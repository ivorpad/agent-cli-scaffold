---
name: agentis
description: >-
  Build a CLI that AI agents can actually drive, or audit one before shipping.
  Invoke for: build a CLI for X, make a tool for agents, wrap this API or website
  in a CLI, derive a client from a website, make this usable by agents, is this
  CLI agent-ready. Encodes what went wrong building orly, mercadona-cli, sxr,
  konpy and xcodebuildmcp-cli.
---

# agentis

Run the CLI. It documents itself, including the build order and what to edit.

```bash
agentis --help
```

Build one, then replace the API layer. The scaffold starts from a passing
checklist rather than working towards one:

```bash
agentis new <name> --description "One line." --triggers "phrases users type"
agentis check <name>          # exits non-zero while anything fails
```

`agentis check` reports what it cannot verify by reading source as unverified,
never as passing. Work those by hand.

Reversing a website into a client: read `references/derivation.md` first. It has
the in-page capture snippet and the cookie-bisection loop, plus the dead ends
already paid for.

Before calling anything done, run the dumb-subagent test in `PLAYBOOK.md`
section 5. It will claim success while having fabricated a quote, so verify its
output against the real tool.

`PLAYBOOK.md` has every rule and the incident that produced it.
