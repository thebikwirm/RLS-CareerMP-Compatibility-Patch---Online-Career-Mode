"""Regression coverage for explicit map preloading."""
import tempfile
import unittest
from pathlib import Path

from scripts.check_shared_resources_040 import manifest, differences, map_copy_plan, share_maps


class SharedMaps(unittest.TestCase):
    def test_missing_map_can_be_shared(self):
        with tempfile.TemporaryDirectory() as tmp:
            west, east = Path(tmp) / "west", Path(tmp) / "east"
            for root in (west, east):
                folder = root / "Resources/Client"
                folder.mkdir(parents=True)
                (folder / "common.zip").write_bytes(b"common")
            name = "RLS_compatible_east_coast_usa_v5.4.zip"
            (east / "Resources/Client" / name).write_bytes(b"map")
            plan = map_copy_plan(manifest(west), manifest(east), west, east)
            self.assertEqual(len(plan), 1)
            share_maps(plan)
            self.assertEqual(differences(manifest(west), manifest(east)), [])
            self.assertEqual((east / "Resources/Client" / name).read_bytes(), b"map")

    def test_unapproved_difference_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "Unapproved"):
            map_copy_plan({}, {"gameplay.zip": ("gameplay.zip", 3, "x")},
                          Path("west"), Path("east"))

    def test_changed_map_bytes_fail_closed(self):
        name = "rls_compatible_east_coast_usa_v5.4.zip"
        with self.assertRaisesRegex(RuntimeError, "Different bytes"):
            map_copy_plan({name: (name, 3, "x")}, {name: (name, 3, "y")},
                          Path("west"), Path("east"))


if __name__ == "__main__":
    unittest.main()
