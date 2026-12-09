"""Run the official bench-lite Playwright suite against a compiled workspace."""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path

_PASS = re.compile(r"(\d+)\s+passed")
_FAIL = re.compile(r"(\d+)\s+failed")


async def run_bench_suite(*, bench_repo: str | Path, test_dir: str | Path,
                          base_url: str, grep: str = "",
                          timeout: float = 1200.0) -> dict:
    bench = Path(bench_repo).resolve()
    tests = Path(test_dir).resolve()
    if not (bench / "run-tests.cjs").is_file():
        raise FileNotFoundError(
            f"{bench}/run-tests.cjs missing; point ARC_BENCH_REPO at the bench checkout")
    if not tests.is_dir():
        raise FileNotFoundError(f"{tests} is not a directory")
    if os.name == "nt":
        args = ["cmd.exe", "/c", "npm", "test", "--", str(tests), base_url]
    else:
        args = ["npm", "test", "--", str(tests), base_url]
    if grep:
        args += ["--grep", grep]
    started = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=str(bench),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        env={**os.environ, "CI": "1"})
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return {"status": "timeout", "passed": 0, "failed": 0, "total": 0,
                "pass_rate": 0.0, "elapsed_s": round(time.monotonic() - started, 1),
                "output": ""}
    output = stdout.decode("utf-8", errors="replace")
    passed = sum(int(match.group(1)) for match in _PASS.finditer(output))
    failed = sum(int(match.group(1)) for match in _FAIL.finditer(output))
    total = passed + failed
    return {"status": "ok" if proc.returncode == 0 else "failed",
            "exit_code": proc.returncode, "passed": passed, "failed": failed,
            "total": total, "pass_rate": round(passed / total, 4) if total else 0.0,
            "elapsed_s": round(time.monotonic() - started, 1),
            "output": output[-20000:]}


def append_bench_record(workspace_root: str | Path, record: dict) -> Path:
    target = Path(workspace_root) / ".arc" / "bench_results.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return target
