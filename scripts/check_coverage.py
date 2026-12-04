"""Fail unless every module of the integration reaches the given line coverage."""

from __future__ import annotations

import json
import subprocess
import sys


def main() -> int:
    minimum = float(sys.argv[1]) if len(sys.argv) > 1 else 95.0
    report = json.loads(
        subprocess.run(
            [sys.executable, "-m", "coverage", "json", "-o", "-", "-q"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    )
    below = {
        path: data["summary"]["percent_covered"]
        for path, data in report["files"].items()
        if data["summary"]["percent_covered"] < minimum
    }
    for path, percent in sorted(below.items()):
        print(f"{path}: {percent:.1f}% < {minimum:.0f}%")
    total = report["totals"]["percent_covered"]
    print(f"Total {total:.1f}%; {len(below)} module(s) below {minimum:.0f}%.")
    return 1 if below else 0


if __name__ == "__main__":
    sys.exit(main())
