"""Evaluate the deterministic demos with python -m evaluation.run."""

from sop_pipeline.checks import evaluate, load_evaluation_cases
from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.workflow import read, run


def main():
    try:
        cases = load_evaluation_cases()
    except ValueError as error:
        print(f"FAIL {error}")
        return 1
    provider = MockProvider(read("config/mock_responses.json"))
    passed = 0
    for case in cases:
        result = run(provider, case["case"])
        errors = evaluate(case, result)
        if errors:
            print(f"FAIL {case['case']}")
            for message in errors:
                print(f"  {message}")
        else:
            passed += 1
            print(f"PASS {case['case']} ({result['status']}, retries={result['retry_count']})")
    print(f"{passed}/{len(cases)} cases passed")
    return int(passed != len(cases))


if __name__ == "__main__":
    raise SystemExit(main())
