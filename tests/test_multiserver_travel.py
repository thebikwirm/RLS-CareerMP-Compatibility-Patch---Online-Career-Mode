"""Source-contract regression checks for the committed map handoff.

The slim reference is 2.8.0; passing this does not validate the 2.8.1 game.
"""
import unittest
from pathlib import Path

from scripts.rls_280_ui_loading import patch_travel_panel, patch_travel_transition, TRAVEL, TRANSITIONS
from scripts.rls_280_careermp_save import patch_committed_travel_save_guard, SAVE
from scripts.prepare_beammp_perf_test import patch_intentional_map_travel

ROOT = Path(__file__).resolve().parents[1]
RLS = ROOT / "upstream/rls_2.8.0_slim"


class TravelContracts(unittest.TestCase):
    def test_travel_uses_native_staging_and_save_completion(self):
        panel = patch_travel_panel((RLS / TRAVEL).read_text(encoding="utf-8-sig"))
        transitions = patch_travel_transition((RLS / TRANSITIONS).read_text(encoding="utf-8-sig"))
        self.assertIn("prepareMapTravel(manifest)", panel)
        self.assertIn("careerMP040PrepareTravel", panel)
        self.assertIn("onCareerMP040TravelFailed", panel)
        self.assertIn('session.switchLevel = nextLevel', transitions)
        self.assertIn('request("career:levelSwitch", nil, {force = true, manual = true})', transitions)
        self.assertIn('if overhaul_career_saveSystem.isSavePending() then return end', transitions)
        self.assertIn('pcall(net.careerMP040CommitTravel', transitions)
        self.assertIn('pcall(net.careerMP040BeginWarmTravel)', transitions)
        self.assertNotIn('pcall(quit)', transitions)
        self.assertIn('careerMP040CanWarmTravel()', transitions)
        # The multiplayer checkpoint must not register a generic exit callback.
        self.assertIn('else\n        overhaul_career_saveSystem.flushSaveForExit', transitions)
        self.assertEqual(panel, patch_travel_panel(panel))
        self.assertEqual(transitions, patch_travel_transition(transitions))

    def test_committed_departure_refuses_new_saves(self):
        entries = {SAVE: (RLS / SAVE).read_bytes()}
        patch_committed_travel_save_guard(entries)
        patched = entries[SAVE].decode()
        self.assertIn("if careerMP040DepartureCommitted() then return end", patched)
        self.assertIn("if careerMP040DepartureCommitted() then return false end", patched)
        self.assertIn("if not careerMP040DepartureCommitted() and not queueSave", patched)
        patch_committed_travel_save_guard(entries)
        self.assertEqual(patched, entries[SAVE].decode())

    def test_client_patch_contract(self):
        # Minimal post-v10 anchor fixture. Tests injection and idempotence,
        # not the actual launcher or Lua runtime.
        fixture = """local function readPrejoinMap(ip, port)
end
local function connectToServer(ip, port, name, skipModWarning)
end
local function leaveServer(goBack)
end
local function onClientEndMission(mission)
end
local function onSerialize()
    return {currentServer = currentServer, isMpSession = isMpSession}
end
local function onDeserialized(data)
end
local function onUpdate(dt)
    pollProxyMap(dt)
end
"""
        patched = patch_intentional_map_travel(fixture)
        self.assertIn('general.justSwitched == true', patched)
        self.assertIn('manifest.destination == r.map', patched)
        self.assertIn('if travelExiting or travelTicket then return end', patched)
        self.assertIn('careerRedirectConnecting = true', patched)
        self.assertIn('pcall(M.connectToServer, r.address, r.port, r.name, false)', patched)
        self.assertIn('tryRestartTravel()', patched)
        self.assertIn('careerMP040RetryTravel', patched)
        self.assertEqual(patched, patch_intentional_map_travel(patched))

    def test_arrival_ticket_retired_only_after_server_ack(self):
        text = (ROOT / "scripts/careermp_040_handshake.py").read_text(encoding="utf-8")
        ack = text.split("local function rxCareerModeReadyAck(data)", 1)[1].split("\nend", 1)[0]
        ready = text.split("local function sendOverhaulReady()", 1)[1].split("\nend", 1)[0]
        self.assertIn("careerMP040CompleteRedirect()", ack)
        self.assertNotIn("careerMP040CompleteRedirect()", ready)


if __name__ == "__main__":
    unittest.main()
