#!/usr/bin/env python3
"""Compare public wheel coverage without downloading or importing a package."""
from dataclasses import dataclass
from functools import lru_cache
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location(
    "bolt_app_kit", Path(__file__).with_name("wheels__bolt_app_kit.py"))
kit = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = kit
spec.loader.exec_module(kit)

try:
    from packaging.specifiers import InvalidSpecifier, SpecifierSet
    from packaging.tags import compatible_tags, cpython_tags, mac_platforms
    from packaging.utils import canonicalize_name, parse_wheel_filename
    from packaging.version import Version
    HAS_TAGS = True
except ImportError:
    HAS_TAGS = False


MINORS = range(9, 15)
TARGETS = (
    ("old", "Linux x64", "glibc 2.17"),
    ("new", "Linux x64", "glibc 2.28"),
    ("arm", "Linux arm64", "glibc 2.28"),
    ("alpine", "Alpine x64", "musl 1.2"),
    ("mac", "macOS arm64", "macOS 13"),
    ("intel", "macOS Intel", "macOS 13"),
    ("win", "Windows x64", "win_amd64"),
)
TOTAL = len(MINORS) * len(TARGETS)
RELEASE = re.compile(r"\d{1,4}\.\d{1,4}(?:\.\d{1,4})?", re.ASCII)
NAME = re.compile(r"[a-zA-Z0-9]+(?:[-_.]+[a-zA-Z0-9]+)*", re.ASCII)
LIMIT = 3 * 1024 * 1024


class Problem(Exception):
    """Only authored short messages go to the launcher."""


def request_key(project, old, new):
    if (len(project) > 26 or not NAME.fullmatch(project)
            or not RELEASE.fullmatch(old) or not RELEASE.fullmatch(new)):
        raise Problem("Use a public project and two numeric releases, e.g. numpy 1.26.4 2.3.3.")
    if Version(old) == Version(new):
        raise Problem("Choose two different releases.")
    # Compact navigation tokens have at most 64 characters.
    key = "_".join((str(canonicalize_name(project)), old, new))
    if len(key) > 55:
        raise Problem("That comparison is too long for a launcher drill-down.")
    return key


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(project, version):
    url = f"https://pypi.org/pypi/{project}/{version}/json"
    req = urllib.request.Request(url, headers={"Accept": "application/json",
        "User-Agent": "WheelCheck-Boltex/1.0 (public release comparison)"})
    opener = urllib.request.build_opener(NoRedirect(), urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5) as response:
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise Problem("Unexpected response from PyPI. No result was inferred.")
            raw = response.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise Problem("The response exceeded 3 MiB. Review this release on PyPI.")
        return json.loads(raw)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 404:
            raise Problem(f"PyPI did not find release {version}. Check the project and version.")
        if e.code == 429:
            raise Problem("PyPI rate limit. Wait before checking again.")
        raise Problem("PyPI did not serve the release. Please try later.")
    except (OSError, ValueError, RecursionError):
        raise Problem("PyPI metadata was unavailable or unreadable. No partial result was used.")


def linux_tags(arch, glibc):
    out = []
    legacy = {17: "manylinux2014", 12: "manylinux2010", 5: "manylinux1"}
    for minor in range(glibc, 4 if arch == "x86_64" else 16, -1):
        out.append(f"manylinux_2_{minor}_{arch}")
        if minor in legacy:
            out.append(f"{legacy[minor]}_{arch}")
    return out


@lru_cache(maxsize=7)
def platforms(target):
    if target in ("old", "new", "arm"):
        return linux_tags("aarch64" if target == "arm" else "x86_64", 17 if target == "old" else 28)
    if target == "alpine":
        return [f"musllinux_1_{m}_x86_64" for m in (2, 1, 0)]
    if target in ("mac", "intel"):
        return list(mac_platforms((13, 0), "arm64" if target == "mac" else "x86_64"))
    if target == "win":
        return ["win_amd64"]
    raise Problem("Unknown platform.")


@lru_cache(maxsize=TOTAL)
def supported(target, minor):
    # Always specify the interpreter, ABI and platforms. The host is irrelevant.
    py = (3, minor)
    cp = f"cp3{minor}"
    choices = platforms(target)
    direct = cpython_tags(py, abis=[cp], platforms=choices)
    fallback = compatible_tags(py, interpreter=cp, platforms=choices)
    return {tag: i for i, tag in enumerate(dict.fromkeys([*direct, *fallback]))}


@dataclass(frozen=True)
class Artifact:
    filename: str
    tags: frozenset
    requires: object
    yanked: bool


def parse_release(payload, project, version):
    try:
        info, records = payload["info"], payload["urls"]
        if (canonicalize_name(info["name"]) != project
                or Version(info["version"]) != Version(version)
                or not isinstance(records, list) or len(records) > 3000):
            raise ValueError()
        wheels = []
        for entry in records:
            if entry.get("packagetype") != "bdist_wheel":
                continue
            filename = entry["filename"]
            if (len(filename) > 240 or not re.fullmatch(r"[\w.+!-]+\.whl", filename, re.ASCII)
                    or filename.count(".") > 40):
                raise ValueError()
            name, actual, _, tags = parse_wheel_filename(filename)
            if name != project or actual != Version(version):
                raise ValueError()
            requires = entry.get("requires_python") or info.get("requires_python") or ""
            if not isinstance(requires, str) or len(requires) > 200:
                raise ValueError()
            wheels.append(Artifact(filename, tags, SpecifierSet(requires), bool(entry.get("yanked"))))
        return wheels
    except (InvalidSpecifier, ValueError, TypeError, AttributeError, KeyError):
        raise Problem("Release metadata could not be validated. Compare on PyPI.")


def match(wheels, platform, minor):
    tags = supported(platform, minor)
    matches, yanked, excluded = [], False, set()
    active = any(not item.yanked for item in wheels)
    for item in wheels:
        rank = min((tags[t] for t in item.tags if t in tags), default=None)
        if item.yanked:
            yanked |= rank is not None
        elif not item.requires.contains(f"3.{minor}.0"):
            excluded.add(str(item.requires))
        elif rank is not None:
            matches.append((rank, item.filename))
    if matches:
        return True, min(matches)[1]
    if not wheels:
        return False, "No wheels published"
    if not active or yanked:
        return False, "Only yanked candidates"
    if excluded and all(w.yanked or not w.requires.contains(f"3.{minor}.0") for w in wheels):
        return False, "Requires Python " + (next(iter(excluded)) if len(excluded) == 1 else "outside target")
    return False, "No matching platform or ABI tag"


def compare(key, get=fetch):
    name, old, new = key.split("_")
    source = parse_release(get(name, old), name, old)
    dest = parse_release(get(name, new), name, new)
    return {t: [(m, match(source, t, m), match(dest, t, m)) for m in MINORS]
            for t, _, _ in TARGETS}

def demo(project, version):
    """Only used by the kit's explicit offline tests."""
    def artifact(suffix, requires):
        return {"filename": f"{project}-{version}-{suffix}.whl",
                "packagetype": "bdist_wheel", "requires_python": requires}
    if version == "1.0":
        files = [artifact("py3-none-any", ">=3.9,<3.13")]
    else:
        files = [artifact("cp311-abi3-win_amd64", ">=3.11"),
                 artifact("cp312-cp312-manylinux_2_28_x86_64", ">=3.11")]
    return {"info": {"name": project, "version": version}, "urls": files}


def count(items):
    old = sum(a[0] for _, a, _ in items)
    new = sum(b[0] for _, _, b in items)
    lost = sum(a[0] and not b[0] for _, a, b in items)
    return old, new, lost, new - old + lost


def state(a, b):
    if a[0]:
        return "Kept" if b[0] else "Lost"
    return "Added" if b[0] else "Missing"


def scope():
    return ("CPython 3.9.0 to 3.14.0, standard builds. Excludes yanked files. "
            "Wheel tags and Python requirements only. Run CI to verify the install.")


def intro():
    rows = []
    for name, old, new, reason in (
        ("numpy", "1.26.4", "2.3.3", "Which Linux builds need a newer base image?"),
        ("pillow", "10.2.0", "12.0.0", "Check the effect of a higher Python minimum."),
        ("requests", "2.32.3", "2.32.5", "Check a portable, pure Python distribution."),
    ):
        title = f"{name}   {old}  →  {new}"
        body = (f"**{reason}**\n\nEnter to compare 42 targets on PyPI.\n\n"
                "### Try another public release\n\n"
                f"`=wheels plan {name} {old} {new}`\n\n"
                "Use the project name and the two versions. Only enter public package names. "
                "The local service reads two releases from pypi.org and keeps them in memory for up to 45 seconds. "
                "No packages are installed.\n\n" + scope())
        rows.append(kit.row(title, reason, icon="Layers", body=body, copy=False,
                            nav={"view": "plan", "arg": request_key(name, old, new)}))
    return rows


def results(view, key, table, focus=""):
    name, old, new = key.split("_")
    title = f"{name}   {old}  →  {new}"
    flattened = [item for group in table.values() for item in group]
    before, after, lost, gain = count(flattened)
    coverage = f"{before} → {after} of {TOTAL}"
    impact = f"{lost} lost   /   {gain} added"
    if view == "detail":
        target = next((x for x in TARGETS if x[0] == focus), None)
        if not target:
            raise Problem("Choose a platform from the comparison.")
        system = f"{target[1]} · {target[2]}"
        changes = table[focus]
        start, end, less, more = count(changes)
        rows = [kit.back_row(f"{name} · return to all platforms", label="All platforms",
            body=(f"### {system}\n\n{title}\n\nWheels for {start} → {end} Python versions.\n\n"
                  f"**{less} lost, {more} added.**\n\n"
                  "Select a Python version for the matching filename or reason it was excluded."))]
        for m, a, b in changes:
            flag = state(a, b)
            reason = "Matching wheel" if b[0] else b[1]
            body = f"### {system}\n\n**CPython 3.{m}.0**   ·   {flag}\n"
            for release, (ok, note) in ((old, a), (new, b)):
                body += f"\n**{release}**\n\n" + (f"`{note}`" if ok else note) + "\n"
            if flag == "Lost":
                body += "\nReview the Python floor and platform before updating your lock file."
            elif b[0]:
                body += "\nOne compatible unyanked file is shown. Check dependencies in CI."
            rows.append(kit.row(f"Python 3.{m}   ·   {flag}", reason, icon="CheckCircle2" if b[0] else "AlertCircle",
                                body=body, copy=f"{title} / {system} / CPython 3.{m}.0 / {flag} / {a[1]} -> {b[1]}"))
        return rows

    changed = []
    rows = []
    body = (f"### {title}\n\n**{coverage}** targets with a wheel.\n\n"
            f"**{lost} lost**   ·   **{gain} added**   ·   {after - gain} kept\n\n")
    summary = [title, f"Wheel coverage {coverage}. {impact}."]
    for code, family, version in TARGETS:
        items = table[code]
        start, end, less, more = count(items)
        system = f"{family} · {version}"
        missing = [f"3.{m}" for m, a, b in items if a[0] and not b[0]]
        added = [f"3.{m}" for m, a, b in items if not a[0] and b[0]]
        if missing:
            changed.append(f"- {system} lost {', '.join(missing)}")
        summary.append(f"{system}  {start} to {end}   lost {', '.join(missing) or 'none'}"
                       f"   added {', '.join(added) or 'none'}")
        detail = (f"### {system}\n\n{name}   {old} → {new}\n\n"
                  + "\n".join(f"- **3.{m}**   {state(a, b)}" for m, a, b in items)
                  + "\n\nEnter for the filenames and exclusion reasons.")
        rows.append(kit.row(system, f"{start} → {end} wheels    ·    {less} lost   /   {more} added",
                    icon="AlertCircle" if less else "CheckCircle2" if end == len(MINORS) else "CircleSlash",
                    tile=kit.tile(version if code not in ("mac", "intel") else family, end,
                                  unit="/ 6", max=6, note=f"{less} lost  /  {more} new"),
                    body=detail, nav={"view": "detail", "arg": key + "_" + code}, copy=False))
    if changed:
        body += "#### Previously covered targets\n\n" + "\n".join(changed)
    else:
        body += "No previously covered targets lost a wheel."
    body += "\n\n" + scope()
    summary.append(scope())
    rows.insert(0, kit.row(title, f"{impact}   ·   {coverage}",
                           icon="Layers", body=body, copy="\n".join(summary)))
    return rows


def run(args, get=fetch, fixture=False):
    if not HAS_TAGS:
        return [kit.row("Install packaging 25.0", "Use the Python environment selected by Boltex.",
                        body="Install the packaging library for the Python 3 interpreter, then try again.")]
    view, p1, p2, p3 = (list(args) + ["-"] * 4)[:4]
    if view in ("-", "home", ""):
        return intro()
    if view not in ("plan", "detail"):
        raise Problem("Try =wheels plan numpy 1.26.4 2.3.3")
    focus = ""
    if p2 == "-" and p3 == "-" and "_" in p1:
        parts = p1.split("_")
        if view == "detail":
            focus = parts.pop()
        if len(parts) != 3 or view == "detail" and focus not in {t[0] for t in TARGETS}:
            raise Problem("Use a comparison or a platform listed in the app.")
        p1, p2, p3 = parts
    elif view == "detail":
        raise Problem("Select a platform on the comparison page.")
    key = request_key(p1, p2, p3)
    table = compare(key, demo if fixture else get)
    rows = results(view, key, table, focus)
    if fixture:
        rows.insert(0, kit.row("Sample data", "Offline kit test only", body="Synthetic wheel metadata."))
    return rows


HOST, PORT = "127.0.0.1", 18647


def read_query(raw):
    from urllib.parse import parse_qsl, urlsplit

    if len(raw) > 512 or not raw.startswith("/v1/wheels?"):
        raise ValueError()
    uri = urlsplit(raw)
    if uri.path != "/v1/wheels" or uri.fragment:
        raise ValueError()
    pairs = parse_qsl(uri.query, keep_blank_values=True, strict_parsing=True,
                      encoding="utf-8", errors="strict", max_num_fields=4)
    values = dict(pairs)
    keys = ["view", "pkg", "old", "new"]
    if set(values) != set(keys) or any(
            len(v) > 64 or not v.isascii() or not v.isprintable() for v in values.values()):
        raise ValueError()
    return [values[k] or "-" for k in keys]


class Releases:
    """A small memory-only cache for drilling into a recent comparison."""
    def __init__(self, read, clock):
        self.read = read
        self.clock = clock
        self.history = []
        self.recent = {}

    def __call__(self, name, version):
        now = self.clock()
        self.history = [stamp for stamp in self.history if now - stamp < 60]
        self.recent = {k: v for k, v in self.recent.items() if now - v[0] < 45}
        k = (name, version)
        if k in self.recent:
            return self.recent[k][1]
        if len(self.history) >= 20:
            raise Problem("Twenty release lookups in one minute. Please wait a minute.")
        self.history.append(now)
        payload = self.read(name, version)
        parse_release(payload, name, version)
        if len(self.recent) >= 8:
            self.recent.pop(next(iter(self.recent)))
        self.recent[k] = (now, payload)
        return payload


def display(args, get=fetch, fixture=False):
    try:
        return run(args, get=get, fixture=fixture)
    except Problem as problem:
        return [kit.row("Check the comparison", str(problem), icon="AlertCircle",
                        body=str(problem) + "\n\nExample\n\n`=wheels plan numpy 1.26.4 2.3.3`")]
    except Exception:
        return [kit.error_row("The comparison failed. No result was inferred.")]


def create_server(port=PORT, get=fetch):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from time import monotonic

    releases = Releases(get, monotonic)

    class Handler(BaseHTTPRequestHandler):
        timeout = 4

        def log_message(self, *args):
            pass   # No access logs or query history on disk.

        def do_GET(self):
            if (self.headers.get_all("Host") != [f"{HOST}:{self.server.server_port}"]
                    or self.headers.get_all("X-Wheel-Check") != ["boltex-v1"]
                    or any(k in self.headers for k in ("Origin", "Referer", "Sec-Fetch-Site"))):
                return self.send_error(403)
            try:
                args = read_query(self.path)
            except ValueError:
                return self.send_error(400)
            rows = display(args, releases)
            body = json.dumps({"rows": rows}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

    return HTTPServer((HOST, port), Handler)


def serve():
    if not HAS_TAGS:
        raise SystemExit("Install packaging==25.0 in this interpreter before starting.")
    with create_server() as server:
        print(f"Wheel Check ready on {HOST}:{PORT}. Press Ctrl+C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    if sys.argv[1:] == ["--serve"]:
        serve()
    else:
        kit.emit(display(sys.argv[1:5], fixture=os.environ.get("BOLT_APP_FIXTURE") == "1"))
