#!/usr/bin/env python3
"""Check a complete MedDeID model directory before publishing it."""

from __future__ import annotations

import argparse
import hashlib
import re
from collections.abc import Callable
from pathlib import Path

MANIFEST = "CHECKSUMS.sha256"
REQUIRED = {"README.md", "bundle.json", "model.safetensors"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_manifest(
    source: str, manifest: bytes, files: set[str], digest: Callable[[str], str]
) -> dict[str, str]:
    """Check coverage against an independent inventory before reading any payload."""
    expected = {}
    for number, line in enumerate(manifest.decode("utf-8").splitlines(), 1):
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match:
            raise RuntimeError(f"{source}: malformed {MANIFEST} line {number}")
        checksum, name = match.groups()
        if (
            "\\" in name
            or ":" in name
            or any(part in {"", ".", ".."} for part in name.split("/"))
        ):
            raise RuntimeError(f"{source}: invalid path in {MANIFEST}: {name!r}")
        if name in expected:
            raise RuntimeError(f"{source}: duplicate {MANIFEST} entry: {name}")
        expected[name] = checksum

    payload = files - {MANIFEST, ".gitattributes"}
    if missing := REQUIRED - payload:
        raise RuntimeError(f"{source}: missing model files: {sorted(missing)}")
    if expected.keys() != payload:
        raise RuntimeError(
            f"{source}: {MANIFEST} missing entries {sorted(payload - expected.keys())}, "
            f"unexpected entries {sorted(expected.keys() - payload)}"
        )
    for name in sorted(payload):
        actual = digest(name)
        if actual != expected[name]:
            raise RuntimeError(
                f"{source}: {name} SHA-256 mismatch: {MANIFEST} lists "
                f"{expected[name]}, found {actual}"
            )
    return expected


def verify_model_directory(root: Path) -> dict[str, str]:
    files = set()
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.is_file() and not name.startswith((".git/", ".cache/huggingface/")):
            files.add(name)
    return verify_manifest(
        str(root),
        (root / MANIFEST).read_bytes(),
        files,
        lambda name: sha256_file(root / name),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    checksums = verify_model_directory(args.directory)
    print(f"{args.directory}: verified {len(checksums)} model files")
