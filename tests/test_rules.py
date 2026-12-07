"""Tests 10-15, 18-19 and 21-23: the rules, with small made-up inputs (DESIGN.md section 10)."""

from helpers import add_command, command, run, sample_data, small_scenario


def test_10_conflicting_duplicate_keeps_first_and_warns():
    data = sample_data()
    data["command_requests"][1]["target_max_power_kw"] = 6000  # req-002
    output = run(data)
    assert command(output, "v1")["target_max_power_kw"] == 8000
    assert any("req-002" in w and "req-001" in w for w in output["warnings"])
    assert any(s["source"] == "req-002" and "conflicts" in s["reason"]
               for s in output["skipped"])


def test_11_over_the_limit_after_confirming():
    data = small_scenario([("14:07:00", 7900), ("14:10:00", 9000)], as_of="14:11:00")
    active = run(data)["active_command"]
    assert active["status"] == "confirmed"
    assert active["compliance"] == "not_compliant"


def test_12_over_the_limit_within_two_minutes_is_ramping_down():
    data = small_scenario([("14:07:30", 8600)], as_of="14:08:00")
    active = run(data)["active_command"]
    assert active["status"] == "applied"
    assert active["compliance"] == "ramping_down"


def test_12b_over_the_limit_after_two_minutes_is_not_compliant():
    data = small_scenario([("14:09:00", 8600)], as_of="14:09:30")
    assert run(data)["active_command"]["compliance"] == "not_compliant"


def test_13_old_reading_makes_compliance_unknown():
    data = small_scenario([("14:07:00", 7900)], as_of="14:12:30")  # 330 s old
    active = run(data)["active_command"]
    assert active["status"] == "confirmed"
    assert active["compliance"] == "unknown"


def test_13b_reading_from_before_applied_makes_compliance_unknown():
    data = small_scenario([("14:06:00", 9500)], as_of="14:07:00")
    assert run(data)["active_command"]["compliance"] == "unknown"


def test_14_after_expiry_there_is_no_active_command():
    output = run(sample_data(), as_of="2026-08-12T14:31:00Z")
    assert output["active_command"] is None
    assert command(output, "v1")["status"] == "replaced"
    assert command(output, "v2")["status"] == "expired"


def test_15_broken_message_is_rejected_without_crashing():
    data = sample_data()
    del data["telemetry_measurements"][0]["power_kw"]  # tm-001
    output = run(data)
    assert output["rejected"] == [
        {"source": "tm-001", "reason": "missing field(s): power_kw"}]
    assert output["active_command"]["compliance"] == "compliant"


def test_18_replacement_that_ends_early_goes_back_to_baseline():
    # v1: 8,000 kW until 14:30. v2 replaces it with 7,500 kW, but only until 14:20.
    data = small_scenario([], as_of="14:22:00")
    add_command(data, "cmd:v2", 7500, effective="14:15:00", expires="14:20:00",
                applied="14:15:35", replaces="cmd:v1")
    output = run(data)
    assert command(output, "v1")["status"] == "replaced"   # v1 doesn't come back
    assert command(output, "v2")["status"] == "expired"
    assert output["active_command"] is None                # back to baseline


def test_19_overlapping_commands_most_recently_applied_wins():
    # Two unrelated commands (neither replaces the other), both applied.
    data = small_scenario([], as_of="14:12:00")
    add_command(data, "cmd:other", 7000, effective="14:10:00", expires="14:20:00",
                applied="14:11:00")
    output = run(data)
    assert output["active_command"]["command_id"] == "cmd:other"


def test_21_lost_step_is_skipped():
    # "picked up" never arrives, so the status goes straight from received to accepted.
    data = small_scenario([], as_of="14:06:20")
    data["controller_events"] = [e for e in data["controller_events"] if e["event_id"] != "e2"]
    output = run(data)
    assert command(output, "v1")["status"] == "accepted"
    assert [entry["status"] for entry in command(output, "v1")["history"]] == [
        "received", "accepted"]


def test_22_without_applied_there_is_no_confirm_and_no_takeover():
    # "applied" never arrives. A reading under the target can't confirm the
    # command, and it never becomes the active one.
    data = small_scenario([("14:07:00", 7900)], as_of="14:08:00")
    data["controller_events"] = [e for e in data["controller_events"] if e["event_id"] != "e4"]
    output = run(data)
    assert command(output, "v1")["status"] == "accepted"
    assert output["active_command"] is None


def test_23_reading_that_arrives_before_applied_still_confirms():
    # The meter is faster than the controller: the reading taken at 14:07
    # arrives at 14:07:02, but "applied" (14:06:40) only arrives at 14:09.
    # Going by when things happened, applied still comes first, so v1 is confirmed.
    data = small_scenario([("14:07:00", 7900)], as_of="14:10:00")
    for event in data["controller_events"]:
        if event["event_id"] == "e4":
            event["received_at"] = "2026-08-12T14:09:00Z"
    history = command(run(data), "v1")["history"]
    assert history[-1]["status"] == "confirmed"
    # The late "applied" still counts, and the history says how late it was.
    applied = next(e for e in history if e.get("status") == "applied")
    assert applied["arrived_after_seconds"] == 140
    # The reading arrived 2 seconds after it was taken: not late, so no note.
    assert "arrived_after_seconds" not in history[-1]

    # A reading that arrives late but still confirms is noted too.
    data = small_scenario([("14:07:00", 7900)], as_of="14:10:00")
    data["telemetry_measurements"][0]["received_at"] = "2026-08-12T14:09:30Z"
    confirmed = command(run(data), "v1")["history"][-1]
    assert confirmed["status"] == "confirmed"
    assert confirmed["arrived_after_seconds"] == 150
