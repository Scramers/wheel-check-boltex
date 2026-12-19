# Wheel Check

Compare wheel coverage before updating a Python lock file. A release engineer
can see which targets lose a binary without manually comparing long file lists.

Type `=wheels` for three live examples. Or enter
`=wheels plan numpy 1.26.4 2.3.3`. The PyPI metadata checked on 19 December
2026 showed coverage falling from 28 to 24 out of 42 targets. Sixteen lost a
wheel and twelve gained one. Enter a platform to inspect filenames. Copy the
summary into a review.

Start the local service with Python 3.10+ and `packaging==25.0`.
Run `python -B scripts/wheels__scan.py --serve` from this directory before
opening the app. Stop it using Ctrl+C. The Boltex panel calls 127.0.0.1:18647.
The service requests two public releases from pypi.org and reuses successful
metadata for 45 seconds in memory. Never enter private package names.
It does not install packages, read your working tree or use account tokens.

Checks use ordinary CPython 3.9.0 through 3.14.0, seven OS profiles, released
wheel tags and Python constraints. Generic unversioned Linux tags and yanked
files are excluded. Keep testing dependencies and native imports in CI.
