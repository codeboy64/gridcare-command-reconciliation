# How I Used AI

Notes on where I used AI, what I kept, what I changed, and how I checked it.

## Dec 3: Understanding the problem (Claude)
- **What I did:** Went through the assignment and the sample data with
  Claude to find the tricky cases before I started designing.
- **What I kept:** The idea of having two separate statuses: "applied" (the
  controller says it's done) and "confirmed" (the meter shows it worked).
  Also the list of tricky cases in the data: duplicates, late messages,
  a replaced command, and a missing event ID.
- **What I changed:** Claude suggested that the old command (v1) stops
  being active when the controller *accepts* the new one (v2). I changed
  it to when the controller *applies* v2. Accepting just means the
  controller agreed to do it. Applying means it says the new limit is in
  effect. Switching at "accepted" would show the operator a limit the site
  isn't running yet.
- **How I checked:** Went through every record in the sample data by hand
  and made sure my rules handle each one.

## Dec 3: Project setup (Claude)
- **What I did:** Had Claude set up the basic Python project and a first
  simple test.
- **What I kept:** The folder layout and project config.
- **What I fixed:** The test opened the data file using a path that only
  worked when run from the main project folder. It failed when I ran it
  from IntelliJ. I changed it so the test finds the file no matter where
  it's run from.
- **How I checked:** The test passes in both IntelliJ and the terminal.

## Dec 3: Handling bad or missing messages (Claude)
- **What I did:** Talked through whether to warn about a missing event ID
  (ctl-008 is missing from the sample data).
- **What I changed:** Claude first suggested adding a warning for gaps in
  event IDs. I pushed back: you could argue for a special check on almost
  every field. Instead I went with one general check: every message must
  have the right fields, types, and site, or it gets rejected with a reason.
  I dropped the gap warning. It doesn't change any command's status, and it
  depends on IDs being numbered in order, which I can't confirm. I listed it
  under "What I Would Do Next."
- **How I decide what to handle:** Does it change what the operator sees or
  what they'd do? If not, I leave it out on purpose.

## Dec 3: Finishing the design (Claude)
- **What I did:** Went through every design decision with Claude, then wrote
  up the command statuses, the processing steps, the output format, and the
  test list.
- **What I caught:** Keeping "is the site following the command right now?"
  separate from the status was explained in the doc but missing from the
  decisions table. I added it as D13, since it's a real choice with a
  reasonable alternative (folding it into the status).
- **What I picked:** Claude suggested a few names for that live answer. I
  went with `compliance` because it's the term power operations teams use.
- **How I'll check:** Verify the expected output by hand against the sample
  data before writing code.

## Dec 4: Data models (Claude)
- **What I did:** Had Claude write the first draft of `models.py`: the
  statuses, the three message types, and the settings.
- **What I changed:** Claude used plain string constants for the statuses
  and compliance values (`APPLIED = "applied"`). I switched them to
  `StrEnum`, so each set of values is grouped together and a bad value
  raises an error instead of slipping through. Because `StrEnum` values
  are also strings, they still print straight into the JSON output.
- **What I kept:** The step order stays a separate dictionary, since only
  the five steps have an order. "Replaced" and "expired" are endings, not
  steps.
- **How I checked:** Confirmed the enums print as plain strings in JSON
  and that an unknown status raises an error.

## Dec 4: Loader review (Claude)
- **What I did:** Reviewed the first draft of `loader.py` before moving on,
  with Claude as a second pair of eyes.
- **What I fixed:** The draft checked each message but not the file as a
  whole. A missing `site` or broken JSON crashed with a raw traceback. I
  added a clear error for those cases. Two optional fields (`command_ref`,
  `replaces_idempotency_key`) were only checked for being present, not for
  being text, so bad values could slip through to the core logic. Now they're
  checked like everything else.
- **How I checked:** Tried a missing file, invalid JSON, a missing `site`, a
  missing `as_of`, and wrong types in the optional fields. Each gives a clear
  message, and the sample data still loads the same.

## Dec 4: Core logic and output (Claude)
- **What I did:** Had Claude write the first draft of `reconcile.py`,
  `output.py`, and the command line, following the steps in DESIGN.md.
- **What I reviewed and kept:** Claude added three things that weren't in
  the design. I checked each one and kept them:
  - Compliance is `unknown` if the latest reading was taken before the
    active command was applied. Otherwise a reading from the old command
    would be judged against the new target.
  - A `replacement_pending` field, so "v2 waiting to take over" (D5) shows
    up in the output instead of only being described.
  - ctl-012 turns out to be caught by the forward-only rule, not the
    "already replaced" rule. It happened at 14:07, before v2 took over, so
    v1 was simply already applied. The result is the same, but the reason
    is more accurate than what I first wrote for D11.
- **What I changed:** The draft built the timeline as a list of 4-part
  tuples sorted by `item[:3]`. It worked, but it was hard to read. I had it
  rewritten as a small sort function (now `when_it_happened`) so I can explain it line by
  line.
- **How I checked:** Ran the tool at 14:18:30, 14:15:20, and 14:31 and
  checked each result against the design. Shuffled the input order 20 ways
  and got the same statuses and histories every time.

## Dec 4: Making the loader simpler (Claude)
- **What I did:** Reviewed the loader and found it too hard to follow and
  explain: a function inside a function fed by `lambda`s, and six tiny
  helpers to jump between.
- **What I changed:** Had it rewritten as one plain loop plus a simple
  checklist for each kind of message. Then I questioned whether all the
  validation was needed at all. The sample data has no broken messages, so
  I trimmed it to the checks that cover the most common real failures:
  required fields, readable timestamps, known event types, and the right
  site. I left out stricter type checks.
- **How I checked:** All 19 tests still pass, and the output for the sample
  data is identical to `examples/sample_output.json`.

## Dec 4: Reviewing the core logic (Claude)
- **What I did:** Went through `reconcile.py` step by step, using a
  step-by-step diagram of the sample data to check my understanding.
- **What I changed:** It was too hard to follow, so I had it simplified
  (plain function names, no generic helpers) and moved the data shapes
  into `models.py`, so `reconcile.py` is only the logic. I added short
  comments wherever a line wasn't obvious.
- **What I questioned:** What happens if a replacement ends before the
  command it replaced? The code goes back to baseline, not to the old
  command. I decided not to change that, but noted it under "What I Would
  Do Next," because going back to the old command would be safer for the
  grid and should be confirmed with the Power Ops team.
- **What I kept:** One check in `check_confirmation` can't trigger, because
  the time-ordered walk already covers it. I kept it as a visible statement
  of the rule.
- **How I checked:** All 19 tests pass and the sample output is unchanged
  after each change.

## Dec 6: Tests for messages that never arrive (Claude)
- **What I did:** While preparing the presentation, I asked what happens if
  a controller message is lost. Two rules had no test: a lost step is
  skipped, and a command can't be confirmed without "applied."
- **What I changed:** Added tests 21 and 22 for those two cases and added
  them to the tests table and the invariants in DESIGN.md.
- **How I checked:** All 24 tests pass.

## Dec 6: Checking the invariants against the tests (Claude)
- **What I did:** Compared the invariants with the full list of tests to
  see if any tested rule had no invariant.
- **What I changed:** Added I8 (only an applied command can be active) and
  I9 (compliance never claims more than the data shows). Both were already
  tested; they just weren't written down as invariants.

## Dec 6: Testing the tests (Claude)
- **What I did:** Broke two rules on purpose to see which tests catch it.
  Turning off the forward-only rule failed tests 5, 7 and 17. Sorting by
  arrival time instead of when things happened only failed test 17.
- **What I questioned:** Why only one? In the sample, "applied" always
  arrives before the reading that confirms it, so both orders give the
  same answer. Sorting by time matters when the meter's message beats the
  controller's: by arrival, the reading would be looked at before
  "applied" and the command would never be confirmed.
- **What I changed:** Added test 23 for exactly that case. Now sorting by
  arrival fails tests 17 and 23.
- **How I checked:** All 25 tests pass.

## Dec 7: Noting late messages that change something (Claude)
- **What I found:** Reviewing my slides, I said late arrivals are noted in
  the history. That was only partly true. Late readings were noted in the
  readings list, and late messages that changed nothing got
  `arrived_after_seconds`. But a late message that moved a status forward
  (a late "applied", or a late reading that confirms) had no note.
- **What I changed:** Those history entries now get `arrived_after_seconds`
  too, when the message arrived a minute or more late. Under a minute is
  normal network delay, so it's left out to avoid noise.
- **How I checked:** Added checks to test 23 for a late "applied" and a
  late confirming reading. All 25 tests pass. The sample output is
  unchanged, since nothing in the sample that changes a status arrives that
  late. Breaking the two rules on purpose still fails the same tests.
