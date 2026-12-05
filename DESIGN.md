# Design

## 1. The problem

GridCARE sends commands to a data center site asking it to use less power for
a while. For example: "use at most 8,000 kW from 14:05 to 14:30."

Three kinds of messages tell us what happened:

- **Commands:** what GridCARE asked the site to do
- **Controller events:** what the site's controller says it did
- **Meter readings:** how much power the site actually used

These messages come from different systems over the network, so they can
show up twice, show up late, show up out of order, or go missing. A command
can also be replaced by a newer one partway through.

This tool reads all three, sorts out the mess, and shows an operator:

- Which command is active right now
- Whether the site is actually following it
- What happened to each command, step by step
- What we can't be sure about

Every answer points back to the messages it's based on, so the operator can
check it.

## 2. Functional requirements

What the tool needs to do.

### Reading the data
1. Load the scenario file and run every message through one small check
   (D9): required fields are there, timestamps can be read, the event type is
   known, and it's for this site and controller. A message that fails is
   skipped and listed as rejected, with the reason, and the rest carry on. If
   the file itself can't be read, isn't JSON, or has no site details or
   `as_of`, the tool prints one clear error instead of crashing.
2. Only use messages whose `received_at` is at or before the "as of" time.
   The output shows what we knew at that moment, not what we learned later.

### Commands
3. If two commands have the same idempotency key and the same content, keep
   one and list the other as a duplicate. If they have the same key but
   different content, keep the first and show a warning (D7).
4. When a new command says it replaces an old one (`replaces_idempotency_key`),
   link the two. The old one stays active until the controller applies the
   new one (D5). Then the old one is marked "replaced" and can't become
   active again (D11).
5. Before its `effective_at`, a command is not active yet. After its
   `expires_at`, it's marked "expired" and the site can go back to its
   `baseline_power_kw` (D10).

### Controller events
6. Skip duplicate events (same event ID) and list them as duplicates. Put
   events in the order they happened (`occurred_at`), not the order they
   arrived (D6).
7. Give each command a status (`received`, `picked_up`, `accepted`,
   `applied`, `confirmed`, `replaced`, `expired`) based on its controller
   events and meter readings. A status only moves forward. The full list and
   the rules for moving between them are in section 7.
8. Track whether the controller is online. If its last connection event is a
   disconnect, show it as offline. A command it picked up but didn't accept
   before disconnecting is not treated as running (D8).
9. If an event is for a step the command has already reached or passed, or
   the command has already been replaced, it changes nothing. It still goes
   into that command's history, with a note saying it changed nothing and how
   long after it happened it arrived (`received_at` minus `occurred_at`).
   Examples: ctl-005 (v1 picked up again) and ctl-012 ("applied v1," which
   arrived 9 minutes after it happened, when v2 was already active) (D11).

### Meter readings
10. Skip duplicate readings (same measurement ID) and list them as
    duplicates. Put readings in the order they were taken (`observed_at`),
    not the order they arrived (D6).
11. To work out compliance at the "as of" time, use the most recent reading:
    the one with the latest `observed_at`, not the one that arrived last. An
    older reading that arrives late is listed in the readings, with a note,
    but never replaces a newer one. Example: at 14:18:30, tm-004 (taken
    14:16:00) is used, not tm-005 (taken 14:01:00, arrived 14:18:00).
12. Give the active command a compliance answer by comparing the latest
    reading to its target (D13):
    - `compliant`: at or under the target plus 1% (D2)
    - `ramping_down`: over that, but within 2 minutes of "applied" (D3)
    - `not_compliant`: over that, after the 2 minutes
13. Compliance is `unknown` if the latest reading is more than 5 minutes old
    at the "as of" time (D4), or if it was taken before the active command
    was applied, since it says nothing about the new target.

### Output
14. Print JSON with:
    - the active command, its target, and its status
    - the latest meter reading, how old it is, and the compliance answer
    - whether the controller is online, and its connection history
    - each command's history, step by step, with the message ID behind each
      step
    - every meter reading, with a note on how it was used
    - every duplicate (skipped) and every message that failed the check in
      requirement 1 (rejected), with the reason
    - any warnings, such as a conflicting duplicate command
    - the settings used
15. Run from the command line: `python -m reconciler <scenario file>`, with
    optional settings for the "as of" time, the buffer (default 1%), the
    slow-down window (default 2 minutes), and the "too old" limit (default
    5 minutes).

## 3. Non-functional requirements

How the tool should behave.

| Requirement | What it means | How I show it |
|---|---|---|
| Same answer every time | Shuffling the input doesn't change the output | A test that shuffles the input |
| Duplicates don't matter | Sending a message twice changes nothing | A test that duplicates everything |
| Never goes backward | A late message can't undo a newer status | A test for the late v1 message |
| Honest | Never says "confirmed" without meter proof; says "Unknown" instead of guessing | A test with old meter data |
| Easy to check | Every status lists the message IDs it's based on, and every skipped message has a reason | Checked in the tests |
| Adjustable | The 1% buffer, 2-minute slow-down window, and 5-minute "too old" limit are settings, not fixed in the code | Command-line options |
| Simple | Plain Python with no extra libraries (only pytest for tests), set up with one command | README |
| Room to grow | Could later handle more sites, live data, or a database | "What I Would Do Next" |

## 4. Decisions

The assignment leaves some things open. Here's how I decided each one.

| # | Question | Decision | Why |
|---|---|---|---|
| D1 | What's the difference between "applied" and "confirmed"? | **Applied** = the controller says it did it. **Confirmed** = the meter shows it worked. | The controller saying "done" isn't proof. The meter is. The operator should know which one they have. |
| D2 | How close to the target is close enough? | The target is a maximum. Anything up to 1% over still counts. | Power goes up and down a little on its own. 8,050 vs 8,000 and 7,520 vs 7,500 both pass. |
| D3 | How long does the site get to slow down? | 2 minutes after "applied." Readings over the target during that time count as "slowing down," not a problem. | Equipment can't drop its power instantly. |
| D4 | When is a meter reading too old? | More than 5 minutes old means the status is "Unknown." | Better to say "Unknown" than to guess from old data. |
| D5 | When does a new command take over from the one it replaces? | When the controller says it has **applied** the new one. Until then, the old one is still active and the new one shows as "waiting." | The screen should show what the site is actually doing, not what we asked for. "Accepted" only means the controller agreed to do it. |
| D6 | Which timestamp do we go by? | When it happened (`occurred_at` / `observed_at`) for putting things in order. When it arrived (`received_at`) for the "as of" cutoff and spotting late messages. | When something happened is the truth. When it arrived only tells us when we found out. |
| D7 | What if the same command key comes with different content? | Keep the first one and flag the conflict. | Quietly overwriting a power command is risky. |
| D8 | Does the controller keep following the command while disconnected? | Assume yes, but show the controller as offline. | Controllers usually keep the last setting, but we can't check while it's offline. |
| D9 | What about broken or unexpected messages? | One small check for every message: required fields are there, timestamps can be read, the event type is known, and it's for this site and controller. If it fails, skip it and list it as rejected with the reason. | One general rule is simpler than lots of special cases, and it covers the most common real failures (missing fields, unreadable timestamps). I kept it deliberately small: stricter checks on each field's type are listed in "What I Would Do Next." I don't check for gaps in event IDs (ctl-008 is missing): it doesn't change any command's status, and it depends on an assumption I can't confirm. Noted in "What I Would Do Next." |
| D10 | What happens after a command ends? | It's marked "Expired" and the site can go back to its `baseline_power_kw` (10,000 kW in the sample). Readings over the old target after that aren't a problem. | That's what the end time means. The operator should only get alerts while a command is in effect. |
| D11 | What if a late message arrives for a command that's already been replaced? (ctl-012: "applied v1" happened at 14:07 but arrived at 14:16, after v2 took over) | Add it to that command's history with a note saying it changed nothing and how late it arrived (9 minutes). Don't change what's active: v2 stays active and v1 stays replaced. | It happened before v2 took over, so it's old news. Once a command is replaced, nothing brings it back. I keep it visible instead of dropping it, so nothing disappears without a trace and a 9-minute delay can be spotted. |
| D12 | Can a site have more than one active command? | No, one at a time. A new command only takes over from the one it replaces (D5). | There's always one clear answer to "what's the limit right now?" The sample data works this way. If two unrelated commands ever overlap, the code treats the most recently applied one as active; a better rule is listed under "What I Would Do Next." |
| D13 | Is "is the site following the command right now?" part of the status, or separate? | Separate. **Status** is how far the command got, and only moves forward. **Compliance** is a live answer for the active command: `compliant`, `ramping_down`, `not_compliant`, or `unknown`. | If the site goes over after being confirmed, the status stays `confirmed` and compliance becomes `not_compliant`. Mixing them would make the status jump back and forth and break the forward-only rule. "Compliance" is the word power operations teams use. |

## 5. Other assumptions

- One site and one controller per file. The data fits in memory.
- The input is a file, but the code handles one message at a time, so it
  could work with live data later.
- The controller and meter clocks are correct.
- `baseline_power_kw` is how much power the site uses when no command is
  active.

## 6. Left out on purpose (for "What I Would Do Next")

Things I noticed but chose not to build. Each one fails the test "does it
change what the operator sees in the sample data?"

- **Stricter message checks:** check each field's type (for example, that
  `power_kw` is a number) and that a command's `expires_at` is after its
  `effective_at`. The current check covers missing fields, unreadable
  timestamps, unknown event types, and the wrong site.
- **Gaps in event IDs:** ctl-008 is missing. If IDs are meant to be numbered
  in order, warn when one is missing.
- **When a replacement ends early:** if v2 replaces v1 but ends before v1
  would have, the site goes back to baseline, not to v1 (a replacement
  cancels the old command). Going back to v1 would be safer for the grid,
  so confirm the intended behavior with the Power Ops team.
- **Overlapping commands:** two commands active at once that don't replace
  each other. Today the most recently applied one wins. I'd pick a proper
  rule, for example "the lower limit wins," because it's the safer one.
- **Real numbers for the settings:** the 1% buffer, 2-minute slow-down
  window, and 5-minute "too old" limit are guesses. They should come from
  how real sites and meters behave.
- **More than one site:** the tool handles one site and one controller per
  file.
- **Live data:** read messages as they arrive instead of from a file, and
  save results in a database.
- **Alerts:** notify the operator when a site goes over its limit, the data
  becomes "Unknown," or the controller goes offline.

## 7. Command statuses and compliance

For each command the tool gives two separate answers:

- **Status:** how far the command got. It only moves forward.
- **Compliance:** whether the site is following the command at the "as of"
  time. It can change from minute to minute.

### Status

A command moves forward through these steps:

**received → picked_up → accepted → applied → confirmed**

| Status | What it means | What moves it here |
|---|---|---|
| `received` | GridCARE has the command | The command request |
| `picked_up` | The controller grabbed it | `command_retrieved` event |
| `accepted` | The controller agreed to do it | `command_accepted` event |
| `applied` | The controller says it's done | `command_applied` event |
| `confirmed` | The meter shows it worked | A meter reading at or under target + 1%, taken after "applied" (D1, D2) |

A command can also end in one of two ways:

| Status | What it means | What moves it here |
|---|---|---|
| `replaced` | A newer command took over | The newer command gets applied (D5) |
| `expired` | Its time is up | The "as of" time is past `expires_at` (D10) |

**Status only moves forward.** A message for an earlier step, or a repeat
of one, goes into the command's history but doesn't move the status back.

Why this matters:

1. **Late messages can't cause wrong answers.** If "applied" arrives before
   a delayed "accepted," the status stays "applied." This is also what stops
   the late "applied v1" (ctl-012) from bringing v1 back.
2. **Same answer in any order.** The order messages arrive in doesn't change
   the result. The shuffle test checks this.
3. **No flickering.** An operator stops trusting a screen that jumps back
   and forth.
4. **It matches reality.** A controller can't un-apply a command by sending
   an older message.

**Sample data at 14:18:30:**

- **v1:** received (14:00:00) → picked_up (14:04:30) → disconnect, stays
  picked_up → picked up again (14:06:05, history only) → accepted (14:06:10)
  → applied (14:06:40) → confirmed (14:07:00, 8,050 kW) → replaced (14:15:35)
- **v2:** received (14:12:00) → picked_up (14:15:05) → accepted (14:15:10)
  → applied (14:15:35) → confirmed (14:16:00, 7,520 kW)

### Compliance

Only the active command gets a compliance answer, based on the latest meter
reading:

| Compliance | When |
|---|---|
| `compliant` | At or under target + 1% (D2) |
| `ramping_down` | Over that, but within 2 minutes of "applied" (D3) |
| `not_compliant` | Over that, after the 2 minutes |
| `unknown` | The latest reading is more than 5 minutes old (D4) |
| `unknown` | The latest reading was taken before the active command was applied, so it says nothing about the new target |

**Why it's separate from status:** "confirmed" is a milestone. If the site
later goes over the limit, the status stays "confirmed" and compliance
becomes `not_compliant`. If the site comes back under, compliance goes back
to `compliant`. Mixing the two would mean the status jumps around, which
breaks the forward-only rule.

Example (made-up readings):

| Time | Meter | Status | Compliance |
|---|---|---|---|
| 14:16 | 7,520 kW | confirmed | compliant |
| 14:20 | 9,000 kW | confirmed | not_compliant |
| 14:22 | 7,400 kW | confirmed | compliant |

## 8. Rules for sorting out the messages

The order the tool does things in. Every step comes from a decision above.

1. **Check every message (D9).** Anything broken goes on the rejected list
   with a reason.
2. **Drop anything received after the "as of" time (D6).** We only use what
   we knew at that moment.
3. **Remove duplicates (D7).** Commands with the same key and content, events
   with the same event ID, readings with the same measurement ID. Each skipped
   copy is listed with the reason. In the sample: req-002, the second ctl-007,
   and the second tm-002.
4. **Put events and readings in order of when they happened (D6),** not when
   they arrived. In the sample, tm-005 (taken 14:01) moves near the start.
5. **Go through the controller events in order and move each command's status
   forward (section 7).** An event for a later step moves the status up. An
   event for an earlier or repeated step goes into the history only (v1's
   second pickup at 14:06:05). Track whether the controller is online (D8).
6. **Handle replacement (D5, D11).** When the new command is applied, the old
   one becomes `replaced`. Any later message about the old one goes into its
   history with no effect (ctl-012).
7. **Check for confirmation (D1, D2).** After a command is applied, the first
   reading taken after that time and within target + 1% marks it `confirmed`.
   A reading taken before "applied" doesn't count: tm-003 (14:05:30) can't
   confirm v1, which was applied at 14:06:40. v1 is confirmed by tm-002
   (14:07:00).
8. **Check expiry (D10).** If the "as of" time is past `expires_at`, the
   command is `expired`.
9. **Pick the active command (D12).** The one that's applied, not replaced,
   and not expired. In the sample: v2.
10. **Work out compliance for the active command (D2, D3, D4, D13)** from the
    reading with the latest `observed_at`. In the sample: tm-004, 7,520 kW,
    2.5 minutes old, so `compliant`.
11. **Build the output (section 9).**

## 9. Output format

The tool prints one JSON object. Every message from the input shows up
somewhere: in a command's history, in the readings list, or in the skipped
or rejected list. Nothing disappears silently (D11).

| Part | What the operator gets from it |
|---|---|
| `settings` | Which numbers were used (buffer, slow-down window, "too old" limit), so the result can be checked |
| `active_command` | What the limit is right now, its status, whether the site is following it, and any replacement waiting to take over (`replacement_pending`, D5). The part to look at first |
| `controller` | Whether the controller is online, and when it connected or dropped out |
| `commands` | Each command's status and step-by-step history, with the message behind every step |
| `readings` | Every meter reading, sorted by when it was taken, with a note on how it was used |
| `skipped` | Duplicates, with the reason |
| `rejected` | Messages that failed the check in D9, with the reason |
| `warnings` | Anything odd, such as a conflicting duplicate command |

Output for the sample data at 14:18:30 (also saved as `examples/sample_output.json`):

```json
{
  "site_id": "dc-rwc-01",
  "as_of": "2026-08-12T14:18:30Z",
  "settings": {
    "tolerance_percent": 1.0,
    "ramp_down_seconds": 120,
    "max_reading_age_seconds": 300
  },
  "active_command": {
    "command_id": "power-event-204:dc-rwc-01:v2",
    "target_max_power_kw": 7500,
    "effective_at": "2026-08-12T14:15:00Z",
    "expires_at": "2026-08-12T14:30:00Z",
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
  },
  "controller": {
    "controller_id": "ctrl-rwc-01",
    "online": true,
    "history": [
      {
        "at": "2026-08-12T13:58:00Z",
        "event": "connected",
        "source": "ctl-001"
      },
      {
        "at": "2026-08-12T14:04:45Z",
        "event": "disconnected",
        "source": "ctl-003"
      },
      {
        "at": "2026-08-12T14:06:00Z",
        "event": "connected",
        "source": "ctl-004"
      }
    ]
  },
  "commands": [
    {
      "command_id": "power-event-204:dc-rwc-01:v1",
      "target_max_power_kw": 8000,
      "status": "replaced",
      "replaced_by": "power-event-204:dc-rwc-01:v2",
      "history": [
        {
          "at": "2026-08-12T14:00:00Z",
          "status": "received",
          "source": "req-001"
        },
        {
          "at": "2026-08-12T14:04:30Z",
          "status": "picked_up",
          "source": "ctl-002"
        },
        {
          "at": "2026-08-12T14:06:05Z",
          "source": "ctl-005",
          "note": "command_retrieved, no change: already picked_up",
          "arrived_after_seconds": 1
        },
        {
          "at": "2026-08-12T14:06:10Z",
          "status": "accepted",
          "source": "ctl-006"
        },
        {
          "at": "2026-08-12T14:06:40Z",
          "status": "applied",
          "source": "ctl-007"
        },
        {
          "at": "2026-08-12T14:07:00Z",
          "source": "ctl-012",
          "note": "command_applied, no change: already applied",
          "arrived_after_seconds": 540
        },
        {
          "at": "2026-08-12T14:07:00Z",
          "status": "confirmed",
          "source": "tm-002",
          "note": "8,050 kW"
        },
        {
          "at": "2026-08-12T14:15:35Z",
          "status": "replaced",
          "source": "ctl-011",
          "note": "replaced by power-event-204:dc-rwc-01:v2"
        }
      ]
    },
    {
      "command_id": "power-event-204:dc-rwc-01:v2",
      "target_max_power_kw": 7500,
      "status": "confirmed",
      "replaces": "power-event-204:dc-rwc-01:v1",
      "history": [
        {
          "at": "2026-08-12T14:12:00Z",
          "status": "received",
          "source": "req-003"
        },
        {
          "at": "2026-08-12T14:15:05Z",
          "status": "picked_up",
          "source": "ctl-009"
        },
        {
          "at": "2026-08-12T14:15:10Z",
          "status": "accepted",
          "source": "ctl-010"
        },
        {
          "at": "2026-08-12T14:15:35Z",
          "status": "applied",
          "source": "ctl-011"
        },
        {
          "at": "2026-08-12T14:16:00Z",
          "status": "confirmed",
          "source": "tm-004",
          "note": "7,520 kW"
        }
      ]
    }
  ],
  "readings": [
    {
      "measurement_id": "tm-001",
      "observed_at": "2026-08-12T13:59:00Z",
      "power_kw": 10020,
      "note": "not used"
    },
    {
      "measurement_id": "tm-005",
      "observed_at": "2026-08-12T14:01:00Z",
      "power_kw": 9990,
      "note": "not used; arrived 17 min after it was taken"
    },
    {
      "measurement_id": "tm-003",
      "observed_at": "2026-08-12T14:05:30Z",
      "power_kw": 9100,
      "note": "not used; arrived 2 min after it was taken"
    },
    {
      "measurement_id": "tm-002",
      "observed_at": "2026-08-12T14:07:00Z",
      "power_kw": 8050,
      "note": "confirmed power-event-204:dc-rwc-01:v1"
    },
    {
      "measurement_id": "tm-004",
      "observed_at": "2026-08-12T14:16:00Z",
      "power_kw": 7520,
      "note": "confirmed power-event-204:dc-rwc-01:v2; latest reading"
    }
  ],
  "skipped": [
    {
      "source": "req-002",
      "reason": "duplicate of req-001 (same key, same content)"
    },
    {
      "source": "ctl-007",
      "reason": "duplicate event ID (second copy, received 14:06:45)"
    },
    {
      "source": "tm-002",
      "reason": "duplicate measurement ID (second copy, received 14:07:05)"
    }
  ],
  "rejected": [],
  "warnings": []
}
```

## 10. Tests

One test for each trap in the sample data, plus tests for the rules and two
big-picture checks: 19 tests in all. Each test is a few lines.

### Traps in the sample data
1. **Duplicate command:** req-002 is skipped, and there's only one v1 (D7).
2. **Duplicate event:** the second ctl-007 is skipped.
3. **Duplicate reading:** the second tm-002 is skipped.
4. **Disconnect before accepting:** v1 stays `picked_up` until it's accepted
   after the reconnect (D8).
5. **Repeat pickup:** ctl-005 goes into the history and doesn't change the
   status.
6. **Replacement:** v1 becomes `replaced` when v2 is applied, not before. At
   14:15:20 (v2 accepted but not applied), v1 is still active (D5).
7. **Late message for a replaced command:** ctl-012 doesn't bring v1 back
   (D11).
8. **Reading taken before "applied":** tm-003 doesn't confirm v1.
9. **Very late old reading:** tm-005 doesn't become the latest reading (D6).

### Rules, with small made-up inputs
10. **Conflicting duplicate:** same key, different target. The first is kept
    and a warning is added (D7).
11. **Over the limit after confirming:** status stays `confirmed`, compliance
    is `not_compliant` (D13).
12. **Over the limit within 2 minutes of "applied":** compliance is
    `ramping_down` (D3). Test 12b checks the other side: after the 2 minutes,
    it's `not_compliant`.
13. **Old reading:** more than 5 minutes old, compliance is `unknown` (D4).
    Test 13b checks the other `unknown` case: the latest reading was taken
    before the command was applied.
14. **After expiry:** at 14:31, commands are `expired` and there's no active
    command (D10).
15. **Broken message:** a missing field is rejected with a reason, and the
    tool doesn't crash (D9).

### Big-picture checks
16. **Shuffle test:** shuffling the input order gives the same output.
17. **Full sample:** the output for `sample_scenario.json` matches the
    expected output in section 9.
