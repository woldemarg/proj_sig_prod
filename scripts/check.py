"""The gate, the same locally and in CI: `uv run python scripts/check.py [stage ...]`.

Stages run in this order unless named: lint, types, tests, contracts. The first failing command stops the run; the
last line is `rc=<code>`.
"""

import subprocess
import sys

PY = [sys.executable, "-m"]
STAGES = {
    "lint": [[*PY, "ruff", "check", "."], [*PY, "ruff", "format", "--check", "."]],
    "types": [[*PY, "mypy"]],
    "tests": [[*PY, "pytest", "-q"]],
    "contracts": [["node", "docs/ssd/tools/check-contract-names.mjs"]],
}


def main(names: list[str]) -> int:
    unknown = set(names) - STAGES.keys()
    if unknown:
        print(f"unknown stage(s): {', '.join(sorted(unknown))}; known: {', '.join(STAGES)}\nrc=2")
        return 2
    for name in names or list(STAGES):
        for command in STAGES[name]:
            print("$", " ".join(command), flush=True)
            rc = subprocess.run(command).returncode
            if rc:
                print(f"{name} failed\nrc={rc}")
                return rc
    print("rc=0")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
