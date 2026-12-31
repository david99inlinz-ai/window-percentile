# Window Percentile

Estimate the 95th percentile of **new latency observations between two snapshots** of a cumulative histogram. The JSON result includes the interval sample count, the finite bucket bounds when available, and an interpolation estimate. The CLI runs offline with Python 3.10+ and the standard library.

```sh
python window_percentile.py examples/before.json examples/after.json
python -m unittest -v test_window_percentile
```

The example contains 10,000 old fast observations and 50 new slow ones. It returns 50 observations in the interval, a P95 bucket from 10 to 20 seconds, and a 19.5-second estimate. Add `--max-gap 60` to require the two snapshots to be at most 60 seconds apart.

## Snapshot contract

Each UTF-8 JSON document describes one histogram series for nonnegative latency in seconds. Provide the same stable `series` identifier, including any labels needed to distinguish the population, and an `instance` identifier that changes on restart. `timestamp` is a nonnegative integer in epoch seconds. `count` is the total number of observations since this instance started.

`buckets` is an object mapping upper bounds to nonnegative integer cumulative counts. Bounds are unsigned decimal strings with up to 15 digits on either side of the decimal point; `+Inf` is required. At least one finite bound is required. Bucket order in JSON is irrelevant. Equivalent bounds such as `1` and `1.0` align across snapshots but cannot coexist in one. Within each snapshot, counts must be nondecreasing by boundary and the final count must equal `count`.

The tool differences matching buckets, checks that their interval counts remain cumulative and locates the first upper bound covering at least 95% of new observations. Integer rank comparisons retain precision for large counters. The returned decimal estimate assumes a uniform distribution inside that bucket. The true percentile can lie anywhere inside it. The lower boundary is exclusive except at the initial zero, where zero latency is allowed. No observations or individual timestamps inside a bucket are reconstructed.

## Interpret the result

| Status | Meaning |
| --- | --- |
| `estimate` | A finite bucket contains the interval P95. Inspect the bounds alongside the interpolated estimate. |
| `overflow` | The target is in the open-ended bucket. Only a lower bound is reported. |
| `no_traffic` | The interval contains zero observations; the estimate is null. |
| `counter_reset` | An instance ID changed or a cumulative counter decreased. |
| `unaligned`, `incomplete`, `inconsistent_delta`, `gap_exceeded` | The series, timestamps, bucket coverage, interval counts or maximum gap do not support an estimate. |

Exit 0 means a finite estimate, 3 means a classified window without a finite estimate, and 2 indicates invalid input, I/O or CLI usage. Observe the reported count when interpreting sparse windows. A reset that preserves the caller-supplied instance ID and leaves every counter higher is not observable from two snapshots alone. The utility accepts normalized JSON, without scraping Prometheus, polling engines, aggregating across series or changing scaling decisions.

## Reproduction and attribution

[Relax issue #1605](https://github.com/redai-studio/Relax/issues/1605) concerns lifetime histogram counts being used on the Rollout autoscaler path. In the [pinned baseline](https://github.com/redai-studio/Relax/blob/9ce8646d771cb7e769d39d4a1f7812a871d4cd87/relax/utils/autoscaler/metrics_collector.py#L456-L487) GenRM alone took a difference. [Zhu-Pengming's PR #1626](https://github.com/redai-studio/Relax/pull/1626) shares that logic with Rollout. The [fixed revision](https://github.com/redai-studio/Relax/commit/b94071ec10fa44c8b7c1f5e6014ee65cbdee4b7c) and baseline were compared with the original parser, quantile, collector and difference methods, using synthetic in-memory responses in place of HTTP.

| Synthetic interval | Baseline Rollout P95 | PR Rollout P95 |
| --- | ---: | ---: |
| 10,000 old observations at or below 1 s, then 50 new between 10 and 20 s | 0.95475 s | 19.5 s |
| 1,000 old observations between 10 and 20 s, then 50 new at or below 1 s | 19.475 s | 0.95 s |

Both the queue-time and time-to-first-token paths produced those values. No real monitoring data, engine, platform performance or live scaling action was tested. This CLI is an independent implementation; its explicit no-estimate states differ from the upstream collector's numeric fallbacks.

The [collector-only patch](patches/relax-1626-collector.patch) reproduces Zhu-Pengming's production changes. To check it without modifying a pinned Relax checkout, run `git apply --check /path/to/relax-1626-collector.patch`. The PR also includes upstream regression tests. The utility and patch are distributed under [Apache-2.0](LICENSE); see [NOTICE](NOTICE) for attribution and the [upstream license](https://github.com/redai-studio/Relax/blob/9ce8646d771cb7e769d39d4a1f7812a871d4cd87/LICENSE).
