"""Compares the answers with what really happens when hand-written commands run, and with `bash -n` for broken ones.

The commands from cases.py run in a temporary folder, and all programs they find are small scripts that write down their
name and start the real one. Nothing else is ever run. Commands made by chance only go to `bash -n`, which reads a
command and does not run it.
"""

import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from cases import FIRST, THEN
from whatwouldrun import what_would_run

PROGRAMS = [
    "awk",
    "basename",
    "bash",
    "cat",
    "chmod",
    "cp",
    "date",
    "dd",
    "diff",
    "env",
    "find",
    "grep",
    "gzip",
    "head",
    "ln",
    "ls",
    "mkdir",
    "mv",
    "nohup",
    "rm",
    "rmdir",
    "sed",
    "sh",
    "sort",
    "split",
    "tail",
    "tar",
    "tee",
    "timeout",
    "touch",
    "tr",
    "truncate",
    "wc",
    "xargs",
    "yes",
]
FILES = [
    "src/x.py",
    "src/y.py",
    "src/old/z.pyc",
    "logs/1.log",
    "logs/2.log",
    "a.txt",
    "b.txt",
    "my file.txt",
    "home/.keep",
]


def prepare(root):
    folder, tools = root / "work", root / "tools"
    for name in FILES:
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"{name}\nline 2\n")
    (folder / "list.txt").write_text("a.txt\nb.txt\n")
    (folder / "conf.ini").write_text("x=1\n")
    tools.mkdir()
    for name in PROGRAMS:
        real = shutil.which(name, path="/bin:/usr/bin") or shutil.which(name)
        if real is None and name == "timeout":  # not on every Mac
            text = '#!/bin/sh\necho timeout >> "$SEEN"\nshift\nexec "$@"\n'
        else:
            text = f'#!/bin/sh\necho {name} >> "$SEEN"\nexec {real} "$@"\n'
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    return folder, tools


def snapshot(folder):
    out = {}
    for path in folder.rglob("*"):
        info = path.lstat()
        out[str(path.relative_to(folder))] = None if path.is_dir() else (info.st_mtime_ns, info.st_size, info.st_mode)
    return out


def happens(command):
    """Runs a command from cases.py and says which programs started and which files changed."""
    with tempfile.TemporaryDirectory() as root:
        root = Path(root).resolve()
        folder, tools = prepare(root)
        seen = root / "seen"
        seen.touch()
        before = snapshot(folder)
        env = {"PATH": str(tools), "HOME": str(folder / "home"), "SEEN": str(seen), "TMPDIR": str(root)}
        shell = ["/bin/bash", "--noprofile", "--norc", "-c", command]
        subprocess.run(
            shell, cwd=folder, env=env, timeout=20, capture_output=True, stdin=subprocess.DEVNULL, check=False
        )
        after = snapshot(folder)
        programs = sorted(set(seen.read_text().split()))
    written = [f for f in after if f not in before or (after[f] != before[f] and after[f] is not None)]
    return {"programs": programs, "written": sorted(written), "deleted": sorted(set(before) - set(after))}


def covers(guesses, file):
    """A guess covers a file if the file is in it, or if the file is a folder that has to be there for it."""
    for guess in guesses:
        guess = guess.replace("~", "home", 1) if guess.startswith("~") else guess
        guess = guess.rstrip("/") or "/"
        signs = {"…": ".*", "*": ".*", "?": ".", "**/": "(.*/)?"}
        pattern = "".join(signs.get(p, re.escape(p)) for p in re.split(r"(\*\*/|[…*?])", guess))
        if guess == "." or re.fullmatch(f"{pattern}(/.*)?", file) or guess.startswith(file + "/"):
            return True
    return False


def compare(command):
    answer, real = what_would_run(command), happens(command)
    programs = {p.rpartition("/")[2] for p in answer.programs}
    missed = [p for p in real["programs"] if p not in programs]
    missed += [f for f in real["written"] if not covers(answer.files["write"], f)]
    missed += [f for f in real["deleted"] if not covers(answer.files["delete"], f)]
    return {
        "command": command,
        "missed": missed,
        "unsure": answer.unsure,
        "too much": sorted(programs - set(real["programs"]) - {"…"}),
    }


def broken(rng, texts):
    """A command with a few characters lost, doubled or swapped."""
    text = rng.choice(texts)
    for _ in range(rng.randint(1, 3)):
        at = rng.randrange(len(text) + 1)
        text = rng.choice([text[:at] + text[at + 1 :], text[:at] + rng.choice("'\"`$(){};|&<> \n#\\=") + text[at:]])
        text = text or "x"
    return text


def reads(texts):
    """What does bash say about these texts? They are only read, in an empty folder and without any programs."""
    with tempfile.TemporaryDirectory() as folder:
        for text in texts:
            shell = ["/bin/bash", "--noprofile", "--norc", "-n", "-c", text]
            env = {"PATH": "/nowhere", "HOME": folder}
            done = subprocess.run(
                shell, cwd=folder, env=env, capture_output=True, stdin=subprocess.DEVNULL, check=False
            )
            yield done.returncode == 0 and b"syntax error" not in done.stderr and b"unexpected EOF" not in done.stderr
        if os.listdir(folder):
            sys.exit("bash -n has run something, stopping")


def main():
    results = {}
    for name, commands in (("first", FIRST), ("then", THEN)):
        results[name] = [compare(c) for c in commands]
    rng, texts = random.Random(1), FIRST + THEN
    texts = [broken(rng, texts) for _ in range(3000)]
    table = {"both": 0, "neither": 0, "only bash": 0, "only whatwouldrun": 0}
    odd = []
    for text, fine in zip(texts, reads(texts), strict=True):
        answer = what_would_run(text)
        mine = answer.read
        key = (
            "both"
            if fine and mine
            else "neither"
            if not (fine or mine)
            else "only bash"
            if fine
            else "only whatwouldrun"
        )
        table[key] += 1
        if key == "only whatwouldrun":
            odd.append(text)
    results["broken"] = table
    results["odd"] = odd[:20]
    with open("results.json", "w") as file:
        json.dump(results, file, indent=1, ensure_ascii=False)
    for name in ("first", "then"):
        rows = results[name]
        wrong = [r for r in rows if r["missed"] and not r["unsure"]]
        print(name, len(rows), "complete", sum(not r["unsure"] for r in rows), "wrong", len(wrong))
        for r in rows:
            if r["missed"] or r["unsure"]:
                print("   ", "WRONG" if r in wrong else "", r)
    print(table, odd[:8])


if __name__ == "__main__":
    main()
