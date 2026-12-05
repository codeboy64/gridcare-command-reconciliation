# Power Command Reconciliation

A small command-line tool that reads a site's power commands, controller
events, and meter readings, and tells an operator:

- which power command is active right now
- whether the site is actually following it
- what happened to each command, step by step
- what we can't be sure about

The input is messy on purpose: duplicates, late and out-of-order messages, a
controller disconnect, and a command replaced partway through. The tool sorts
that out and shows its reasoning, with every answer pointing back to the
messages it's based on.

The full design, including every decision and why, is in
[DESIGN.md](DESIGN.md).

## Setup

### 1. Install Python 3.11 or newer

Check what you have:

```bash
python3 --version
```

If it's older than 3.11, or not found, install a newer one:

- **Mac:** `brew install python@3.12` (with [Homebrew](https://brew.sh)), or
  the installer from [python.org](https://www.python.org/downloads/)
- **Windows:** the installer from
  [python.org](https://www.python.org/downloads/). Tick "Add python.exe to
  PATH" during install, and use `python` instead of `python3` below.
- **Linux (Ubuntu/Debian):** `sudo apt install python3.12 python3.12-venv`

If `python3 --version` still shows the old version after installing, use
the new one by name in step 3, for example `python3.12 -m venv .venv`.

You also need [Git](https://git-scm.com/downloads) to get the code.

### 2. Get the code

```bash
git clone https://github.com/codeboy64/gridcare-command-reconciliation.git
cd gridcare-command-reconciliation
```

If you received a zip file instead, unzip it and `cd` into the folder.

### 3. Create a virtual environment and install

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

The last line installs the tool and **pytest**, the only extra library
(used for the tests). The tool itself uses only the Python standard library.

If you open a new terminal later, run the `activate` line again before
running the tool or the tests.

## Run

```bash
python -m reconciler data/sample_scenario.json
```

Check the state at a different time, for example just before the
replacement command took over:

```bash
python -m reconciler data/sample_scenario.json --as-of 2026-08-12T14:15:20Z
```

Other options (see `python -m reconciler --help`):

| Option | Default | Meaning |
|---|---|---|
| `--as-of` | the file's `as_of` | Time to check the state at |
| `--tolerance-percent` | 1 | How far over the target still counts as compliant |
| `--ramp-down-seconds` | 120 | Time after "applied" before being over the target counts |
| `--max-reading-age-seconds` | 300 | Readings older than this make compliance `unknown` |

## Test

```bash
pytest
```

22 tests: one for each trap in the sample data, one for each rule, a test
that shuffles the input and checks the output doesn't change, a test that
checks the full sample output, the two documented edge cases (a replacement
ending early, and overlapping commands), and the command line's error
handling. The list is in
[DESIGN.md, section 10](DESIGN.md#10-tests).

## Example output

For the sample data at 14:18:30, the part an operator looks at first:

```json
"active_command": {
  "command_id": "power-event-204:dc-rwc-01:v2",
  "target_max_power_kw": 7500,
  "status": "confirmed",
  "compliance": "compliant",
  "compliance_reason": "7,520 kW is within 1% of the 7,500 kW target",
  "replacement_pending": null,
  "latest_reading": {
    "measurement_id": "tm-004",
    "observed_at": "2026-08-12T14:16:00Z",
    "power_kw": 7520,
    "age_seconds": 150
  }
}
```

The full output, with each command's history, every meter reading, and the
skipped duplicates, is in
[examples/sample_output.json](examples/sample_output.json).

## How it works

Each command gets two answers:

- **Status:** how far the command got: `received` → `picked_up` →
  `accepted` → `applied` → `confirmed`, or it ends as `replaced` or
  `expired`. A status only moves forward, so a late or repeated message can
  never move it back.
- **Compliance:** whether the site is following the active command right
  now, based on the latest meter reading: `compliant`, `ramping_down`,
  `not_compliant`, or `unknown`.

The rules that are always true, whatever the input (for example, "every
message is accounted for" and "at most one command is active"), are listed
with the tests that check them in [DESIGN.md, section 7](DESIGN.md#7-invariants).

The main decisions:

- **The controller saying "applied" isn't proof.** A command is only
  `confirmed` once a meter reading, taken after it was applied, shows the
  site under the target.
- **Order by when things happened, not when they arrived.** A reading taken
  at 14:01 that arrives at 14:18 doesn't count as the latest reading.
- **A replacement takes over when the controller applies it**, not when
  GridCARE sends it. Until then the old command is still active and the new
  one shows as `replacement_pending`.
- **"Unknown" is better than a guess.** If the latest reading is more than 5
  minutes old, or was taken before the active command was applied,
  compliance is `unknown`.
- **Every message is accounted for.** Each one shows up in a command's
  history, in the readings list, or in the skipped or rejected list with a
  reason.

The code follows the same steps as [DESIGN.md, section 8](DESIGN.md#8-reconciliation-steps):

| File | What it does |
|---|---|
| `src/reconciler/models.py` | All the data shapes: statuses, the three kinds of message, the loaded scenario, settings, and what the tool works out. No logic |
| `src/reconciler/loader.py` | Reads the file, rejects messages with missing fields, unreadable timestamps, unknown event types, or the wrong site (with a reason), and applies the "as of" cutoff |
| `src/reconciler/reconcile.py` | The core logic: removes duplicates, sorts by time, moves statuses forward, handles replacement, works out compliance |
| `src/reconciler/output.py` | Builds the JSON output |
| `src/reconciler/__main__.py` | The command line |

## Assumptions

- One site and one controller per file, and one active command at a time.
- The controller and meter clocks are correct.
- While the controller is offline, it keeps following the last command it
  applied. The output shows it as offline so the operator knows we can't
  confirm that.
- The 1% buffer, 2-minute slow-down window, and 5-minute limit are
  reasonable starting values. They're settings, so they can be changed.

## What I Would Do Next

Things I noticed but chose not to build, because they don't change what the
operator sees for the sample data.

**To confirm with the Power Ops team**

- **When a replacement ends early.** If v2 replaces v1 but ends before v1
  would have, the site goes back to baseline, not to v1, because a
  replacement cancels the old command. Going back to v1 would be safer for
  the grid, so I'd confirm the intended behavior.
- **Overlapping commands** that don't replace each other. Today the most
  recently applied one wins. I'd pick a proper rule, such as "the lower
  limit wins," because it's the safer one.
- **Real numbers for the settings,** based on how fast real sites respond
  and how often real meters report.

**Stronger checks**

- **Confirmation over a time window.** Today one reading within the limit
  confirms a command. Requiring the site to stay under the limit for a short
  window would guard against one lucky reading.
- **Stricter message checks.** Today each message is checked for missing
  fields, unreadable timestamps, unknown event types, and the wrong site.
  Next I'd check each field's type (for example, that `power_kw` is a number)
  and that a command ends after it starts.
- **Gaps in event IDs.** ctl-008 is missing. If event IDs are meant to be
  numbered in order, warn when one is missing.

**For production**

- **Live data:** process messages as they arrive instead of from a file,
  and store results in a database. The core logic already handles messages
  one at a time in time order, so this is mostly a change at the edges.
- **More than one site** per run.
- **Alerts** when a site goes over its limit, compliance becomes
  `unknown`, or the controller goes offline.

## How I Used AI

I used Claude throughout: to talk through the assignment and find the
tricky cases in the data, to go through each design decision, to write
first drafts of the code and tests, and to draft documentation. I made the
design decisions, reviewed every line, and changed things where I disagreed.
The full log is in [AI_LOG.md](AI_LOG.md).

**One suggestion I changed:** Claude proposed that an old command (v1) stops
being active when the controller *accepts* the new one (v2). I changed it to
when the controller *applies* v2. Accepting only means the controller agreed
to do it. Applying means it says the new limit is in effect. This keeps the
rule in line with the rest of the design: only trust what has actually
happened.

Other examples:

- Claude suggested warning about the missing event ID. I pushed back: you
  could argue for a special check on almost every field. I went with one
  general check for broken messages instead, and listed the gap under
  "What I Would Do Next."
- Claude's first draft used plain string constants for the statuses. I
  switched them to `StrEnum`, so bad values raise an error.
- I asked Claude to review its own draft of the loader. It found that a
  broken file (as opposed to a broken message) crashed with a raw traceback.
  I had it fixed to print a clear error instead.

**How I checked the work:** the 22 tests, including one per trap in the
data and a shuffle test. I also broke the code on purpose (turning off the
forward-only rule, and sorting by arrival time) to make sure the tests
catch it. I ran the tool at several `--as-of` times and checked each result
against the sample data by hand.
