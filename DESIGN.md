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

What the tool must do:

1. Read the scenario and reject broken messages with a reason.
2. Only use messages received by the `as_of` time.
3. Work out each command's status, handling duplicates, late messages, and
   replacements.
4. Say which command is active and whether the site is complying with it.
5. Show each command's history and every skipped or rejected message.

The details are in the decisions (section 6) and the steps (section 8).

## 3. Non-functional requirements

How the tool should be built, beyond the correctness rules in section 7
(Invariants):

- **Adjustable:** the 1% buffer, 2-minute slow-down window, and 5-minute
  "too old" limit are settings, not fixed in the code.
- **Simple:** plain Python with no extra libraries (only pytest for tests),
  set up with one command.
- **Room to grow:** the core logic handles one message at a time in time
  order, so it could run on live data later.

## 4. Assumptions

- One site and one controller per file.
- The controller and meter clocks are correct.
- `baseline_power_kw` is how much power the site uses when no command is
  active.

## 5. Command statuses and compliance

I model each command with two separate parts:

- **Status** is the command's history: how far it got.
- **Compliance** is the live check: is the site under the limit at the
  `as_of` time? It can change from minute to minute.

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

Either ending can happen from any status that hasn't ended yet, even
`received` or `picked_up`. A command stuck at `picked_up` when its window
closes becomes `expired`: it never took effect.

A late or repeated message never moves a status back (invariant I1). It
goes into the command's history instead.

### Compliance

Only the active command gets a compliance answer, based on the latest meter
reading:

| Compliance | When |
|---|---|
| `compliant` | At or under target + 1% (D2) |
| `ramping_down` | Over that, but within 2 minutes of "applied" (D3) |
| `not_compliant` | Over that, after the 2 minutes |
| `unknown` | The latest reading is more than 5 minutes old (D4), or was taken before the command was applied |

## 6. Decisions

Choices the assignment left open, and why I made each one. The key
decisions are in bold.

| # | Question | Decision | Why |
|---|---|---|---|
| **D1** | **What's the difference between "applied" and "confirmed"?** | **Applied** = the controller says it did it. **Confirmed** = the meter shows it worked. | The controller saying "done" isn't proof. The meter is. The operator should know which one they have. |
| D2 | How close to the target is close enough? | The target is a maximum. Anything up to 1% over still counts. | Power goes up and down a little on its own. 8,050 vs 8,000 and 7,520 vs 7,500 both pass. |
| D3 | How long does the site get to slow down? | 2 minutes after "applied." Readings over the target during that time count as `ramping_down`, not a problem. | Equipment can't drop its power instantly. |
| D4 | When is a meter reading too old? | More than 5 minutes old means compliance is `unknown`. | Better to say "unknown" than to guess from old data. |
| **D5** | **When does a new command take over from the one it replaces?** | When the controller says it has **applied** the new one. Until then, the old one is still active and the new one shows as pending (`replacement_pending`). | The screen should show what the site is actually doing, not what we asked for. "Accepted" only means the controller agreed to do it. |
| **D6** | **Which timestamp do we go by?** | When it happened (`occurred_at` / `observed_at`) for putting things in order. When it arrived (`received_at`) for the "as of" cutoff and spotting late messages. | When something happened is the truth. When it arrived only tells us when we found out. |
| D7 | What if the same command key comes with different content? | Keep the first one and flag the conflict. | Quietly overwriting a power command is risky. |
| D8 | Does the controller keep following the command while disconnected? | Assume yes, but show the controller as offline. | Controllers usually keep the last setting, but we can't check while it's offline. |
| D9 | What about broken or unexpected messages? | One small check for every message: required fields are there, timestamps can be read, the event type is known, and it's for this site and controller. If it fails, skip it and list it as rejected with the reason. | One general rule is simpler than lots of special cases, and it covers the most common real failures (missing fields, unreadable timestamps). I don't check for gaps in event IDs (ctl-008 is missing): it doesn't change any command's status. Tracking gaps is in the README under "What I Would Do Next." |
| D10 | What happens after a command ends? | It's marked `expired` and the site can go back to its `baseline_power_kw` (10,000 kW in the sample). Readings over the old target after that aren't a problem. | That's what the end time means. The operator should only get alerts while a command is in effect. |
| **D11** | **What if a late message arrives for a command that's already been replaced? (ctl-012: "applied v1" happened at 14:07 but arrived at 14:16, after v2 took over)** | Add it to that command's history with a note saying it changed nothing and how late it arrived (9 minutes). Don't change what's active: v2 stays active and v1 stays replaced. | It happened when v1 was already applied, so it changes nothing. Once a command is replaced, nothing brings it back. I keep it visible instead of dropping it, so nothing disappears without a trace and a 9-minute delay can be spotted. |
| D12 | Can a site have more than one active command? | No, one at a time. A new command only takes over from the one it replaces (D5). | There's always one clear answer to "what's the limit right now?" The sample data works this way. If two unrelated commands ever overlap, the code treats the most recently applied one as active; a better rule is listed in the README under "What I Would Do Next." |
| **D13** | **Is "is the site following the command right now?" part of the status, or separate?** | Separate. **Status** is how far the command got. **Compliance** is a live answer for the active command: `compliant`, `ramping_down`, `not_compliant`, or `unknown`. | If the site goes over after being confirmed, the status stays `confirmed` and compliance becomes `not_compliant`. Mixing them would make the status jump back and forth. "Compliance" is the word power operations teams use. |

## 7. Invariants

Rules that are always true, whatever the input looks like. Each one is
checked by a test (section 10).

| # | Always true | Why | Tests |
|---|---|---|---|
| I1 | A status only moves forward. A late or repeated message never moves it back. | Messages arrive in any order, but things at the site happen in one order. | 5, 7, 21 |
| I2 | A replaced or expired command never becomes active again. | Replacing cancels the old command (D5); expiry ends it (D10). | 7, 14, 18 |
| I3 | At most one command is active at any time. | One clear answer to "what's the limit right now?" (D12). | 6, 14, 19 |
| I4 | `confirmed` always has a meter reading behind it, taken after "applied." | The controller saying "done" isn't proof (D1). | 8, 11, 22 |
| I5 | Every message that has arrived is accounted for: used, skipped, or rejected, with a reason. | Nothing disappears without a trace (D9, D11). Messages that arrive after `as_of` haven't arrived yet, so they're left out (I7). | 1, 2, 3, 15, 17 |
| I6 | Results depend on when things happened, not on the order messages are read or arrive. | Test 16 shuffles the order the messages are read in; test 23 has the meter reading arrive before the controller's "applied". Same answer both times (D6). | 16, 23 |
| I7 | Everything is judged at the `as_of` time, using only messages that had arrived by then. | Lets you replay any moment and get the same answer. | 4, 6, 14 |
| I8 | Only an applied command can be active. "Accepted" isn't enough. | The limit shown as in force is always one the site actually applied (D5). | 6, 22 |
| I9 | Compliance never claims more than the data shows. It uses the newest reading by when it was taken, and is `unknown` if that reading is too old or from before "applied." | An operator acts on compliance, so a guess is worse than "unknown" (D4, D6). | 9, 13, 13b |


### What the tool can't know

The invariants above are what the tool guarantees. These are its limits:

- **Whether the site follows the limit while the controller is offline.**
  We assume it keeps the last setting (D8), but the output shows the
  controller as offline so the operator knows it's an assumption.
- **What happens between meter readings.** Compliance is based on the
  latest reading. A spike between two readings won't show up, and after
  5 minutes with no new reading, compliance becomes `unknown` (D4).
- **Messages that haven't arrived yet.** Every answer is "as of" a time
  (I7). A late message can change the answer for a later `as_of`, which is
  why late arrivals are noted in the history.
- **Whether controller and meter clocks are right.** Ordering trusts
  `occurred_at` and `observed_at` (D6). A clock that drifts could put
  things in the wrong order. Handling drift is in the README under "What I
  Would Do Next."
- **Whether the meter itself is accurate.** A reading is taken at face
  value.

### How an operator should read the result

- `confirmed` + `compliant`: the strongest answer. The controller says it
  applied the limit, and a recent reading shows the site is under it.
- `applied` but not `confirmed`: the controller says it's done, but no
  reading has proven it yet.
- `ramping_down`: over the target, but still inside the 2 minutes the site
  gets to slow down (D3). Not a problem yet.
- `not_compliant`: over the target after the ramp-down window. This is the
  one to act on.
- `unknown`: no recent evidence either way. It isn't a violation, but if it
  lasts, someone should check the meter feed.

## 8. Reconciliation steps

The order the tool does things in. Every step comes from a decision above.

1. Check every message; reject broken ones with a reason (D9).
2. Keep only what arrived by the `as_of` time (D6).
3. Remove duplicates (D7).
4. Put events and readings in order of when they happened (D6).
5. Walk through them in that order, moving each command's status forward.
6. When a replacement is applied, mark the old command replaced (D5).
7. A reading taken after "applied" and within the limit confirms the
   command (D1, D2).
8. Mark commands past their end time as expired (D10).
9. Pick the active command (D12).
10. Work out its compliance from the latest reading (D13).
11. Build the output (section 9).

## 9. Output

The tool prints one JSON object. Every message from the input shows up
somewhere: in a command's history, in the readings list, or in the skipped
or rejected list (invariant I5).

| Part | What the operator gets from it |
|---|---|
| `settings` | Which numbers were used (buffer, slow-down window, "too old" limit), so the result can be checked |
| `active_command` | What the limit is right now, its status, whether the site is following it, and any replacement waiting to take over (`replacement_pending`, D5). The part to look at first |
| `controller` | Whether the controller is online, and when it connected or dropped out |
| `commands` | Each command's status and step-by-step history, with the message behind every step. A message that arrived a minute or more late is marked with `arrived_after_seconds` |
| `readings` | Every meter reading, sorted by when it was taken, with a note on how it was used |
| `skipped` | Duplicates, with the reason |
| `rejected` | Messages that failed the check in D9, with the reason |
| `warnings` | Anything odd, such as a conflicting duplicate command |

For the sample data at 14:18:30, the part to look at first:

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

The full output is in `examples/sample_output.json`.

## 10. Tests

| # | Test | What it checks |
|---|---|---|
| 1 | Duplicate command | A resent command is skipped and counted once |
| 2 | Duplicate event | A repeated event is skipped |
| 3 | Duplicate reading | A repeated reading is skipped |
| 4 | Disconnect before accepting | A command picked up but not accepted before a disconnect isn't treated as running |
| 5 | Repeat pickup | A repeated event goes into the history without changing the status |
| 6 | Replacement | The old command stays active until the new one is applied |
| 7 | Late message | A late message can't bring a replaced command back |
| 8 | Reading taken before applied | A reading from before "applied" can't confirm a command |
| 9 | Very late old reading | An old reading that arrives late doesn't become the latest |
| 10 | Conflicting duplicate | Same key, different content: the first is kept and a warning is added |
| 11 | Over the limit after confirming | Status stays `confirmed`, compliance is `not_compliant` |
| 12 | Over the limit, within 2 minutes | Compliance is `ramping_down` |
| 12b | Over the limit, after 2 minutes | Compliance is `not_compliant` |
| 13 | Old reading | A reading older than 5 minutes makes compliance `unknown` |
| 13b | Reading from before applied | Compliance is `unknown` |
| 14 | After expiry | Commands past their end time are `expired`, and nothing is active |
| 15 | Broken message | A message with a missing field is rejected with a reason, and the tool doesn't crash |
| 16 | Shuffle test | Shuffling the input gives the same output |
| 17 | Full sample | The output matches `examples/sample_output.json` |
| 18 | Replacement ends early | When a replacement ends before the old command would have, the site goes back to baseline, not to the old command |
| 19 | Overlapping commands | If two unrelated commands are both applied, the most recently applied one is active |
| 20 | Broken file | A missing or invalid file gives a clear error and exit code 1, not a crash |
| 21 | Lost step | If "picked up" never arrives, the status goes straight from received to accepted |
| 22 | Lost "applied" | Without "applied", a reading under the target doesn't confirm the command, and it never becomes active |
| 23 | Meter faster than controller | A reading taken after "applied" still confirms the command, even if it arrives before the "applied" message. Late messages that change a status are marked with how late they arrived |

Tests 1–9 use the sample data, 10–15, 18–19 and 21–23 use small made-up inputs,
16–17 check the whole tool, and 20 checks the command line.

## 11. Alternatives considered

These are the main options I weighed.

| Approach | Pros | Cons |
|---|---|---|
| **Last message wins:** take each command's status from the newest message to arrive | Simplest to build | Wrong under late and out-of-order messages: a late message can bring a replaced command back, and an old reading that arrives late counts as the latest |
| **Site-level desired vs. actual:** compare the limit the site should be under with what the meter shows, and nothing else | Very simple; one answer for the operator | Loses each command's story (picked up, accepted, applied, replaced), so the operator can't see why |
| **One combined status:** fold compliance into the status (for example, `violating`) | One field to read | The status jumps back and forth as power changes, and overwrites the fact that the command worked (D13) |
| **Per-command history with forward-only statuses, plus a live compliance answer** (chosen) | Correct with duplicates, late, and out-of-order messages; shows both the history and what's happening now; easy to test | More to explain than the simplest options |

**Why I chose the last one:** the sample data is built around messy
messages: duplicates, a disconnect, late and out-of-order arrivals, and a
replaced command. The chosen approach handles every one of them correctly
(section 10), while keeping the simple "what's the limit, and is the site
following it?" answer at the top of the output. It's the best fit for this
problem, not the simplest model.

Two refinements I'd consider next, rather than different models: confirming
over a time window instead of a single reading, and processing live data as
it arrives instead of replaying a file. Both are in the README under "What I
Would Do Next."
