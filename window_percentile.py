import argparse
import json
import re
import sys
from decimal import Decimal, localcontext
from pathlib import Path

BOUND = re.compile(r"(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,15})?")


def unique_keys(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate JSON key: {key!r}")
        data[key] = value
    return data


def integer(value):
    return type(value) is int and value >= 0


def unpack(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("a snapshot must be a JSON object")
    for key in ("series", "instance"):
        if not isinstance(snapshot.get(key), str) or not snapshot[key].strip():
            return None
    if not integer(snapshot.get("timestamp")) or not integer(snapshot.get("count")):
        return None
    raw = snapshot.get("buckets")
    if not isinstance(raw, dict) or "+Inf" not in raw or len(raw) < 2:
        return None
    counts = {}
    for label, value in raw.items():
        if not integer(value):
            raise ValueError("each bucket count must be a nonnegative integer")
        if label == "+Inf":
            bound = Decimal("Infinity")
        elif isinstance(label, str) and BOUND.fullmatch(label):
            bound = Decimal(label)
        else:
            raise ValueError("finite bucket bounds must be unsigned decimal seconds, up to 15 digits on each side")
        if bound in counts:
            raise ValueError("duplicate numeric bucket boundary")
        counts[bound] = value
    ordered = [counts[b] for b in sorted(counts)]
    if ordered != sorted(ordered) or ordered[-1] != snapshot["count"]:
        raise ValueError("cumulative buckets must be nondecreasing and +Inf must match count")
    return counts


def measure(before, after, max_gap=None):
    left, right = unpack(before), unpack(after)
    report = {"status": None, "observations": None, "estimate_seconds": None,
              "lower_seconds": None, "upper_seconds": None}
    if left is None or right is None:
        return {**report, "status": "incomplete"}
    gap = after["timestamp"] - before["timestamp"]
    if before["series"] != after["series"] or gap <= 0 or left.keys() != right.keys():
        return {**report, "status": "unaligned"}
    if before["instance"] != after["instance"]:
        return {**report, "status": "counter_reset"}
    if max_gap is not None and gap > max_gap:
        return {**report, "status": "gap_exceeded"}
    bounds = sorted(left)
    deltas = [right[b] - left[b] for b in bounds]
    if any(n < 0 for n in deltas):
        return {**report, "status": "counter_reset"}
    if any(b < a for a, b in zip(deltas, deltas[1:])):
        return {**report, "status": "inconsistent_delta"}
    total = deltas[-1]
    report["observations"] = total
    if not total:
        return {**report, "status": "no_traffic"}
    rank100 = 95 * total
    lower, prev = Decimal(0), 0
    for bound, n in zip(bounds, deltas):
        if n * 100 >= rank100:
            report["lower_seconds"] = str(lower)
            if bound.is_infinite():
                return {**report, "status": "overflow"}
            with localcontext() as ctx:
                ctx.prec = 36
                estimate = lower + (bound - lower) * (rank100 - 100 * prev) / (100 * (n - prev))
            return {**report, "status": "estimate", "upper_seconds": str(bound), "estimate_seconds": str(estimate)}
        prev, lower = n, bound
    raise ValueError("no bucket contains the target rank")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Estimate interval P95 from two cumulative latency histograms.")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--max-gap", type=int, metavar="SECONDS", help="decline a window longer than this")
    args = parser.parse_args(argv)
    if args.max_gap is not None and args.max_gap < 1:
        parser.error("--max-gap must be positive")
    try:
        snapshots = [json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
                     for path in (args.before, args.after)]
        report = measure(*snapshots, args.max_gap)
    except (OSError, ValueError, RecursionError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "estimate" else 3


if __name__ == "__main__":
    sys.exit(main())
