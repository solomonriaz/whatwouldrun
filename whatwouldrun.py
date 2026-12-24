"""Says which programs a shell command would start and which files it would change, without running it."""

import argparse
import json
import posixpath
import re
import sys
from itertools import pairwise

from programs import GAP, HARMLESS, SHELLS, WRAPPERS, effects
from shell import CannotRead, parse

DEEPEST = 20  # calls inside of calls
MOST = 1000  # words from one pair of braces
LONGEST = 20_000  # commands to look at, a short text can stand for millions


class Answer:
    """`runs` has the programs with their arguments, `files` has the files for each kind of access.

    `unsure` has the reasons why something may be missing here. If it is empty, the answer is meant to be complete.
    Text that is not known yet shows as `…`. `read` is False if the command could not even be read.
    """

    def __init__(self):
        self.runs, self.unsure, self.read, self.steps = [], [], True, 0
        self.files = {"read": [], "write": [], "delete": [], "network": []}

    def add(self, what, thing):
        place = {"run": self.runs, "unsure": self.unsure, **self.files}[what]
        thing = thing.replace(GAP, "…")
        if thing not in place:
            place.append(thing)

    @property
    def programs(self):
        return sorted({run.split(" ")[0] for run in self.runs})

    def __str__(self):
        names = {"read": "reads", "write": "writes", "delete": "deletes", "network": "contacts"}
        rows = [("runs", r) for r in self.runs] + [(names[k], f) for k, files in self.files.items() for f in files]
        rows += [("cannot tell", reason) for reason in self.unsure]
        return "\n".join(f"{what:<12}{thing}" for what, thing in rows) or "nothing"


def what_would_run(text):
    answer = Answer()
    try:
        script = parse(text)
    except (CannotRead, RecursionError) as error:
        answer.add("unsure", str(error) if isinstance(error, CannotRead) else "it is nested too deeply")
        answer.read = False
        return answer
    try:
        Walk(answer).script(script)
    except (CannotRead, RecursionError) as error:
        answer.add("unsure", str(error) if isinstance(error, CannotRead) else "it is nested too deeply")
    return answer


class Walk:
    """Goes through the tree and keeps in mind what each variable can be. A variable that is not certain is None."""

    def __init__(self, answer, depth=0):
        self.answer, self.depth = answer, depth
        self.variables, self.folder, self.functions = {}, "", {}

    # what is known at one point, and what is still known if something may or may not have happened

    def state(self):
        return dict(self.variables), self.folder, dict(self.functions)

    def back_to(self, state):
        self.variables, self.folder, self.functions = dict(state[0]), state[1], dict(state[2])

    def maybe(self, state):
        """Either this happened or `state` is still true."""
        self.variables = {k: v if state[0].get(k) == v else None for k, v in {**state[0], **self.variables}.items()}
        self.folder = self.folder if self.folder == state[1] else GAP
        for name, body in state[2].items():
            if self.functions.get(name, body) != body:
                self.answer.add("unsure", f"there are two functions called {name}")
        self.functions = {**state[2], **self.functions}

    def script(self, nodes):
        for node in nodes:
            self.node(node)

    def apart(self, nodes):
        """Runs in a process of its own, so nothing is remembered afterwards."""
        state = self.state()
        self.script(nodes)
        self.back_to(state)

    def node(self, node):
        kind = node[0]
        self.answer.steps += 1
        if self.answer.steps > LONGEST:
            raise CannotRead("there is too much to look at")
        if kind == "command":
            self.command(*node[1:])
        elif kind == "pipe":
            for part in node[1]:
                self.apart([part])
        elif kind == "background":
            self.apart([node[1]])
        elif kind in ("and", "or"):
            self.node(node[1])
            state = self.state()
            self.node(node[2])
            self.maybe(state)
        elif kind == "subshell":
            state = self.state()
            self.redirect(node[2])
            self.script(node[1])
            self.back_to(state)
        elif kind == "group":
            self.redirect(node[2])
            self.script(node[1])
        elif kind == "if":
            self.ways([[*test, *script] for test, script in node[1]] + [node[2]])
        elif kind == "case":
            self.words([node[1]])
            self.ways([*node[2], []])
        elif kind == "for":
            self.loop(node)
        elif kind == "while":
            self.again([*node[1], *node[2]])
        elif kind == "function":
            self.functions[node[1]] = node[2]

    def ways(self, scripts):
        before, after = self.state(), None
        for script in scripts:
            self.back_to(before)
            self.script(script)
            if after:
                self.maybe(after)
            after = self.state()

    def again(self, script):
        """Goes round until nothing new is learned about the variables."""
        for _ in range(DEEPEST):
            state = self.state()
            self.script(script)
            self.maybe(state)
            if self.state() == state:
                return
        self.answer.add("unsure", "a loop changes too much")

    def loop(self, node):
        _, name, words, script = node
        fields = [GAP] if words is None else self.words(words)
        state = self.state()
        for field in dict.fromkeys(fields):
            self.variables[name] = field
            self.again(script)
        self.maybe(state)

    # words

    def value(self, name):
        if name in ("HOME", "PWD", "OLDPWD") and name not in self.variables:
            return {"HOME": "~", "PWD": self.folder or "."}.get(name, GAP)
        value = self.variables.get(name)
        return GAP if value is None else value

    def words(self, words):
        """The arguments that a list of words turns into."""
        out = []
        for parts in words:
            fields = self.fields(parts)
            out += [f for field in fields for f in braces(field)]
        return [text.replace("\1", "") for text in out]

    def fields(self, parts):
        """One word can turn into several, or into none. Characters that stand for themselves get a \\1 before them."""
        out, open_, seen = [""], False, False
        for part in parts:
            kind = part[0]
            if kind == "text":
                text = part[1]
                if part[2]:
                    text = re.sub(r"([{},])", "\1\\1", text)
                elif not out[-1] and not seen and re.match(r"~(/|$)", text):
                    text = self.value("HOME") + text[1:]
                out[-1] += text
                seen = True
                continue
            if kind == "changes":
                self.variables[part[1]] = None
                continue
            if kind == "variable":
                quoted, text = part[2], self.value(part[1])
            elif kind == "files":
                quoted, text = True, "/dev/fd/63"
                self.apart(part[1])
            elif kind == "output":
                quoted, text = part[2], GAP
                self.apart(part[1])
            else:
                quoted, text = part[2], GAP
                self.fields(part[1])
            text = re.sub(r"([{},])", "\1\\1", text)
            if quoted:
                out[-1] += text
                seen = True
            else:
                pieces = re.split(r"[ \t\n]+", text)
                out[-1] += pieces[0]
                out += pieces[1:]
                open_ = True
        return [f for f in out if f or not open_] if open_ else out

    def text(self, parts):
        """A word that stays one word, as after = and >."""
        return "".join(
            self.fields([(*p[:-1], True) if p[0] in ("variable", "output", "unknown") else p for p in parts])
        ).replace("\1", "")

    # commands

    def path(self, name):
        if name.startswith(("/", "~", "-")) and name != "-" or not self.folder:
            joined = name
        elif self.folder == GAP:
            joined = f"{GAP}/{name}"
        else:
            joined = f"{self.folder}/{name}"
        if GAP in joined and ".." in joined:
            return joined
        clean = posixpath.normpath(joined) if joined else joined
        return clean + "/" if name.endswith("/") and clean != "/" else clean

    def file(self, what, name):
        if name in ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/stdin", "/dev/tty", "/dev/fd/63"):
            return
        path = self.path(name)
        self.answer.add(what, path)
        if GAP in path and what in ("write", "delete"):
            self.answer.add("unsure", f"the name of a file: {path}")

    def redirect(self, redirections):
        for sign, target in redirections:
            name = self.text(target)
            if sign in ("<<", "<<-", "<<<") or (sign in ("<&", ">&") and re.fullmatch(r"\d*-?", name)):
                continue
            if sign in ("<", "<>", "<&"):
                self.file("read", name)
            if sign not in ("<", "<&"):
                self.file("write", name)

    def command(self, assignments, words, redirections):
        args = self.words(words)
        self.redirect(redirections)
        values = {name: self.text(value) for name, value in assignments}
        for name in values:
            if name in ("PATH", "IFS", "BASH_ENV", "ENV", "LD_PRELOAD", "PROMPT_COMMAND"):
                self.answer.add("unsure", f"{name} is changed, so other programs may run")
        if args:
            self.run(args)
        elif words:
            self.answer.add("unsure", "the name of a program")
        else:
            self.variables.update(values)

    def run(self, args):
        name, rest = args[0], args[1:]
        if GAP in name:
            self.answer.add("run", " ".join(args))
            self.answer.add("unsure", f"the name of a program: {name}")
        elif name in self.functions:
            self.call(name, rest)
        elif builtin := getattr(self, "do_" + {".": "source"}.get(name, name), None):
            builtin(rest)
        elif name in HARMLESS:
            if name in ("set", "shopt", "getopts", "let"):
                self.variables = dict.fromkeys(self.variables)
        else:
            self.answer.add("run", " ".join(quote(a) for a in args))
            self.program(posixpath.basename(name), rest)
            if "/" in name and not name.startswith(("/bin/", "/usr/bin/")):
                self.answer.add("unsure", f"{name} may be any program")

    def program(self, name, args):
        if name in WRAPPERS:
            self.wrapper(name, args)
        elif name in SHELLS:
            self.shell(name, args)
        elif name == "xargs":
            self.xargs(args)
        elif name == "find":
            self.find(args)
        else:
            for what, thing in effects(name, args):
                if what in ("read", "write", "delete"):
                    self.file(what, thing)
                else:
                    self.answer.add(what, thing)
            if any(GAP in a and not a.strip(GAP) for a in args):
                self.answer.add("unsure", f"an argument of {name}")

    def deeper(self, script):
        """Something that starts from the beginning: another shell, or a text that becomes a command."""
        if self.depth >= DEEPEST:
            self.answer.add("unsure", "it goes deeper and deeper")
            return
        if GAP in script:
            self.answer.add("unsure", "a command that is put together while it runs")
        try:
            tree = parse(script.replace(GAP, "$_"))
        except CannotRead as error:
            self.answer.add("unsure", str(error))
            return
        self.depth += 1
        self.script(tree)
        self.depth -= 1

    def call(self, name, args):
        if self.depth >= DEEPEST:
            self.answer.add("unsure", f"{name} calls itself again and again")
            return
        body, state = self.functions[name], self.variables
        own = {str(i): a for i, a in enumerate(args, 1)}
        self.variables = {**{k: v for k, v in state.items() if not k.isdigit()}, **own}
        self.depth += 1
        self.node(body)
        self.depth -= 1
        self.variables = {**self.variables, **{k: v for k, v in state.items() if k.isdigit()}}

    def wrapper(self, name, args):
        flags, values, before = WRAPPERS[name]
        while args and args[0].startswith("-") and len(args[0]) > 1:
            arg, args = args[0], args[1:]
            if arg == "--":
                break
            letters = arg[1:]
            if arg.startswith("--"):
                if "=" not in arg and arg[2:] not in ("preserve-status", "foreground", "ignore-environment"):
                    self.answer.add("unsure", f"I do not know the option {arg} of {name}")
            elif letters[0] in values:
                args = args if len(letters) > 1 else args[1:]
            elif name == "nice" and letters.isdigit():
                pass
            elif any(c not in flags for c in letters):
                self.answer.add("unsure", f"I do not know the option {arg} of {name}")
        args = args[before:]
        if name in ("env", "sudo"):
            while args and re.match(r"[A-Za-z_]\w*=", args[0]):
                if args[0].startswith(("PATH=", "LD_PRELOAD=", "BASH_ENV=")):
                    self.answer.add("unsure", "PATH is changed, so other programs may run")
                args = args[1:]
        if args:
            self.outside(args)

    def outside(self, args):
        """Started by another program, so the functions of this shell do not count."""
        functions, self.functions = self.functions, {}
        if args:
            self.run(args)
        self.functions = functions

    def shell(self, name, args):
        while args and re.fullmatch(r"-[aefluvx]+|--(norc|noprofile|posix)|-o|pipefail", args[0]):
            args = args[1:]
        if args and re.fullmatch(r"-[aefluvx]*c", args[0]) and len(args) > 1:
            state = self.state()
            self.variables, self.functions = {str(i): a for i, a in enumerate(args[2:])}, {}
            self.deeper(args[1])
            self.back_to(state)
        elif args and not args[0].startswith("-"):
            self.file("read", args[0])
            self.answer.add("unsure", f"{name} runs {args[0]}, which I have not read")
        else:
            self.answer.add("unsure", f"{name} runs commands that come from somewhere else")

    def xargs(self, args):
        i, replaced = 0, None
        while i < len(args) and args[i].startswith("-"):
            letter, value = args[i][1:2], args[i][2:]
            if letter not in "0rtpnLPIdsE" or args[i].startswith("--"):
                self.answer.add("unsure", f"I do not know the option {args[i]} of xargs")
            elif letter in "nLPIdsE":
                if not value:
                    i += 1
                    value = args[i] if i < len(args) else ""
                replaced = value if letter == "I" else replaced
            i += 1
        rest = args[i:] or ["echo"]
        self.outside([a.replace(replaced, GAP) for a in rest] if replaced else [*rest, GAP])

    def find(self, args):
        at = next((i for i, a in enumerate(args) if a.startswith("-") or a in ("(", "!")), len(args))
        places, tests = args[:at] or ["."], args[at:]
        for place in places:
            self.file("read", place)
        found, i = [place.rstrip("/") + "/*" for place in places], 0
        names = [tests[i + 1] for i, t in enumerate(tests[:-1]) if t == "-name"]
        if len(names) == 1 and not {"-o", "!", "-not"} & set(tests):
            found = [place.rstrip("/") + "/**/" + names[0] for place in places]
        while i < len(tests):
            test = tests[i]
            i += 1
            if test == "-delete":
                for path in found:
                    self.file("delete", path)
            elif test in ("-exec", "-execdir", "-ok", "-okdir"):
                end = next((k for k in range(i, len(tests)) if tests[k] in (";", "+")), len(tests))
                for path in found:
                    self.outside([a.replace("{}", path) for a in tests[i:end]])
                i = end + 1
            elif test in ("-fprint", "-fprint0", "-fls"):
                self.file("write", tests[i] if i < len(tests) else "")
                i += 1
            elif test in (
                "-name",
                "-iname",
                "-path",
                "-type",
                "-size",
                "-mtime",
                "-mmin",
                "-maxdepth",
                "-mindepth",
                "-newer",
                "-user",
                "-perm",
                "-regex",
            ):
                i += 1
            elif test not in (
                "-print",
                "-print0",
                "-o",
                "-a",
                "-and",
                "-or",
                "!",
                "-not",
                "(",
                ")",
                "-empty",
                "-prune",
                "-depth",
                "-ls",
                "-quit",
            ):
                self.answer.add("unsure", f"I do not know the option {test} of find")

    # commands that are part of the shell

    def do_cd(self, args):
        args = [a for a in args if a not in ("-P", "-L", "--")]
        place = args[0] if args else "~"
        self.folder = GAP if place == "-" or GAP in place else self.path(place)
        self.folder = "" if self.folder == "." else self.folder.rstrip("/") or "/"

    def do_pushd(self, args):
        self.do_cd(args)

    def do_popd(self, args):
        self.folder = GAP

    def do_export(self, args):
        for arg in args:
            name, equal, value = arg.partition("=")
            if equal:
                self.variables[name] = value
                if name in ("PATH", "IFS", "BASH_ENV", "ENV", "LD_PRELOAD"):
                    self.answer.add("unsure", f"{name} is changed, so other programs may run")
            elif arg.startswith("-") and arg not in ("-r", "-x", "-g", "-i"):
                self.answer.add("unsure", f"I do not know the option {arg}")

    do_local = do_declare = do_typeset = do_readonly = do_export

    def do_printf(self, args):
        if args[:1] == ["-v"]:
            self.variables[args[1] if len(args) > 1 else ""] = None

    def do_unset(self, args):
        self.variables |= dict.fromkeys(args, "")

    def do_read(self, args):
        self.variables |= dict.fromkeys([a for a in args if not a.startswith("-")])

    def do_mapfile(self, args):
        self.do_read(args)

    def do_eval(self, args):
        self.deeper(" ".join(args))

    def do_source(self, args):
        self.file("read", args[0] if args else "")
        self.answer.add("unsure", f"it runs {args[0] if args else 'a file'}, which I have not read")

    def do_trap(self, args):
        if args and args[0] != "-":
            state = self.state()
            self.deeper(args[0])
            self.back_to(state)

    def do_alias(self, args):
        self.answer.add("unsure", "alias changes what later commands mean")

    do_enable = do_bind = do_complete = do_fc = do_alias

    def do_builtin(self, args):
        if args:
            self.run(args)

    def do_command(self, args):
        if args and args[0] not in ("-v", "-V"):
            self.wrapper("command", args)

    def do_exec(self, args):
        if args:
            self.wrapper("exec", args)


def braces(text):
    """a{b,c} turns into ab and ac, and a{1..3} into a1, a2 and a3. A \1 protects the character after it."""
    for start in (m.start() for m in re.finditer(r"(?<!\x01)\{", text)):
        depth, cuts = 0, [start]
        for sign in re.finditer(r"(?<!\x01)[{},]", text[start:]):
            at = start + sign.start()
            depth += {"{": 1, "}": -1}.get(sign.group(), 0)
            if depth == 0 or (depth == 1 and sign.group() == ","):
                cuts.append(at)
            if depth == 0:
                break
        if depth or len(cuts) == 1:
            continue
        inside = [text[i + 1 : k] for i, k in pairwise(cuts)]
        if len(inside) == 1:
            inside = steps(inside[0])
        if inside:
            after = braces(text[cuts[-1] + 1 :])
            out = [text[:start] + one + rest for option in inside for one in braces(option) for rest in after]
            if len(out) > MOST:
                raise CannotRead("the braces { } make too many words")
            return out
    return [text]


def steps(text):
    """The numbers or letters of 1..5, or nothing if it is something else."""
    match = re.fullmatch(r"(-?\d+)\.\.(-?\d+)|([a-zA-Z])\.\.([a-zA-Z])", text)
    if not match:
        if ".." in text:
            raise CannotRead(f"{{{text}}} is not covered")
        return []
    if match.group(1) and re.search(r"\b0\d", text):
        raise CannotRead("zeros before a number are not covered")
    low, high = (int(x) for x in match.group(1, 2)) if match.group(1) else (ord(x) for x in match.group(3, 4))
    if abs(high - low) > MOST:
        raise CannotRead("the braces { } make too many words")
    numbers = range(low, high + 1) if low <= high else range(low, high - 1, -1)
    return [str(n) if match.group(1) else chr(n) for n in numbers]


def quote(arg):
    return arg if re.fullmatch(r"[\w@%+=:,./~*?\[\]{}\0-]+", arg) else "'" + arg.replace("'", "'\\''") + "'"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="whatwouldrun", description=__doc__)
    parser.add_argument("command", nargs="?", help="the command as one text, otherwise it is read from the input")
    parser.add_argument("--json", action="store_true", help="for other programs")
    options_ = parser.parse_args(argv)
    answer = what_would_run(sys.stdin.read() if options_.command is None else options_.command)
    if options_.json:
        print(json.dumps({"runs": answer.runs, **answer.files, "cannot tell": answer.unsure}, ensure_ascii=False))
    else:
        print(answer)
    return 3 if answer.unsure else 0


if __name__ == "__main__":
    sys.exit(main())
