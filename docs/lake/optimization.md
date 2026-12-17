# Lake optimization (compaction)

Same aggregation on 486860 rows, median of 5 runs.

| | before | after OPTIMIZE |
|---|---:|---:|
| files | 80 | 1 |
| median query time (s) | 0.59 | 0.28 |
| size on disk (MB) | 4.2 | 3.4 |

speed-up x2.1
