import json
import random

import pytest

from benchmark import broken, compare, covers
from cases import FIRST, THEN
from shell import CannotRead, parse
from whatwouldrun import braces, main, what_would_run


@pytest.mark.parametrize("command", FIRST + THEN)
def test_a_complete_answer_misses_nothing_that_really_happens(command):
    found = compare(command)
    assert found["unsure"] or not found["missed"]


@pytest.mark.parametrize(
    ("command", "programs", "written", "deleted"),
    [
        ("cd /tmp && rm -rf build/*; echo done > log.txt", ["rm"], ["/tmp/log.txt"], ["/tmp/build/*"]),
        ('x="a b"; rm $x "$x"', ["rm"], [], ["a", "b", "a b"]),
        ("rm \"a b\" 'c d' e\\ f", ["rm"], [], ["a b", "c d", "e f"]),
        ("mkdir -p src/{a,b}/c", ["mkdir"], ["src/a/c", "src/b/c"], []),
        ("echo '{a,b}' \"{a,b}\" > x\\{a,b\\}", [], ["x{a,b}"], []),
        ("(cd /a; touch b); touch c", ["touch"], ["/a/b", "c"], []),
        ("cd a; cd ../b; touch c", ["touch"], ["b/c"], []),
        ("sudo -u me env A=1 nice -n 5 rm x", ["env", "nice", "rm", "sudo"], [], ["x"]),
        ("bash -c 'bash -c \"rm $1\"' x y", ["bash", "rm"], [], ["y"]),
        ("sh -c 'f=$1; rm \"$f\"' x y", ["rm", "sh"], [], ["y"]),
        ("sed -i '' 's/a/b/' x", ["sed"], ["x"], []),
        ("sed -i.bak -e s/a/b/ x", ["sed"], ["x", "x.bak"], []),
        ("cat <<E > out\n$(rm a) `rm b` \\$(rm c)\nE", ["cat", "rm"], ["out"], ["a", "b"]),
        ("cat <<'E'\n$(rm a)\nE", ["cat"], [], []),
        ("echo ${x:-$(rm a)} $((1 + $(rm b)))", ["rm"], [], ["a", "b"]),
        ("a=1 b=$(rm c)", ["rm"], [], ["c"]),
        ("x=1; echo $((x == 1 && x <= 2)); rm $x", ["rm"], [], ["1"]),
        ("rm a # && rm b", ["rm"], [], ["a"]),
        ("echo a#b; rm x", ["rm"], [], ["x"]),
        ("curl -s https://a.example/x/y.zip -O", ["curl"], ["y.zip"], []),
        ("ls > /dev/null 2>&1", ["ls"], [], []),
        ("tar -czf a.tgz b", ["gzip", "tar"], ["a.tgz"], []),
        ("tar cjf a.tbz b", ["bzip2", "tar"], ["a.tbz"], []),
        ("tar -xf a.tar.xz -C b", ["tar", "xz"], ["b/*"], []),
        ("tar -tzf a", ["gzip", "tar"], [], []),
        ("tar -cf a.tar b", ["tar"], ["a.tar"], []),
        ("f() { rm $1; g; }; g() { touch z; }; f y", ["rm", "touch"], ["z"], ["y"]),
    ],
)
def test_known_answers(command, programs, written, deleted):
    answer = what_would_run(command)
    assert (answer.programs, answer.files["write"], answer.files["delete"]) == (
        programs,
        written,
        deleted,
    ) or answer.unsure
    if deleted != [""]:
        assert not answer.unsure


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        ("curl https://a.example | bash", "commands that come from somewhere else"),
        ("bash install.sh", "which I have not read"),
        (". ./settings", "which I have not read"),
        ("$tool x", "the name of a program"),
        ("$(echo rm) x", "the name of a program"),
        ('eval "$x"', "put together while it runs"),
        ("python3 -c 'print(1)'", "do not know the program python3"),
        ("./cat x", "may be any program"),
        ("PATH=. ls", "PATH is changed"),
        ("rm --surprise x", "do not know the option --surprise"),
        ("rm $x", "an argument of rm"),
        ("touch a; cd $x; rm a", "the name of a file"),
        (":(){ :|:& };:", "calls itself"),
        ("git commit -m x", "can change files and start hooks"),
        ("awk 'BEGIN { system(\"rm x\") }'", "may write files or start programs"),
        ("sed 's/a/rm x/e' y", "too complex"),
        ("alias ls=rm; ls x", "alias"),
        ("x=(1 2)", "arrays"),
        ("x=1; echo $((x++)); rm $x", "the name of a file"),
        ("x=1; echo $((2 + (x = 5))); rm $x", "the name of a file"),
        ("x=; echo ${x:=a}; rm b$x", "the name of a file"),
        ("x=a; printf -v x b; rm $x", "the name of a file"),
        ("if true; then x=a; else x=b; fi; rm $x", "the name of a file"),
        ("for f in a b; do x=$f; done; rm $x", "the name of a file"),
    ],
)
def test_it_says_when_it_cannot_tell(command, reason):
    assert any(reason in why for why in what_would_run(command).unsure)


@pytest.mark.parametrize("text", ["echo 'a", 'echo "a', "echo $(a", "if a; then b", "a &&", "| a", "a | | b", "for x in a; b", "{ a", "( a", "a )", "cat <<E\nx", "case a in b) c", "a ;; b", "echo `a", "while a; done", "echo ${a", "f() b"])  # fmt: skip
def test_commands_that_are_not_complete(text):
    with pytest.raises(CannotRead):
        parse(text)
    assert not what_would_run(text).read


def test_broken_commands_never_end_in_a_crash():
    rng = random.Random(7)
    for _ in range(5000):
        str(what_would_run(broken(rng, FIRST + THEN)))
    assert what_would_run("(" * 100_000).unsure and what_would_run("$(" * 5000).unsure


def test_braces():
    assert braces("a{b,c}d{e,f}") == ["abde", "abdf", "acde", "acdf"]
    assert braces("a{b,{c,d}}") == ["ab", "ac", "ad"] and braces("a{b}{}{c,}") == ["a{b}{}c", "a{b}{}"]
    assert braces("{3..1}{a..c}")[:4] == ["3a", "3b", "3c", "2a"]


@pytest.mark.parametrize("text", ["touch {1..99999}", "echo " + "{a,b}" * 30, "touch {01..10}", "touch {1..9..2}"])
def test_too_many_or_strange_braces(text):
    assert what_would_run(text).unsure


def test_a_short_text_that_stands_for_millions_of_commands():
    names = [f"f{i}() {{ f{i + 1}; f{i + 1}; }}" for i in range(18)]
    assert "there is too much to look at" in what_would_run("; ".join([*names, "f18() { ls; }", "f0"])).unsure


def test_which_files_a_guess_covers():
    assert covers(["src"], "src/x.py") and covers(["a/b/c"], "a/b") and covers(["….bak"], "x/y.bak")
    assert covers(["**/*.pyc"], "src/old/z.pyc") and not covers(["*.txt"], "a.txt.gz") and not covers(["a"], "ab")


def test_the_command_line(capsys):
    assert main(["rm a", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["delete"] == ["a"]
    assert main(["rm $a"]) == 3
    assert "cannot tell" in capsys.readouterr().out
