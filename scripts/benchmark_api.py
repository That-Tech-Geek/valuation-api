#!/usr/bin/env python3
"""Measure live API performance and verify results against a deterministic DCF oracle."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import resource
import socket
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


def percentile(values: list[float], p: float) -> float:
    if not values or not 0 <= p <= 1:
        raise ValueError("percentile requires samples and p in [0, 1]")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p * len(ordered)) - 1)]


def request(url: str) -> tuple[float, bytes]:
    start = time.perf_counter()
    with urlopen(url, timeout=10) as response:
        payload = response.read()
    return (time.perf_counter() - start) * 1000, payload


def expected_valuation(i: int) -> dict:
    """Independent FCFF/Gordon-growth oracle for scripts/create_fixture.py."""
    ebit, shares, price = 150_000.0 + 10_000.0 * i, 10_000.0 + 100.0 * i, 25.0 + i
    tax, da, capex, delta_nwc, debt, cash = 0.25, 20_000.0, 25_000.0, 5_000.0, 100_000.0, 50_000.0
    beta, rf, erp, growth, terminal_growth = 1.0, 0.04, 0.05, 0.08, 0.025
    equity_market_value = price * shares
    capital = equity_market_value + debt
    cost_equity, cost_debt = rf + beta * erp, rf + 0.02
    wacc = (equity_market_value / capital) * cost_equity + (debt / capital) * cost_debt * (1 - tax)
    fcff = ebit * (1 - tax) + da - capex - delta_nwc
    pv_forecast = sum(fcff * (1 + growth) ** t / (1 + wacc) ** t for t in range(1, 6))
    fcff_6 = fcff * (1 + growth) ** 5 * (1 + terminal_growth)
    pv_terminal = (fcff_6 / (wacc - terminal_growth)) / (1 + wacc) ** 5
    enterprise = pv_forecast + pv_terminal
    equity = enterprise - debt + cash
    fair_value = equity / shares
    return {
        "ticker": f"FIX{i:05}.X", "as_of_date": "2026-09-30", "currency": "USD",
        "market_price": price, "terminal_growth": terminal_growth, "flags": [],
        "wacc": wacc, "enterprise_value": enterprise, "equity_value": equity,
        "fair_value_per_share": fair_value, "margin_of_safety": fair_value / price - 1,
    }


def _close(actual: object, expected: float, field: str, row: int) -> None:
    if isinstance(actual, bool) or not isinstance(actual, (int, float)):
        raise RuntimeError(f"row {row} {field} is not numeric: {actual!r}")
    if not math.isfinite(float(actual)) or not math.isclose(float(actual), expected, rel_tol=1e-10, abs_tol=1e-7):
        raise RuntimeError(f"row {row} {field} mismatch: actual={actual!r}, expected={expected:.12g}")


def _validate_row(actual: object, row: int) -> dict:
    if not isinstance(actual, dict):
        raise RuntimeError(f"row {row}: expected object, got {type(actual).__name__}")
    expected = expected_valuation(row)
    for field in ("ticker", "as_of_date", "currency", "flags"):
        if actual.get(field) != expected[field]:
            if field == "ticker":
                raise RuntimeError(f"batch ticker/order mismatch at row {row}: {actual.get(field)!r}")
            raise RuntimeError(f"row {row} {field} mismatch: {actual.get(field)!r}")
    for field in ("market_price", "terminal_growth", "wacc", "enterprise_value", "equity_value", "fair_value_per_share", "margin_of_safety"):
        _close(actual.get(field), expected[field], field, row)
    return actual


def validate_single(payload: bytes, row: int = 0) -> dict:
    try:
        result = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("single endpoint returned invalid JSON") from exc
    return _validate_row(result, row)


def validate_batch(payload: bytes, rows: int) -> list[dict]:
    try:
        document = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("batch endpoint returned invalid JSON") from exc
    if not isinstance(document, dict):
        raise RuntimeError("batch endpoint expected object JSON document")
    results = document.get("results")
    if not isinstance(results, list) or len(results) != rows:
        count = len(results) if isinstance(results, list) else type(results).__name__
        raise RuntimeError(f"expected {rows} batch results, got {count}")
    for index, result in enumerate(results):
        _validate_row(result, index)
    return results


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rss_mib(pid: int) -> float | None:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        pass
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--rows", type=int, default=1000)
    parser.add_argument("--single-iterations", type=int, default=100)
    parser.add_argument("--batch-iterations", type=int, default=30)
    parser.add_argument("--warmup-single", type=int, default=10)
    parser.add_argument("--warmup-batch", type=int, default=3)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="0 selects an unused local port")
    parser.add_argument("--max-startup-ms", type=float, default=2000)
    parser.add_argument("--max-single-p95-ms", type=float, default=5)
    parser.add_argument("--max-batch-p95-ms", type=float, default=200)
    parser.add_argument("--max-rss-mib", type=float, default=250)
    args = parser.parse_args()
    if min(args.rows, args.single_iterations, args.batch_iterations) < 1:
        parser.error("rows and measured iteration counts must be positive")
    if min(args.warmup_single, args.warmup_batch, args.port) < 0 or args.port > 65535:
        parser.error("warm-up counts must be non-negative and port must be 0..65535")

    binary, data = args.binary.resolve(strict=True), args.data.resolve(strict=True)
    if args.port:
        port = args.port
    else:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((args.host, 0))
            port = sock.getsockname()[1]
    base = f"http://{args.host}:{port}"
    env = os.environ.copy()
    env.update(HOST=args.host, PORT=str(port))
    proc = subprocess.Popen([str(binary), "--data", str(data)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
    rss_samples: list[float] = []
    stop = threading.Event()

    def sample_rss() -> None:
        while not stop.is_set():
            value = _rss_mib(proc.pid)
            if value is not None:
                rss_samples.append(value)
            stop.wait(0.003)

    sampler = threading.Thread(target=sample_rss, daemon=True)
    sampler.start()
    started = time.perf_counter()
    try:
        deadline = started + 15
        while True:
            if proc.poll() is not None:
                message = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
                raise RuntimeError(f"API exited before readiness: {message}")
            try:
                _, ready_body = request(base + "/ready")
                break
            except (URLError, TimeoutError, OSError):
                if time.perf_counter() >= deadline:
                    raise RuntimeError("API readiness timed out")
                time.sleep(0.025)
        startup_ms = (time.perf_counter() - started) * 1000
        ready = json.loads(ready_body)
        if ready.get("status") != "ready" or ready.get("rows") != args.rows:
            raise RuntimeError(f"expected ready API with {args.rows} rows, got {ready!r}")

        single_url, batch_url = base + "/value/FIX00000.X?fmt=json", base + "/value/batch?fmt=json"
        _, first = request(single_url)
        validate_single(first)
        for _ in range(args.warmup_single):
            _, body = request(single_url)
            validate_single(body)
        for _ in range(args.warmup_batch):
            _, body = request(batch_url)
            validate_batch(body, args.rows)

        single_times, batch_times = [], []
        for _ in range(args.single_iterations):
            elapsed, body = request(single_url)
            validate_single(body)
            single_times.append(elapsed)
        for _ in range(args.batch_iterations):
            elapsed, body = request(batch_url)
            validate_batch(body, args.rows)
            batch_times.append(elapsed)

        stop.set()
        sampler.join(timeout=1)
        proc.terminate()
        proc.wait(timeout=5)
        # Linux ru_maxrss is KiB; this benchmark starts only one child process.
        peak_rss = max(max(rss_samples, default=0), resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024)
        result = {
            "commit_sha": os.environ.get("GITHUB_SHA", "local"),
            "rows": args.rows,
            "fixture_sha256": _sha256(data),
            "runner": {"os": platform.platform(), "architecture": platform.machine(), "python": platform.python_version()},
            "methodology": {
                "latency": "time.perf_counter; full HTTP request/response read",
                "rss": "max of 3ms /proc sampling and Linux RUSAGE_CHILDREN for the API child",
                "warmup_single": args.warmup_single, "warmup_batch": args.warmup_batch,
                "single_samples": len(single_times), "batch_samples": len(batch_times),
                "oracle": "every single and batch valuation compared with independent fixture DCF calculations",
            },
            "startup_ms": round(startup_ms, 3),
            "single_p50_ms": round(statistics.median(single_times), 3),
            "single_p95_ms": round(percentile(single_times, 0.95), 3),
            "single_p99_ms": round(percentile(single_times, 0.99), 3),
            "batch_p50_ms": round(statistics.median(batch_times), 3),
            "batch_p95_ms": round(percentile(batch_times, 0.95), 3),
            "batch_p99_ms": round(percentile(batch_times, 0.99), 3),
            "peak_rss_mib": round(peak_rss, 3),
            "limits": {"startup_ms": args.max_startup_ms, "single_p95_ms": args.max_single_p95_ms, "batch_p95_ms": args.max_batch_p95_ms, "peak_rss_mib": args.max_rss_mib},
        }
        print(json.dumps(result, indent=2))
        failures = [
            f"startup {startup_ms:.2f}ms > {args.max_startup_ms:.2f}ms" if startup_ms > args.max_startup_ms else None,
            f"single p95 {result['single_p95_ms']:.2f}ms > {args.max_single_p95_ms:.2f}ms" if result["single_p95_ms"] > args.max_single_p95_ms else None,
            f"batch p95 {result['batch_p95_ms']:.2f}ms > {args.max_batch_p95_ms:.2f}ms" if result["batch_p95_ms"] > args.max_batch_p95_ms else None,
            f"peak RSS {peak_rss:.2f}MiB > {args.max_rss_mib:.2f}MiB" if peak_rss > args.max_rss_mib else None,
        ]
        failures = [failure for failure in failures if failure]
        if failures:
            raise SystemExit("BENCHMARK GATE FAILED: " + "; ".join(failures))
    finally:
        stop.set()
        sampler.join(timeout=1)
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    main()
