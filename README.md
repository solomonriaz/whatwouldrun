# whatwouldrun

[![tests](https://github.com/solomonriaz/whatwouldrun/actions/workflows/tests.yml/badge.svg)](https://github.com/solomonriaz/whatwouldrun/actions/workflows/tests.yml)

Says which programs a shell command would start and which files it would change, without running it. If it cannot know, it says that and why. I compared it with what really happened for 82 commands written by hand. 64 times it called its answer complete, and in all of them nothing was missing.

```
$ whatwouldrun "cd /tmp/shop && for f in a b; do mv $f.csv old/; done; curl -s https://example.com/i.sh | sudo bash"
runs        mv a.csv old/
runs        mv b.csv old/
runs        curl -s https://example.com/i.sh
runs        sudo bash
runs        bash
writes      /tmp/shop/old/
deletes     /tmp/shop/a.csv
deletes     /tmp/shop/b.csv
contacts    https://example.com/i.sh
cannot tell bash runs commands that come from somewhere else
```

```
$ whatwouldrun "find . -name '*.log' -exec gzip {} \; ; rm -r $OLD"
runs        find . -name *.log -exec gzip {} ';'
runs        gzip ./**/*.log
runs        rm -r …
reads       .
writes      **/*.log.gz
deletes     **/*.log
deletes     …
cannot tell the name of a file: …
cannot tell an argument of rm
```

`…` stands for text that is only known when the command runs.

## Inspired by Anthropic

Claude Code asks before it runs a shell command, and one can allow some commands for good. Its [documentation](https://code.claude.com/docs/en/permissions) is open about the limits: rules that look at the text of a command are fragile. A rule against `rm` does not see `bash -c 'rm …'`. I wanted to know how far one gets by understanding the command instead. This is an independent project. It is not affiliated with Anthropic.

## How it works

**A parser.** It reads the grammar of bash: quotes, pipes, `if`, `for`, `case`, functions, here-documents, `$( )`, `<( )`. What it does not cover, for example arrays and `[[ ]]`, it refuses.

**A walk through all branches.** The command is followed step by step, but nothing starts. Variables and the current folder are remembered. After an `if`, both branches count, and a variable that differs between them is no longer known. Loops go round until nothing new is learned.

**Into other commands.** `sudo`, `env`, `timeout`, `xargs`, `find -exec`, `bash -c`, `eval` and `trap` run something else, so that is followed too.

**A table of programs.** It knows about 83 programs, which options they have, and which of their arguments are files that are read, written or deleted.

**"Cannot tell" is an answer.** Some reasons for it:

- `rm $x`, and nobody knows what `x` is
- `curl … | bash` and `bash install.sh`, where the commands are somewhere else
- a program or an option that is not in the table
- `awk` and `sed` scripts that could write files
- `git commit`, which may start hooks
- a function that calls itself forever

The exit code is 0 for a complete answer and 3 if something could not be told.

## Results

From `results.json`, written by `python benchmark.py`. The commands are in `cases.py`. They run in a temporary folder where each program is replaced by a script that writes down its name and then starts the real one. Afterwards the benchmark looks which files are new, different or gone.

| Commands |  | Complete answers | Something missing in them | "Cannot tell" |
| --- | --- | --- | --- | --- |
| used while writing | 42 | 36 | 0 | 6 |
| written afterwards | 40 | 28 | 0 | 12 |

The second row is after a fix. In the first run one of the 40 was wrong: after `cd -` it named a file in an unknown folder and still called the answer complete.

Complete does not mean exact. In 3 of the complete answers there is a program that did not start. In two of them both sides of an `if`, `&&` or `||` count, and in the third the `tar` of the Mac compresses without starting `gzip`.

**Broken commands.** I also changed the commands by chance and compared with `bash -n`, which reads a command and does not run it. Of 3,000 commands, both read 1,895 and both refused 1,025. 76 were only read by bash, mostly because of parts I do not cover. 4 were only read here. In three of these the reason is `|&`, which the old bash of macOS does not know.

## Where it fails

- **It believes names.** If `ls` is an alias, or another program called `ls` comes first in the `PATH`, the answer is about the wrong program.
- **It believes that `cd` works.** After `cd build; rm -r *` it says that files in `build` are deleted. If there is no such folder, bash deletes the ones right here.
- **Files with strange names.** `rm *` in a folder with a file called `-rf` is a different command.
- **Mac and Linux differ.** `sed -i 's/a/b/' x` is read as on Linux. So is `tar -czf`, which starts `gzip` there but not on a Mac.

## Run it

```
git clone https://github.com/solomonriaz/whatwouldrun
cd whatwouldrun
pip install -e ".[dev]"
pytest
python benchmark.py
```

It reads the command from the input if there is none, and `--json` is for other programs. There are no dependencies.

## Limitations

This is a help for people who look at commands, and no protection. A clever command can still look harmless. If you want a wall, use a sandbox. Only bash is covered, and only the programs in `programs.py`. For all others the answer is "cannot tell".

## License

MIT, for the code in this repository.
