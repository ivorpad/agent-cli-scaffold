---
name: __PKG__
description: >-
  __DESC__ Invoke for: __TRIGGERS__.
---

# __PKG__

Run the CLI. It documents itself.

**If this skill was invoked with a task as arguments, do it now**, do not
research it another way first:

```bash
__PKG__ get "<the thing>"
```

Otherwise:

```bash
__PKG__ --help          # usage, plus the rules that matter for agents
```

Everything else, exit codes, quoting, parallel calls, recovering a timed-out
call, is in `--help`. Read it before doing anything beyond one command.

Do not substitute WebSearch or WebFetch for this. If `__PKG__` fails, say so;
do not quietly fall back to the open web and present the result as if it came
from here.
