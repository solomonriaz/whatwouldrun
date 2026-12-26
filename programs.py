"""What common programs do with the files they are given.

`TABLE` has a line for each program: its options without a value, its options with a value, and what the other
arguments are. An option that is not in the line is reported, because it could change everything.
"""

import re

GAP = "\0"  # stands for text that is only known when the command runs

# read, write, delete: files. first: the first argument is no file. none: no files at all.
TABLE = {
    "basename": ("a", {"s": None}, "none"),
    "cat": ("benstuvAET", {}, "read"),
    "chmod": ("RfvcHLP", {"reference": "read"}, "first write"),
    "chown": ("RfvchHLP", {"reference": "read"}, "first write"),
    "cmp": ("bls", {"n": None, "i": None}, "read"),
    "comm": ("123i", {}, "read"),
    "cut": ("ns", {"b": None, "c": None, "d": None, "f": None, "output-delimiter": None}, "read"),
    "date": ("uR", {"d": None, "r": "read", "iso-8601": None}, "none"),
    "df": ("ahHiklmPT", {}, "read"),
    "diff": ("abBcdeiNqrstTuwy", {"U": None, "C": None, "x": None, "color": None}, "read"),
    "dirname": ("", {}, "none"),
    "du": ("achHkLmsx", {"d": None, "max-depth": None}, "read"),
    "expr": ("", {}, "none"),
    "file": ("biLz", {}, "read"),
    "fold": ("bs", {"w": None}, "read"),
    "grep": ("abcEFGhHiIlLnoPqrRsvwxyzZ", {"A": None, "B": None, "C": None, "e": "script", "f": "script read", "m": None, "include": None, "exclude": None, "exclude-dir": None, "color": None}, "script read"),
    "head": ("qv", {"n": None, "c": None}, "read"),
    "hostname": ("fs", {}, "none"),
    "id": ("ugnGr", {}, "none"),
    "join": ("i", {"1": None, "2": None, "t": None, "a": None, "v": None, "o": None, "e": None, "j": None}, "read"),
    "jq": ("acCeMnrRsS", {}, "script read"),
    "ls": ("1aAbBcCdfFgGhHiklLmnopqrRsStTuUvwx", {"color": None}, "read"),
    "md5sum": ("bt", {}, "read"),
    "mkdir": ("pv", {"m": None}, "write"),
    "mktemp": ("du", {"t": None, "p": None}, "write"),
    "nl": ("p", {"b": None, "n": None, "s": None, "w": None, "v": None}, "read"),
    "od": ("bcdox", {"A": None, "t": None, "N": None, "j": None, "w": None}, "read"),
    "paste": ("s", {"d": None}, "read"),
    "ps": ("aAefuxwlj", {"o": None, "p": None, "u": None}, "none"),
    "readlink": ("fenm", {}, "read"),
    "realpath": ("ems", {"relative-to": None}, "read"),
    "rm": ("rRfvdiI", {}, "delete"),
    "rmdir": ("pv", {}, "delete"),
    "seq": ("w", {"s": None, "f": None}, "none"),
    "sha256sum": ("bt", {}, "read"),
    "shasum": ("bt", {"a": None}, "read"),
    "sleep": ("", {}, "none"),
    "sort": ("bcdfghiMnRrsuVz", {"k": None, "t": None, "o": "write"}, "read"),
    "split": ("d", {"l": None, "b": None, "a": None, "n": None}, "split"),
    "stat": ("Lt", {"f": None, "c": None}, "read"),
    "tac": ("br", {"s": None}, "read"),
    "tail": ("fFqrv", {"n": None, "c": None}, "read"),
    "tee": ("ai", {}, "write"),
    "touch": ("acmh", {"d": None, "t": None, "r": "read"}, "write"),
    "tr": ("cCdst", {}, "none"),
    "truncate": ("co", {"s": None, "r": "read"}, "write"),
    "tty": ("s", {}, "none"),
    "uname": ("amnprsv", {}, "none"),
    "uniq": ("cdiu", {"f": None, "s": None, "w": None}, "in out"),
    "wc": ("clmwL", {}, "read"),
    "which": ("as", {}, "none"),
    "whoami": ("", {}, "none"),
    "yes": ("", {}, "none"),
}  # fmt: skip
LONG = {  # long names of options without a value that are common, they do no harm
    "all", "append", "brief", "count", "force", "human-readable", "ignore-case", "invert-match", "line-number", "lines",
    "parents", "quiet", "recursive", "reverse", "silent", "summarize", "unique", "verbose", "version", "help",
}  # fmt: skip
WRAPPERS = {  # programs that start another one: options without a value, options with a value, arguments before it
    "command": ("p", "", 0),
    "exec": ("cl", "a", 0),
    "env": ("i0", "uC", 0),
    "ionice": ("t", "cn", 0),
    "nice": ("", "n", 0),
    "nohup": ("", "", 0),
    "setsid": ("fw", "", 0),
    "stdbuf": ("", "ioe", 0),
    "sudo": ("AbEHnPSik", "ugpCrT", 0),
    "time": ("alp", "fo", 0),
    "timeout": ("v", "ks", 1),
}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
HARMLESS = {"echo", "printf", "true", "false", ":", "test", "[", "pwd", "wait", "shift", "return", "exit", "break", "continue", "hash", "type", "umask", "ulimit", "times", "jobs", "kill", "set", "shopt", "let", "getopts", "logout", "history"}  # fmt: skip
READING_GIT = {"status", "log", "diff", "show", "blame", "describe", "rev-parse", "ls-files", "shortlog", "grep"}
SAFE_SED = re.compile(r"\s*(?:(?:\d+|\$|/[^/]*/)(?:,(?:\d+|\$|/[^/]*/))?\s*)?(?:[dp]|s([/|#,@:])(?:(?!\1).)*\1(?:(?!\1).)*\1[gpIi0-9]*)\s*", re.DOTALL)  # fmt: skip


def options(args, flags, values):
    """Splits arguments into options with their value, other arguments, and options that are not known."""
    found, rest, strange, i = [], [], [], 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            rest += args[i:]
            break
        if arg.startswith("--"):
            name, equal, value = arg[2:].partition("=")
            if name in values:
                if not equal and name != "color":
                    value, i = args[i] if i < len(args) else "", i + 1
                found.append((name, value))
            elif name not in LONG or equal:
                strange.append(arg)
        elif arg.startswith("-") and len(arg) > 1:
            for at, letter in enumerate(arg[1:], 2):
                if letter in values:
                    value = arg[at:]
                    if not value:
                        value, i = args[i] if i < len(args) else "", i + 1
                    found.append((letter, value))
                    break
                if letter not in flags and not (letter.isdigit() and arg[1:].isdigit()):
                    strange.append(arg)
                    break
                found.append((letter, None))
        else:
            rest.append(arg)
    return found, rest, strange


def effects(name, args):
    """What a program does with files, as a list of (what, file). "unsure" comes with a reason."""
    out = []
    if name in TABLE:
        flags, values, others = TABLE[name]
        found, rest, strange = options(args, flags, values)
        out += [("unsure", f"I do not know the option {arg} of {name}") for arg in strange]
        out += [(values[k].split()[-1], v) for k, v in found if values.get(k) not in (None, "script")]
        others = others.split()
        if others[0] in ("first", "script"):
            given = others[0] == "script" and any((values.get(k) or "").startswith("script") for k, _ in found)
            rest, others = rest if given else rest[1:], others[1:]
        if others == ["in", "out"]:
            return out + [("read", a) for a in rest[:1]] + [("write", a) for a in rest[1:]]
        if others == ["split"]:
            return out + [("read", a) for a in rest[:1]] + [("write", (rest[1] if len(rest) > 1 else "x") + "*")]
        if name == "mktemp" and not rest:
            return [*out, ("write", "a new file in the folder for temporary files")]
        return out + [(others[0], a) for a in rest if others[0] != "none" and a != "-"]
    return SPECIAL[name](args) if name in SPECIAL else [("unsure", f"I do not know the program {name}")]


def copy(name, args):
    found, rest, strange = options(args, "aAfHiLlnNpPrRsTuvx", {"t": "write", "target-directory": "write"})
    out = [("unsure", f"I do not know the option {arg} of {name}") for arg in strange]
    folder = [v for k, v in found if k in ("t", "target-directory")]
    sources, target = (rest, folder[0]) if folder else (rest[:-1], rest[-1] if rest else "")
    if name == "ln" and len(rest) == 1 and not folder:
        sources, target = rest, rest[0].rstrip("/").rpartition("/")[2]
    out += [("delete" if name == "mv" else "read", a) for a in sources if name != "ln"]
    return [*out, ("write", target)] if target else out


def sed(args):
    if "-i" in args[:-1] and args[args.index("-i") + 1] == "":  # this is how it is written on a Mac
        args = args[: args.index("-i") + 1] + args[args.index("-i") + 2 :]
    place = [a for a in args if re.match(r"-[nErsuz]*i|--in-place", a)]
    args = [re.sub(r"^(-[nErsuz]*)i.*", r"\1", a) if a in place else a for a in args if not a.startswith("--in-place")]
    found, rest, strange = options([a for a in args if a != "-"], "nErsuz", {"e": None, "f": "read"})
    scripts = [v for k, v in found if k == "e"]
    out = [("unsure", f"I do not know the option {arg} of sed") for arg in strange]
    out += [e for k, v in found if k == "f" for e in (("read", v), ("unsure", "the script of sed is in a file"))]
    if not scripts and not any(k == "f" for k, _ in found):
        scripts, rest = rest[:1], rest[1:]
    for script in scripts:
        if not all(
            SAFE_SED.fullmatch(part) for part in ([script] if SAFE_SED.fullmatch(script) else script.split(";"))
        ):
            out.append(("unsure", "the script of sed is too complex, it could write files or start programs"))
    return (
        out
        + [("write" if place else "read", a) for a in rest]
        + [("write", a + place[0].split("i", 1)[1]) for a in rest if place and re.match(r"-\w*i.", place[0])]
    )


def awk(args):
    found, rest, strange = options(args, "", {"F": None, "v": None, "f": "read"})
    out = [("unsure", f"I do not know the option {arg} of awk") for arg in strange]
    if any(k == "f" for k, _ in found):
        return [*out, *(("read", v) for k, v in found if k == "f"), ("unsure", "the program of awk is in a file")]
    if rest and re.search(r">|\||system|getline|@|\0", re.sub(r'"[^">|]*"|/[^/>|]*/', "", rest[0])):
        out.append(("unsure", "the program of awk may write files or start programs"))
    return out + [("read", a) for a in rest[1:]]


def git(args):
    while args[:1] == ["-C"] or args[:1] == ["-c"]:
        args = args[2:]
    if (
        args
        and args[0] in READING_GIT
        and not any(a.startswith(("--output", "--ext-diff", "-O", "--open")) for a in args)
    ):
        return [("read", ".git")]
    return [
        ("write", ".git"),
        ("unsure", f"git {args[0] if args else ''} can change files and start hooks".replace("  ", " ")),
    ]


def curl(args):
    values = dict.fromkeys(
        ["X", "H", "u", "A", "e", "m", "request", "header", "user", "max-time", "retry", "connect-timeout"]
    )
    values |= {
        "o": "write",
        "output": "write",
        "d": "send",
        "data": "send",
        "F": "send",
        "T": "read",
        "K": "read",
        "upload-file": "read",
    }
    found, rest, strange = options(args, "fsSLkIivgO#46", values)
    out = [
        ("unsure", f"I do not know the option {a} of curl")
        for a in strange
        if a not in ("--fail", "--location", "--show-error")
    ]
    out += [(values[k], v) for k, v in found if values.get(k) in ("read", "write") and v != "-"]
    out += [("read", v.partition("@")[2]) for k, v in found if values.get(k) == "send" and "@" in v]
    out += [("write", re.sub(r"[?#].*", "", url).rpartition("/")[2]) for url in rest if any(k == "O" for k, _ in found)]
    return out + [("network", url) for url in rest]


def wget(args):
    values = {"O": "write", "P": None, "o": "write", "T": None, "t": None}
    found, rest, strange = options(args, "qcNnvr", values)
    out = [("unsure", f"I do not know the option {a} of wget") for a in strange]
    out += [("write", v) for k, v in found if values.get(k) and v != "-"]
    folder = next((v.rstrip("/") + "/" for k, v in found if k == "P"), "")
    if not any(k == "O" for k, _ in found):
        out += [
            (
                "write",
                folder
                + (re.sub(r"[?#].*", "", u.partition("://")[2]).partition("/")[2].rpartition("/")[2] or "index.html"),
            )
            for u in rest
        ]
    return out + [("network", url) for url in rest]


def dd(args):
    parts = dict(a.partition("=")[::2] for a in args)
    return [(what, parts[k]) for k, what in (("if", "read"), ("of", "write")) if k in parts]


# The tar of Linux starts another program to compress. When it reads, it notices by itself that it has to.
COMPRESS = {"z": ("gzip", (".gz", ".tgz")), "j": ("bzip2", (".bz2", ".tbz", ".tbz2")), "J": ("xz", (".xz", ".txz"))}


def tar(args):
    if args and not args[0].startswith("-"):
        args = ["-" + args[0], *args[1:]]
    found, rest, strange = options(args, "cxtrzjJvpkm", {"f": None, "C": None, "exclude": None})
    out = [("unsure", f"I do not know the option {a} of tar") for a in strange]
    given = dict(found)
    archive, folder = [given["f"]] if given.get("f", "-") != "-" else [], given.get("C", ".").rstrip("/")
    reads = "x" in given or "t" in given
    for key, (program, endings) in COMPRESS.items():
        if key in given or (reads and any(a.endswith(endings) for a in archive)):
            out.append(("run", f"{program} -d" if reads else program))
    if "x" in given:
        return [*out, *(("read", a) for a in archive), ("write", folder + "/*")]
    if "t" in given:
        return out + [("read", a) for a in archive]
    return out + [("read", folder + "/" + a if "C" in given else a) for a in rest] + [("write", a) for a in archive]


def zipped(args):
    found, rest, strange = options(args, "123456789cdfknrqtv", {"S": None})
    out = [("unsure", f"I do not know the option {a} of gzip") for a in strange]
    keys = {k for k, _ in found}
    if keys & {"c", "t", "l"} or not rest:
        return out + [("read", a) for a in rest]
    new = [a.removesuffix(".gz") if "d" in keys else a + ".gz" for a in rest]
    return out + [("read" if "k" in keys else "delete", a) for a in rest] + [("write", a) for a in new]


SPECIAL = {
    "awk": awk, "curl": curl, "dd": dd, "git": git, "gzip": zipped, "sed": sed, "tar": tar, "wget": wget,
    "gunzip": lambda args: zipped(["-d", *args]),
    "cp": lambda args: copy("cp", args), "mv": lambda args: copy("mv", args), "ln": lambda args: copy("ln", args),
}  # fmt: skip
