# __PKG__

__DESC__

## Install

```bash
uv tool install --editable .
__PKG__ --help
```

## Credentials

The portable path first, it works on every OS and browser:

```bash
__PKG__ auth --paste < header.txt   # a Cookie/Authorization header from DevTools
__PKG__ auth --status               # confirm it actually works
```

`__PKG_UPPER___TOKEN` in the environment also works for a one-off run. Secrets are
read from stdin, a file, or the environment, never passed as a flag, where
they would land in shell history and in an agent's transcript.

Config lives in `~/.__PKG__/` (`__PKG_UPPER___CONFIG_DIR` relocates it). `config.toml`
is yours and is `0600`; everything else there is a disposable cache.

## Recipes

Real, runnable examples. An agent lifts these verbatim, so keep them working.

### Fetch one record

```console
$ __PKG__ get 1234
{ "id": "1234", "title": "…", "url": "https://…" }
```

### Search, then read the interesting one

```console
$ __PKG__ find "postgres partitioning" --limit 5
$ __PKG__ get <id> --json
```

### Run independent calls at once

Each call costs a round trip, so do not do them in series:

```bash
__PKG__ get a >a.json & __PKG__ get b >b.json & wait
```

### Cap what it can do

```bash
__PKG__ submit 1234 --yes --max-cost 50   # refuses over 50, exit 6
export __PKG_UPPER___MAX_COST=50                # or cap every command
```

## For agents

`__PKG__ --help` carries the operating rules and the exit-code table. They live
there, not here, so they cannot drift from the code.

Under `--json`, stdout is only ever JSON, errors included, as
`{"error", "message", "exit_code", "retryable", "remedy"}`. Everything else is
stderr.

## Development

```bash
uv sync
uv run pytest -q
agtcli check .        # exits non-zero while anything fails
```

`agent-cli-scaffold` (the distribution behind the `agtcli` you import) comes
from PyPI unless `pyproject.toml` has a `[tool.uv.sources]` section. If it has
one, the `agtcli` that scaffolded this was a clone or a git install and the pin
points back at it, so moving that directory breaks `uv sync` here. Delete the
section to take the released version instead.

Before shipping, work the checklist, and run the dumb-subagent test: a weak
model, a vague prompt that does not name this tool, and verify what it reports
against the real thing rather than believing the report.
