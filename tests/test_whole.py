"""Tests 16-17: big-picture checks (DESIGN.md section 10)."""

import json
import random

from helpers import EXPECTED, run, sample_data


def test_16_shuffled_input_gives_the_same_output():
    expected = run(sample_data())
    for seed in range(25):
        data = sample_data()
        shuffle = random.Random(seed).shuffle
        shuffle(data["command_requests"])
        shuffle(data["controller_events"])
        shuffle(data["telemetry_measurements"])
        assert run(data) == expected, f"different output with seed {seed}"


def test_17_sample_output_matches_the_saved_example():
    assert run(sample_data()) == json.loads(EXPECTED.read_text())
