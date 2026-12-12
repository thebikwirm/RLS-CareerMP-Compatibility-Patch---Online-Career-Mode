"""Coalesce RLS route refreshes during BeamMP join and guard FRE child lifetimes.

Source-checked against the slim RLS 2.8 tree. Does not alter BeamMP's mod
allowlist, session protocol, or persistent career data.
"""
from __future__ import annotations
import re

ROUTES = "lua/ge/extensions/overhaul/ui/routes.lua"
HOST = "lua/ge/extensions/overhaul/events/fre/host.lua"
MARKER = "-- CareerMP040 coalesced UI route refresh"

def replace_once(source: str, old: str, new: str, label: str) -> str:
    # Normalize archive line endings before matching; retain strict unique
    # statement anchors. Only leading/trailing horizontal whitespace may vary.
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    trailing_newline = old.endswith("\n")
    lines = old.rstrip("\n").split("\n")
    pattern = r"(?m)^" + r"\n".join(
        r"[ \t]*" + re.escape(line.strip(" \t")) + r"[ \t]*"
        for line in lines
    ) + (r"\n" if trailing_newline else r"$")
    matches = list(re.finditer(pattern, source))
    if len(matches) != 1:
        first = old.splitlines()[0].strip()
        name = re.search(r"(?:local function |function )([\w.]+)", first)
        nearby = []
        if name:
            nearby = [line.strip() for line in source.splitlines()
                      if name.group(1) in line][:6]
        raise RuntimeError(f"Unexpected RLS {label} source (matches={len(matches)}); "
                           f"expected {first!r}; related lines: {nearby!r}")
    match = matches[0]
    return source[:match.start()] + new + source[match.end():]

def patch_routes(source: str) -> str:
    if MARKER in source:
        return source
    source = replace_once(source, "local enabled = false", """local enabled = false
local pendingRefresh = false
local refreshQuiet = 0
local queuedEvents = 0

-- CareerMP040 coalesced UI route refresh
local function joining()
  return MPCoreNetwork and (
    (MPCoreNetwork.isGoingMPSession and MPCoreNetwork.isGoingMPSession())
    or (MPCoreNetwork.careerMP040IsLeaving and MPCoreNetwork.careerMP040IsLeaving()))
end""", "route state")
    source = replace_once(source, """  declarations = nil
  local success = disable()""", """  declarations = nil
  pendingRefresh = false
  queuedEvents = 0
  local success = disable()""", "route teardown")
    source = replace_once(source, """M.onModActivated = refreshDeclarations
M.onModDeactivated = function(modData)
  if modIdentity.isOwnMod(modData) then return end
  return refreshDeclarations()
end""", """local function flushPending()
  if not pendingRefresh then return true end
  local count = queuedEvents
  pendingRefresh = false
  queuedEvents = 0
  refreshQuiet = 0
  log("I", "RLSCareerMP040", "Flushing RLS route refresh for " .. tostring(count) .. " mod events")
  -- Re-register once even if declarations look identical: a mounted
  -- component may have changed without a manifest change.
  local ok, result = pcall(refreshDeclarations)
  if not ok or result == false then
    pendingRefresh = true
    log("W", "RLSCareerMP040", "Route refresh failed; will retry after join: " .. tostring(result))
    return false
  end
  return result
end

local function onModChange()
  if joining() or pendingRefresh then
    if not pendingRefresh then
      log("I", "RLSCareerMP040", "Coalescing RLS UI route refreshes during multiplayer transition")
    end
    pendingRefresh = true
    refreshQuiet = 0
    queuedEvents = queuedEvents + 1
    return true
  end
  return refreshDeclarations()
end

M.onUpdate = function(dtReal)
  if not pendingRefresh then return end
  -- Wait for BeamMP's mod sync and allowlist pass to finish. A patched
  -- client may supply the explicit event before requesting the map.
  -- Stock clients flush on leaving the joining phase.
  if joining() then return end
  refreshQuiet = refreshQuiet + math.max(0, dtReal or 0)
  if refreshQuiet >= 0.5 then flushPending() end
end
M.onCareerMP040ResourcesReady = flushPending
M.onBeamMPServerLeave = function()
  -- The next frame sees the final mounted roster, after session cleanup.
  if pendingRefresh then refreshQuiet = 0 end
end
M.onModActivated = onModChange
M.onModDeactivated = function(modData)
  if modIdentity.isOwnMod(modData) then return end
  return onModChange()
end""", "route mod hooks")
    return source

def patch_host(source: str) -> str:
    if "-- CareerMP040 FRE lifetime guard" in source:
        return source
    source = replace_once(source, "local loadedExtensions = {}", """local loadedExtensions = {}
-- CareerMP040 FRE lifetime guard
-- Host callbacks can outlive child extensions during a mod transition.
local function childrenReady()
  return type(overhaul_events_fre_state) == "table"
    and type(overhaul_events_fre_skills) == "table"
    and type(overhaul_events_fre_offers) == "table"
    and type(overhaul_events_fre_sanctionedRacing) == "table"
    and type(overhaul_events_fre_raceCache) == "table"
    and type(overhaul_events_fre_ui) == "table"
end
local missingLogged = false""", "FRE host state")
    source = replace_once(source, """  if not overhaul_events_fre_state.isCareerActive() then return end""", """  if not childrenReady() then
    if not missingLogged then
      log("W", "RLSCareerMP040", "FRE host waiting for child extensions")
      missingLogged = true
    end
    return
  end
  if missingLogged then
    log("I", "RLSCareerMP040", "FRE host child extensions available again")
    missingLogged = false
  end
  if not overhaul_events_fre_state.isCareerActive() then return end""", "FRE maintenance callback")
    # Don't silently skip saving or initialization; only protect the observed
    # per-frame callback. Other lifecycle failures remain visible in logs.
    return source

PROXY = "lua/ge/extensions/overhaul/world/levelProxy.lua"

def patch_proxy(source: str) -> str:
    """Use stable exported proxy methods, not version-specific generation internals."""
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    if "function M.careerMP040MapReady(" in source:
        return source
    # RLS releases reorganize the generator and its cleanup helpers. Both
    # the completion status and generated level files must agree before
    # BeamMP can start loading. Never treat info.json alone as readiness.
    if not re.search(r"(?m)^\s*(?:function\s+M\.getStatus\s*\(|M\.getStatus\s*=)", source):
        raise RuntimeError("RLS levelProxy has no public getStatus API; review this release.")
    if not re.search(r"(?m)^\s*(?:function\s+M\.getGeneratedLevels\s*\(|M\.getGeneratedLevels\s*=)", source):
        raise RuntimeError("RLS levelProxy has no public getGeneratedLevels API; review this release.")
    api = """-- CareerMP040 public proxy readiness adapter
function M.careerMP040MapReady(level)
  if type(level) ~= 'string' or not level:match('^[%w_%-]+$') then
    return false, 'invalid target'
  end
  local current = M.getStatus()
  if type(current) ~= 'table' or current.state ~= 'ready' then
    return false, type(current) == 'table' and (current.error or current.state) or 'unknown status'
  end
  local targets = M.getGeneratedLevels()
  if type(targets) ~= 'table' or not targets[level] then return false, 'unknown target' end
  local root = '/levels/' .. level .. '/'
  if not FS:fileExists(root .. 'info.json') or not FS:fileExists(root .. 'main/items.level.json') then
    return false, 'generated mission files not mounted'
  end
  return true, 'ready'
end

return M"""
    # In the audited source, status can become ready for one target while
    # a multi-target job is still running. Guard the job when this release
    # exposes that exact module-local variable; no private cleanup hooks.
    if re.search(r"(?m)^local job(?:\s*=\s*nil)?[ \t]*$", source):
        api = api.replace("  local current = M.getStatus()",
                          "  if job then return false, 'generating' end\n  local current = M.getStatus()", 1)
    return replace_once(source, "return M", api, "level proxy public API")


MAPS = "lua/ge/extensions/overhaul/world/maps.lua"
TRAVEL = "lua/ge/extensions/overhaul/career/garage/switchMap.lua"
TRANSITIONS = "lua/ge/extensions/overhaul/career/start/transitions.lua"

def patch_travel_maps(source: str) -> str:
    if "-- CareerMP040 server travel destinations" in source:
        return source
    return replace_once(source, "local function getOtherAvailableMaps()", """local function getOtherAvailableMaps()
  -- CareerMP040 server travel destinations
  if MPCoreNetwork and MPCoreNetwork.isMPSession and MPCoreNetwork.isMPSession() then
    local directory = careerMPEnabler and careerMPEnabler.getMapServers and careerMPEnabler.getMapServers()
    local destinations = {}
    if type(directory) == "table" and directory.currentMap == getCurrentLevelIdentifier()
        and type(directory.maps) == "table" then
      for id, entry in pairs(directory.maps) do
        if id ~= directory.currentMap and type(entry) == "table" and entry.enabled ~= false
            and type(entry.name) == "string" and entry.name ~= "" then
          destinations[id] = entry.name
        end
      end
    end
    return destinations
  end""", "server destination catalog")

def patch_travel_panel(source: str) -> str:
    if "-- CareerMP040 travel scene diagnostics" in source:
        return source
    source = replace_once(source, "local function switchMap(levelName)", """-- CareerMP040 travel scene diagnostics
local function isMultiplayerTravel()
  return MPCoreNetwork and MPCoreNetwork.isMPSession and MPCoreNetwork.isMPSession()
end

local function travelDiagnostics()
  local level = getCurrentLevelIdentifier()
  local trigger = levelData.travelTrigger()
  local gate = scenetree and scenetree.findObject("Level Gate")
  local destinations = overhaul_world_maps and overhaul_world_maps.getOtherAvailableMaps()
  local names = {}
  for id, name in pairs(destinations or {}) do names[#names + 1] = id .. "=" .. tostring(name) end
  table.sort(names)
  local result = {
    level = level, triggerPresent = trigger ~= nil, gatePresent = gate ~= nil,
    triggerPosition = trigger and tostring(trigger:getPosition()) or "missing",
    destinations = table.concat(names, ", "),
    panelActive = panelActive, walkingInside = walkingInside,
  }
  log("I", "CareerMP040", "Map travel scene: level=" .. tostring(level)
    .. " switchMaps=" .. tostring(result.triggerPresent) .. " Level Gate=" .. tostring(result.gatePresent)
    .. " position=" .. result.triggerPosition .. " destinations=" .. result.destinations)
  return result
end
M.careerMP040TravelDiagnostics = travelDiagnostics

local function switchMap(levelName)
  if isMultiplayerTravel() then
    local net = MPCoreNetwork
    local directory = careerMPEnabler and careerMPEnabler.getMapServers and careerMPEnabler.getMapServers()
    if not net.careerMP040PrepareTravel or not net.careerMP040CommitTravel then
      return refuseTravel(levelName, "Update the BeamMP performance client to enable server travel.")
    end
    if not directory or not directory.maps or not directory.maps[levelName] or directory.currentMap == levelName then
      return refuseTravel(levelName, "This destination is not enabled on the connected server.")
    end
    local saves = overhaul_career_saveSystem
    if not saves or not saves.isSavePending or saves.isSavePending() then
      return refuseTravel(levelName, "Wait for the current save to finish before staging travel.")
    end
  end""", "travel request and diagnostics")
    source = replace_once(source, "local function resolveTravelBlockers(levelName)", """local function resolveTravelBlockers(levelName)
  if isMultiplayerTravel() then
    return refuseTravel(levelName, "Finish or cancel your existing jobs and rentals before multiplayer travel.")
  end""", "protect travel obligations")
    source = replace_once(source, "local entering = data.event == \"enter\"", """local entering = data.event == "enter"
  if isMultiplayerTravel() and subjectId == tonumber(be:getPlayerVehicleID(0)) then
    log("I", "CareerMP040", "Map travel trigger player " .. data.event .. " subject=" .. tostring(subjectId))
  end""", "travel trigger event")
    source = replace_once(source, "function M.onOverhaulActive(active)", """function M.onOverhaulActive(active)
  if active and isMultiplayerTravel() then
    local ok, err = pcall(travelDiagnostics)
    if not ok then log("W", "CareerMP040", "Map travel diagnostic failed: " .. tostring(err)) end
  end""", "travel scene activation")
    source = replace_once(source, "M.onUiReady = publishStagingData", """M.onCareerMP040TravelFailed = function()
  switchInProgress = false
  publishStagingData()
end

M.onUiReady = publishStagingData""", "travel failure panel recovery")
    return source

def patch_travel_transition(source: str) -> str:
    """Reuse native staged travel and save lifecycle; request a same-process server handoff."""
    if "-- CareerMP040 restart-based server travel" in source:
        return source
    source = replace_once(source, """    local compatibleMaps = overhaul_world_maps.getCompatibleMaps() or nil""", """    -- CareerMP040 restart-based server travel
    if MPCoreNetwork and MPCoreNetwork.isMPSession and MPCoreNetwork.isMPSession() then
      local net = MPCoreNetwork
      local saves = overhaul_career_saveSystem
      local directory = careerMPEnabler and careerMPEnabler.getMapServers and careerMPEnabler.getMapServers()
      if not net.careerMP040WarmTravelStatus or not net.careerMP040BeginWarmTravel then
        return "Warm travel client patch missing: install BeamMP client v17."
      end
      local ready, reason = net.careerMP040WarmTravelStatus()
      if not ready then return reason or "Warm launcher is not ready." end
      if not net.careerMP040PrepareTravel or not net.careerMP040CommitTravel or not net.careerMP040CancelTravel then
        return "Update the BeamMP performance client before travelling."
      end
      if not directory or directory.currentMap ~= getCurrentLevelIdentifier()
          or not directory.maps or not directory.maps[nextLevel] then
        return "Destination is not available in the connected server's map directory."
      end
      if not saves or not saves.isSavePending or saves.isSavePending() then
        return "Wait for the current career save to complete before travelling."
      end
      -- The remote map need not be mounted in the source session.
      return nil
    end
    local compatibleMaps = overhaul_world_maps.getCompatibleMaps() or nil""", "remote travel eligibility")
    source = replace_once(source, """    session.levelSwitchSequence = session.levelSwitchSequence + 1
    session.levelSwitch = {""", """    local serverHandoff = MPCoreNetwork and MPCoreNetwork.isMPSession and MPCoreNetwork.isMPSession() == true
    if serverHandoff then
      local ok, accepted, reason = pcall(MPCoreNetwork.careerMP040PrepareTravel, nextLevel)
      if not ok or accepted ~= true then
        return false, tostring(ok and reason or accepted)
      end
      guihooks.trigger("toastrMsg", {type="info", title="Server travel", msg="Saving the staged vehicles and career, then transferring to the destination server."})
    end
    session.levelSwitchSequence = session.levelSwitchSequence + 1
    session.levelSwitch = {
      serverHandoff = serverHandoff == true,""", "prepare server travel")
    source = replace_once(source, """    extensions.hook("onOverhaulPrepareCareerLevelSwitch", currentLevel, nextLevel)
    extensions.hook("onOverhaulBeforeCareerLevelSwitch", currentLevel, nextLevel)
    travel.startLevelSwitchSaveWatchdog(session.levelSwitchSequence)
    -- Leaving the map requires a checkpoint even when periodic autosaves are disabled.
    require("overhaul/lib/save/store").bind(overhaul_career_saveSystem).request("career:levelSwitch", nil, {force = true, manual = true})
    overhaul_career_saveSystem.flushSaveForExit(function() context.module.onOverhaulSaveFinished() end)
    return true""", """    local function requestCheckpoint()
      extensions.hook("onOverhaulPrepareCareerLevelSwitch", currentLevel, nextLevel)
      extensions.hook("onOverhaulBeforeCareerLevelSwitch", currentLevel, nextLevel)
      travel.startLevelSwitchSaveWatchdog(session.levelSwitchSequence)
      -- The RLS save owns general.level, justSwitched, inventory and the manifest.
      -- For multiplayer settle before capture, then wait for the real save
      -- completion hook. Do not register a generic exit continuation, which
      -- RLS can later execute on its "continue without saving" path.
      if serverHandoff then extensions.hook("onOverhaulBeforeSaveExit") end
      local accepted = require("overhaul/lib/save/store").bind(overhaul_career_saveSystem).request("career:levelSwitch", nil, {force = true, manual = true})
      if serverHandoff then
        if accepted ~= true then error("Travel checkpoint was not accepted") end
      else
        overhaul_career_saveSystem.flushSaveForExit(function() context.module.onOverhaulSaveFinished() end)
      end
    end
    if serverHandoff then
      local ok, err = xpcall(requestCheckpoint, debug.traceback)
      if not ok then
        -- A capture may already be running. Never cancel its destination
        -- while a snapshot is still being committed.
        if overhaul_career_saveSystem.isSavePending() then
          log("E", "CareerMP040", "Travel checkpoint request raised while save pending: " .. tostring(err))
          return true
        end
        travel.failLevelSwitch(tostring(err), true)
        return false, tostring(err)
      end
    else
      requestCheckpoint()
    end
    return true""", "travel checkpoint admission")
    source = replace_once(source, """      if overhaul_career_saveSystem.isSavePending() then return end
      session.levelSwitch.phase = "loadingLevel" """.rstrip(), """      if overhaul_career_saveSystem.isSavePending() then return end
      if session.levelSwitch.serverHandoff then
        -- The network handoff owns the controlled leave and destination join.
        -- The native save has completed; verify its durable destination
        -- and vehicle manifest before stopping the career.
        local net = MPCoreNetwork
        local ok, committed, reason = pcall(net.careerMP040CommitTravel, session.levelSwitch.destination)
        session.levelSwitch.phase = "restartPending"
        local verified = ok and committed == true
        if not verified then
          log("E", "CareerMP040", "Travel verification failed: " .. tostring(ok and reason or committed))
        end
        local sequence = session.levelSwitch.sequence
        core_jobsystem.create(function(job)
          job.sleep(0.01)
          if not session.levelSwitch or session.levelSwitch.sequence ~= sequence then return end
          local stopped, err = pcall(deactivateCareer, false)
          if not stopped or session.active then
            log("E", "CareerMP040", "Travel career stop failed: " .. tostring(err))
            guihooks.trigger("toastrMsg", {type="error", title="Map travel", msg="Close BeamNG and check the travel log before continuing."})
            return
          end
          if not verified then
            guihooks.trigger("toastrMsg", {type="error", title="Travel verification failed", msg="The source career was stopped. Close BeamNG and inspect the log before continuing."})
            return
          end
          log("I", "CareerMP040", "Travel checkpoint verified; requesting same-process map transfer")
          local started, accepted = pcall(net.careerMP040BeginWarmTravel)
          if not started or accepted ~= true then
            log("E", "CareerMP040", "Warm handoff refused: " .. tostring(accepted))
            guihooks.trigger("toastrMsg", {type="error", title="Map transfer stopped", msg="Your travel checkpoint is saved. No automatic shutdown. Restart manually to recover."})
          end
        end)
        return
      end
      session.levelSwitch.phase = "loadingLevel" """.rstrip(), "intercept committed travel before local map load")
    source = replace_once(source, """        failLevelSwitch("Career save did not finish within " .. tostring(LEVEL_SWITCH_SAVE_TIMEOUT) .. " seconds")""", """        if session.levelSwitch.serverHandoff then
          -- Cancelling an in-flight destination capture could leave a
          -- committed travel snapshot while the source career resumes.
          log("W", "CareerMP040", "Travel save still pending; refusing to unload or cancel mid-capture")
          guihooks.trigger("toastrMsg", {type="warning", title="Travel waiting for save", msg="Check the save status. The game will not change servers until the checkpoint finishes."})
        else
          failLevelSwitch("Career save did not finish within " .. tostring(LEVEL_SWITCH_SAVE_TIMEOUT) .. " seconds")
        end""", "travel save watchdog")
    source = replace_once(source, """  local function failLevelSwitch(reason)
    reason = tostring(reason or "Unknown map travel failure")""", """  local function failLevelSwitch(reason, skipManifestCleanup)
    reason = tostring(reason or "Unknown map travel failure")
    if session.levelSwitch and session.levelSwitch.serverHandoff then
      local net = MPCoreNetwork
      local ok, cancelled = pcall(net.careerMP040CancelTravel)
      if not ok or cancelled ~= true then
        -- If a destination was already committed, retain the ticket and
        -- do not let a retry write a source-map snapshot over that save.
        session.levelSwitch.phase = "restartPending"
        context.blockInputActions(true)
        log("E", "CareerMP040", "Could not cancel travel safely: " .. reason)
        guihooks.trigger("toastrMsg", {type="error", title="Travel recovery required", msg="Close BeamNG and check the last committed save before continuing."})
        return
      end
      if not skipManifestCleanup then
        local inventory = overhaul_career_garage_inventory
        if inventory and inventory.clearPreparedMapTravel then inventory.clearPreparedMapTravel() end
        extensions.hook("onCareerMP040TravelFailed")
      end
    end""", "cancel failed server travel")
    return source

def patch_ui_loading(entries: dict[str, bytes]) -> None:
    for path, patch in ((ROUTES, patch_routes), (HOST, patch_host), (PROXY, patch_proxy),
                        (MAPS, patch_travel_maps), (TRAVEL, patch_travel_panel),
                        (TRANSITIONS, patch_travel_transition)):
        if path not in entries:
            raise RuntimeError("Missing required RLS source: " + path)
        entries[path] = patch(entries[path].decode("utf-8-sig")).encode("utf-8")
    print("PASS: RLS route coalescing, FRE guard, map readiness and server travel discovery")
