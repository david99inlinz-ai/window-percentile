import json
import subprocess
import sys
import unittest
from pathlib import Path

from window_percentile import measure


def snapshot(fast, slow, time, instance="one", overflow=0):
    total = fast + slow + overflow
    return {"series": "test.queue", "instance": instance, "timestamp": time, "count": total,
            "buckets": {"1": fast, "10": fast, "20": fast + slow, "+Inf": total}}


class WindowTests(unittest.TestCase):
    def test_fast_history_then_slow_interval(self):
        result = measure(snapshot(10000, 0, 1), snapshot(10000, 50, 2))
        self.assertEqual((result["observations"], result["estimate_seconds"], result["lower_seconds"], result["upper_seconds"]),
                         (50, "19.5", "10", "20"))

    def test_slow_history_then_recovery(self):
        result = measure(snapshot(0, 1000, 1), snapshot(50, 1000, 2))
        self.assertEqual(result["estimate_seconds"], "0.95")

    def test_reset_incomplete_unaligned_no_traffic_and_gap(self):
        a = snapshot(20, 10, 1)
        b = snapshot(20, 10, 2)
        cases = [(b, "no_traffic"), (snapshot(10, 1, 2), "counter_reset"),
                 (snapshot(50, 50, 2, "two"), "counter_reset"),
                 ({**b, "series": "different"}, "unaligned"), ({**b, "timestamp": 1}, "unaligned"),
                 ({**b, "instance": None}, "incomplete"), ({**b, "buckets": {"1": 20}}, "incomplete"),
                 ({**b, "buckets": {"1":20, "+Inf":30}}, "unaligned")]
        for after, status in cases:
            with self.subTest(status=status):
                out = measure(a, after)
                self.assertEqual(out["status"], status)
                self.assertIsNone(out["estimate_seconds"])
        self.assertEqual(measure(a, {**b, "timestamp": 10}, 2)["status"], "gap_exceeded")

    def test_overflow_has_only_a_lower_bound(self):
        res = measure(snapshot(5, 0, 1), snapshot(5, 0, 2, overflow=10))
        self.assertEqual((res["status"], res["observations"], res["lower_seconds"]), ("overflow", 10, "20"))
        self.assertIsNone(res["estimate_seconds"])
        self.assertIsNone(res["upper_seconds"])

    def test_inconsistent_deltas_and_bad_totals(self):
        a = snapshot(0, 10, 1)
        b = snapshot(0, 10, 2)
        b["buckets"].update({"1": 5, "10": 5})
        self.assertEqual(measure(a,b)["status"], "inconsistent_delta")
        for change in [{"count": 11}, {"buckets": {"1": 4, "1.0": 4, "+Inf": 10}},
                       {"buckets": {"1": 2.5, "+Inf": 10}}, {"buckets": {"1":12, "+Inf":10}}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                measure(a, {**b, **change})

    def test_label_order_and_rank_above_float_precision(self):
        a = snapshot(2**60, 0, 1)
        b = snapshot(2**60 + 19, 1, 2)
        b["buckets"] = dict(reversed(list(b["buckets"].items())))
        out = measure(a, b)
        self.assertEqual(out["observations"], 20)
        self.assertEqual(out["upper_seconds"], "1")
        self.assertEqual(out["estimate_seconds"], "1")

    def test_cli_exit_codes(self):
        root = Path(__file__).parent
        cli = [sys.executable, "-B", str(root / "window_percentile.py")]
        a, b = (str(root / "examples" / name) for name in ("before.json","after.json"))
        for files, code, status in [([a,b],0,"estimate"),([b,a],3,"unaligned"),([a,b,"--max-gap","2"],3,"gap_exceeded")]:
            proc = subprocess.run([*cli,*files],capture_output=True,text=True)
            self.assertEqual(proc.returncode,code,proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["status"],status)
        self.assertEqual(subprocess.run([*cli,a],capture_output=True).returncode,2)


if __name__ == "__main__":
    unittest.main()
