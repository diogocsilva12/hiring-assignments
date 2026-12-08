#!/usr/bin/env python3
"""Summarize a Locust run as Markdown tables, ready to paste into solution.md.

Usage:
    python3 summarize.py locust-results.txt            # file from the load-test workflow
    python3 summarize.py loadtest/results/<timestamp>  # folder from `make load`

For each load step (user count) it takes the median of every per-second sample, skipping
the first third of the step while the load settles. Standard library only.
"""

import csv
import io
import re
import statistics
import sys
from pathlib import Path


def read_csvs(path):
    """Return {file name: CSV text} from a results folder or a workflow results file."""
    source = Path(path)
    if source.is_dir():
        return {f.name: f.read_text() for f in source.glob("stats_*.csv")}

    # The workflow file is Locust's log followed by "=== <name>.csv" sections.
    sections, current = {}, None
    for line in source.read_text().splitlines(keepends=True):
        if line.startswith("=== "):
            current = line[4:].strip()
            sections[current] = ""
        elif current:
            sections[current] += line
    return sections


def rows(csv_text):
    return list(csv.DictReader(io.StringIO(csv_text or "")))


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):  # Locust writes "N/A" before the first response
        return None


def median(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def fmt(value, unit=""):
    return "n/a" if value is None else f"{value:,.0f}{unit}"


def steps_table(history):
    steps, peak = {}, 0
    for row in history:
        users = int(number(row.get("User Count")) or 0)
        if row.get("Name") != "Aggregated" or users == 0:
            continue
        if users < peak:
            break  # users are being stopped at the end of the test: not a load step
        peak = users
        steps.setdefault(users, []).append(row)

    lines = ["| Users | Requests/s | Failures/s | p50 | p95 | p99 |", "|---|---|---|---|---|---|"]
    for users, samples in steps.items():
        settled = samples[len(samples) // 3:]
        value = lambda column: median(number(s.get(column)) for s in settled)
        lines.append(
            f"| {users} | {fmt(value('Requests/s'))} | {fmt(value('Failures/s'))} "
            f"| {fmt(value('50%'), ' ms')} | {fmt(value('95%'), ' ms')} | {fmt(value('99%'), ' ms')} |"
        )
    return lines


def failures_table(failures):
    counts = {}
    for row in failures:
        # "CatchResponseError('HTTP 503')" -> "HTTP 503"
        error = row.get("Error", "")
        match = re.search(r"'([^']*)'", error)
        label = match.group(1) if match else error
        counts[label] = counts.get(label, 0) + int(number(row.get("Occurrences")) or 0)

    lines = ["| Failure | Count |", "|---|---|"]
    lines += [f"| {label} | {count:,} |" for label, count in sorted(counts.items(), key=lambda kv: -kv[1])]
    return lines


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    csvs = read_csvs(sys.argv[1])

    history = rows(csvs.get("stats_stats_history.csv"))
    if not history:
        sys.exit("No stats_stats_history.csv found: was the run cancelled before it started?")

    print("\n".join(steps_table(history)))

    total = next((r for r in rows(csvs.get("stats_stats.csv")) if r.get("Name") == "Aggregated"), None)
    if total:
        requests = int(number(total["Request Count"]) or 0)
        failed = int(number(total["Failure Count"]) or 0)
        share = f" ({failed / requests:.1%})" if requests else ""
        print(f"\nTotal: {requests:,} requests, {failed:,} failed{share}")

    failures = rows(csvs.get("stats_failures.csv"))
    if failures:
        print()
        print("\n".join(failures_table(failures)))


if __name__ == "__main__":
    main()
