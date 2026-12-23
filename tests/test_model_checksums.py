"""Model manifests must cover one complete, consistent publication."""

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import verify_release
from model_checksums import MANIFEST, verify_model_directory

PAYLOAD = {
    "bundle.json": b'{"version": 1}\n',
    "README.md": b"model card\n",
    "model.safetensors": b"weights",
    "provenance/metrics.json": b"{}\n",
}
HASHES = {name: hashlib.sha256(data).hexdigest() for name, data in PAYLOAD.items()}
LINES = [f"{value}  {name}\n" for name, value in HASHES.items()]


class DirectoryChecks(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name, data in PAYLOAD.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.manifest = self.root / MANIFEST
        self.manifest.write_text("".join(LINES), encoding="utf-8")

    def test_complete_snapshot_excludes_hub_metadata(self):
        (self.root / ".gitattributes").touch()
        for name in (".git/HEAD", ".cache/huggingface/download/README.md.metadata"):
            path = self.root / name
            path.parent.mkdir(parents=True)
            path.touch()
        self.assertEqual(verify_model_directory(self.root), HASHES)

    def test_changed_bundle_card_or_nested_file_names_the_offending_file(self):
        for name, data in PAYLOAD.items():
            with self.subTest(name=name):
                (self.root / name).write_bytes(data + b"\n")
                with self.assertRaisesRegex(RuntimeError, f"{name} SHA-256 mismatch"):
                    verify_model_directory(self.root)
                (self.root / name).write_bytes(data)

    def test_malformed_duplicate_unsafe_and_incomplete_manifests_fail(self):
        for lines, reason in [
            (["bad line\n"], "malformed"),
            (LINES + LINES[:1], "duplicate"),
            (LINES + ["a" * 64 + "  ../outside\n"], "invalid path"),
            (LINES + ["a" * 64 + "  deleted.txt\n"], "deleted.txt"),
            (LINES[:-1], "provenance/metrics.json"),
        ]:
            with self.subTest(reason=reason):
                self.manifest.write_text("".join(lines), encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, reason):
                    verify_model_directory(self.root)

    def test_required_bundle_cannot_disappear_from_both_directory_and_manifest(self):
        (self.root / "bundle.json").unlink()
        self.manifest.write_text("".join(LINES[1:]), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "missing model files.*bundle.json"):
            verify_model_directory(self.root)


class HubChecks(unittest.TestCase):
    def setUp(self):
        self.repo = "example/model"
        self.sha = "a" * 40
        self.files = {name: {"rfilename": name} for name in [MANIFEST, *PAYLOAD]}
        self.files["model.safetensors"]["lfs"] = {"sha256": HASHES["model.safetensors"]}
        self.api = {
            "id": self.repo,
            "sha": self.sha,
            "private": False,
            "siblings": list(self.files.values()),
        }
        self.lock = {
            "repository": self.repo,
            "revision": self.sha,
            "weights_artifact": "model.safetensors",
            "bundle_artifact": "bundle.json",
            "weights_sha256": HASHES["model.safetensors"],
            "bundle_sha256": HASHES["bundle.json"],
        }
        base = f"https://huggingface.co/{self.repo}/resolve/{self.sha}/"
        urls = {
            f"{base}{name}?download=true": digest
            for name, digest in HASHES.items()
            if name != "model.safetensors"
        }
        manifest = {f"{base}{MANIFEST}?download=true": "".join(LINES).encode()}
        self.metadata = self.enterContext(
            patch.object(verify_release, "read_json", return_value=self.api)
        )
        self.enterContext(
            patch.object(verify_release, "read_bytes", side_effect=manifest.__getitem__)
        )
        self.enterContext(
            patch.object(verify_release, "remote_sha256", side_effect=urls.__getitem__)
        )

    def test_live_downloads_use_resolved_commit_and_lfs_content_hash(self):
        self.assertEqual(verify_release.verify_model_snapshot(self.repo), HASHES)
        self.metadata.assert_called_once_with(
            f"https://huggingface.co/api/models/{self.repo}?blobs=true"
        )
        self.files["model.safetensors"]["lfs"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(RuntimeError, "model.safetensors SHA-256 mismatch"):
            verify_release.verify_model_snapshot(self.repo)

    def test_locked_snapshot_must_still_match_independent_pins(self):
        verify_release.verify_locked_model(self.lock)
        self.metadata.assert_called_once_with(
            f"https://huggingface.co/api/models/{self.repo}/revision/{self.sha}?blobs=true"
        )
        for field in ("weights_sha256", "bundle_sha256"):
            with (
                self.subTest(field=field),
                self.assertRaisesRegex(RuntimeError, "suite lock"),
            ):
                verify_release.verify_locked_model({**self.lock, field: "0" * 64})

    def test_lock_rejects_moving_or_wrong_revision(self):
        for revision in ("main", None, "b" * 40):
            with (
                self.subTest(revision=revision),
                self.assertRaisesRegex(RuntimeError, "revision"),
            ):
                verify_release.verify_locked_model({**self.lock, "revision": revision})
