"""Source-contract tests for the staged warm join protocol."""
import unittest
from scripts.patch_beammp_launcher_warm_join import patch_core, patch_resources
from scripts.check_shared_resources_040 import differences

CORE = """#include <future>
void StartSync(const std::string& Data) {
    std::thread GS(TCPGameServer, IP, std::stoi(Data.substr(Data.find(':') + 1)));
    GS.detach();
}
    case 'C':
        StartSync(Data);
"""
RESOURCES = """#include <atomic>
void NewSyncResources(SOCKET Sock, const std::string& Mods, const std::vector<ModInfo> ModInfos) {
}
void SyncResources(SOCKET Sock) {
    debug("Mod info: " + Ret);
    if (Ret.empty())
        return;

    if (!SecurityWarning())
        return;
}
"""


class WarmProtocol(unittest.TestCase):
    def test_explicit_packet_and_worker_guard(self):
        source = patch_core(CORE)
        self.assertIn('Data.at(0) == \'H\'', source)
        self.assertIn('CoreSend("Hsupported:1")', source)
        self.assertIn('careerMP040ServerWorker.load()', source)
        self.assertEqual(source, patch_core(source))

    def test_verify_only(self):
        source = patch_resources(RESOURCES)
        start = source.index("static void CareerMP040WarmSync")
        end = source.index("void NewSyncResources", start)
        helper = source[start:end]
        self.assertIn("CareerMP040VerifyPool", helper)
        self.assertIn('TCPSend("Done", sock)', helper)
        self.assertNotIn("copy_file", helper)
        self.assertNotIn("fs::rename", helper)
        self.assertIn("parsed->second.size() != json.size()", source)
        self.assertEqual(source, patch_resources(source))

    def test_changed_source_fails_closed(self):
        with self.assertRaises(RuntimeError):
            patch_core(CORE.replace("GS.detach();", "GS.join();"))

    def test_pool_diff(self):
        west = {"same.zip": ("same.zip", 1, "a"), "old.zip": ("old.zip", 1, "b")}
        east = {"same.zip": ("same.zip", 1, "c"), "new.zip": ("new.zip", 2, "d")}
        self.assertEqual(differences(west, west), [])
        self.assertEqual(differences(west, east), [
            "East only: new.zip", "West only: old.zip", "Different bytes: same.zip"
        ])


if __name__ == "__main__":
    unittest.main()
