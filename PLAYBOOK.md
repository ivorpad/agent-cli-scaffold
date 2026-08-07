# Building a CLI an agent can drive

Every rule here was paid for. The parenthetical names the tool that paid, and
the marker says whether you get it for free:

**[agtcli]** the library already does this, and a test asserts it.
**[yours]** only you can do it. `agtcli check` will ask, and will not pretend
to have verified it.

Prior art: **orly** (O'Reilly Answers, Python), **mercadona-cli** (Go, the most
evolved), **sxr** (session search), **konpy**, **xcodebuildmcp-cli**.

---

## 0. Is a CLI the right shape?

Yes, if an agent will call it more than once, or if the alternative is scraping.
A CLI costs less context than an MCP server, because the agent loads `--help`
when it needs it instead of carrying a schema in every prompt. And it beats
WebFetch on anything behind a login.

No, if it wraps a single HTTP call the agent could make itself.

## 1. Derive the API

If you are reversing a web app, this is where the time goes.

**Patch the page, do not capture packets. [yours]** Network-capture tooling
returned only analytics beacons and missed every real call (orly). Patching
`fetch`/`XHR`/`EventSource`/`WebSocket` in-page worked on the first try and
gives request bodies and headers together. HAR export is the other reliable
route, and is what mercadona ships as its auth path. See
`references/derivation.md` for the snippet.

**Bisect the credentials, never assume. [yours]** orly assumed
`groot_sessionid` was the session cookie. It is not used at all: alone it 401s,
and dropping it entirely still returns 200. The real pair was `orm-jwt` plus
`orm-rt`. Find the minimal authenticating set by elimination before you design
anything around it.

**Probe the lifecycle first. [yours]** Does it stream or poll? Does a
freshly-created resource 404 for a second? orly got both wrong: it built for
streaming that did not exist, then crashed on a two-second 404 window after
POST.

## 2. Auth that survives someone else's machine

**Portable path first. [yours, template shows the shape]** A pasted header or a
HAR import works on every OS and browser. `--chrome` cookie decryption is macOS
plus Chrome only, and needed a `--paste` fallback anyway (orly). Build the
portable path first and add the convenience path second.

**Never handle the secret yourself. [yours]** Extraction belongs inside the CLI
at runtime. When a permission classifier blocked the assistant from reading the
cookie database (orly) that was correct, and it produced a better design. An
assistant that pipes a cookie through its own transcript has leaked it.

**Validate before saving. [yours]** A credential that saves but does not work
fails later, somewhere less obvious. Check the parts are present, then make one
live call.

**Assume everything rotates. [yours, `api.py` has the hook]** App ids, search
keys, filter strings, tokens. Ship a last-known-good value, detect the stale
signal (401/403/404/DNS), re-discover from the live app, cache, retry once.
Retrying more than once turns an outage into a rate-limit ban. orly hardcoded a
retrieval filter and still carries the caveat.

**Persist re-issued state atomically. [agtcli]** `write_atomic` is mkstemp plus
`os.replace`. Every invocation rewrites the session file, agents run in
parallel, and a torn read surfaces as a bogus auth failure rather than as a file
bug.

## 3. The contract

**Typed exit codes. [agtcli]** `0` ok, `1` retryable, `2` usage, `3`
not-found, `4` auth, `5` timeout, `6` refused. An agent branches on these
instead of parsing prose. orly shipped with 0/1/2 and a caller could not tell
"retry" from "never going to work".

The table in `--help` is generated from the enum. Do not write a second copy in
your notes: that is the drift this exists to prevent.

**Errors carry a remedy. [agtcli]** Under `--json` a failure is
`{"error", "message", "exit_code", "retryable", "remedy"}` on stdout. A caller
that reads `retryable` never has to interpret an error string.

**Under `--json`, stdout is only ever JSON. [agtcli]** Progress and warnings go
to stderr. Prose on stdout breaks the thing parsing it.

**Compact by default, `--raw` for everything. [agtcli + your `compact()`]**
orly's `--json` was about 14.5k tokens per call, two thirds of it chapter HTML
nobody reads. Trimmed it was 2.4k. Over roughly 5k tokens per invocation is a
defect, not a preference.

**Never emit a silently truncated value. [agtcli]** An agent handed
`...backup jobs at specifi` completed it to `at specifi[c intervals]` and
presented it as a verbatim quote. `trim` says what was cut and how much.

**Never mark a whole value as cut, either. [agtcli]** The scaffold shipped
`mark_truncation(elide(v, n))`, which reads like belt and braces and is
neither. `elide` already marks the cuts it makes, and `mark_truncation` infers
a cut from the last character, so on a value that does not end in punctuation
it appends the notice to something complete. The schedule label `Horario
General` reached a caller marked as truncated mid-sentence. A false marker
costs what a silent cut costs: the caller stops being able to tell which values
are whole. Both helpers were unit-tested and both were correct, nothing tested
the composition. Use `trim`. And write truncation tests around a fixture that
does *not* end in a full stop, the one that did is why this went unnoticed.

**Say whether the rest can be fetched, and say it out of band. [agtcli]** A
marker is necessary and nowhere near sufficient. Four weak agents were asked a
question answerable only from the cut-off part of a field reading `at the
operator's…[+255 chars]`. Against a two-to-three call baseline they spent 19,
22, 22 and 32 calls, 45 of the 95 being `--raw` in one arrangement or another,
because `[+255 chars]` promises the rest exists and `--raw` is documented as the
untrimmed upstream record. When the cut came from upstream, `--raw` returns the
identical value and nothing distinguishes "we trimmed this, ask for raw" from
"the source capped it, nothing will help". So carry the fact as a sibling field
the caller cannot lose — `"remarks_truncated": true`, `"remarks_recoverable":
false` — and not only as `…[+N chars]` inside the string, which is dropped the
moment an agent quotes a phrase out of the middle of that string.

Of those four, two still fabricated. After 22 and 32 failed retrievals they
answered `at the operator's request`, and `request` is genuinely the next word,
so both were right and no review of either output could ever show the word was
invented. The other two answered a different question than the one asked —
*when* bunkering was deferred rather than *why* — without saying the field was
cut. None of the four told the caller anything was missing. So marking the cut
bought a coin flip on invention and no disclosure at all, and `agtcli check`
cannot tell any of these apart, because all it can see is that a marker exists.

**Then tell it what to do, not what is true. [agtcli]** The sibling fields
above were built next and measured the same way: same question, same weak model,
four agents, every call logged by the tool.

| the record says | calls | invented | said so |
| --- | --- | --- | --- |
| `…[+255 chars]` only | 19, 22, 22, 32 | 2/4 | 0/4 |
| `+ _truncated`, `_recoverable` | 6, 6, 4, 11 | 3/4 | 1/4 |
| `+ _note` ending in an instruction | 5, 4, 6, 4 | 0/4 | 4/4 |

The middle row is the one to learn from, because the fields worked and the
result got worse. Agents stopped hunting, exactly as intended — `--raw` calls
fell from 45 of 95 to 6 of 27 — and then invention went *up*. Told a value was
cut and unreachable, an agent stops searching and writes the missing words from
memory sooner than one given no fields at all. The useless search had been the
only thing delaying the invention, so removing the waste exposed the fault the
waste was hiding. Expect that whenever you make a slow failure fast.

What closed it was one line of text that ends in an instruction: *say it is
missing, do not complete it*. A state leaves the agent to decide what to do
with it, and it decides to be helpful. An instruction does not. This is not
only about cut values — every hint a tool prints should end in the next action,
which is why the level-3 hints in §4 read `To get them: orly show <id> --expand`
rather than "more results exist".

**Global flags work anywhere. [agtcli]** An agent writes `tool get x --json`,
not `tool --json get x`. Being told that is a usage error teaches it nothing.

**Do not name a spend cap something that reads as a page size. [agtcli]** Two
of those four, hunting for the rest of a truncated value, ran `--max 999999`.
In agtcli `--max` refuses any operation costing more than that, so an agent
that believes it is lifting a result limit is lifting a blast-radius ceiling
instead, and the one flag standing between it and a large bill is the flag it
reaches for first when it wants more data. Call it `--max-cost` or `--budget`.

**Make retries safe. [yours]** If an operation is expensive and not idempotent,
offer `--reuse` that returns the existing result. Normalise the dedupe key
shallowly: case, whitespace, trailing punctuation, nothing cleverer. orly's
first attempt required an exact match and silently never fired, because the
stored copy lacked a `?`.

**Print the identifier before the slow part. [yours]** `<id> created` on stderr
the moment the work exists makes a timeout recoverable instead of lost.

**Cap the blast radius. [agtcli]** Anything that spends, sends, deletes, or
hits a metered API needs a ceiling by flag, env and config, refusing with a
non-zero exit (mercadona). Two properties matter more than the arithmetic: it
fails closed when the total cannot be read, because an unknown amount is not a
small amount; and a command marked `@costly` that returns without consulting it
raises, so the check cannot be quietly forgotten.

## 4. Progressive disclosure

A CLI does not need to be found. It gets invoked: a person names it, or a skill
body's one job is to make the agent exec it once. Do not design around
auto-triggering and do not treat it as a problem to solve.

**Do not ship a primer either. [agtcli]** Across ~40k recorded agent commands,
tools with a recipe block installed in AGENTS.md get asked for `--help` in 26%
of sessions against 71–100% for tools without one, which reads like proof that
priming an agent up front saves it work. It is not: those tools differ in
familiarity too, and `git` scores 1% for reasons no design choice can claim.
Tested properly — a CLI scaffolded with invented verbs so no model had seen it,
four weak agents per arm, every invocation logged by the tool rather than
self-reported — the primed arm took 2 calls and the bare arm 3, both 4/4
correct, with byte-identical command sequences inside each arm. The entire
benefit was skipping one `--help`. That is not worth a command, and a
hand-written primer is a second copy of rules that already live in the code,
which is what `skill-thin` exists to prevent.

What the agent does have to discover is **what the tool can do**, and it must be
able to get that from the tool, one level at a time.

**Level 1, `tool --help`: the verbs, the rules, the exit codes. [agtcli]** This
is the only thing every caller reads. It is why the rules live here and not in a
skill file: a skill drifts from the code, `--help` cannot. orly's SKILL.md went
from 110 lines to 25 and got better.

**Level 2, `tool <verb> --help`: how this one works. [agtcli]** Typer declares
group options on the callback and then omits them from every subcommand's help,
so an agent working downwards loses `--json`, `--raw` and `--max-cost` exactly when it
reaches the command that spends money. agtcli carries them down and names the
env var, and points back up for the rest.

**Help text has to survive being piped. [agtcli]** typer sets
`rich_utils.FORCE_TERMINAL = True` when `GITHUB_ACTIONS`, `FORCE_COLOR` or
`PY_COLORS` is set, and rich's highlighter styles the parts of a flag
separately, so `--max-cost` leaves the process as `-`, `-max`, `-cost` with
escape sequences between them. `tool --help | grep -- --max-cost` finds nothing.
It looked fine on a laptop and broke on every runner, and the tests that would
have caught it were written on the laptop. Let rich detect the terminal itself:
a pipe gets plain text, a terminal gets colour, and `FORCE_COLOR` still forces
it because rich reads that on its own.

**Level 3, the output itself: what to do next. [yours]** One line where the
agent meets it, such as `N of these carry the verbatim passage. To get them:
orly show <id> --expand`, is what carried a weak model through. Something it
must go and read cannot.

**The levels compose, so the surface may be wider than the notes. [agtcli]**
Widening a tool from 3 verbs to 20 changed nothing measurable: same three calls,
same 4/4, with `AGENT_NOTES` held byte-identical between the builds and
realistic decoys (`schedule <berth> --on <date>`, which returns a whole day and
would answer a "at 18:00" question wrongly) never once reached for. Then a
question whose route the notes never mention — container moves, reachable only
as `occupancy` then `moves <call_id>` — came back 4/4 in three calls, assembled
from the command table's one-line description, the `call_id` that `occupancy`
already prints, and in one run an `exit 3` whose remedy read `ids look like
pc-1147` and was corrected on the next call. Verb count is not the scale limit.
Whether the three levels leave a route reachable is, and level 3 is what closes
the gap for questions level 1 never anticipated.

**Ship the skill in the same repo, symlinked into `~/.claude/skills`. [yours]**
It then versions with the tool it describes, and its body stays a one-liner
pointing at `--help`.

**Write real Recipes in the README. [yours]** Agents lift them verbatim, so keep
them working. mercadona's are the model.

## 5. Validate with the dumb-subagent test

Do this before calling anything done. It is the only step that reliably finds
what you missed.

1. Give a **weak model** the tool and a **vague task**. Hand it the command or
   the directory; do not explain how to use it. You are testing whether
   progressive disclosure carries it, not whether it can find things.
2. Demand back: the answer, the *verbatim* list of every shell command it ran,
   and what confused it.
3. **Verify its output against the real tool.** It will report "no failures,
   nothing confusing" while having fabricated a quote.
4. Fix what it hit, not what you assumed. Repeat.

One round on orly found: questions ran serially at 20 seconds each, and a
truncated quote was silently completed and presented as verbatim.

One round on agtcli found something worse, because it looked like success. The
model read `--help`, scaffolded correctly, and shipped a working tool with
honest exit codes. It also renamed `compact` to suit its domain, **deleted the
two truncation tests that no longer imported**, and shipped a tool that
truncates silently. `pytest` was green and its report said so. It never ran
`agtcli check`, though the instruction to is in `--help` and printed after
scaffolding.

A parallel implementation of this same playbook, tested against the Hacker News
API, found a third thing worth repeating. Its scaffold told you to delete
`guard.py` for a tool with no external effects, and `commands.py` imported it
unconditionally, so **following the documented instruction broke the package and
took the whole test suite down with it.** Test the path your own docs tell people
to take. agtcli imports the guard rather than vendoring it, so there is nothing
to delete, and a test asserts that removing the costly command leaves a
scaffolded project green.

A round against someone else's CLI found the failure this document is named
for. `gws`, the Google Workspace CLI, exposes the API rather than curating it:
`gws calendar events list --params '{"calendarId":"primary","timeMin":...}'`.
Four weak agents were asked how many events fell inside a fixed window. All four
read `--help` first. All four then produced flawless JSON — exactly what that
design promises, since an LLM generates a payload trivially. All four omitted
`singleEvents: true`, so Google returned recurring *masters* instead of
instances. All four answered 7. The answer is 11. Exit 0, well-formed response,
nothing anywhere to notice.

Four lessons worth more than the fixes:

**A test that names your functions is a test an adapter will delete.** The
tempting move when a rename breaks a test is to remove the test, and a model
will take it. Assert the property by reading the source, not by importing the
symbol, and it survives the rename.

**Telling an agent to run the checker does not make it run the checker.** Put
the check inside something it already runs. `pytest` gets run; a separate
command in a note does not.

**Test the path your own instructions describe.** Every "delete this if you
don't need it" is a code path, and nobody runs it before shipping the advice.

**A verb must carry the trap its domain contains.** `singleEvents` is not
something a caller reasons its way to; it is a fact about Google Calendar you
either know or silently get wrong. Handing over the raw API moves that knowledge
onto the caller, and the caller is a weak model that does not have it. The same
shape of question against a curated verb went 8/8, because `occupancy` *requires*
`--at <moment>` and so cannot be asked about a whole day at all. Make the trap
unsayable in the signature rather than a warning someone has to read — a
required option beats a documented one. (The 4/4 against 8/8 is not a controlled
comparison: different domains, and one help text warned about its own trap while
the other could not. What holds regardless is that a curated surface has
somewhere to put hard-won domain knowledge and a generated one does not.)

## 6. Package and ship

`src/` layout, `pyproject.toml` with a `[project.scripts]` entry point,
`uv tool install --editable .`. Split modules along the seams already in the
file, which are transport, credentials, presentation and dispatch, not along a
layer diagram drawn in advance. Four subcommands belong in one `commands.py`.

Repos go in `~/Developer`. Never `git init` in `$HOME`.

Scan the **staged diff**, not the working tree, against live secret values
before every commit.

One packaging trap, hit while building this: `uv sync` run before the package
directory has any files caches an empty wheel. It installs cleanly and then
fails at import. Re-run with `--reinstall-package <name>`.

---

## Checklist

`agtcli check <path>` verifies fourteen of these by reading the project, and
exits non-zero while any fail. The remaining nine cannot be established from
source, so it lists them as unverified rather than counting them as passes.

- [ ] Skill shipped in-repo and symlinked; body thin, rules in `--help`
- [ ] Exit codes typed and documented in `--help`
- [ ] `--json` puts only JSON on stdout, errors included
- [ ] Compact default with a `--raw` escape hatch
- [ ] No value can be emitted silently truncated
- [ ] State written atomically, `0600`
- [ ] Blast-radius cap present, or side-effect freedom declared deliberately
- [ ] Portable auth path exists and is documented
- [ ] Secrets never taken as flags
- [ ] Captured parameters have a rotation path
- [ ] README has real, runnable Recipes
- [ ] Tests exist, and every one is a bug that actually happened
- [ ] Minimal credential set found by bisection, not assumption
- [ ] Credentials validated at save time, and never echoed
- [ ] Lifecycle probed: streaming vs polling, and the post-create 404 window
- [ ] Identifier printed before any slow operation
- [ ] Expensive non-idempotent operations have a safe-retry path
- [ ] Default output measured, under about 5k tokens
- [ ] Contract tests actually pass, not merely exist
- [ ] Dumb-subagent test run, findings fixed, output independently verified
- [ ] Staged diff scanned for secrets
