"""Reads the text of a shell command into a tree. Nothing is run and nothing is replaced here.

A script is a list of nodes, and a node is a tuple that starts with its kind:
    ("command", assignments, words, redirections)   ("pipe", [node, ...])   ("and", node, node)   ("or", node, node)
    ("subshell", script, redirections)   ("group", script, redirections)   ("background", node)
    ("if", [(script, script), ...], script)   ("for", name, words, script)   ("while", script, script)
    ("case", word, [script, ...])   ("function", name, node)
A word is a list of parts: ("text", string, quoted), ("variable", name, quoted), ("output", script, quoted),
("files", script) for <( ), and ("unknown", [parts inside], quoted) for everything that would have to be worked out.
Inside of it, ("changes", name) is a variable that gets a new value on the way, as in $((n++)).
"""

import re

SPECIAL = "|&;()<> \t\n"
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
RESERVED = {
    "if",
    "then",
    "else",
    "elif",
    "fi",
    "for",
    "while",
    "until",
    "do",
    "done",
    "case",
    "esac",
    "in",
    "{",
    "}",
    "!",
}
REDIRECT = re.compile(r"(\d*)(&>>|&>|<<<|<<-|<<|<>|<&|>&|>>|>\||<|>)")
CHANGES = re.compile(rf"({NAME.pattern})\s*(?:[-+*/%&|^]?=(?!=)|<<=|>>=|\+\+|--)|(?:\+\+|--)\s*({NAME.pattern})")
OTHERS = re.compile(r"(\(\(|\[\[|function|select|coproc|time)(?=[\s(]|$)")


class CannotRead(ValueError):
    """The text is not a complete command, or it uses a part of the language that is not covered."""


def parse(text):
    reader = Reader(text)
    script = reader.script(())
    if reader.at < len(text):
        raise CannotRead(f"unexpected {text[reader.at : reader.at + 10]!r}")
    return script


class Reader:
    def __init__(self, text):
        self.text, self.at, self.waiting = text, 0, []

    def starts(self, *options):
        return next((o for o in options if self.text.startswith(o, self.at)), None)

    def take(self, option):
        if not self.starts(option):
            raise CannotRead(f"expected {option!r} at position {self.at}")
        self.at += len(option)

    def space(self, lines=False):
        while self.at < len(self.text):
            if self.text[self.at] in " \t":
                self.at += 1
            elif self.starts("\\\n"):
                self.at += 2
            elif self.text[self.at] == "#" and (self.at == 0 or self.text[self.at - 1] in SPECIAL):
                end = self.text.find("\n", self.at)
                self.at = len(self.text) if end < 0 else end
            elif lines and self.text[self.at] == "\n":
                self.newline()
            else:
                return

    def newline(self):
        """After a line with << come the lines that belong to it."""
        self.at += 1
        for end, tabs, quoted, parts in self.waiting:
            body = []
            while True:
                if self.at >= len(self.text):
                    raise CannotRead(f"the text up to {end!r} is missing")
                stop = self.text.find("\n", self.at)
                stop = len(self.text) if stop < 0 else stop
                line = self.text[self.at : stop]
                self.at = stop + 1
                if (line.lstrip("\t") if tabs else line) == end:
                    self.at = min(self.at, len(self.text))
                    break
                body.append(line + "\n")
            inside = "".join(body)
            parts += [("text", inside, True)] if quoted else Reader(inside).quoted(None)
        self.waiting = []

    def reserved(self):
        """The reserved word at this place, if there is one."""
        match = re.compile(r"[a-z]+|[{}!]").match(self.text, self.at)
        end = match and match.end()
        after = self.text[end] if match and end < len(self.text) else " "
        return match.group() if match and match.group() in RESERVED and after in SPECIAL else None

    def script(self, stop):
        """Commands up to one of the words or characters in `stop`."""
        out = []
        while True:
            self.space(lines=True)
            if self.at >= len(self.text) or self.starts(")", ";;") or self.reserved() in stop:
                return out
            node = self.chain()
            self.space()
            if self.starts("&") and not self.starts("&&"):
                self.at += 1
                node = ("background", node)
            elif self.starts(";") and not self.starts(";;"):
                self.at += 1
            elif self.at < len(self.text) and not self.starts("\n", ")", ";;"):
                raise CannotRead(f"unexpected {self.text[self.at : self.at + 10]!r}")
            out.append(node)

    def body(self, *stop):
        """Like script, but it may not be empty."""
        out = self.script(stop)
        if not out:
            raise CannotRead("a command is missing")
        return out

    def chain(self):
        node = self.pipe()
        while True:
            self.space()
            sign = self.starts("&&", "||")
            if not sign:
                return node
            self.at += 2
            self.space(lines=True)
            node = ("and" if sign == "&&" else "or", node, self.pipe())

    def pipe(self):
        while self.reserved() == "!":
            self.at += 1
            self.space()
        nodes = [self.command()]
        while True:
            self.space()
            if not self.starts("|") or self.starts("||"):
                return nodes[0] if len(nodes) == 1 else ("pipe", nodes)
            self.at += 2 if self.starts("|&") else 1
            self.space(lines=True)
            nodes.append(self.command())

    def word_is(self, word):
        self.space(lines=True)
        if self.reserved() != word:
            raise CannotRead(f"expected {word!r} at position {self.at}")
        self.at += len(word)

    def command(self):
        self.space()
        if match := OTHERS.match(self.text, self.at):
            raise CannotRead(f"{match.group()} is not covered")
        if self.starts("("):
            self.at += 1
            script = self.body()
            self.take(")")
            return "subshell", script, self.redirections()
        word = self.reserved()
        if word is None:
            return self.simple()
        self.at += len(word)
        if word == "{":
            script = self.body("}")
            self.word_is("}")
            return "group", script, self.redirections()
        if word == "if":
            node = self.condition()
        elif word in ("while", "until"):
            test = self.body("do")
            node = "while", test, self.loop()
        elif word == "for":
            node = self.each()
        elif word == "case":
            node = self.case()
        else:
            raise CannotRead(f"unexpected {word!r}")
        after = self.redirections()
        return ("group", [node], after) if after else node

    def condition(self):
        ways, last = [], []
        while True:
            test = self.body("then")
            self.word_is("then")
            ways.append((test, self.body("elif", "else", "fi")))
            word = self.reserved()
            if word is None:
                raise CannotRead("expected 'fi'")
            self.at += len(word)
            if word == "else":
                last = self.body("fi")
                self.word_is("fi")
            if word != "elif":
                return "if", ways, last

    def loop(self):
        self.word_is("do")
        script = self.body("done")
        self.word_is("done")
        return script

    def each(self):
        self.space()
        name = NAME.match(self.text, self.at)
        if not name:
            raise CannotRead("expected a name after 'for'")
        self.at, words = name.end(), None
        self.space(lines=True)
        if self.reserved() == "in":
            self.at += 2
            words = self.words()
            self.space()
            if not self.starts(";", "\n"):
                raise CannotRead("expected ';' after the words of 'for'")
        if self.starts(";") and not self.starts(";;"):
            self.at += 1
        return "for", name.group(), words, self.loop()

    def case(self):
        self.space()
        word, scripts = self.word(), []
        self.word_is("in")
        while True:
            self.space(lines=True)
            if self.reserved() == "esac":
                self.at += 4
                return "case", word, scripts
            if self.starts("("):
                self.at += 1
            while True:
                self.space()
                self.word()
                self.space()
                if not self.starts("|"):
                    break
                self.at += 1
            self.take(")")
            scripts.append(self.script(("esac",)))
            if self.starts(";;"):
                self.at += 2
            elif self.reserved() != "esac":
                raise CannotRead("expected ';;' or 'esac'")

    def words(self):
        out = []
        while True:
            self.space()
            if self.at >= len(self.text) or (self.text[self.at] in SPECIAL and not self.starts("<(", ">(")):
                return out
            out.append(self.word())

    def redirections(self):
        out = []
        while True:
            self.space()
            match = REDIRECT.match(self.text, self.at)
            if not match or self.starts("<(", ">("):
                return out
            self.at = match.end()
            self.space()
            sign, start = match.group(2), self.at
            target = self.word()
            if sign in ("<<", "<<-"):
                raw = self.text[start : self.at]
                end, body = re.sub(r"""['"\\]""", "", raw), []
                self.waiting.append((end, sign == "<<-", end != raw, body))
                target = body
            out.append((sign, target))

    def simple(self):
        assignments, words, redirections = [], [], []
        while True:
            redirections += self.redirections()
            if self.at >= len(self.text) or (self.text[self.at] in SPECIAL and not self.starts("<(", ">(")):
                break
            match = re.compile(rf"({NAME.pattern})(\+?)=").match(self.text, self.at)
            if match and not words:
                self.at = match.end()
                if self.starts("("):
                    raise CannotRead("arrays are not covered")
                empty = self.at >= len(self.text) or self.text[self.at] in SPECIAL
                value = [] if empty else self.word()
                assignments.append((match.group(1), [("unknown", value, True)] if match.group(2) else value))
                continue
            words.append(self.word())
            self.space()
            if self.starts("(") and len(words) == 1 and not assignments:
                return self.function(words[0])
        if not (assignments or words or redirections):
            raise CannotRead(f"a command is missing at position {self.at}")
        return "command", assignments, words, redirections

    def function(self, word):
        self.at += 1
        self.space()
        self.take(")")
        if len(word) != 1 or word[0][0] != "text" or word[0][2]:
            raise CannotRead("a strange name for a function")
        self.space(lines=True)
        if not self.starts("(") and self.reserved() not in ("{", "if", "for", "while", "until", "case"):
            raise CannotRead("expected the body of a function")
        return "function", word[0][1], self.command()

    def word(self):
        parts, start = [], self.at
        while self.at < len(self.text):
            c = self.text[self.at]
            if self.starts("<(", ">("):
                self.at += 2
                script = self.script(())
                self.take(")")
                parts.append(("files", script))
            elif c in SPECIAL:
                break
            elif c == "'":
                end = self.text.find("'", self.at + 1)
                if end < 0:
                    raise CannotRead("a ' is missing")
                parts.append(("text", self.text[self.at + 1 : end], True))
                self.at = end + 1
            elif c == '"':
                self.at += 1
                parts += [("text", "", True), *self.quoted('"')]
                self.take('"')
            elif c == "\\":
                if self.at + 1 >= len(self.text):
                    raise CannotRead("nothing after the last \\")
                if self.text[self.at + 1] != "\n":
                    parts.append(("text", self.text[self.at + 1], True))
                self.at += 2
            elif c in "$`":
                parts.append(self.dollar(False))
            else:
                end = self.at + 1
                while end < len(self.text) and self.text[end] not in SPECIAL + "'\"\\$`":
                    end += 1
                parts.append(("text", self.text[self.at : end], False))
                self.at = end
        if self.at == start:
            raise CannotRead(f"a word is missing at position {self.at}")
        return parts

    def quoted(self, stop):
        """The parts between double quotes, or up to the end if `stop` is None."""
        parts, text = [], ""
        while self.at < len(self.text) and self.text[self.at] != stop:
            c = self.text[self.at]
            if c == "\\" and self.text[self.at + 1 : self.at + 2] in ("$", "`", '"', "\\", "\n"):
                follows = self.text[self.at + 1]
                text += "" if follows == "\n" else "\\" + follows if follows == '"' and stop is None else follows
                self.at += 2
            elif c in "$`":
                parts += [("text", text, True), self.dollar(True)]
                text = ""
            else:
                text += c
                self.at += 1
        if stop and self.at >= len(self.text):
            raise CannotRead(f"a {stop} is missing")
        return [*parts, ("text", text, True)]

    def dollar(self, quoted):
        """Something that starts with $ or a backquote."""
        if self.starts("`"):
            end = self.at + 1
            while end < len(self.text) and self.text[end] != "`":
                end += 2 if self.text[end] == "\\" else 1
            if end >= len(self.text):
                raise CannotRead("a ` is missing")
            inside = re.sub(r"\\([$`\\])", r"\1", self.text[self.at + 1 : end])
            self.at = end + 1
            return "output", parse(inside), quoted
        self.at += 1
        if self.starts("(("):
            return "unknown", self.arithmetic(), quoted
        if self.starts("("):
            self.at += 1
            script = self.script(())
            self.take(")")
            return "output", script, quoted
        if self.starts("{"):
            return self.braces(quoted)
        if self.starts("'", '"') and not quoted:
            raise CannotRead("$'...' is not covered")
        match = re.compile(rf"{NAME.pattern}|[0-9@*#?$!-]").match(self.text, self.at)
        if not match:
            return "text", "$", True
        self.at = match.end()
        return "variable", match.group(), quoted

    def braces(self, quoted):
        """${name} is a variable. In ${name:-other} and the like, the parts inside are kept, they may run something."""
        plain = re.compile(rf"\{{({NAME.pattern}|[0-9]+|[@*#?$!-])\}}").match(self.text, self.at)
        if plain:
            self.at = plain.end()
            return "variable", plain.group(1), quoted
        match = re.compile(rf"\{{[!#]?({NAME.pattern}|[0-9]+|[@*#?$!-])").match(self.text, self.at)
        if not match:
            raise CannotRead("a strange ${ }")
        self.at, parts = match.end(), []
        if self.starts(":=", "="):
            parts.append(("changes", match.group(1)))
        while not self.starts("}"):
            if self.at >= len(self.text):
                raise CannotRead("a } is missing")
            c = self.text[self.at]
            if c in "$`":
                parts.append(self.dollar(True))
            elif c == "'" and not quoted:
                end = self.text.find("'", self.at + 1)
                if end < 0:
                    raise CannotRead("a ' is missing")
                self.at = end + 1
            elif c == '"':
                self.at += 1
                parts += self.quoted('"')
                self.take('"')
            else:
                self.at += 2 if c == "\\" else 1
        self.at += 1
        return "unknown", parts, quoted

    def arithmetic(self):
        self.at += 2
        parts, depth, start = [], 0, self.at
        while not (depth == 0 and self.starts("))")):
            if self.at >= len(self.text) or depth < 0:
                raise CannotRead("a )) is missing")
            c = self.text[self.at]
            if c in "$`":
                parts.append(self.dollar(True))
                continue
            depth += (c == "(") - (c == ")")
            self.at += 1
        for match in CHANGES.finditer(self.text, start, self.at):
            parts.append(("changes", match.group(1) or match.group(2)))
        self.at += 2
        return parts
