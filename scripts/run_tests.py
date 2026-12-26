r"""Run every scripts/test_*.py and say which failed.

    .venv\Scripts\python.exe scripts\run_tests.py
    .venv\Scripts\python.exe scripts\run_tests.py concurrent symbol_risk   # only matching names

Each test file is its own program that exits non-zero on a failed check, so
this only starts them, a few at a time, and collects the exit codes. None needs
a broker, a database or a network. Run it before every deploy: nothing else
re-checks the rails that were added after live incidents.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT_SECONDS = 600
WORKERS = max(2, min(6, (os.cpu_count() or 4) // 2))


def run_one(path: Path) -> tuple[Path, int, str, float]:
    started = time.monotonic()
    try:
        result = subprocess.run(
            [sys.executable, str(path)], cwd=ROOT, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=TIMEOUT_SECONDS,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        code, output = result.returncode, (result.stdout or "") + (result.stderr or "")
    except subprocess.TimeoutExpired:
        code, output = -1, f"timed out after {TIMEOUT_SECONDS}s"
    return path, code, output, time.monotonic() - started


def main() -> int:
    wanted = [a.lower() for a in sys.argv[1:]]
    tests = sorted(p for p in (ROOT / "scripts").glob("test_*.py")
                   if not wanted or any(w in p.stem.lower() for w in wanted))
    if not tests:
        print("no test files matched")
        return 1

    failed: list[str] = []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for path, code, output, took in pool.map(run_one, tests):  # in name order
            lines = [line for line in output.strip().splitlines() if line.strip()]
            counts = [line for line in lines if "passed" in line]
            summary = (counts or lines or ["(no output)"])[-1].strip()
            print(f"[{'PASS' if code == 0 else 'FAIL'}] {path.name:34} {took:5.1f}s  {summary[:90]}", flush=True)
            if code != 0:
                failed.append(path.name)
                for line in lines:
                    if "FAIL" in line or "Error" in line or "expected" in line or "actual" in line:
                        print(f"         {line.strip()[:160]}")

    print(f"\n{len(tests) - len(failed)}/{len(tests)} test files passed")
    if failed:
        print("failed: " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
