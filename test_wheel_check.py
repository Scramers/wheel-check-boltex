"""Offline behavior checks. Run with python -B -m unittest -v test_wheel_check."""
from pathlib import Path
import importlib.util
import json
import sys
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parent
APP = ROOT / "wheels"
spec = importlib.util.spec_from_file_location("wheel_check", APP / "scripts/wheels__scan.py")
wc = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = wc
spec.loader.exec_module(wc)


def release(*tags, req=None, version="1.2.3", yanked=False):
    return {
        "info": {"name": "sample-project", "version": version},
        "urls": [{"filename": f"sample_project-{version}-{tag}.whl",
                  "packagetype": "bdist_wheel", "requires_python": req,
                  "yanked": yanked} for tag in tags],
    }


def unpack(data):
    return wc.parse_release(data, "sample-project", "1.2.3")


class Controls(unittest.TestCase):
    def test_home_never_fetches(self):
        get = MagicMock(side_effect=AssertionError)
        rows = wc.run(["home"], get)
        self.assertEqual(len(rows), 3)
        self.assertFalse(wc.kit.validate_rows(rows))
        get.assert_not_called()

    def test_bad_inputs_do_not_leave_machine(self):
        get = MagicMock(side_effect=AssertionError)
        for args in [
            ["plan", "../escape", "1.0", "1.1"], ["plan", "https://host", "1.0", "2.0"],
            ["plan", "x", "1.0", "1.0.0"], ["plan", "test", "a", "1.1"],
            ["plan", "test", "1.1", "2.0?token=hidden"], ["detail", "x_1.0_2.0_und"],
            ["plan", "sample", "1.0", "1.1\n"], ["invalid", "x_1.0_2.0"],
        ]:
            with self.subTest(args=args), self.assertRaises(wc.Problem):
                wc.run(args, get)
        get.assert_not_called()

    def test_name_normalized_and_names_are_never_paths(self):
        self.assertEqual(wc.request_key("Sample_..project", "1.0", "1.1"),
                         "sample-project_1.0_1.1")

    def test_details_are_named_and_go_back(self):
        rows = wc.run(["plan", "sample", "1.0", "2.0"], wc.demo)
        self.assertEqual(len(rows), 8)
        self.assertIn("25 lost", rows[0]["subtitle"])
        self.assertIn("2 added", rows[0]["subtitle"])
        for row in rows[1:]:
            with self.subTest(target=row["title"]):
                args = row["nav"]
                detail = wc.run([args["view"], args["arg"]], wc.demo)
                self.assertFalse(wc.kit.validate_rows(detail))
                self.assertEqual(len(detail), 7)
                self.assertEqual(detail[0]["nav"], {"back": True})
                self.assertIn("Python 3.14", detail[-1]["title"])

    def test_fixture_explicit(self):
        real_path = wc.run(["plan", "sample_1.0_2.0"], wc.demo)
        fixture_path = wc.run(["plan", "sample_1.0_2.0"], fixture=True)
        self.assertEqual("Sample data", fixture_path[0]["title"])
        self.assertEqual(real_path, fixture_path[1:])

    def test_installation_tip(self):
        with patch.object(wc, "HAS_TAGS", False):
            self.assertIn("packaging", wc.run(["home"])[0]["title"])


class Wheels(unittest.TestCase):
    def test_source_only(self):
        data = release()
        data["urls"].append({"packagetype": "sdist", "filename": "sample_project-1.2.3.tar.gz"})
        self.assertEqual(wc.match(unpack(data), "old", 10), (False, "No wheels published"))

    def test_yanked_never_wins(self):
        items = unpack(release("cp311-cp311-win_amd64", yanked=True))
        self.assertEqual(wc.match(items, "win", 11), (False, "Only yanked candidates"))
        items.extend(unpack(release("py3-none-any")))
        self.assertIn("py3-none-any", wc.match(items, "win", 11)[1])

    def test_requires_python_and_patch(self):
        items = unpack(release("py3-none-any", req=">=3.10.1"))
        self.assertEqual(wc.match(items, "old", 10), (False, "Requires Python >=3.10.1"))
        self.assertTrue(wc.match(items, "mac", 11)[0])

    def test_abi3_and_standard_cpython(self):
        items = unpack(release("cp311-abi3-win_amd64"))
        self.assertEqual([wc.match(items, "win", m)[0] for m in wc.MINORS],
                         [False, False, True, True, True, True])
        free = unpack(release("cp314-cp314t-win_amd64"))
        self.assertFalse(wc.match(free, "win", 14)[0])

    def test_x86_platform_floors_and_arch(self):
        items = unpack(release("cp312-cp312-manylinux_2_28_x86_64"))
        covered = [t for t, _, _ in wc.TARGETS if wc.match(items, t, 12)[0]]
        self.assertEqual(covered, ["new"])
        self.assertFalse(wc.match(items, "new", 13)[0])

    def test_manylinux_compressed_and_legacy(self):
        for platform in ["manylinux2014_x86_64", "manylinux_2_17_x86_64.manylinux2014_x86_64"]:
            with self.subTest(platform=platform):
                items = unpack(release("cp310-cp310-" + platform))
                self.assertEqual([p for p, _, _ in wc.TARGETS if wc.match(items, p, 10)[0]],
                                 ["old", "new"])

    def test_alpine_only(self):
        items = unpack(release("cp39-abi3-musllinux_1_1_x86_64"))
        self.assertEqual([p for p, _, _ in wc.TARGETS if wc.match(items, p, 11)[0]], ["alpine"])

    def test_mac_universal2(self):
        items = unpack(release("py3-none-macosx_11_0_universal2"))
        self.assertEqual([p for p, _, _ in wc.TARGETS if wc.match(items, p, 12)[0]], ["mac", "intel"])

    def test_prefer_specific_to_generic(self):
        items = unpack(release("py3-none-any", "cp311-abi3-win_amd64", "cp311-cp311-win_amd64"))
        self.assertIn("-cp311-cp311-", wc.match(items, "win", 11)[1])
        self.assertIn("-cp311-abi3-", wc.match(items, "win", 12)[1])
        self.assertIn("-py3-none-any", wc.match(items, "mac", 12)[1])

    def test_counts_not_net_change(self):
        yes, no = (True, ""), (False, "")
        self.assertEqual(wc.count([(11, yes, no), (12, no, yes),
                                   (13, yes, yes), (14, no, no)]), (2, 2, 1, 1))


class Validation(unittest.TestCase):
    def test_bad_metadata_stops_comparison(self):
        for key, value in [("filename", "other-1.2.3-py3-none-any.whl"),
                           ("filename", "sample_project-2.5-py3-none-any.whl"),
                           ("filename", "bad/file.whl"), ("requires_python", "no"),
                           ("requires_python", "x" * 201)]:
            data = release("py3-none-any")
            data["urls"][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(wc.Problem):
                unpack(data)

    def test_failed_second_response_is_never_shown_as_missing(self):
        get = MagicMock(side_effect=[release("py3-none-any"), wc.Problem("offline")])
        with self.assertRaisesRegex(wc.Problem, "offline"):
            wc.run(["plan", "sample-project", "1.2.3", "1.2.4"], get)
        self.assertEqual(get.call_count, 2)

    def test_limits_before_using_response(self):
        for value in [b"{}", b"1" * (wc.LIMIT+1), b"not-json"]:
            with self.subTest(size=len(value)), patch.object(wc.urllib.request, "build_opener") as op:
                resp = op.return_value.open.return_value.__enter__.return_value
                resp.status = 200
                resp.headers.get_content_type.return_value = "application/json"
                resp.read.return_value = value
                if value == b"{}":
                    self.assertEqual(wc.fetch("sample-project", "1.2.3"), {})
                else:
                    with self.assertRaises(wc.Problem):
                        wc.fetch("sample-project", "1.2.3")
                resp.read.assert_called_once_with(wc.LIMIT + 1)
                req = op.return_value.open.call_args.args[0]
                self.assertEqual(req.full_url, "https://pypi.org/pypi/sample-project/1.2.3/json")
                self.assertEqual(req.get_method(), "GET")

    def test_error_messages_are_specific_and_private(self):
        for code, text in [(404, "did not find"), (429, "rate limit"), (500, "did not serve")]:
            with self.subTest(code=code), patch.object(wc.urllib.request, "build_opener") as op:
                op.return_value.open.side_effect = HTTPError(
                    "https://example.invalid", code, "do not reflect me", {}, None)
                with self.assertRaises(wc.Problem) as err:
                    wc.fetch("sample-project", "1.2.3")
                self.assertIn(text, str(err.exception))
                self.assertNotIn("reflect", str(err.exception))

    def test_checker_and_listing_target_same_bridge(self):
        app = json.loads((APP / "bolt-app.json").read_text(encoding="utf8"))
        checker = json.loads((APP / "check.json").read_text(encoding="utf8"))
        self.assertEqual(app["id"], app["tests"][0]["target"])
        self.assertEqual((APP / checker["script"]).resolve(), Path(wc.__file__).resolve())
        self.assertEqual([p.name for p in (APP / "utilities").glob("*.yaml")], [app["id"] + ".yaml"])
        expectations = [case["expect"] for case in checker["cases"]]
        self.assertTrue(all(e.get("text_present") for e in expectations))


class LocalService(unittest.TestCase):
    def setUp(self):
        from threading import Thread
        self.get = MagicMock(side_effect=wc.demo)
        self.server = wc.create_server(port=0, get=self.get)
        self.thread = Thread(target=self.server.serve_forever,
                             kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(1)

    def make_request(self, query="view=home&pkg=-&old=-&new=-", headers=None, method="GET"):
        from http.client import HTTPConnection
        conn = HTTPConnection(wc.HOST, self.server.server_port, timeout=3)
        try:
            if headers is None:
                headers = {"X-Wheel-Check": "boltex-v1"}
            conn.request(method, "/v1/wheels?" + query, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            if response.status != 200:
                return response.status, []
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            return 200, json.loads(raw)["rows"]
        finally:
            conn.close()

    def test_home_and_binding(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        status, rows = self.make_request()
        self.assertEqual((status, len(rows)), (200, 3))
        self.get.assert_not_called()

    def test_navigation_is_wired_to_real_comparison_logic(self):
        status, rows = self.make_request("view=plan&pkg=sample&old=1.0&new=2.0")
        self.assertEqual((status, len(rows)), (200, 8))
        self.assertIn("25 lost", rows[0]["subtitle"])
        for row in rows[1:]:
            token = row["nav"]["arg"]
            status, details = self.make_request(f"view=detail&pkg={token}&old=-&new=-")
            self.assertEqual((status, len(details)), (200, 7))
            self.assertIn("All platforms", details[0]["title"])
        self.assertEqual(self.get.call_count, 2)

    def test_request_scope(self):
        good = {"X-Wheel-Check": "boltex-v1"}
        for headers in [{}, dict(good, Host="example.invalid"),
                        dict(good, Origin="https://example.invalid"),
                        dict(good, Referer="http://localhost/"), dict(good, **{"Sec-Fetch-Site":"cross-site"})]:
            with self.subTest(headers=headers):
                self.assertEqual(self.make_request(headers=headers)[0], 403)
        self.assertEqual(self.make_request(method="POST")[0], 501)
        self.get.assert_not_called()

    def test_no_requests_for_bad_input(self):
        for q in ["view=plan&view=home&old=-&new=-", "view=home", "a" * 1024,
                  "view=plan&pkg=a%0Ab&old=1.0&new=2.0", "view=bad%ff&pkg=x&old=-&new=-"]:
            with self.subTest(query=q[:60]):
                self.assertEqual(self.make_request(q)[0], 400)
        status, rows = self.make_request("view=plan&pkg=xx%2Fyy&old=1.0&new=2.0")
        self.assertEqual((status, rows[0]["title"]), (200, "Check the comparison"))
        self.get.assert_not_called()

    def test_unavailable_release_yields_only_one_message(self):
        self.get.side_effect = wc.Problem("PyPI unavailable")
        status, rows = self.make_request("view=plan&pkg=sample&old=1.0&new=2.0")
        self.assertEqual((status, len(rows)), (200, 1))
        self.assertIn("PyPI unavailable", rows[0]["subtitle"])
        self.get.side_effect = wc.demo
        self.assertEqual(len(self.make_request("view=plan&pkg=sample&old=1.0&new=2.0")[1]), 8)


class Freshness(unittest.TestCase):
    def test_expire_from_first_access(self):
        clock = MagicMock(return_value=0)
        read = MagicMock(side_effect=wc.demo)
        cache = wc.Releases(read, clock)
        cache("sample", "1.0")
        clock.return_value = 44
        cache("sample", "1.0")
        self.assertEqual(read.call_count, 1)
        clock.return_value = 45
        cache("sample", "1.0")
        self.assertEqual(read.call_count, 2)

    def test_bound_cache_and_refresh_budget(self):
        clock = MagicMock(return_value=0)
        read = MagicMock(side_effect=wc.demo)
        cache = wc.Releases(read, clock)
        for i in range(20):
            cache("sample", f"1.{i}")
        self.assertEqual(len(cache.recent), 8)
        with self.assertRaises(wc.Problem):
            cache("sample", "1.0")
        self.assertEqual(read.call_count, 20)
        clock.return_value = 61
        cache("sample", "1.0")
        self.assertEqual(len(cache.recent), 1)
        self.assertEqual(read.call_count, 21)


if __name__ == "__main__":
    unittest.main()
