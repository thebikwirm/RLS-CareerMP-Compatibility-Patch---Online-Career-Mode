"""Contract checks for the conservative retained-resource experiment."""
import unittest
from scripts.prepare_beammp_perf_test import patch_retained_session_resources


NETWORK = """local careerLeaveWarned
local function connectToServer(ip, port, name, skipModWarning)
end
local function leaveServer(goBack)
    send('QS') -- Quit session
    callback = function()
        if careerLeavePhase == "cleanup" then
            log("I", "CareerMP040", "Game mode ended; cleaning multiplayer resources")
            local ok, err = pcall(MPModManager.cleanUpSessionMods)
            if not ok then
                log("E", "CareerMP040", "Resource cleanup failed: " .. tostring(err))
                guihooks.trigger("toastrMsg", {type="error", title="Restart required", msg="Close BeamNG before reconnecting."})
                return
            end
            careerLeavePhase = nil
            if careerRedirect and careerRedirect.stage == "leaving" then
                careerRedirect.stage = "reload"
                log("I", "CareerMP040", "Redirect resources cleaned; waiting for Lua reload")
            end
        end
        MPModManager.reloadLuaReloadWithDelay()
    end
end
local function onClientEndMission(mission)
end
local function onSerialize()
    return {currentServer = currentServer, isMpSession = isMpSession}
end
local function onDeserialized(data)
end
"""

MANAGER = """local function onExtensionLoaded()
    cleanUpSessionMods()
    --extensionLoader()
end
local function onServerLeave()
    cleanUpSessionMods() -- removes any leftover session mods
end
M.onExit = cleanUpSessionMods
"""


class RetainedResources(unittest.TestCase):
    def test_retention_and_restart_guard(self):
        network, manager = patch_retained_session_resources(NETWORK, MANAGER)
        self.assertNotIn("MPModManager.cleanUpSessionMods", network)
        self.assertNotIn("MPModManager.reloadLuaReloadWithDelay()", network)
        self.assertNotIn("cleanUpSessionMods()", manager)
        self.assertNotIn("M.onExit = cleanUpSessionMods", manager)
        self.assertIn("function M.onPreExit()", network)
        self.assertIn("retainedSessionResources or hasSessionArchives()", network)
        self.assertIn("careerMP040RetainedResources", network)
        self.assertIn("if processExiting then return end", network)
        self.assertIn("send('QS')", network)
        self.assertEqual((network, manager), patch_retained_session_resources(network, manager))

    def test_unrecognized_shutdown_anchor_fails_closed(self):
        with self.assertRaises(RuntimeError):
            patch_retained_session_resources(NETWORK, MANAGER.replace("M.onExit = cleanUpSessionMods", ""))


if __name__ == "__main__":
    unittest.main()
