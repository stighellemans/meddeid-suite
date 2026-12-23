"""Regression tests for the two independent Space revision checks."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

# Import the local verifier even if another installed package owns "scripts".
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import verify_release  # noqa: E402


class HostedDemoChecks(unittest.TestCase):
    def setUp(self):
        self.release = {"repository": "example/demo", "revision": "a" * 40}
        self.live = {"repository": "example/demo", "revision": "b" * 40}
        self.api = "https://huggingface.co/api/spaces/example/demo"
        self.snapshot = self.api + "/revision/" + self.release["revision"]
        self.responses = {
            self.api: {"id": "example/demo", "sha": self.live["revision"], "private": False},
            self.snapshot: {"id": "example/demo", "sha": self.release["revision"], "private": False},
        }

    def verify(self):
        with patch.object(
            verify_release, "read_json", side_effect=self.responses.__getitem__
        ) as read:
            verify_release.verify_hosted_demo(self.release, self.live)
            self.assertEqual(read.call_count, 2)

    def test_release_can_be_older_than_live_deployment(self):
        self.verify()

    def test_wrong_commit_private_space_or_wrong_repository_fails_on_either_endpoint(self):
        for endpoint in self.responses:
            for field, value in (("sha", "c" * 40), ("private", True), ("id", "example/other")):
                with self.subTest(endpoint=endpoint, field=field):
                    with patch.dict(self.responses[endpoint], {field: value}):
                        with self.assertRaises(RuntimeError):
                            self.verify()

    def test_neither_pin_can_be_a_branch(self):
        for record in (self.release, self.live):
            with patch.dict(record, {"revision": "main"}):
                with self.assertRaisesRegex(RuntimeError, "invalid .* demo revision"):
                    self.verify()

    def test_deployment_cannot_point_to_another_space(self):
        self.live["repository"] = "example/another"
        with self.assertRaisesRegex(RuntimeError, "repository differs"):
            self.verify()
