# Wheel Check for Boltex

**Which of our CI images would lose a wheel if we upgraded this library?**

One Python version gaining wheels can hide another one losing them. In a check of NumPy 1.26.4 → 2.3.3, coverage dropped by four targets. Sixteen targets lost coverage and twelve gained it. Open an affected target to see whether you need to look at the Python requirement or the wheel tags.

[Watch the 38-second desktop recording](demo.mp4) · [Test results and scope](VERIFICATION.md) · [How to read the code](#how-it-works)

## Run it

The desktop app uses `runtime: http_local`. You start its companion process yourself. The installer shows tier 3 and a high-risk warning because the two Python source files travel with the package. Read them before installing. There is no account, key for a web API, project scan, or package installation by the service.

Start in a fresh checkout. You need Boltex, Node 22, Git and Python 3.10+ with venv. The instructions below use a POSIX shell. Tested on Linux. The only runtime dependency outside the Python standard library and the vendored kit is pinned in `requirements.txt`.

### Build and run from source

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-deps -r requirements.txt
tools="$(mktemp -d)"
git init -q "$tools/kit"
git -C "$tools/kit" fetch -q --depth=1 https://github.com/SparcleHQ/bolt-apps.git ef14265c0bc314514f5bffd8a0f490b27ece7ab7
git -C "$tools/kit" checkout -q --detach FETCH_HEAD
b="$tools/kit/bolt-apps"
"$b" lint wheels --personal
"$b" check wheels
"$b" verify wheels
"$b" keygen --out "$tools/local.pem"
"$b" pack wheels --personal --key "$tools/local.pem" --version 1.1.1 --out wheels.boltpack
"$b" verify wheels.boltpack
python -B wheels/scripts/wheels__scan.py --serve
```

Use the generated key for this local build only. Keep it private and out of version control. For future releases use your own retained development key and an increased version. Keep the last process running while you use the panel. Stop it with Ctrl+C.

1. Open **Settings → Boltex Apps → Apps on this device → Install a Boltex pack**. Select the locally built `wheels.boltpack`. Compare the review card with the source, including the local port. If you trust that build, install it, expand Wheel Check and select **Review and accept**. Use **Reload** if the approval badge is stale.
2. In the launcher type `=wheels`, press Enter and run the app. Choose the NumPy example and press Enter. Highlight a platform, press Enter again and select a Python release for the matching file or a reason.
3. Pick **Back**. For a fresh example, type `plan pandas 2.2.3 3.0.0` **after** the `=wheels` chip and press Enter. The summary and version rows include copyable text.

If the endpoint is unavailable, check that the companion printed its ready message on port 18647. Allow the service to reach pypi.org over HTTPS. No inbound network exposure is required.

## How it works

- The [panel](wheels/utilities/wheels.yaml) sends the query to 127.0.0.1:18647. It does not launch a shell. The [service](wheels/scripts/wheels__scan.py) validates names and numeric versions and reads the two [PyPI release JSON records](https://docs.pypi.org/api/json/). Use **public** project names only. Project and release names are sent to PyPI.
- The service holds at most eight validated release records in process memory for reuse within 45 seconds. It does not persist queries, read local package inventories, download wheels, use cookies or accept redirects. It limits new lookups to 20 per minute. The local request header helps reject browser requests. Other local processes can call the service.
- [Packaging tags](https://packaging.pypa.io/en/stable/tags.html), per-file Python requirements and yanked status determine eligible wheels. A missing, corrupt or unavailable response produces an error message. Only explicit offline kit checks use synthetic releases.
- The seven profiles are x86-64 Linux with glibc 2.17 or 2.28, arm64 Linux with glibc 2.28, x86-64 Alpine with musl 1.2, macOS 13 on arm64 or Intel, and x86-64 Windows. Each uses the standard CPython build at patch zero for 3.9 through 3.14. Input accepts common public names up to 26 characters and releases like `1.2` and `1.2.3`.

Results estimate published wheel availability under these profiles. They exclude unversioned Linux tags, free-threaded builds, source builds and dependency resolution. A wheel can still fail to install or import. Keep your actual CI tests.

## Attribution

Codex developed and tested this entry, including automating the keyboard input for the real Boltex recording. There is no AI runtime or analytics in Wheel Check. The unmodified official flat kit and its notices are identified in [NOTICE](NOTICE).
