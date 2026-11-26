"""Tests of the payload generator and of both scripts against a fake Management API.

Run from the repository root:  python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import functional_check  # noqa: E402
import load_background  # noqa: E402
from bench import payloads  # noqa: E402
from fake_edc import make_server  # noqa: E402


class PayloadTests(unittest.TestCase):
    def test_exact_sizes_from_1k(self):
        for level in ("1K", "S2", "4K", "S4"):
            target = payloads.SIZE_LEVELS[level]
            bodies = (
                payloads.asset("a-1", target),
                payloads.policy_definition("p-1", target),
                payloads.contract_definition("c-1", target, "p", "p", None),
                payloads.transfer_request(target, "agr", "prov", "http://x/2025-1",
                                          "dataspace-protocol-http:2025-1", "HttpData-PULL"),
            )
            for body in bodies:
                self.assertEqual(payloads.size(body), target, (level, body.get("@type")))

    def test_s1_reports_minimum_when_target_is_too_small(self):
        body = payloads.contract_definition("c-1", payloads.SIZE_LEVELS["S1"], "p", "p", None)
        self.assertGreaterEqual(payloads.size(body), payloads.SIZE_LEVELS["S1"])

    def test_deterministic(self):
        self.assertEqual(payloads.compact(payloads.asset("a-1", 4096)),
                         payloads.compact(payloads.asset("a-1", 4096)))

    def test_special_characters_present(self):
        text = payloads.asset("a-1", 2048)["properties"]["description"]
        for fragment in ('"', "\n", "é"):
            self.assertIn(fragment, text)
        plain = payloads.asset("a-1", 2048, special=False)
        self.assertEqual(payloads.size(plain), 2048)
        self.assertNotIn('"', plain["properties"]["description"])

    def test_growth_units(self):
        big = payloads.asset("a-1", payloads.SIZE_LEVELS["S4"])
        self.assertIn("dataDictionary", big["properties"])
        self.assertNotIn("dataDictionary", payloads.asset("a-1", 2048)["properties"])
        cd = payloads.contract_definition("c-1", 4096, "p", "p", None)
        self.assertGreater(len(cd["assetsSelector"]), 1)
        pd = payloads.policy_definition("p-1", 4096)
        self.assertGreater(len(pd["policy"]["permission"]), 1)


class ScriptTests(unittest.TestCase):
    def setUp(self):
        self.server, self.stores = make_server()
        self.url = f"http://127.0.0.1:{self.server.server_port}/management"
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_load_catalogue_entities_and_resume(self):
        for entity, kind in (("asset", "assets"), ("policy", "policydefinitions"),
                             ("contract-definition", "contractdefinitions")):
            rc = load_background.main(["--entity", entity, "--count", "25", "--size", "S2",
                                       "--mgmt", self.url, "--out", self.tmp.name, "--verify"])
            self.assertEqual(rc, 0)
            self.assertEqual(len(self.stores[kind]), 25)
        # Running again only finds what is there (409) and fails nothing.
        rc = load_background.main(["--entity", "asset", "--count", "25", "--mgmt", self.url,
                                   "--out", self.tmp.name])
        self.assertEqual(rc, 0)
        manifests = sorted(Path(self.tmp.name).glob("*_asset_*.json"))
        last = json.loads(manifests[-1].read_text())
        self.assertEqual(last["outcomes"], {"already_present": 25})

    def test_functional_check_passes_on_a_correct_store(self):
        rc = functional_check.main(["--label", "fake", "--mgmt", self.url, "--out", self.tmp.name])
        self.assertEqual(rc, 0)
        report = json.loads(next(Path(self.tmp.name).glob("*.json")).read_text())
        self.assertEqual(report["failed"], 0)
        self.assertGreater(report["passed"], 20)

    def test_functional_check_flags_fn1_and_fn2(self):
        self.server.shutdown()
        self.server.server_close()
        self.server, self.stores = make_server(broken=True)
        url = f"http://127.0.0.1:{self.server.server_port}/management"
        rc = functional_check.main(["--label", "broken", "--mgmt", url, "--out", self.tmp.name])
        self.assertEqual(rc, 1)
        report = json.loads(next(Path(self.tmp.name).glob("*.json")).read_text())
        failed = {r["id"] for r in report["checks"] if r["status"] == "fail"}
        self.assertTrue({"AS-3", "AS-6", "AS-7"} <= failed, failed)


if __name__ == "__main__":
    unittest.main()
