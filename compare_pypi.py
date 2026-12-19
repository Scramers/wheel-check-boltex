"""Optional check against pip for eight public releases. Uses the network."""
from pip._internal.models.wheel import Wheel
from pip._internal.utils.compatibility_tags import get_supported
from pip._vendor.packaging.specifiers import SpecifierSet
from test_wheel_check import wc


def load():
    datasets = {}
    for name, old, new in (
        ("numpy", "1.26.4", "2.3.3"), ("pandas", "2.2.3", "3.0.0"),
        ("pillow", "10.2.0", "12.0.0"), ("requests", "2.32.3", "2.32.5"),
    ):
        for version in (old, new):
            datasets[(name, version)] = wc.fetch(name, version)
        matrix = wc.compare(wc.request_key(name, old, new), lambda p, v: datasets[(p, v)])
        print(name, old, new, wc.count([cell for row in matrix.values() for cell in row]))
    return datasets


def check():
    n = 0
    for (name, version), data in load().items():
        own = wc.parse_release(data, name, version)
        files = [(Wheel(f['filename']), SpecifierSet(f['requires_python'] or '')) for f in data['urls']
                 if f['packagetype'] == 'bdist_wheel' and not f['yanked']]
        for code, _, _ in wc.TARGETS:
            for minor in wc.MINORS:
                pyver = f'3{minor}'
                allowed = get_supported(version=pyver, platforms=wc.platforms(code), impl='cp', abis=['cp'+pyver])
                candidates = {w.filename for w, s in files if s.contains(f'3.{minor}.0') and w.supported(allowed)}
                ok, choice = wc.match(own, code, minor)
                if ok != bool(candidates) or (ok and choice not in candidates):
                    raise AssertionError((name, version, code, minor, choice, sorted(candidates)[:2]))
                n += 1
    print(n, "matches with pip (same target platform lists). Only release metadata was requested.")

if __name__ == '__main__':
    check()
