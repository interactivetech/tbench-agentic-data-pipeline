"""Convert a pytest JUnit report to Harbor's binary reward, failing closed."""
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


def grade(weights, report, status):
    if status not in (0, 1):
        raise ValueError(f"Invalid pytest exit status: {status}")
    outcomes = {}
    for case in ET.parse(report).iter("testcase"):
        name = case.get("name", "").split("[", 1)[0]
        if name not in weights:
            raise ValueError(f"Unexpected collected test: {name}")
        if case.find("error") is not None or case.find("skipped") is not None:
            raise ValueError(f"Error or skipped test: {name}")
        passed = case.find("failure") is None
        outcomes[name] = outcomes.get(name, True) and passed
    if set(outcomes) != set(weights):
        raise ValueError("Missing or uncollected weighted test functions")
    all_passed = all(outcomes.values())
    if (status == 0) != all_passed:
        raise ValueError("pytest exit status disagrees with the report")
    return {"reward": int(all_passed),
            "weighted_score": sum(weights[n] for n, passed in outcomes.items() if passed),
            "tests": outcomes}


def main():
    weights_path, log_dir, status = sys.argv[1:]
    logs = Path(log_dir)
    reward = logs / "reward.txt"
    reward.unlink(missing_ok=True)
    try:
        result = grade(json.loads(Path(weights_path).read_text()), logs / "pytest.xml", int(status))
    except (OSError, ValueError, ET.ParseError) as exc:
        sys.exit(f"Invalid verification: {exc}")
    (logs / "test-summary.json").write_text(json.dumps(result, indent=2) + "\n")
    reward.write_text(f'{result["reward"]}\n')
    print(json.dumps(result))


if __name__ == "__main__":
    main()
