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

See what happens when the site goes over the limit. This file is the sample
plus one reading of 8,200 kW at 14:18, over v2's 7,500 kW target:

```bash
python -m reconciler examples/over_limit_scenario.json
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

There are 25 tests. The full list is in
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

## What I Would Do Next

1. **Settle two open rules with the Power Ops team.** If a replacement
   expires before the command it replaced, the site goes back to baseline;
   going back to the old command may be safer. If two unrelated commands
   overlap, the most recently applied one wins; the lower limit winning may
   be safer. These are business rules, so they should be confirmed, not
   assumed.

2. **Alert only when an operator must act:** over the limit after the
   slow-down window, compliance `unknown` for several minutes, or "applied but
   never confirmed," which usually means site equipment didn't respond.

3. **Base the settings on real data.** Measure how fast sites ramp down and
   how often meters report, and set the buffer and time limits per site.

4. **Confirm over a time window, not one reading,** so one lucky reading
   can't prove the site delivered.

5. **Run it on live data:** process messages as they arrive, save each
   command's history so a restart can resume, and handle controller clocks
   that drift (today I assume they're correct).

6. **Track message delays and gaps.** One message in the sample arrived 9
   minutes late and an event ID is missing. Tracking these per controller
   would catch network or controller problems early.

## How I Used AI

I used Claude throughout: to talk through the assignment and find the
tricky cases in the data, to go through each design decision, to write
first drafts of the code and tests, and to draft documentation. I made the
design decisions, reviewed every line, and changed things where I disagreed.
The full log is in [AI_LOG.md](AI_LOG.md).

**One suggestion I changed:** When v2 replaces v1, Claude suggested making
v2 the active command as soon as the controller *accepts* it. I changed it
to when the controller *applies* it. "Accepted" only means the controller
agreed to do it; "applied" means it says the new limit is now in effect. If
we switched at "accepted", the operator would see a 7,500 kW limit the site
isn't running yet, and compliance would be judged against the wrong target.
In the sample, v2 is accepted at 14:15:10 and applied at 14:15:35, so at
14:15:20 v1 is still the active command and v2 shows as pending. Test 6
checks this.

Other places I pushed back or changed things:

- Claude suggested warning about the missing event ID. I pushed back: you
  could argue for a special check on almost every field. I went with one
  general check for broken messages instead, and listed the gap under
  "What I Would Do Next."
- Claude's first draft used plain string constants for the statuses. I
  switched them to `StrEnum`, so bad values raise an error.

**How I checked the work:** 25 tests, covering every trap in the sample
plus edge cases, and a shuffle test. I also broke the code on purpose to
make sure the tests catch it: turning off the forward-only rule fails
tests 5, 7 and 17, and sorting by arrival time instead of when things
happened fails tests 17 and 23. I ran the tool at several `--as-of` times
and checked each result against the design.
