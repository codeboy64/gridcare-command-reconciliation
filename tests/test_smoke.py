import json
from pathlib import Path

SCENARIO = Path(__file__).resolve().parent.parent / "data" / "sample_scenario.json"


def test_scenario_loads():
    with SCENARIO.open() as f:
        assert json.load(f)["site"]["site_id"] == "dc-rwc-01"