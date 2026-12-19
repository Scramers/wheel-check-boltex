# Verification

The demo is a single continuous capture of Boltex Desktop 1.0.5 on Linux on 19 December 2026. It uses the personal local HTTP app and a Python 3.13.5 service with packaging 25.0. It shows two real PyPI comparisons, including a project typed outside the three home suggestions. There is no voice track. The entry includes keyboard automation and real responses from the running application.

| Time | What to check |
|---|---|
| 00:04 | NumPy 1.26.4 → 2.3.3 loses 16 targets and adds 12 |
| 00:13 | The operator types a new query for pandas |
| 00:21 | pandas 2.2.3 → 3.0.0 loses 17 and adds 6 |
| 00:35 | On Linux x64 with glibc 2.17, the old release has a CPython 3.11 wheel and the new one lacks a matching tag |

The video is 38 seconds long, 1280 × 840 at 15 fps. The recorded 1.1.0 build and the 1.1.1 build have byte-identical YAML and both Python files. The listing now explicitly declares the command capability the kit infers from the Python files.

## Repeat the tests

Run `python -B -m unittest -v test_wheel_check` in the project root with the environment from the README. These 28 cases run offline and include actual loopback requests, navigation, stale metadata, a missing release, input limits, ABI selection, yanked files, macOS universal2 and Linux platform differences.

All 12 kit cases passed on the Linux test machine. The cases for macOS and Windows use the kit's OS settings. Native macOS and Windows Boltex installations were not tested. The CLI checks on the folder and on the signed local package returned success. The toolkit emits two `script_unused` warnings. It sees Python files in the package and no direct command from the YAML. That is expected for a service started by the developer. The listing's target declaration follows the [official non-transform example](https://github.com/SparcleHQ/bolt-apps/blob/ef14265c0bc314514f5bffd8a0f490b27ece7ab7/kit/examples/live-metrics-http/bolt-app.json). The real behavioral tests are in [check.json](wheels/check.json) and [test_wheel_check.py](test_wheel_check.py).

## Public release cross-check

| Project | Old | New | Old targets | New targets | Lost | Added |
|---|---|---|---:|---:|---:|---:|
| numpy | 1.26.4 | 2.3.3 | 28 | 24 | 16 | 12 |
| pandas | 2.2.3 | 3.0.0 | 35 | 24 | 17 | 6 |
| pillow | 10.2.0 | 12.0.0 | 28 | 35 | 7 | 14 |
| requests | 2.32.3 | 2.32.5 | 42 | 42 | 0 | 0 |

Each pair was checked using saved public PyPI JSON from that day. All eight releases across 42 targets agreed with pip 23.2.1's wheel and specifier checks on the same platform lists. The comparison checks matching. The operating system lists are a shared assumption. The reference run used Python 3.11.5 and packaging 23.1. The recording used the pinned 25.0 dependency. The optional live comparison below uses your pip version and current public data. Both may change.

```sh
python -B compare_pypi.py
```

This extra check uses private pip interfaces only for testing. It makes eight GET requests for public release metadata. No target package or distribution is installed or imported.
