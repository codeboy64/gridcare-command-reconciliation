"""Tests 1-9: one test for each trap in the sample data (DESIGN.md section 10)."""

from helpers import command, run, sample_data, sources


def test_1_duplicate_command_is_skipped():
    output = run(sample_data())
    assert {"source": "req-002",
            "reason": "duplicate of req-001 (same key, same content)"} in output["skipped"]
    v1_commands = [c for c in output["commands"] if c["command_id"].endswith("v1")]
    assert len(v1_commands) == 1


def test_2_duplicate_event_is_skipped():
    output = run(sample_data())
    skipped = [s for s in output["skipped"] if s["source"] == "ctl-007"]
    assert len(skipped) == 1
    assert sources(output, "v1").count("ctl-007") == 1


def test_3_duplicate_reading_is_skipped():
    output = run(sample_data())
    assert [s["source"] for s in output["skipped"]].count("tm-002") == 1
    assert [r["measurement_id"] for r in output["readings"]].count("tm-002") == 1


def test_4_disconnect_before_accepting_keeps_v1_picked_up():
    # At 14:05:30 the controller had picked up v1 and then disconnected.
    output = run(sample_data(), as_of="2026-08-12T14:05:30Z")
    assert command(output, "v1")["status"] == "picked_up"
    assert output["controller"]["online"] is False
    assert output["active_command"] is None


def test_5_repeat_pickup_changes_nothing():
    output = run(sample_data())
    entry = next(e for e in command(output, "v1")["history"] if e["source"] == "ctl-005")
    assert "status" not in entry
    assert "no change" in entry["note"]


def test_6_old_command_stays_active_until_replacement_is_applied():
    # 14:15:20: v2 has been accepted (14:15:10) but not applied (14:15:35).
    before = run(sample_data(), as_of="2026-08-12T14:15:20Z")
    assert before["active_command"]["command_id"].endswith("v1")
    assert before["active_command"]["replacement_pending"].endswith("v2")
    assert command(before, "v2")["status"] == "accepted"

    after = run(sample_data(), as_of="2026-08-12T14:15:40Z")
    assert after["active_command"]["command_id"].endswith("v2")
    assert command(after, "v1")["status"] == "replaced"


def test_7_late_message_does_not_bring_v1_back():
    output = run(sample_data())
    assert command(output, "v1")["status"] == "replaced"
    assert output["active_command"]["command_id"].endswith("v2")
    entry = next(e for e in command(output, "v1")["history"] if e["source"] == "ctl-012")
    assert "status" not in entry
    assert entry["arrived_after_seconds"] == 540


def test_8_reading_taken_before_applied_does_not_confirm():
    output = run(sample_data())
    history = command(output, "v1")["history"]
    confirmed = [e for e in history if e.get("status") == "confirmed"]
    assert [e["source"] for e in confirmed] == ["tm-002"]  # not tm-003


def test_9_very_late_old_reading_is_not_the_latest():
    output = run(sample_data())
    latest = output["active_command"]["latest_reading"]
    assert latest["measurement_id"] == "tm-004"  # not tm-005
    tm_005 = next(r for r in output["readings"] if r["measurement_id"] == "tm-005")
    assert "arrived 17 min after it was taken" in tm_005["note"]
