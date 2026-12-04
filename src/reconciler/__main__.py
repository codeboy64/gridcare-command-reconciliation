import json
import sys


def main() -> None:
    with open(sys.argv[1]) as f:
        scenario = json.load(f)
    print(f"Loaded scenario: {scenario['scenario_name']}")


if __name__ == "__main__":
    main()
