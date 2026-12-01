"""Stage matching client-side Overhaul-only server handshake.

Requires scripts/careermp_040_server.py and the dedicated RLS mode adapter.
No standalone CareerMP support is included.
"""
from __future__ import annotations

CLIENT = "lua/ge/extensions/careerMPEnabler.lua"

def patch_client_handshake(entries: dict[str, bytes]) -> None:
    if CLIENT not in entries:
        raise RuntimeError("CareerMP enabler missing")
    source = entries[CLIENT].decode("utf-8").replace("\r\n", "\n")
    marker = "-- CareerMP040 negotiated Overhaul-only session"
    if marker in source:
        return

    anchor = "local function rxCareerSync(data)"
    prelude = '''-- CareerMP040 negotiated Overhaul-only session
local modeConfirmed = false
local modeReadySent = false
local mapServers
local mapAdmissionBlocked = false
local function blockMapAdmission(reason)
  if not mapAdmissionBlocked then
    log("E", logTag, "CareerMP040 career map admission blocked: " .. tostring(reason))
    guihooks.trigger("toastrMsg", {type="error", title="Career map unavailable", msg=tostring(reason)})
  end
  mapAdmissionBlocked = true
  return false
end

-- Called at the final profile-selection boundary, before RLS can mutate a save.
function M.checkSavedCareerMap(profile)
  if mapAdmissionBlocked then return false end
  local net = MPCoreNetwork
  local expected = net and net.careerMP040RedirectExpected and net.careerMP040RedirectExpected()
  if not mapServers and not expected then return true end
  if not mapServers then return blockMapAdmission("Destination has no valid map directory.") end
  if type(profile) ~= "string" or not profile:match("^[A-Za-z0-9][A-Za-z0-9_-]*$") then
    return blockMapAdmission("Invalid career profile name.")
  end
  if expected and (expected.profile ~= profile or expected.map ~= mapServers.currentMap) then
    return blockMapAdmission("Destination map or selected career profile differs from redirect. Check serverSaveName and profile settings.")
  end
  local saves = overhaul_career_saveSystem
  if not saves or type(saves.getSaveRootDirectory) ~= "function" or type(saves.getNewestSave) ~= "function" then
    return blockMapAdmission("RLS save lookup is unavailable.")
  end
  local root = saves.getSaveRootDirectory()
  if type(root) ~= "string" or root == "" then
    return blockMapAdmission("RLS save root is unavailable.")
  end
  local profilePath = root:gsub("/+$", "") .. "/" .. profile
  if not FS:directoryExists(profilePath) then
    if expected then return blockMapAdmission("Redirected career profile is missing; will not create a new save.") end
    return true -- genuine new career
  end
  local ok, slot = pcall(saves.getNewestSave, profilePath)
  if not ok or type(slot) ~= "string" or slot == "" then
    return blockMapAdmission("Existing profile has no valid committed save; will not overwrite it.")
  end
  local readOk, general = pcall(jsonReadFile, slot .. "/career/general.json")
  local level = readOk and type(general) == "table" and general.level
  if type(level) ~= "string" or not level:match("^[%w_%-]+$") then
    return blockMapAdmission("Cannot identify the saved career map.")
  end
  if level == mapServers.currentMap then return true end
  if expected then return blockMapAdmission("Saved map still differs after redirect; automatic retry stopped.") end
  local target = mapServers.maps[level]
  if type(target) ~= "table" then
    return blockMapAdmission("Career is saved on " .. level .. ", which is not enabled in this server's map directory.")
  end
  if not net or type(net.careerMP040QueueRedirect) ~= "function" then
    return blockMapAdmission("Career is saved on " .. level .. ". Update the patched BeamMP client or connect there manually.")
  end
  local accepted = net.careerMP040QueueRedirect(level, target.address, target.port, target.name, profile)
  if not accepted then
    return blockMapAdmission("Could not safely redirect to " .. level .. ". Connect there manually.")
  end
  mapAdmissionBlocked = true
  log("I", logTag, "CareerMP040 saved career map redirect: " .. mapServers.currentMap .. " -> " .. level)
  return false
end
-- Read-only snapshot of the directory advertised by the connected server.
function M.getMapServers()
  if modeConfirmed and mapServers and MPCoreNetwork and MPCoreNetwork.isMPSession
    and MPCoreNetwork.isMPSession() then return deepcopy(mapServers) end
end

local function rxCareerModeReadyAck(data)
  local ok, payload = pcall(jsonDecode, data)
  if not ok or type(payload) ~= "table" or payload.protocol ~= 1
      or payload.mode ~= "overhaul" or payload.active ~= true then
    log("E", logTag, "CareerMP040 received invalid ready acknowledgement")
    return
  end
  -- Keep restart travel recovery until the destination acknowledges activation.
  if modeReadySent and MPCoreNetwork and MPCoreNetwork.careerMP040CompleteRedirect then
    MPCoreNetwork.careerMP040CompleteRedirect()
  end
  log("I", logTag, "CareerMP040 server acknowledged RLS career activation")
end

-- Expose the server-negotiated state to the RLS startup guard.
-- Unlike careerMP_compat, this only returns true after rxCareerModeConfig.
function M.isOverhaulModeNegotiated()
  return modeConfirmed == true
end

local function rxCareerModeConfig(data)
  local ok, payload = pcall(jsonDecode, data)
  if not ok or type(payload) ~= "table" or payload.protocol ~= 1 or payload.mode ~= "overhaul" then
    log("E", logTag, "RLS Overhaul session refused by server")
    return
  end
  mapServers = nil
  local directory = payload.mapServers
  if type(directory) == "table" and directory.version == 1
    and type(directory.maps) == "table" and type(directory.currentMap) == "string"
    and type(directory.maps[directory.currentMap]) == "table" then
    local server = MPCoreNetwork and MPCoreNetwork.getCurrentServer and MPCoreNetwork.getCurrentServer()
    local level = server and type(server.map) == "string" and server.map:match("^/?levels/([^/]+)/")
    if level == directory.currentMap then
      mapServers = deepcopy(directory)
      log("I", logTag, "CareerMP040 map directory received; currentMap=" .. directory.currentMap)
    else
      log("W", logTag, "CareerMP040 map directory currentMap does not match connected server map")
    end
  end
  modeConfirmed = true
  log("I", logTag, "CareerMP040 mode negotiation accepted; requesting career sync")
  TriggerServerEvent("careerSyncRequested", "")
end

-- CareerMP040: wait for the complete RLS package and multiplayer-safe shell.
-- Deferring the pending start does not change the negotiated server protocol.
local rlsWaitLogged = false
local function careerMP040RlsReady()
  if not modeConfirmed then return false end
  local fsReady = FS and type(FS.fileExists) == "function"
    and FS:fileExists("/lua/ge/extensions/overhaul/career/saveSystem.lua")
    and FS:fileExists("/lua/ge/extensions/overhaul/shell/gameMode.lua")
  local mode = type(extensions) == "table" and rawget(extensions, "overhaul_shell_gameMode")
  local ready = fsReady and type(mode) == "table"
    and type(mode.start) == "function" and mode.careerMPVehicleSafety == true
  if not ready and not rlsWaitLogged then
    log("I", logTag, "CareerMP040 waiting for RLS mount and protected game mode")
    rlsWaitLogged = true
  elseif ready and rlsWaitLogged then
    log("I", logTag, "CareerMP040 RLS ready, resuming deferred activation")
    rlsWaitLogged = false
  end
  return ready
end

-- The old worldReadyState can survive a connection reset. Require a
-- real level mission to exist before resending negotiation. In particular,
-- 248+ BeamMP resources may take minutes to activate before the map loads.
local function careerMP040MissionLoaded()
  if worldReadyState ~= 2 or not (MPGameNetwork and MPCoreNetwork) then return false end
  if not MPCoreNetwork.isMPSession or not MPCoreNetwork.isMPSession()
      or not MPCoreNetwork.isGoingMPSession or MPCoreNetwork.isGoingMPSession()
      or not MPGameNetwork.launcherConnected or not MPGameNetwork.launcherConnected() then return false end
  if type(getMissionFilename) ~= "function" then return false end
  local ok, mission = pcall(getMissionFilename)
  if not ok or type(mission) ~= "string" or mission == "" then return false end
  local level = mission:match("^/?levels/([^/]+)/")
  local server = MPCoreNetwork.getCurrentServer and MPCoreNetwork.getCurrentServer()
  if not level or type(server) ~= "table" or type(server.map) ~= "string"
      or server.map:gsub("^/", "") ~= mission:gsub("^/", "") then return false end
  if not (scenetree and scenetree.findObject and scenetree.findObject("MissionGroup")) then return false end
  if not (FS and type(FS.fileExists) == "function" and FS:fileExists(mission)) then return false end
  if level:match("^rls_") then
    local proxy = overhaul_world_levelProxy
    if not proxy or type(proxy.careerMP040MapReady) ~= "function" then return false end
    local proxyOk, ready = pcall(proxy.careerMP040MapReady, level)
    if not proxyOk or ready ~= true then return false end
  end
  return true
end

-- All initial and recovery hello paths share the same mission/transport gate.
local helloCooldown = 0
local function careerMP040SendHello()
  if modeConfirmed or not careerMP040MissionLoaded() or helloCooldown > 0
      or type(TriggerServerEvent) ~= "function" then return false end
  helloCooldown = 5
  TriggerServerEvent("careerModeHello", jsonEncode({ protocol = 1, mode = "overhaul" }))
  log("I", logTag, "CareerMP040 hello sent after valid mission and BeamMP transport")
  return true
end

local reconnectHelloElapsed = 0
local reconnectWaitLogged = false
local function careerMP040ReconnectHello(dtReal)
  helloCooldown = math.max(0, helloCooldown - (tonumber(dtReal) or 0))
  if modeConfirmed then
    reconnectHelloElapsed = 0
    reconnectWaitLogged = false
    return
  end
  -- A stale worldReadyState is not proof BeamMP finished resource sync.
  if not careerMP040MissionLoaded() then
    reconnectHelloElapsed = 0
    if not reconnectWaitLogged then
      log("I", logTag, "CareerMP040 holding retry hello until BeamMP level mission is mounted")
      reconnectWaitLogged = true
    end
    return
  end
  if reconnectWaitLogged then
    log("I", logTag, "CareerMP040 level mission available; retry hello re-enabled")
    reconnectWaitLogged = false
  end
  reconnectHelloElapsed = reconnectHelloElapsed + (tonumber(dtReal) or 0)
  if reconnectHelloElapsed < 8 then return end
  reconnectHelloElapsed = 0
  log("I", logTag, "CareerMP040 hello send: worldReady=" .. tostring(worldReadyState)
    .. " MPGameNetwork=" .. type(MPGameNetwork)
    .. " MPCoreNetwork=" .. type(MPCoreNetwork)
    .. " TriggerServerEvent=" .. type(TriggerServerEvent))
  careerMP040SendHello()
end

local function sendOverhaulReady()
  if modeReadySent or not careerMPActive then return end
  local mode = type(extensions) == "table" and rawget(extensions, "overhaul_shell_gameMode")
  local career = type(extensions) == "table" and rawget(extensions, "overhaul_career_career")
  if not (mode and type(mode.isActive) == "function" and mode.isActive()
      and career and type(career.isActive) == "function" and career.isActive()) then return end
  TriggerServerEvent("careerModeReady", jsonEncode({ protocol = 1, mode = "overhaul", active = true }))
  modeReadySent = true
  log("I", logTag, "RLS Overhaul mode confirmed active to CareerMP server")
end

'''
    if source.count(anchor) != 1:
        raise RuntimeError("CareerMP sync handler anchor changed")
    source = source.replace(anchor, prelude + anchor, 1)
    # User-provided CareerMP.zip employs requestCareerSync(), plus a jobsystem
    # recovery request. Route BOTH through mode negotiation before sync.
    if 'local function requestCareerSync(reason)' in source:
        old = 'TriggerServerEvent("careerSyncRequested", "")'
        # The inserted rxCareerModeConfig handler contains the one *allowed*
        # careerSyncRequested send; do not replace that server-response step.
        pre, post = source.split("local function rxCareerSync(data)", 1)
        if post.count(old) != 2:
            raise RuntimeError(f"Custom CareerMP sync event call sites changed (found {post.count(old)})")
        post = post.replace(
            old,
            'careerMP040SendHello()',
        )
        source = pre + "local function rxCareerSync(data)" + post
        hook = '\tAddEventHandler("rxCareerSync", rxCareerSync)'
        if source.count(hook) != 1:
            raise RuntimeError("Custom CareerMP event registry changed")
        source = source.replace(hook, '\tAddEventHandler("rxCareerModeConfig", rxCareerModeConfig)\n\tAddEventHandler("rxCareerModeReadyAck", rxCareerModeReadyAck)\n' + hook, 1)
        tick = '''local function onUpdate(dtReal, dtSim, dtRaw)
\tprocessPendingCareerStart(dtReal)'''
        if source.count(tick) != 1:
            raise RuntimeError("Custom CareerMP update callback changed")
        source = source.replace(tick, '''local function onUpdate(dtReal, dtSim, dtRaw)
  careerMP040ReconnectHello(dtReal)
  sendOverhaulReady()
  if mapAdmissionBlocked or not careerMP040MissionLoaded() or not careerMP040RlsReady() then return end
  -- RLS accepts the start request before its job-based profile activation
  -- completes. Do not invoke CareerMP's retry worker during that interval.
  local rlsMode = type(extensions) == "table" and rawget(extensions, "overhaul_shell_gameMode")
  local rlsCareer = type(extensions) == "table" and rawget(extensions, "overhaul_career_career")
  if rlsMode and type(rlsMode.isActive) == "function" and rlsMode.isActive()
      and not (rlsCareer and type(rlsCareer.isActive) == "function" and rlsCareer.isActive()) then
    return
  end
\tprocessPendingCareerStart(dtReal)''', 1)
        leave = '''\tcareerMPActive = false
\tsyncRequested = false'''
        if source.count(leave) != 1:
            raise RuntimeError("Custom CareerMP disconnect state changed")
        source = source.replace(leave, '''\tcareerMPActive = false
\tsyncRequested = false
  modeConfirmed = false
  modeReadySent = false
  mapServers = nil
  mapAdmissionBlocked = false
  reconnectHelloElapsed = 0
  helloCooldown = 0''', 1)
        sync = '''local function rxCareerSync(data)
\tclientConfig = jsonDecode(data)'''
        if source.count(sync) != 1:
            raise RuntimeError("Custom CareerMP rxCareerSync changed")
        source = source.replace(sync, '''local function rxCareerSync(data)
  if not modeConfirmed then
    log("E", logTag, "Ignoring sync before RLS Overhaul mode negotiation")
    return
  end
\tclientConfig = jsonDecode(data)''', 1)
        entries[CLIENT] = source.encode("utf-8")
        return

    old = '''\t\tTriggerServerEvent("careerSyncRequested", "")
\t\tsyncRequested = true'''
    new = '''\t\tif careerMP040SendHello() then syncRequested = true end'''
    if source.count(old) != 1:
        raise RuntimeError("CareerMP world ready handshake changed")
    source = source.replace(old, new, 1)
    hook = '\tAddEventHandler("rxCareerSync", rxCareerSync)'
    if source.count(hook) != 1:
        raise RuntimeError("CareerMP event registration changed")
    source = source.replace(hook, '\tAddEventHandler("rxCareerModeConfig", rxCareerModeConfig)\n\tAddEventHandler("rxCareerModeReadyAck", rxCareerModeReadyAck)\n' + hook, 1)
    tick = '''local function onUpdate(dtReal, dtSim, dtRaw)
\tif worldReadyState ~= 2 or not clientConfig then return end'''
    if source.count(tick) != 1:
        raise RuntimeError("CareerMP frame callback changed")
    source = source.replace(tick, '''local function onUpdate(dtReal, dtSim, dtRaw)
  careerMP040ReconnectHello(dtReal)
  sendOverhaulReady()
  if mapAdmissionBlocked or not careerMP040MissionLoaded() or not careerMP040RlsReady() then return end
  -- RLS accepts the start request before its job-based profile activation
  -- completes. Do not invoke CareerMP's retry worker during that interval.
  local rlsMode = type(extensions) == "table" and rawget(extensions, "overhaul_shell_gameMode")
  local rlsCareer = type(extensions) == "table" and rawget(extensions, "overhaul_career_career")
  if rlsMode and type(rlsMode.isActive) == "function" and rlsMode.isActive()
      and not (rlsCareer and type(rlsCareer.isActive) == "function" and rlsCareer.isActive()) then
    return
  end
\tif worldReadyState ~= 2 or not clientConfig then return end''', 1)
    leave = '''\tcareerMPActive = false
\tsyncRequested = false'''
    if source.count(leave) != 1:
        raise RuntimeError("CareerMP disconnect state changed")
    source = source.replace(leave, '''\tcareerMPActive = false
\tsyncRequested = false
  modeConfirmed = false
  modeReadySent = false
  mapServers = nil
  mapAdmissionBlocked = false
  reconnectHelloElapsed = 0
  helloCooldown = 0''', 1)
    sync = '''local function rxCareerSync(data)
\tclientConfig = jsonDecode(data)'''
    if source.count(sync) != 1:
        raise RuntimeError("CareerMP sync entry changed")
    source = source.replace(sync, '''local function rxCareerSync(data)
  if not modeConfirmed then
    log("E", logTag, "Ignoring career sync before Overhaul mode negotiation")
    return
  end
\tclientConfig = jsonDecode(data)''', 1)
    entries[CLIENT] = source.encode("utf-8")
