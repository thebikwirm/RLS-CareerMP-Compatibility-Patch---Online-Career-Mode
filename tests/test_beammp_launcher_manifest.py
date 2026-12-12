"""Regression checks for the generated launcher dependency manifest."""
import json
import tempfile
import unittest
from pathlib import Path

from scripts.build_beammp_launcher import VCPKG_BASELINE, ensure_vcpkg_baseline


class LauncherManifest(unittest.TestCase):
    def test_add_baseline_and_preserve_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "vcpkg.json"
            original = {"dependencies": ["curl", "openssl", "zlib", "cpp-httplib", "nlohmann-json"]}
            manifest.write_text(json.dumps(original), encoding="utf-8")
            ensure_vcpkg_baseline(root)
            actual = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(actual, {**original, "builtin-baseline": VCPKG_BASELINE})
            before = manifest.read_bytes()
            ensure_vcpkg_baseline(root)
            self.assertEqual(manifest.read_bytes(), before)

    def test_respect_existing_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "vcpkg.json"
            manifest.write_text(json.dumps({"dependencies": ["curl"], "builtin-baseline": "a" * 40}), encoding="utf-8")
            before = manifest.read_bytes()
            ensure_vcpkg_baseline(root)
            self.assertEqual(manifest.read_bytes(), before)

    def test_respect_existing_registry_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "vcpkg.json"
            manifest.write_text(json.dumps({"dependencies": ["curl"]}), encoding="utf-8")
            (root / "vcpkg-configuration.json").write_text(json.dumps({"default-registry": {"kind": "builtin", "baseline": "a" * 40}}), encoding="utf-8")
            before = manifest.read_bytes()
            ensure_vcpkg_baseline(root)
            self.assertEqual(manifest.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
