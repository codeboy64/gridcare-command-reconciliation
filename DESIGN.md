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
1. Load the scenario file. If a record is broken or belongs to a different
   site, flag it instead of crashing.
2. Only use messages that had arrived by the "as of" time. The output should
   show what we knew at that moment, not what we learned later.

### Commands
3. If the same command is sent twice (same idempotency key, same content),
   treat it as one. If the same key comes with different content, flag it.
4. When a new command says it replaces an old one, handle the switch.
5. A command isn't active before its start time or after its end time.

### Controller events
6. Ignore duplicate events (same event ID). Put events in the order they
   happened, not the order they arrived.
7. Work out each command's status from its events.
8. Notice when the controller disconnects and reconnects.
9. If a late event shows up for a command that's already been replaced, add
   it to that command's history, but don't let it change what's active now.

### Meter readings
10. Ignore duplicate readings (same measurement ID). Put readings in the order
    they were taken, not the order they arrived.
11. Use the most recently *taken* reading for "right now," not the most
    recently *received* one.
12. Check whether the site is under the target, with a small buffer and a
    short slow-down window (see D2 and D3).
13. If the latest reading is too old, say "Unknown" (see D4).

### Output
14. Print JSON with: the current status, each command's history, the messages
    that were skipped and why, and any warnings.
15. Run from the command line, with options to change the "as of" time and
    the settings below.

## 3. Non-functional requirements

How the tool should behave.

| Requirement | What it means | How I show it |
|---|---|---|
| Same answer every time | Shuffling the input doesn't change the output | A test that shuffles the input |
| Duplicates don't matter | Sending a message twice changes nothing | A test that duplicates everything |
| Never goes backward | A late message can't undo a newer status | A test for the late v1 message |
| Honest | Never says "confirmed" without meter proof; says "Unknown" instead of guessing | A test with old meter data |
| Easy to check | Every status lists the messages it's based on | Checked in the tests |
| Adjustable | Buffer, slow-down window, and "too old" limit are settings | Command-line options |
| Simple | Plain Python, no extra libraries, one command to set up | README |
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
| D9 | What about broken or unexpected messages? | Check every message against one set of rules: required fields, correct types, valid timestamps, known event types, right site and controller. If it fails, skip it and list it as rejected with the reason. | One general rule is simpler and safer than lots of special cases. A bad message should never crash the tool or quietly change the answer. I don't check for gaps in event IDs (ctl-008 is missing): it doesn't change any command's status, and it depends on an assumption I can't confirm. Noted in "What I Would Do Next." |
| D10 | What happens after a command ends? | It's marked "Expired" and the site can go back to its `baseline_power_kw` (10,000 kW in the sample). Readings over the old target after that aren't a problem. | That's what the end time means. The operator should only get alerts while a command is in effect. |
| D11 | What if a late message arrives for a command that's already been replaced? (ctl-012: "applied v1" happened at 14:07 but arrived at 14:16, after v2 took over) | Add it to that command's history, marked as late. Don't change what's active: v2 stays active and v1 stays replaced. | It happened before v2 took over, so it's old news. Once a command is replaced, nothing brings it back. I keep it visible instead of dropping it, so nothing disappears without a trace and a 9-minute delay can be spotted. |
| D12 | Can a site have more than one active command? | No, one at a time. A new command only takes over from the one it replaces (D5). | There's always one clear answer to "what's the limit right now?" The sample data works this way. Overlapping commands that don't replace each other are listed under "What I Would Do Next." |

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

- **Gaps in event IDs:** ctl-008 is missing. If IDs are meant to be numbered
  in order, warn when one is missing.
- **Overlapping commands:** two commands active at once that don't replace
  each other. I'd pick a rule, for example "the lower limit wins" because
  it's the safer one.
- **Real numbers for the settings:** the 1% buffer, 2-minute slow-down
  window, and 5-minute "too old" limit are guesses. They should come from
  how real sites and meters behave.
- **More than one site:** the tool handles one site and one controller per
  file.
- **Live data:** read messages as they arrive instead of from a file, and
  save results in a database.
- **Alerts:** notify the operator when a site goes over its limit, the data
  becomes "Unknown," or the controller goes offline.

## 7. Command statuses

_TODO: the list of statuses and what moves a command from one to the next._

## 8. Rules for sorting out the messages

_TODO: duplicates, ordering, replaced commands, checking against the target._

## 9. Output format

_TODO: what the JSON looks like._

## 10. Tests

_TODO: one test for each tricky case in the sample data, plus the shuffle and duplicate tests._
