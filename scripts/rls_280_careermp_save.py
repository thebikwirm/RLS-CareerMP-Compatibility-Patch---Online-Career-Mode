"""Add a CareerMP Save Career button to the existing RLS pause menu.

Only visible for negotiated multiplayer sessions. Calls RLS's own local save
function, never a BeamMP server-side data write.
"""
from __future__ import annotations

PAUSE = "lua/ge/extensions/overhaul/ui/pause.lua"
ANCHOR = '  return {\n    {id = "progress", label = "Skills"'
INSERT = '''  -- CareerMP040 Save Career button: local RLS profile only.
  local mp = type(extensions) == "table" and rawget(extensions, "careerMPEnabler")
  local negotiated = mp and type(mp.isOverhaulModeNegotiated) == "function"
    and mp.isOverhaulModeNegotiated()
  local tabs = {
    {id = "progress", label = "Skills"'''
OLD_END = '''    }},
  }
end

-- Tab ids this file registered'''
NEW_END = '''    }},
  }
  if negotiated then
    tabs[#tabs + 1] = {id = "careermp", label = "CareerMP", icon = "floppyDisk", buttons = {
      {id = "careermp.save", label = "Save Career", icon = "floppyDisk",
        componentName = ACTION_CARD,
        props = {title = "Save Career", description = "Save your local RLS career profile.",
          actionLabel = "Save Now",
          action = 'if overhaul_career_saveSystem and overhaul_career_saveSystem.careerMP040Save then overhaul_career_saveSystem.careerMP040Save() else guihooks.trigger("toastrMsg", {type="warning", title="Career save", msg="RLS save API unavailable"}) end'}},
    }}
  end
  return tabs
end

-- Tab ids this file registered'''


SAVE = "lua/ge/extensions/overhaul/career/saveSystem.lua"
MODE = "lua/ge/extensions/overhaul/shell/gameMode.lua"

# Both custom controls and the native game-mode save button use the same
# RLS-owned manual save queue. No direct writes or forced profile selection.
SAVE_API = """-- CareerMP040 manual save admission and status
function M.careerMP040Save()
  local profile, path = M.getCurrentProfile()
  local career = overhaul_career_career
  local active = career and career.isActive and career.isActive() == true
  log("I", "RLSCareerMP040", "Manual save requested: profile=" .. tostring(profile)
    .. " path=" .. tostring(path) .. " careerActive=" .. tostring(active))
  if not active or not profile or not path then
    guihooks.trigger("toastrMsg", {type="warning", title="Career save",
      msg="No active RLS profile. Save not accepted."})
    return false
  end
  local ok, accepted = pcall(M.saveCurrent, nil, {manual=true, force=true, playSuccessSound=true})
  log(ok and accepted == true and "I" or "E", "RLSCareerMP040",
    "Manual save admission: " .. tostring(ok and accepted == true) .. " result=" .. tostring(accepted))
  if not ok or accepted ~= true then
    guihooks.trigger("toastrMsg", {type="error", title="Career save", msg="Save request failed. See beamng.log."})
    return false
  end
  guihooks.trigger("toastrMsg", {type="info", title="Career save",
    msg="Save queued. Stop your vehicle and return to driving to let the save finish."})
  return true
end

return M"""

def patch_save_api(entries: dict[str, bytes]) -> None:
    for path in (SAVE, MODE):
        if path not in entries:
            raise RuntimeError("Missing RLS save integration module: " + path)
    source = entries[SAVE].decode("utf-8-sig").replace("\r\n", "\n")
    if "-- CareerMP040 manual save admission and status" not in source:
        # Match only the final module return, not internal return statements.
        import re
        match = re.search(r"(?m)^return M[ \t]*\n?[ \t\n]*\Z", source)
        if not match or "M.getCurrentProfile = getCurrentProfile" not in source or "M.saveCurrent = saveCurrent" not in source:
            raise RuntimeError("RLS save public API changed")
        source = source[:match.start()] + SAVE_API + "\n"
        # The native completion path still owns the save stamp and recovery.
        # Log only after its real completion hook and only in multiplayer.
        for event, message in (("onOverhaulSaveFinished", "Save committed"), ("onOverhaulSaveFailed", "Save failed; see preceding RLS error")):
            pattern = re.compile(r"(?m)^([ \t]*)(extensions\.hook\([\"']" + event + r"[\"'][^\n]*\))[ \t]*$")
            matches = list(pattern.finditer(source))
            if len(matches) == 1:
                m = matches[0]
                indent = m.group(1)
                source = source[:m.start()] + indent + 'if MPCoreNetwork and MPCoreNetwork.isMPSession and MPCoreNetwork.isMPSession() then\n' + indent + '  log("I", "RLSCareerMP040", "' + message + ': " .. tostring(M.getCurrentProfile()))\n' + indent + 'end\n' + m.group(0) + source[m.end():]
            else:
                print("NOTE: save completion diagnostic anchor differs: " + event)
        entries[SAVE] = source.encode("utf-8")
    mode = entries[MODE].decode("utf-8-sig").replace("\r\n", "\n")
    marker = "-- CareerMP040 use real RLS save profile"
    if marker not in mode:
        anchor = "function M.save()\n"
        if mode.count(anchor) != 1:
            raise RuntimeError("RLS game mode save API changed")
        mode = mode.replace(anchor, anchor + """  -- CareerMP040 use real RLS save profile
  if MPCoreNetwork and MPCoreNetwork.isMPSession and MPCoreNetwork.isMPSession() then
    local saves = overhaul_career_saveSystem
    if saves and saves.careerMP040Save then return saves.careerMP040Save() end
    log("E", "RLSCareerMP040", "RLS save API unavailable")
    return false
  end
""", 1)
        entries[MODE] = mode.encode("utf-8")


STORE = "lua/ge/extensions/overhaul/lib/save/store.lua"
PURCHASE_SPAWN = "lua/ge/extensions/overhaul/career/market/vehicleShopping/spawn.lua"

def patch_purchase_save_diagnostics(entries: dict[str, bytes]) -> None:
    """Observe native settlement/async gates; do not release a transaction early."""
    marker = "-- CareerMP040 purchase save diagnostics"
    if STORE in entries:
        source = entries[STORE].decode("utf-8-sig").replace("\r\n", "\n")
        if marker not in source and "local active = {}" in source and source.rstrip().endswith("return M"):
            summary = """-- CareerMP040 purchase save diagnostics
function M.careerMP040HoldSummary()
  local reasons = {}
  for _, entry in pairs(active) do
    reasons[#reasons + 1] = tostring(entry.reason) .. " (" .. tostring(entry.stage) .. ")"
  end
  table.sort(reasons)
  return #reasons > 0 and table.concat(reasons, ", ") or "none"
end

return M"""
            source = source.rstrip()[:-len("return M")] + summary + "\n"
            entries[STORE] = source.encode("utf-8")
        elif marker not in source:
            print("NOTE: save hold diagnostics skipped; store layout differs")
    source = entries[SAVE].decode("utf-8-sig").replace("\r\n", "\n")
    anchor = "local function onUpdate(dt, dtSim)"
    if marker not in source and source.count(anchor) == 1 and all(
        word in source for word in ("local asyncSaveExtensions", "local queueSave", "local saveInProgress", "stoppedFor", "saveStore")):
        # A single throttled log observes the real queue and in-flight async
        # participants, including on a save which never reaches capture.
        diagnostic = """-- CareerMP040 purchase save diagnostics
local careerMP040LastSaveProbe = 0
local function careerMP040ProbeSave()
  if not (MPCoreNetwork and MPCoreNetwork.isMPSession and MPCoreNetwork.isMPSession()) then return end
  if not queueSave and not saveInProgress then return end
  local now = os.time()
  if now - careerMP040LastSaveProbe < 10 then return end
  careerMP040LastSaveProbe = now
  local ok, err = pcall(function()
    local owners = {}
    for name in pairs(asyncSaveExtensions) do owners[#owners + 1] = tostring(name) end
    table.sort(owners)
    local holds = saveStore.careerMP040HoldSummary and saveStore.careerMP040HoldSummary()
      or tostring(saveStore.isHeld())
    local shop = overhaul_career_market_vehicleShopping
    local purchasePending = shop and shop.isSettlementPending and shop.isSettlementPending()
    log("I", "RLSCareerMP040", "Save state: queued=" .. tostring(queueSave)
      .. " busy=" .. tostring(saveInProgress) .. " stationary_s=" .. tostring(stoppedFor)
      .. " holds=" .. tostring(holds) .. " purchasePending=" .. tostring(purchasePending)
      .. " async=" .. table.concat(owners, ",")
      .. " route=" .. tostring(careerContext.currentUiRouteName()))
  end)
  if not ok then log("W", "RLSCareerMP040", "Save diagnostic unavailable: " .. tostring(err)) end
end

"""
        source = source.replace(anchor, diagnostic + anchor + "\n  careerMP040ProbeSave()", 1)
        entries[SAVE] = source.encode("utf-8")
    elif marker not in source:
        print("NOTE: save queue diagnostics skipped; saveSystem layout differs")
    if PURCHASE_SPAWN in entries:
        source = entries[PURCHASE_SPAWN].decode("utf-8-sig").replace("\r\n", "\n")
        if marker not in source:
            anchor = '    state.personalPurchaseAttempt = attempt\n'
            release = '    attempt.saveHold.release()\n    state.personalPurchaseAttempt = nil\n'
            callback = '    local inventoryId = overhaul_career_garage_inventory.addVehicle(vehId, nil, {'
            if source.count(anchor) == 1 and source.count(callback) == 1 and source.count(release) == 2:
                source = source.replace(anchor, anchor + '''    -- CareerMP040 purchase save diagnostics
    log("I", "RLSCareerMP040", "Purchase settlement started; save held; token=" .. tostring(attempt.token))
''', 1)
                source = source.replace(callback, '''    log("I", "RLSCareerMP040", "Purchase spawn callback; vehicleId=" .. tostring(vehId))
''' + callback, 1)
                # Both cancellation and successful settlement release the
                # native hold; the original rollback/payment logic is untouched.
                source = source.replace(release, '''    log("I", "RLSCareerMP040", "Purchase settlement releasing save hold; token=" .. tostring(attempt.token))
''' + release)
                entries[PURCHASE_SPAWN] = source.encode("utf-8")
            else:
                print("NOTE: purchase settlement diagnostics skipped; spawn layout differs")

def patch_committed_travel_save_guard(entries: dict[str, bytes]) -> None:
    """A committed departure must not start another capture on the source."""
    source = entries[SAVE].decode("utf-8-sig").replace("\r\n", "\n")
    if "-- CareerMP040 committed travel save guard" in source:
        return
    anchor = "local function tryStartPendingSave()\n"
    request = "local function queueSaveRequest(vehiclesThumbnailUpdate, arg2, arg3)\n"
    if source.count(anchor) != 1 or source.count(request) != 1:
        raise RuntimeError("RLS travel save guard anchors changed")
    source = source.replace(anchor, """-- CareerMP040 committed travel save guard
local function careerMP040DepartureCommitted()
  local net = MPCoreNetwork
  return net and net.careerMP040IsTravelExiting and net.careerMP040IsTravelExiting()
end

local function tryStartPendingSave()
  if careerMP040DepartureCommitted() then return end
""", 1)
    source = source.replace(request, request + """  if careerMP040DepartureCommitted() then return false end
""", 1)
    # Automatic save scheduling must not queue new work between successful
    # travel capture and the deferred shutdown job.
    anchor = "  if not queueSave and not saveInProgress and currentProfile and isCareerActive() and autosaveEnabled() and autosaveIntervalReady() and not exitFlush then queueSave = true end"
    if source.count(anchor) != 1:
        raise RuntimeError("RLS travel autosave guard anchor changed")
    source = source.replace(anchor, "  if not careerMP040DepartureCommitted() and not queueSave and not saveInProgress and currentProfile and isCareerActive() and autosaveEnabled() and autosaveIntervalReady() and not exitFlush then queueSave = true end", 1)
    entries[SAVE] = source.encode("utf-8")


def patch_pause_save(entries: dict[str, bytes]) -> None:
    patch_save_api(entries)
    patch_purchase_save_diagnostics(entries)
    patch_committed_travel_save_guard(entries)
    if PAUSE not in entries:
        raise RuntimeError("RLS pause menu extension missing")
    s = entries[PAUSE].decode("utf-8")
    if "-- CareerMP040 Save Career button:" in s:
        return
    if s.count(ANCHOR) != 1 or s.count(OLD_END) != 1:
        raise RuntimeError("RLS pause menu structure changed")
    s = s.replace(ANCHOR, INSERT, 1).replace(OLD_END, NEW_END, 1)
    entries[PAUSE] = s.encode("utf-8")
