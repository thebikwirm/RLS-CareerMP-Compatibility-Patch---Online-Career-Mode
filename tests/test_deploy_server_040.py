"""Regression tests for safe 0.40 server deployment (no BeamNG needed)."""
from __future__ import annotations

import json
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "deploy_server_040.py"
sys.path.insert(0, str(ROOT / "scripts"))
from deploy_server_040 import RLS_NAME, prepare_rls
from rls_280_careermp_phone import PHONE_FILES, patch_careermp_phone

REQUIRED = {
    "lua/ge/extensions/overhaul/ui/routes.lua": "CareerMP040 coalesced UI route refresh",
    "lua/ge/extensions/overhaul/events/fre/host.lua": "CareerMP040 FRE lifetime guard",
    "lua/ge/extensions/overhaul/world/levelProxy.lua": "function M.careerMP040MapReady(",
    "lua/ge/extensions/overhaul/career/saveSystem.lua": "function M.careerMP040Save(",
}


def make_zip(path: Path, entries: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for key, value in entries.items():
            z.writestr(key, value)


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.server = root / "server"
        self.build = root / "build"
        for base in (self.server, self.build):
            (base / "Resources" / "Client").mkdir(parents=True)
            (base / "Resources" / "Server" / "CareerMP").mkdir(parents=True)
        self.old_lua = self.server / "Resources" / "Server" / "CareerMP" / "careerMP.lua"
        self.new_lua = self.build / "Resources" / "Server" / "CareerMP" / "careerMP.lua"
        self.old_lua.write_text("old-server")
        self.new_lua.write_text("careerModeHello careerModeReady")
        self.client = self.server / "Resources" / "Client" / "CareerMP.zip"
        make_zip(self.client, {"old.txt": "old"})
        make_zip(self.build / "Resources" / "Client" / "CareerMP.zip", {"new.txt": "new"})
        self.config = self.server / "Resources" / "Server" / "CareerMP" / "config.json"
        self.config.write_text('{"keep":true}')
        directory = self.build / "Resources/Server/CareerMP/config/mapServers.json"
        directory.parent.mkdir(parents=True)
        directory.write_text('{"version":1,"enabled":false}')

    def run_deploy(self, *extra):
        return subprocess.run([sys.executable, str(SCRIPT), "--server-root", str(self.server),
                               "--build-root", str(self.build), *extra],
                              capture_output=True, text=True)

    def test_dry_run_does_not_modify_server(self):
        result = self.run_deploy("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.old_lua.read_text(), "old-server")
        self.assertFalse((self.build / "deployment-backups").exists())

    def test_deploy_preserves_config_and_records_backups(self):
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("careerModeHello", self.old_lua.read_text())
        self.assertEqual(self.config.read_text(), '{"keep":true}')
        runs = list((self.build / "deployment-backups").iterdir())
        self.assertEqual(len(runs), 1)
        self.assertEqual(json.loads((runs[0] / "manifest.json").read_text())["status"], "installed")
        self.assertEqual((runs[0] / "Resources" / "Server" / "CareerMP" / "careerMP.lua").read_text(), "old-server")

    def test_missing_full_rls_fails_before_any_install(self):
        (self.build / "RLS-OVERLAY-ONLY").mkdir()
        (self.build / "RLS-OVERLAY-ONLY" / "patched.lua").write_text("new")
        result = self.run_deploy("--patch-rls")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.old_lua.read_text(), "old-server")

    def prepare_fixture(self, additions=None, *, originals=None, slim=False):
        full = self.server / "Resources/Client" / RLS_NAME
        entries = {} if slim else {f"other/file-{i}.txt": f"value{i}" for i in range(40)}
        original = {name: "old" for name in REQUIRED}
        original["patched.lua"] = "old"
        entries.update(original)
        make_zip(full, entries)
        changes = {name: data.encode() for name, data in REQUIRED.items()}
        changes["patched.lua"] = b"new"
        changes.update(additions or {})
        if originals:
            original.update(originals)
        overlay = self.build / "RLS-OVERLAY-ONLY"
        for name, data in changes.items():
            path = overlay / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        manifest = {"rls_archive": RLS_NAME, "files": {
            name: {
                "original_sha256": hashlib.sha256(original[name].encode()).hexdigest() if name in original else None,
                "patched_sha256": hashlib.sha256(data).hexdigest(),
            } for name, data in changes.items()
        }}
        (self.build / "rls-overlay-manifest.json").write_text(json.dumps(manifest))
        return full

    def test_rls_overlay_replaces_only_matching_entry(self):
        full = self.prepare_fixture()
        result = self.run_deploy("--patch-rls")
        self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(full) as z:
            self.assertEqual(z.read("patched.lua"), b"new")
            self.assertEqual(z.read("other/file-1.txt"), b"value1")

    def test_rls_allows_all_generated_phone_assets(self):
        phone = {}
        patch_careermp_phone(phone)
        self.assertEqual(set(phone), PHONE_FILES)
        full = self.prepare_fixture(phone)
        before = full.read_bytes()
        preflight = self.run_deploy("--patch-rls", "--dry-run")
        self.assertEqual(preflight.returncode, 0, preflight.stderr)
        self.assertEqual(full.read_bytes(), before)
        result = self.run_deploy("--patch-rls")
        self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(full) as z:
            for name, data in phone.items():
                self.assertEqual(z.read(name), data)

    def test_rls_unknown_new_assets_rejected(self):
        self.prepare_fixture({"unapproved.lua": b"wrong"})
        result = self.run_deploy("--patch-rls")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unapproved.lua", result.stderr)
        self.assertEqual(self.old_lua.read_text(), "old-server")

    def test_missing_original_phone_asset_rejected_even_with_known_prior_deployment(self):
        name = sorted(PHONE_FILES)[0]
        full = self.prepare_fixture({name: b"new"}, originals={name: "original"})
        manifest = json.loads((self.build / "rls-overlay-manifest.json").read_text())
        with self.assertRaisesRegex(RuntimeError, "missing:"):
            prepare_rls(full, self.build / "RLS-OVERLAY-ONLY", Path(self.temp.name),
                        manifest, previously_installed=True)

    def test_slim_rls_target_rejected(self):
        self.prepare_fixture(slim=True)
        result = self.run_deploy("--patch-rls")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("slim source", result.stderr)
        self.assertEqual(self.old_lua.read_text(), "old-server")


if __name__ == "__main__":
    unittest.main()
