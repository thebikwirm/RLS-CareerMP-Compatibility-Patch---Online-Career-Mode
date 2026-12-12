"""Prepare a separate BeamMP test ZIP with upstream loading-performance PRs.
Fetches the exact reviewed commits, applies their diffs to the installed client
ZIP, and leaves the installed ZIP and server untouched. Requires Git and Python.
"""
from __future__ import annotations
import argparse
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path

UPSTREAM = "https://github.com/BeamMP/BeamMP.git"
PRS = (
    (1026, "7d9e4327df374e2f0f693d25c70a4a74fbe97d4a"),
    (1027, "b0fa99158d9c118565be8991d33f22869052571d"),
    (1028, "8e9d735624fe37cdeeb21338fd66143a7638bc08"),
)
FILES = {"lua/ge/extensions/MPModManager.lua",
         "lua/ge/extensions/MPCoreNetwork.lua"}
LAUNCHER = "https://github.com/awagoner2019/BeamMP-Launcher.git"

def git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(root), *args])

def resolve_client_zip(source: Path) -> Path:
    """Accept a ZIP or a directory; identify the client by its Lua entries."""
    def is_client(path: Path) -> bool:
        try:
            with zipfile.ZipFile(path) as archive:
                return FILES <= set(archive.namelist())
        except (OSError, zipfile.BadZipFile):
            return False

    if source.is_file():
        if not is_client(source):
            raise RuntimeError(f"Not a BeamMP client ZIP: {source}")
        return source
    if not source.is_dir():
        raise RuntimeError(f"Path does not exist: {source}")
    matches = [p for p in source.rglob("*")
               if p.is_file() and p.suffix.lower() == ".zip" and is_client(p)]
    if not matches:
        raise RuntimeError(f"No ZIP containing both BeamMP Lua modules found in {source}. "
                           "Check the launcher installation or start BeamMP once.")
    if len(matches) != 1:
        raise RuntimeError("Multiple BeamMP client ZIPs found; specify the exact stock archive:\n"
                           + "\n".join(str(p) for p in matches))
    return matches[0]

def prepare(source: Path, out: Path) -> None:
    source = resolve_client_zip(source)
    print(f"Detected BeamMP client: {source.resolve()}", flush=True)
    if source.resolve() == out.resolve() or out.exists():
        raise RuntimeError("Output must be a new ZIP; existing files are not overwritten.")
    with tempfile.TemporaryDirectory(prefix="beammp-perf-") as tmp:
        root = Path(tmp)
        fetch = root / "upstream"
        fetch.mkdir()
        git(fetch, "init", "--quiet")
        work = root / "client"
        work.mkdir()
        git(work, "init", "--quiet")
        with zipfile.ZipFile(source) as original:
            if len(original.namelist()) != len(set(original.namelist())):
                raise RuntimeError("Input ZIP contains duplicate entries.")
            for name in FILES:
                path = work / name
                path.parent.mkdir(parents=True, exist_ok=True)
                data = original.read(name)
                path.write_bytes(data.replace(b"\r\n", b"\n"))
            for number, sha in PRS:
                print(f"Fetching PR #{number} ({sha[:12]})", flush=True)
                git(fetch, "fetch", "--quiet", "--no-tags", "--depth=2", UPSTREAM,
                    f"refs/pull/{number}/head")
                git(fetch, "cat-file", "-e", sha + "^{commit}")
                if git(fetch, "rev-parse", "FETCH_HEAD").decode().strip() != sha:
                    raise RuntimeError(f"PR #{number} changed; refusing unreviewed revision")
                changed = set(git(fetch, "diff-tree", "--no-commit-id", "--name-only",
                                  "-r", sha).decode().splitlines())
                if not changed or not changed <= FILES:
                    raise RuntimeError(f"Unexpected files changed in PR #{number}: {changed}")
                patch = root / f"pr-{number}.patch"
                patch.write_bytes(git(fetch, "show", "--format=", "--no-ext-diff",
                                      "--binary", sha))
                git(work, "apply", "--check", str(patch))
                git(work, "apply", str(patch))
                print(f"Applied PR #{number}", flush=True)
            out.parent.mkdir(parents=True, exist_ok=True)
            staged = root / "BeamMP.zip"
            with zipfile.ZipFile(staged, "w") as archive:
                for entry in original.infolist():
                    data = ((work / entry.filename).read_bytes()
                            if entry.filename in FILES else original.read(entry))
                    archive.writestr(entry, data)
            with zipfile.ZipFile(staged) as check:
                if check.testzip():
                    raise RuntimeError("Output ZIP failed CRC validation.")
                for name in FILES:
                    if check.read(name) != (work / name).read_bytes():
                        raise RuntimeError(f"Output verification failed for {name}")
            import shutil
            with out.open("xb") as target, staged.open("rb") as stream:
                shutil.copyfileobj(stream, target)
    print(f"Test ZIP: {out.resolve()}")
    print("No installed files were changed. Close BeamNG before replacing the original archive.")
    print(f"Install the generated ZIP under the EXACT original filename: {source.name}")
    print(f"Original destination: {source.resolve()}")
    print("Back up the stock ZIP outside mods; launcher updates may overwrite the test ZIP.")

def patch_map_readiness(source: str) -> str:
    """Gate only RLS proxy missions, keep launcher heartbeats alive while waiting."""
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    if "-- CareerMP040 wait for RLS proxy mount" in source:
        return source
    def replace(old: str, new: str) -> None:
        nonlocal source
        if source.count(old) != 1:
            raise RuntimeError("Unexpected MPCoreNetwork map-load anchor: " + old[:100])
        source = source.replace(old, new, 1)

    replace('local function loadLevel(map)', '''-- CareerMP040 wait for RLS proxy mount
local pendingProxyMap
local pendingProxyServer
local pendingProxyElapsed = 0
local pendingProxyPoll = 0
local pendingProxyReason

local function proxyLevelId(map)
    if type(map) ~= "string" then return nil end
    return map:match("^/?levels/(rls_[%w_%-]+)/info%.json$")
end

local function missionGroupPresent()
    return scenetree and scenetree.findObject and scenetree.findObject("MissionGroup") ~= nil
end

local function proxyReady(level)
    local proxy = overhaul_world_levelProxy
    if not proxy or type(proxy.careerMP040MapReady) ~= "function" then
        return false, "waiting for patched RLS level proxy"
    end
    local ok, ready, reason = pcall(proxy.careerMP040MapReady, level)
    if not ok then return false, tostring(ready) end
    return ready == true, reason
end

local function loadLevel(map)''')
    replace('if getMissionFilename() == map then --or string.match(getMissionFilename(), parsedMapName) then',
            'if getMissionFilename() == map and (not proxyLevelId(map) or missionGroupPresent()) then -- reuse only a real mission')
    anchor = "-- VV============= OTHERS =============VV"
    replace(anchor, '''local function receiveMap(map)
    local level = proxyLevelId(map)
    if not level then loadLevel(map); return end
    if not isGoingMpSession or not currentServer or status ~= "LoadingMap" then
        log("W", "CareerMP040", "Ignoring map packet outside map-request phase")
        return
    end
    pendingProxyMap, pendingProxyServer = map, currentServer
    pendingProxyElapsed, pendingProxyPoll = 0, 0
    pendingProxyReason = nil
    status = "WaitingForRLSMap"
    log("I", "CareerMP040", "Waiting for generated RLS mission: " .. map)
    UI.updateLoading("lPreparing RLS map from installed level...")
end

local function pollProxyMap(dt)
    if not pendingProxyMap then return end
    if not isGoingMpSession or currentServer ~= pendingProxyServer
        or status ~= "WaitingForRLSMap" then
        pendingProxyMap, pendingProxyServer = nil, nil
        return
    end
    pendingProxyElapsed = pendingProxyElapsed + math.max(0, tonumber(dt) or 0)
    pendingProxyPoll = pendingProxyPoll + math.max(0, tonumber(dt) or 0)
    if pendingProxyPoll < 0.2 then return end
    pendingProxyPoll = 0
    local map = pendingProxyMap
    local ready, reason = proxyReady(proxyLevelId(map))
    if not ready and tostring(reason) ~= pendingProxyReason then
        pendingProxyReason = tostring(reason)
        log("W", "CareerMP040", "RLS map waiting: " .. map .. "; " .. pendingProxyReason)
    end
    if ready then
        pendingProxyMap, pendingProxyServer = nil, nil
        log("I", "CareerMP040", "RLS mission ready; loading " .. map)
        loadLevel(map)
    elseif pendingProxyElapsed >= 120 then
        pendingProxyMap, pendingProxyServer = nil, nil
        log("E", "CareerMP040", "RLS map readiness timed out: " .. map .. "; " .. tostring(reason))
        M.leaveServer(false)
        UI.updateLoading("lRLS map preparation failed. See beamng.log.")
    end
end

''' + anchor)
    # The pending request already belongs to one server object and one
    # loading phase. Polling cancels it when either changes, so no dependency
    # on the version-specific declaration or signature of leaveServer.
    updates = list(re.finditer(
        r"(?m)^([ \t]*)(?:local[ \t]+function[ \t]+onUpdate|onUpdate[ \t]*=[ \t]*function)"
        r"[ \t]*\([ \t]*([A-Za-z_]\w*)[ \t]*(?:,[^\n)]*)?\)[ \t]*(?:--[^\n]*)?$",
        source))
    if len(updates) != 1:
        raise RuntimeError(f"Unexpected MPCoreNetwork onUpdate signature (matches={len(updates)}): "
                           + repr([line.strip() for line in source.splitlines()
                                   if "onUpdate" in line][:8]))
    update = updates[0]
    source = source[:update.end()] + "\n" + update.group(1) + "\tpollProxyMap(" + update.group(2) + ")" + source[update.end():]
    # The audited map packet dispatch invokes loadLevel(params) exactly once.
    # Match just that call so spacing/comments on the handler do not matter.
    calls = list(re.finditer(r"\bloadLevel[ \t]*\([ \t]*params[ \t]*\)", source))
    if len(calls) != 1:
        raise RuntimeError(f"Unexpected MPCoreNetwork map dispatch (matches={len(calls)}): "
                           + repr([line.strip() for line in source.splitlines()
                                   if "Received Map" in line or "loadLevel(" in line][:8]))
    call = calls[0]
    source = source[:call.start()] + "receiveMap(params)" + source[call.end():]
    return source

def patch_vehicle_paints(source: str) -> str:
    """Prevent non-finite paint values from overflowing the server JSON parser."""
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    marker = "-- CareerMP040 finite network paint values"
    if marker in source:
        return source
    anchor = "local function sendVehicleSpawn(gameVehicleID)"
    if source.count(anchor) != 1:
        raise RuntimeError("Unexpected MPVehicleGE spawn declaration")
    # Correct only invalid numeric values. Preserve every finite paint field,
    # including HDR color values, and do not edit the source mod or PC file.
    helper = """-- CareerMP040 finite network paint values
local function careerMP040FinitePaints(paints)
  local corrected = 0
  local function finite(value, default)
    if type(value) == "number" and (value ~= value or value == math.huge or value == -math.huge) then
      corrected = corrected + 1
      return default
    end
    return value
  end
  local defaults = {metallic = 0, roughness = 0.5, clearcoat = 0, clearcoatRoughness = 0.5}
  local result = deepcopy(paints)
  for _, paint in pairs(result or {}) do
    if type(paint) == "table" then
      for field, default in pairs(defaults) do
        paint[field] = finite(paint[field], default)
      end
      if type(paint.baseColor) == "table" then
        for index, value in pairs(paint.baseColor) do
          paint.baseColor[index] = finite(value, 1)
        end
      end
    end
  end
  if corrected > 0 then
    log("W", "CareerMP040", "Corrected " .. tostring(corrected) .. " non-finite network paint values")
  end
  return result
end

"""
    source = source.replace(anchor, helper + anchor, 1)
    old = "vehicleTable.vcf.paints = MPHelpers.getColorsFromVehObj(veh)"
    if source.count(old) != 2:
        raise RuntimeError("Unexpected MPVehicleGE spawn/edit paint extraction")
    source = source.replace(old, "vehicleTable.vcf.paints = careerMP040FinitePaints(MPHelpers.getColorsFromVehObj(veh))")
    old = "jsonEncode(paintData)"
    if source.count(old) != 1:
        raise RuntimeError("Unexpected MPVehicleGE paint update encoding")
    return source.replace(old, "jsonEncode(careerMP040FinitePaints(paintData))", 1)

def patch_safe_leave(network: str, manager: str) -> tuple[str, str]:
    """Keep the career and its resources alive until the native stop completes."""
    network = network.replace("\r\n", "\n")
    manager = manager.replace("\r\n", "\n")
    marker = "-- CareerMP040 orderly career leave"
    if marker in network and marker in manager:
        return network, manager
    if marker in network or marker in manager:
        raise RuntimeError("Partially applied orderly leave patch")
    def replace(text, old, new):
        if text.count(old) != 1:
            raise RuntimeError("Unexpected orderly leave anchor: " + old[:100])
        return text.replace(old, new, 1)

    # Declare state before connectToServer so both entry points share it.
    network = replace(network, "local function connectToServer(ip, port, name, skipModWarning)",
        """-- CareerMP040 orderly career leave
local careerLeavePhase
local careerLeaveStarted
local careerLeaveWarned
M.careerMP040IsLeaving = function() return careerLeavePhase ~= nil end
M.careerMP040DefersCleanup = function() return careerLeavePhase == "cleanup" end

local function connectToServer(ip, port, name, skipModWarning)
    if careerLeavePhase then
        log("W", "CareerMP040", "Connect refused while career leave is in progress")
        return
    end""")
    declaration = list(re.finditer(r"(?m)^([ \t]*)(?:local[ \t]+function[ \t]+leaveServer|leaveServer[ \t]*=[ \t]*function)[ \t]*\([ \t]*([A-Za-z_]\w*)[ \t]*\)[ \t]*(?:--[^\n]*)?$", network))
    if len(declaration) != 1:
        raise RuntimeError("Unexpected BeamMP leaveServer declaration")
    match = declaration[0]
    arg = match.group(2)
    guard = """
    if careerLeavePhase and careerLeavePhase ~= "ready" then return end
    if careerLeavePhase == "ready" then
        careerLeavePhase = "cleanup"
    elseif ARG == true and isMpSession then
        local mode = overhaul_shell_gameMode
        if mode and type(mode.isActive) == "function" and mode.isActive() then
            careerLeavePhase = "saving"
            careerLeaveStarted = os.time()
            careerLeaveWarned = false
            log("I", "CareerMP040", "Leave requested; finishing RLS career before disconnect")
            local ok, result, reason = pcall(mode.stop)
            if not ok or (result == false and reason ~= "save_pending") then
                careerLeavePhase = nil
                log("E", "CareerMP040", "Career stop refused: " .. tostring(ok and reason or result))
                guihooks.trigger("toastrMsg", {type="error", title="Leave cancelled", msg="Career could not stop safely. Check the log."})
            end
            return
        end
    end""".replace("ARG", arg)
    network = network[:match.end()] + guard + network[match.end():]
    # Keep the standard disconnect and leave hooks, but postpone the destructive
    # mod cleanup to the engine's game-mode exit continuation.
    # The upstream file also contains a commented-out assignment with the
    # same text. Match only the executable assignment, not that comment.
    callbacks = list(re.finditer(
        r"(?m)^([ \t]*)callback = function\(\) MPModManager\.reloadLuaReloadWithDelay\(\) end[ \t]*(?:--[^\n]*)?$",
        network))
    if len(callbacks) != 1:
        raise RuntimeError(f"Unexpected orderly leave callback assignment (matches={len(callbacks)})")
    callback = callbacks[0].group(0)
    network = replace(network, callback, callbacks[0].group(1) + """callback = function()
        if careerLeavePhase == "cleanup" then
            log("I", "CareerMP040", "Game mode ended; cleaning multiplayer resources")
            local ok, err = pcall(MPModManager.cleanUpSessionMods)
            if not ok then
                log("E", "CareerMP040", "Resource cleanup failed: " .. tostring(err))
                guihooks.trigger("toastrMsg", {type="error", title="Restart required", msg="Close BeamNG before reconnecting."})
                return
            end
            careerLeavePhase = nil
        end
        MPModManager.reloadLuaReloadWithDelay()
    end""")
    anchor = "pollProxyMap("
    # patch_map_readiness already installed this poll in onUpdate.
    updates = list(re.finditer(r"(?m)^([ \t]*)pollProxyMap\([A-Za-z_]\w*\)[ \t]*$", network))
    if len(updates) != 1:
        raise RuntimeError("Missing BeamMP map polling anchor for orderly leave")
    m = updates[0]
    code = """
    if careerLeavePhase == "saving" then
        local mode = overhaul_shell_gameMode
        local career = overhaul_career_career
        if mode and type(mode.isActive) == "function" and not mode.isActive()
            and (not career or not career.isActive or not career.isActive()) then
            careerLeavePhase = "ready"
            M.leaveServer(true)
        elseif not careerLeaveWarned and os.time() - careerLeaveStarted >= 60 then
            careerLeaveWarned = true
            log("W", "CareerMP040", "Still waiting for career stop; refusing to unload active career")
            guihooks.trigger("toastrMsg", {type="warning", title="Waiting for career save", msg="Career has not stopped. Check save errors before closing the game."})
        end
    end"""
    network = network[:m.end()] + code + network[m.end():]
    manager = replace(manager, "cleanUpSessionMods() -- removes any leftover session mods",
        """-- CareerMP040 orderly career leave
        if not (MPCoreNetwork.careerMP040DefersCleanup and MPCoreNetwork.careerMP040DefersCleanup()) then
            cleanUpSessionMods() -- removes any leftover session mods
        else
            log("I", "CareerMP040", "Deferring resource cleanup until game mode ends")
        end""")
    return network, manager

def patch_map_redirect(network: str) -> str:
    """One-shot join redirect, carried through the orderly leave Lua reload."""
    marker = "-- CareerMP040 saved-map redirect"
    if marker in network:
        return network

    def replace(old: str, new: str) -> None:
        nonlocal network
        if network.count(old) != 1:
            raise RuntimeError("Unexpected map redirect anchor: " + old[:100])
        network = network.replace(old, new, 1)

    replace("local careerLeaveWarned\n", """local careerLeaveWarned
-- CareerMP040 saved-map redirect
local careerRedirect
local careerRedirectConnecting = false
local function validCareerRedirect(r)
    return type(r) == "table" and type(r.map) == "string" and #r.map <= 100
        and r.map:match("^[%w_%-]+$")
        and type(r.address) == "string" and #r.address <= 253
        and r.address:match("^[%w%.%-]+$")
        and type(r.port) == "number" and r.port % 1 == 0 and r.port >= 1 and r.port <= 65535
        and type(r.name) == "string" and #r.name <= 100
        and type(r.profile) == "string" and r.profile:match("^[A-Za-z0-9][A-Za-z0-9_-]*$")
end
function M.careerMP040QueueRedirect(map, address, port, name, profile)
    if careerRedirect or careerLeavePhase or not isMpSession or isGoingMpSession then return false end
    local mode, career = overhaul_shell_gameMode, overhaul_career_career
    if (mode and mode.isActive and mode.isActive()) or
       (career and career.isActive and career.isActive()) then return false end
    local r = {map=map, address=address, port=port, name=name, profile=profile, stage="queued"}
    if not validCareerRedirect(r) then return false end
    if currentServer and currentServer.map and currentServer.map:match("^/?levels/([^/]+)/") == map then return false end
    if currentServer and tostring(currentServer.ip):lower() == address:lower() and tonumber(currentServer.port) == port then return false end
    careerRedirect = r
    guihooks.trigger("toastrMsg", {type="info", title="Redirecting career", msg="Your saved career is on " .. name .. ". Connecting there."})
    return true
end
function M.careerMP040RedirectExpected()
    if careerRedirect and careerRedirect.stage == "arrival" then return deepcopy(careerRedirect) end
end
function M.careerMP040CompleteRedirect()
    if careerRedirect and careerRedirect.stage == "arrival" then careerRedirect = nil end
end
""")
    replace("local function connectToServer(ip, port, name, skipModWarning)\n",
            """local function connectToServer(ip, port, name, skipModWarning)
    if careerRedirect and not careerRedirectConnecting then
        if careerRedirect.stage ~= "arrival" then
            log("W", "CareerMP040", "Connect refused while saved-map redirect is in progress")
            return
        end
        -- A manual connection is a new attempt, not an automatic redirect loop.
        careerRedirect = nil
    end
""")
    replace("            careerLeavePhase = nil\n        end\n        MPModManager.reloadLuaReloadWithDelay()",
            """            careerLeavePhase = nil
            if careerRedirect and careerRedirect.stage == "leaving" then
                careerRedirect.stage = "reload"
                log("I", "CareerMP040", "Redirect resources cleaned; waiting for Lua reload")
            end
        end
        MPModManager.reloadLuaReloadWithDelay()""")
    # The frame poll runs outside the career start and network event callbacks.
    poll = list(re.finditer(r"(?m)^([ \t]*)pollProxyMap\([A-Za-z_]\w*\)[ \t]*$", network))
    if len(poll) != 1:
        raise RuntimeError("Missing redirect frame polling anchor")
    m = poll[0]
    network = network[:m.end()] + """
    if careerRedirect and careerRedirect.stage == "queued" then
        careerRedirect.stage = "leaving"
        careerLeavePhase = "ready"
        log("I", "CareerMP040", "Redirect leaving wrong-map session before career activation")
        M.leaveServer(true)
        return
    end
    if careerRedirect and careerRedirect.stage == "connect" then
        if launcherConnected and not isMpSession and not isGoingMpSession
            and not missionGroupPresent() then
            local r = careerRedirect
            r.stage = "arrival"
            careerRedirectConnecting = true
            log("I", "CareerMP040", "Redirect connecting to " .. r.map .. " at " .. r.address .. ":" .. tostring(r.port))
            local ok, err = pcall(M.connectToServer, r.address, r.port, r.name, false)
            careerRedirectConnecting = false
            if not ok then
                log("E", "CareerMP040", "Redirect connection failed: " .. tostring(err))
                careerRedirect = nil
            end
            return
        elseif os.time() - careerRedirect.loadedAt > 120 then
            guihooks.trigger("toastrMsg", {type="error", title="Redirect timed out", msg="Connect to " .. careerRedirect.name .. " manually."})
            careerRedirect = nil
        end
    end
""" + network[m.end():]
    replace("isMpSession = isMpSession}", """isMpSession = isMpSession,
            careerRedirect = careerRedirect and (careerRedirect.stage == "reload" or careerRedirect.stage == "arrival") and careerRedirect or nil}""")
    replace("isMpSession = data and data.isMpSession",
            """isMpSession = data and data.isMpSession
    local redirect = data and data.careerRedirect
    if validCareerRedirect(redirect) then
        if redirect.stage == "reload" and not isMpSession then
            careerRedirect = redirect
            careerRedirect.stage = "connect"
            careerRedirect.loadedAt = os.time()
            log("I", "CareerMP040", "Saved-map redirect restored after Lua reload")
        elseif redirect.stage == "arrival" then
            careerRedirect = redirect
        end
    end""")
    # Do not let the original in-session Join shortcut unload all mounted
    # resources and immediately start a new connection. The one-shot redirect
    # reconnects only after its controlled leave/reload.
    replace("if isMpSession then log('W', 'connectToServer', 'Already in an MP Session! Leaving server!') M.leaveServer() end",
            """if isMpSession or isGoingMpSession then
        log("W", "CareerMP040", "Direct join blocked while multiplayer session is active; leave safely first")
        guihooks.trigger("toastrMsg", {type="warning", title="Leave current server first",
            msg="Save and use Leave Server before connecting to another map."})
        return
    end""")
    return network

def patch_prejoin_map_redirect(network: str) -> str:
    """Redirect an explicitly selected existing profile before mounting server mods."""
    marker = "-- CareerMP040 prejoin saved-map redirect"
    if marker in network:
        return network
    anchor = "local function connectToServer(ip, port, name, skipModWarning)"
    if network.count(anchor) != 1:
        raise RuntimeError("Unexpected prejoin connection declaration")
    network = network.replace(anchor, """-- CareerMP040 prejoin saved-map redirect
local function readPrejoinMap(ip, port)
    -- This directory is operator-provisioned, not accepted from arbitrary
    -- server listings. Only consider endpoints listed in this local file.
    local directory = jsonReadFile("/settings/rls_careermp_map_servers.json")
    if type(directory) ~= "table" or directory.version ~= 1 or directory.enabled ~= true
        or type(directory.maps) ~= "table" then return end
    local selected
    for id, entry in pairs(directory.maps) do
        if type(entry) == "table" and entry.enabled ~= false and type(entry.address) == "string"
            and entry.address:lower() == tostring(ip):lower() and entry.port == tonumber(port) then
            if selected then return end -- ambiguous endpoint
            selected = id
        end
    end
    if not selected then return end
    local config = jsonReadFile("/settings/rls_careermp_profile.json")
    -- Server-selected names and new profiles are not known safely before
    -- server negotiation. Only pre-route an explicit existing local save.
    if type(config) ~= "table" or config.mode ~= "existing" then return end
    local profile = config.profileName
    if type(profile) ~= "string" or not profile:match("^[A-Za-z0-9][A-Za-z0-9_-]*$") then return end
    local folder = "/settings/cloud/overhaul/saves/" .. profile
    if not FS:directoryExists(folder) then return end
    local newest, metadata
    local function seq(info)
        local n = info.saveSequence
        if type(n) == "number" and n >= 0 and n < math.huge and n % 1 == 0 then return n end
    end
    local function older(a, b)
        local left, right = seq(a), seq(b)
        if (left ~= nil) ~= (right ~= nil) then return left == nil end
        if left and right and left ~= right then return left < right end
        return a.date < b.date
    end
    for _, slot in pairs(FS:directoryList(folder, false, true) or {}) do
        local info = jsonReadFile(slot .. "/info.json")
        if type(info) == "table" and type(info.date) == "string" and not info.corrupted
            and (not metadata or older(metadata, info)) then
            newest, metadata = slot, info
        end
    end
    if not newest then return end
    local general = jsonReadFile(newest .. "/career/general.json")
    local level = type(general) == "table" and general.level
    if type(level) ~= "string" or level == selected then return end
    local target = directory.maps[level]
    if type(target) ~= "table" or target.enabled == false then return end
    local r = {map=level, address=target.address, port=target.port, name=target.name, profile=profile, stage="arrival"}
    if not validCareerRedirect(r) then return end
    if r.address:lower() == tostring(ip):lower() and r.port == tonumber(port) then return end
    return r
end

local function connectToServer(ip, port, name, skipModWarning)""", 1)
    anchor = "if ip and port then -- Direct connect"
    if network.count(anchor) != 1:
        raise RuntimeError("Unexpected BeamMP direct connection anchor")
    network = network.replace(anchor, """if not careerRedirectConnecting and not careerRedirect and ip and port then
        local ok, r = pcall(readPrejoinMap, ip, port)
        if ok and r then
            careerRedirect = r
            log("I", "CareerMP040", "Prejoin saved-map redirect to " .. r.map .. " at " .. r.address .. ":" .. tostring(r.port))
            guihooks.trigger("toastrMsg", {type="info", title="Career destination", msg="Connecting directly to " .. r.name})
            ip, port, name, skipModWarning = r.address, r.port, r.name, false
        elseif not ok then
            log("W", "CareerMP040", "Prejoin map lookup failed: " .. tostring(r))
        end
    end
    """ + anchor, 1)
    # The in-game hot teardown demonstrably still crashes. Refuse the late
    # auto-redirect and preserve the admission guard instead.
    anchor = '    careerRedirect = r\n    guihooks.trigger("toastrMsg", {type="info", title="Redirecting career", msg="Your saved career is on " .. name .. ". Connecting there."})\n    return true'
    if network.count(anchor) != 1:
        raise RuntimeError("Unexpected late redirect anchor")
    return network.replace(anchor, """    log("W", "CareerMP040", "Late redirect requires a fresh game launch; saved map " .. map .. " at " .. address .. ":" .. tostring(port))
    guihooks.trigger("toastrMsg", {type="error", title="Career on another map",
        msg="Close BeamNG and connect to " .. name .. " (" .. address .. ":" .. tostring(port) .. "). Hot map switching is disabled."})
    return false""", 1)


def seed_local_map_directory(source: Path) -> None:
    """Provision the local prejoin directory from the two operator configs."""
    import json
    import os
    roots = [Path("D:/beamng_server_west"), Path("D:/beamng_server_east")]
    configs = [root / "Resources/Server/CareerMP/config/mapServers.json" for root in roots]
    if not all(p.is_file() for p in configs):
        print("NOTE: no local two-server map directory found; prejoin redirect is not provisioned.")
        return
    try:
        west, east = [json.loads(p.read_text(encoding="utf-8-sig")) for p in configs]
        if not all(isinstance(c, dict) and c.get("version") == 1 and c.get("enabled") is True for c in (west, east)):
            raise ValueError("both server map directories must be enabled, version 1")
        maps = west.get("maps")
        if not isinstance(maps, dict) or maps != east.get("maps") or west.get("currentMap") == east.get("currentMap"):
            raise ValueError("server map directories must agree and have distinct currentMap values")
        if not all(isinstance(maps.get(c.get("currentMap")), dict) and maps[c["currentMap"]].get("enabled") is not False for c in (west, east)):
            raise ValueError("missing or disabled current map")
        mod_root = next((p for p in source.parents if p.name.lower() == "mods"), None)
        if mod_root is None:
            raise ValueError("installed client is not inside the user mods directory")
        settings = mod_root.parent / "settings"
        settings.mkdir(parents=True, exist_ok=True)
        target = settings / "rls_careermp_map_servers.json"
        # Explicit local installer provision; no remote or third-party directory.
        payload = {"version": 1, "enabled": True, "maps": maps}
        if target.exists():
            if json.loads(target.read_text(encoding="utf-8-sig")) != payload:
                print(f"NOTE: preserving existing {target}; review or remove it to regenerate from your servers.")
            else:
                print(f"Prejoin map directory already current: {target}")
            return
        with target.open("x", encoding="utf-8") as out:
            json.dump(payload, out, indent=4)
            out.write("\n")
        print(f"Provisioned prejoin map directory: {target}")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"NOTE: prejoin map directory not provisioned: {exc}")

def patch_intentional_map_travel(network: str) -> str:
    """Restart-based handoff: no hot resource unload, no direct edits to saves."""
    marker = "-- CareerMP040 committed map travel"
    if marker in network:
        return network

    def replace(old: str, new: str) -> None:
        nonlocal network
        if network.count(old) != 1:
            raise RuntimeError("Unexpected intentional travel anchor: " + old[:100])
        network = network.replace(old, new, 1)

    replace("local function readPrejoinMap(ip, port)", """-- CareerMP040 committed map travel
local travelFile = "/settings/rls_careermp_pending_travel.json"
local travelExiting = false
local travelStartupChecked = false
local travelTicket

local function readTravelTicket()
    if not FS:fileExists(travelFile) then return end
    local ok, r = pcall(jsonReadFile, travelFile)
    if ok and validCareerRedirect(r) and type(r.source) == "string"
        and r.source:match("^[%w_%-]+$") and r.source ~= r.map then return r end
end

local function clearTravelTicket()
    if FS:fileExists(travelFile) then
        local ok, result = pcall(FS.removeFile, FS, travelFile)
        if not ok or FS:fileExists(travelFile) then
            log("W", "CareerMP040", "Could not remove map travel ticket: " .. tostring(result))
            return false
        end
    end
    travelTicket = nil
    return true
end

local function isTravelCheckpoint(r, slot)
    if type(slot) ~= "string" or slot == "" then return false end
    local info = jsonReadFile(slot .. "/info.json")
    local general = jsonReadFile(slot .. "/career/general.json")
    local inventory = jsonReadFile(slot .. "/career/inventory.json")
    local manifest = type(inventory) == "table" and inventory.mapTravel
    return type(info) == "table" and type(info.date) == "string" and not info.corrupted
        and type(general) == "table" and general.level == r.map and general.justSwitched == true
        and type(manifest) == "table" and manifest.source == r.source
        and manifest.destination == r.map and type(manifest.groups) == "table"
        and (manifest.version == 1 or manifest.version == 2)
end

-- The client starts before RLS server resources mount. Match RLS's
-- sequence-first save selection without loading any career extensions.
local function newestTravelSlot(profile)
    local root = "/settings/cloud/overhaul/saves/" .. profile
    if not FS:directoryExists(root) then return end
    local newest, metadata
    local function seq(info)
        local n = info.saveSequence
        if type(n) == "number" and n >= 0 and n < math.huge and n % 1 == 0 then return n end
    end
    local function older(a, b)
        local left, right = seq(a), seq(b)
        if (left ~= nil) ~= (right ~= nil) then return left == nil end
        if left and right and left ~= right then return left < right end
        return a.date < b.date
    end
    for _, slot in pairs(FS:directoryList(root, false, true) or {}) do
        local info = jsonReadFile(slot .. "/info.json")
        if type(info) == "table" and type(info.date) == "string" and not info.corrupted
            and (not metadata or older(metadata, info)) then
            newest, metadata = slot, info
        end
    end
    return newest
end

function M.careerMP040PrepareTravel(map)
    if travelExiting or travelTicket or careerRedirect or careerLeavePhase
        or not isMpSession or isGoingMpSession or type(quit) ~= "function" then
        return false, "Client is not ready for restart-based travel."
    end
    if FS:fileExists(travelFile) then
        return false, "A previous travel ticket exists. Restart the game or cancel it before travelling again."
    end
    local directory = careerMPEnabler and careerMPEnabler.getMapServers and careerMPEnabler.getMapServers()
    local target = directory and directory.maps and directory.maps[map]
    local saves = overhaul_career_saveSystem
    local profile = saves and saves.getCurrentProfile and saves.getCurrentProfile()
    local r = type(target) == "table" and {map=map, address=target.address, port=target.port,
        name=target.name, profile=profile, source=directory.currentMap, stage="arrival"} or nil
    if not validCareerRedirect(r) or type(r.source) ~= "string" or r.source ~= getCurrentLevelIdentifier()
        or r.source == r.map then return false, "Invalid server destination or career profile." end
    if currentServer and tostring(currentServer.ip):lower() == r.address:lower()
        and tonumber(currentServer.port) == r.port then return false, "Destination is this server." end
    local ok, slot = pcall(newestTravelSlot, profile)
    local general = ok and slot and jsonReadFile(slot .. "/career/general.json")
    if type(general) ~= "table" or general.level ~= r.source then
        return false, "Save your career on this map before travelling."
    end
    -- If a local operator directory exists, do not allow a server to
    -- redirect this explicit travel to an endpoint inconsistent with it.
    local localDir = jsonReadFile("/settings/rls_careermp_map_servers.json")
    if type(localDir) == "table" and localDir.enabled == true then
        local known = type(localDir.maps) == "table" and localDir.maps[map]
        if type(known) ~= "table" or known.enabled == false or known.address ~= r.address
            or known.port ~= r.port then return false, "Destination differs from local map directory." end
    end
    if type(saves.jsonWriteFileSafe) ~= "function" then return false, "Safe travel ticket writer unavailable." end
    local written, result = pcall(saves.jsonWriteFileSafe, travelFile, r, true)
    local persisted = readTravelTicket()
    if not written or result ~= true or not persisted or persisted.map ~= r.map or persisted.source ~= r.source
        or persisted.profile ~= r.profile or persisted.address ~= r.address or persisted.port ~= r.port then
        clearTravelTicket()
        return false, "Could not write the restart travel ticket."
    end
    travelTicket = r
    travelStartupChecked = true
    log("I", "CareerMP040", "Travel prepared: " .. r.source .. " -> " .. r.map .. "; profile=" .. r.profile)
    return true
end

function M.careerMP040CancelTravel()
    if travelExiting then return false end
    if isMpSession then
        if not travelTicket then return false end
        local ok, safe = pcall(function()
            local slot = newestTravelSlot(travelTicket.profile)
            local general = slot and jsonReadFile(slot .. "/career/general.json")
            return type(general) == "table" and general.level == travelTicket.source
        end)
        if not ok or not safe then
            travelExiting = true
            return false
        end
    end
    return clearTravelTicket()
end

function M.careerMP040CommitTravel(map)
    if not travelTicket or travelTicket.map ~= map then return false, "No matching travel ticket." end
    travelExiting = true
    local ok, slot = pcall(newestTravelSlot, travelTicket.profile)
    local checked, valid = pcall(isTravelCheckpoint, travelTicket, ok and slot or nil)
    if not checked or not valid then return false, "Destination checkpoint or staged vehicles not committed." end
    log("I", "CareerMP040", "Travel checkpoint committed: " .. map .. "; slot=" .. tostring(slot))
    return true
end

function M.careerMP040IsTravelExiting() return travelExiting end

function M.careerMP040RetryTravel(r)
    if not validCareerRedirect(r) or isMpSession or isGoingMpSession or travelExiting then return end
    careerRedirect = r
    careerRedirectConnecting = true
    local ok, err = pcall(M.connectToServer, r.address, r.port, r.name, false)
    careerRedirectConnecting = false
    if not ok then
        careerRedirect = nil
        log("E", "CareerMP040", "Manual travel retry failed: " .. tostring(err))
    end
end

local function tryRestartTravel()
    if travelStartupChecked or travelExiting or careerRedirect or careerLeavePhase
        or not launcherConnected or not loggedIn or isMpSession or isGoingMpSession
        or status ~= "" then return end
    local mission = getMissionFilename()
    if mission and mission ~= "" then return end
    travelStartupChecked = true
    local r = readTravelTicket()
    if not r then return end
    local ok, valid = pcall(function() return isTravelCheckpoint(r, newestTravelSlot(r.profile)) end)
    if not ok or not valid then
        log("W", "CareerMP040", "Restart travel ticket has no matching committed checkpoint; ignoring")
        guihooks.trigger("toastrMsg", {type="warning", title="Map travel",
            msg="No committed travel checkpoint found. Select your saved map manually."})
        clearTravelTicket()
        return
    end
    careerRedirect = r
    careerRedirectConnecting = true
    log("I", "CareerMP040", "Restart travel connecting to " .. r.map .. " at " .. r.address .. ":" .. tostring(r.port))
    local connected, err = pcall(M.connectToServer, r.address, r.port, r.name, false)
    careerRedirectConnecting = false
    if not connected then
        careerRedirect = nil
        log("E", "CareerMP040", "Restart travel connection failed: " .. tostring(err))
    end
end

local function readPrejoinMap(ip, port)""")
    replace("local function connectToServer(ip, port, name, skipModWarning)\n", """local function connectToServer(ip, port, name, skipModWarning)
    travelStartupChecked = true
    if travelExiting or travelTicket then return end
    -- A manual retry of the intended destination must enforce the same
    -- profile and map as the automatic connection.
    if not careerRedirectConnecting and not isMpSession and not isGoingMpSession then
        local r = readTravelTicket()
        if r and tostring(ip):lower() == r.address:lower() and tonumber(port) == r.port then
            local ok, valid = pcall(function() return isTravelCheckpoint(r, newestTravelSlot(r.profile)) end)
            if ok and valid then
                careerRedirect = r
                -- The existing redirect guard treats an unmarked join as
                -- a new manual attempt. Preserve the expected profile here.
                return M.careerMP040RetryTravel(r)
            end
        end
    end
""")
    # These helpers are declared after the original completion function.
    # Wrap it at the declaration site where the file helpers are in scope.
    replace("local function tryRestartTravel()", """local completeMapRedirect = M.careerMP040CompleteRedirect
M.careerMP040CompleteRedirect = function()
    local r = readTravelTicket()
    local saves = overhaul_career_saveSystem
    local profile = saves and saves.getCurrentProfile and saves.getCurrentProfile()
    if r and profile == r.profile then
        local server = currentServer
        local level = server and type(server.map) == "string" and server.map:match("^/?levels/([^/]+)/")
        if level == r.map and clearTravelTicket() then
            log("I", "CareerMP040", "Restart travel arrived on " .. r.map)
        end
    end
    return completeMapRedirect()
end

local function tryRestartTravel()""")
    # During process exit the launcher connection dies normally. Do not
    # invoke BeamMP's destructive hot leave on the mission-end hook.
    replace("local function onClientEndMission(mission)\n", """local function onClientEndMission(mission)
    if travelExiting or travelTicket then return end
""")
    # Explicit leave requests while the checkpoint is committed also
    # must not start the hot cleanup path.
    matches = list(re.finditer(r"(?m)^([ \t]*)(?:local[ \t]+function[ \t]+leaveServer|leaveServer[ \t]*=[ \t]*function)[ \t]*\([ \t]*[A-Za-z_]\w*[ \t]*\)[ \t]*(?:--[^\n]*)?$", network))
    if len(matches) != 1:
        raise RuntimeError("Unexpected travel leave declaration")
    m = matches[0]
    network = network[:m.end()] + "\n    if travelExiting or travelTicket then return end" + network[m.end():]
    replace("local function onDeserialized(data)\n", """local function onDeserialized(data)
    -- A Lua reload is not a fresh process start.
    if data and (data.careerMP040TravelReload or data.currentServer or data.isMpSession) then
        travelStartupChecked = true
        if data.careerMP040TravelReload then
            travelTicket = readTravelTicket()
            travelExiting = data.careerMP040TravelExiting == true
        end
    end
""")
    replace("return {currentServer = currentServer,", """return {currentServer = currentServer,
            careerMP040TravelReload = true,
            careerMP040TravelExiting = travelExiting,""")
    polls = list(re.finditer(r"(?m)^([ \t]*)pollProxyMap\([A-Za-z_]\w*\)[ \t]*$", network))
    if len(polls) != 1:
        raise RuntimeError("Missing travel startup polling anchor")
    m = polls[0]
    network = network[:m.end()] + "\n    tryRestartTravel()" + network[m.end():]
    return network

def patch_final_mod_check(manager: str) -> str:
    """Batch mod-manager state writes throughout the final join reconciliation."""
    marker = "-- CareerMP040 final mod reconciliation"
    if marker in manager:
        return manager
    manager = manager.replace("\r\n", "\n").replace("\r", "\n")

    def replace(old: str, new: str) -> None:
        nonlocal manager
        # Match complete executable lines, ignoring indentation and trailing
        # whitespace. The reviewed upstream PR and the combined PR archive
        # can use different indentation. Never match a commented-out line.
        lines = old.splitlines()
        pattern = r"(?m)^([ \t]*)" + re.escape(lines[0].strip()) + r"[ \t]*"
        for line in lines[1:]:
            pattern += r"\n[ \t]*" + re.escape(line.strip()) + r"[ \t]*"
        pattern += r"$"
        matches = list(re.finditer(pattern, manager))
        if len(matches) != 1:
            raise RuntimeError(f"Unexpected final mod check anchor (matches={len(matches)}): " + old[:100])
        match = matches[0]
        # Lua is indentation-insensitive. Keep the matched first-line
        # indentation; subsequent inserted lines retain their relative layout.
        replacement = match.group(1) + new.lstrip(" \t")
        manager = manager[:match.start()] + replacement + manager[match.end():]

    replace("local deferredUiUpdate = false", """local deferredUiUpdate = false
-- CareerMP040 final mod reconciliation
local deferredDbWrite""")
    replace("deferredUiUpdate = false\n\toriginalJsonWriteFile = jsonWriteFile",
            "deferredUiUpdate = false\n\tdeferredDbWrite = nil\n\toriginalJsonWriteFile = jsonWriteFile")
    replace("if filename == 'mods/db.json' then return true end", """if filename == 'mods/db.json' or filename == '/mods/db.json' then
            -- Remember the latest state, not every intermediate state.
            deferredDbWrite = {n = select('#', ...) + 1, filename, ...}
            return true
        end""")
    replace("guihooks.trigger = originalGuiTrigger\n\tif deferredUiUpdate then core_modmanager.requestState() end",
            """guihooks.trigger = originalGuiTrigger
    local pending = deferredDbWrite
    deferredDbWrite = nil
    if pending then
        local ok, result = pcall(jsonWriteFile, unpack(pending, 1, pending.n))
        if not ok or result == false then
            log("E", "CareerMP040", "Final mod database write failed: " .. tostring(result))
        end
    end
    if deferredUiUpdate then core_modmanager.requestState() end""")
    # Preserve the original synchronous permission check; do not permit
    # unapproved mods to remain active or change the allowed list.
    replace("        stopDeferringModManagerState() -- before checkAllMods, so its state update writes db.json\n        checkAllMods()", """        log("I", "CareerMP040", "Final mod reconciliation started; deferring database and UI updates")
        local checked, checkError = xpcall(checkAllMods, debug.traceback)
        stopDeferringModManagerState()
        if not checked then
            log("E", "CareerMP040", "Final mod reconciliation failed: " .. tostring(checkError))
            guihooks.trigger("toastrMsg", {type="error", title="Server mod check failed", msg="See beamng.log. Map loading cancelled."})
            return
        end
        log("I", "CareerMP040", "Final mod reconciliation complete")""")
    return manager

def patch_retained_session_resources(network: str, manager: str) -> tuple[str, str]:
    """Leave native session teardown intact, but never delete mounted ZIPs on exit.

    The stock launcher copies/renames resource ZIPs even if they are identical.
    Until a verified reuse protocol is available, refuse a second connection
    in the same process when previous session resources remain mounted.
    """
    marker = "-- CareerMP040 retained session resources"
    if marker in network and marker in manager:
        return network, manager
    if marker in network or marker in manager:
        raise RuntimeError("Partially applied retained resource patch")

    def replace(source: str, old: str, new: str) -> str:
        if source.count(old) != 1:
            raise RuntimeError("Unexpected retained resource anchor: " + old[:100])
        return source.replace(old, new, 1)

    network = replace(network, "local careerLeaveWarned\n", """local careerLeaveWarned
-- CareerMP040 retained session resources
local retainedSessionResources = false
local processExiting = false

function M.careerMP040IsProcessExiting() return processExiting end

-- This is a native exit hook, not an alternative to the RLS save hook.
-- Do not disconnect/delete vehicles or request Lua reload during process exit.
function M.onPreExit()
    processExiting = true
    log("I", "CareerMP040", "Process exit: retaining mounted server resources")
end

local function hasSessionArchives()
    for _, path in ipairs(FS:findFiles("/mods/multiplayer", "*.zip", -1, false, false) or {}) do
        local name = path:gsub("\\\\", "/"):match("([^/]+)$")
        if name and name:lower() ~= "beammp.zip" then return true end
    end
    return false
end
""")
    # This guard runs before any prejoin routing or launcher resource request.
    network = replace(network, "local function connectToServer(ip, port, name, skipModWarning)\n",
        """local function connectToServer(ip, port, name, skipModWarning)
    if processExiting then return end
    if not isMpSession and not isGoingMpSession and (retainedSessionResources or hasSessionArchives()) then
        log("W", "CareerMP040", "Join blocked: previous server resources retained; fresh launcher start required")
        guihooks.trigger("toastrMsg", {type="warning", title="Restart required",
            msg="Server mods are still mounted. Restart BeamMP before joining another server."})
        return
    end
""")
    # The existing orderly leave job still finishes the career before this
    # point. Keep the network disconnect, session hooks, vehicle cleanup and
    # endActiveGameMode; only drop the subsequent archive cleanup / Lua reload.
    callback = """callback = function()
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
    end"""
    network = replace(network, callback, """callback = function()
        careerLeavePhase = nil
        log("I", "CareerMP040", "Game mode ended; retaining server resources at main menu")
        if careerRedirect and careerRedirect.stage == "leaving" then
            careerRedirect = nil
        end
    end""")
    # Guard before the orderly-career-stop branch, not after it.
    declarations = list(re.finditer(r"(?m)^([ \t]*)(?:local[ \t]+function[ \t]+leaveServer|leaveServer[ \t]*=[ \t]*function)[ \t]*\([ \t]*[A-Za-z_]\w*[ \t]*\)[ \t]*(?:--[^\n]*)?$", network))
    if len(declarations) != 1:
        raise RuntimeError("Unexpected retained resource leave declaration")
    decl = declarations[0]
    network = network[:decl.end()] + "\n    if processExiting then return end" + network[decl.end():]
    # Match the actual executable send line regardless of indentation.
    pattern = r"(?m)^([ \t]*)send\('QS'\)[ \t]*(?:--[^\n]*)?$"
    matches = list(re.finditer(pattern, network))
    if len(matches) != 1:
        raise RuntimeError("Unexpected session disconnect send anchor")
    m = matches[0]
    indent = m.group(1)
    network = network[:m.start()] + indent + """if isMpSession or isGoingMpSession or hasSessionArchives() then
        retainedSessionResources = true
    end
""" + m.group(0) + network[m.end():]
    network = replace(network, "local function onClientEndMission(mission)\n",
        """local function onClientEndMission(mission)
    if processExiting or (not isMpSession and not isGoingMpSession) then return end
""")
    # Persist the restart requirement even if a user requests Ctrl+L.
    network = replace(network, "return {currentServer = currentServer,",
        """return {currentServer = currentServer,
            careerMP040RetainedResources = retainedSessionResources,""")
    network = replace(network, "local function onDeserialized(data)\n",
        """local function onDeserialized(data)
    retainedSessionResources = data and data.careerMP040RetainedResources == true or false
""")

    # The launcher PreGame removes previous session files before starting the
    # process. Do not remove archives from onExtensionLoaded (also runs on
    # Lua reload), onBeamMPServerLeave or onExit.
    manager = replace(manager, "cleanUpSessionMods() -- removes any leftover session mods",
        'log("I", "CareerMP040", "Leaving session: server ZIPs retained")')
    startup = list(re.finditer(r"(?m)^([ \t]*)cleanUpSessionMods\(\)[ \t]*\n([ \t]*--extensionLoader\(\))", manager))
    if len(startup) != 1:
        raise RuntimeError("Unexpected startup mod cleanup anchor")
    m = startup[0]
    manager = manager[:m.start()] + m.group(1) + marker + "\n" + m.group(1) + 'log("I", "CareerMP040", "Startup: launcher owns cold resource cleanup")\n' + m.group(2) + manager[m.end():]
    manager = replace(manager, "M.onExit = cleanUpSessionMods", """M.onExit = function()
    log("I", "CareerMP040", "Shutdown: skipping multiplayer ZIP deletion")
end""")
    return network, manager


def patch_warm_map_transfer(network: str, manager: str) -> tuple[str, str]:
    """Experimental same-process transfer; no implicit quit or cold fallback."""
    marker = "-- CareerMP040 warm map transfer"
    if marker in network and marker in manager:
        return network, manager

    def replace(source, old, new):
        if source.count(old) != 1:
            raise RuntimeError("Unexpected warm transfer anchor: " + old[:110])
        return source.replace(old, new, 1)

    network = replace(network, "local processExiting = false", """local processExiting = false
-- CareerMP040 warm map transfer
local warmSupported = false
local warmPhase
local warmStarted = 0
local warmRetryAt = 0
local warmVerified = false
local warmListVerified = false

function M.careerMP040CanWarmTravel()
    return warmSupported and not warmPhase and launcherConnected and loggedIn
end""")
    network = replace(network, "function M.careerMP040PrepareTravel(map)\n", """function M.careerMP040PrepareTravel(map)
    if not M.careerMP040CanWarmTravel() then
        return false, "Warm travel requires the compiled experimental launcher."
    end
""")
    # Begin only after the durable destination checkpoint and RLS stop.
    network = replace(network, "function M.careerMP040IsTravelExiting() return travelExiting end", """function M.careerMP040IsTravelExiting() return travelExiting end

local function warmFailure(reason)
    log("E", "CareerMP040", "Warm travel stopped: " .. tostring(reason))
    warmPhase = "failed"
    warmVerified, warmListVerified = false, false
    -- Keep the committed ticket. No automatic cold join or process exit.
    guihooks.trigger("toastrMsg", {type="error", title="Map transfer stopped",
        msg=tostring(reason) .. ". Career checkpoint retained. Restart manually to recover."})
end

function M.careerMP040BeginWarmTravel()
    if not travelExiting or not travelTicket or not warmSupported or warmPhase then return false end
    local ok, valid = pcall(function()
        return isTravelCheckpoint(travelTicket, newestTravelSlot(travelTicket.profile))
    end)
    if not ok or not valid then return false end
    warmPhase = "stopping"
    warmStarted = os.time()
    log("I", "CareerMP040", "Warm transfer requested: " .. travelTicket.map)
    return true
end

local function handleWarmReply(data)
    if data == "supported:1" then warmSupported = true; return end
    if warmPhase ~= "joining" then return end
    if data == "busy" then
        warmPhase = "menu"
        warmRetryAt = os.time() + 1
        currentServer = nil
        status = ""
    elseif data == "verified" then
        warmVerified = true
        log("I", "CareerMP040", "Launcher verified retained resource pool")
    elseif data:sub(1,6) == "error:" then
        warmFailure(data:sub(7))
    end
end""")
    # Guarded leave path bypasses only the travel-ticket guard, not normal
    # session teardown; game mode has already stopped.
    matches = list(re.finditer(r'(?m)^    if travelExiting or travelTicket then return end
    """Upgrade existing experimental builds without reapplying upstream PRs."""
    import os
    manager_path = "lua/ge/extensions/MPModManager.lua"
    marker = 'extensions.hook("onCareerMP040ResourcesReady")'
    anchor = "        MPCoreNetwork.requestMap()"
    if not built.is_file():
        raise RuntimeError("Build the performance test ZIP before installing.")
    with zipfile.ZipFile(built) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("Test ZIP failed CRC verification.")
        source = archive.read(manager_path).decode("utf-8")
        network_path = "lua/ge/extensions/MPCoreNetwork.lua"
        network = patch_map_readiness(archive.read(network_path).decode("utf-8"))
        if ("stopDeferringModManagerState()" not in source or
                "alreadyLoaded" not in source or source.count(anchor) != 1):
            raise RuntimeError("Unexpected performance client layout; refusing hook injection.")
        if marker not in source:
            source = source.replace(anchor, '''        -- CareerMP040: all mod activation/deactivation is complete.
        local ok, err = pcall(function()
            extensions.hook("onCareerMP040ResourcesReady")
        end)
        if not ok then log('E', 'CareerMP040', 'Resources-ready hook failed: '..tostring(err)) end
''' + anchor, 1)
        source = patch_final_mod_check(source)
        network, source = patch_safe_leave(network, source)
        network = patch_map_redirect(network)
        network = patch_prejoin_map_redirect(network)
        network = patch_intentional_map_travel(network)
        network, source = patch_retained_session_resources(network, source)
        network, source = patch_warm_map_transfer(network, source)
        vehicle_path = "lua/ge/extensions/MPVehicleGE.lua"
        vehicle = patch_vehicle_paints(archive.read(vehicle_path).decode("utf-8"))
        changes = {manager_path: source.encode("utf-8"), network_path: network.encode("utf-8"),
                   vehicle_path: vehicle.encode("utf-8")}
        if all(archive.read(n) == data for n, data in changes.items()):
            return built
        target = built.with_name(built.stem + "-map-ready-v16.zip")
        # Reuse our previous derived archive only if it is exactly the expected
        # upgrade of this build. Never overwrite an unrelated existing file.
        if target.exists():
            with zipfile.ZipFile(target) as previous:
                if (previous.namelist() == archive.namelist() and
                    previous.testzip() is None and
                    all(previous.read(n) == changes.get(n, archive.read(n)) for n in archive.namelist())):
                    return target
            raise RuntimeError(f"Stale derived archive: {target}. Move it aside before installing.")
        fd, temp_name = tempfile.mkstemp(prefix=".resources-ready-", suffix=".tmp", dir=built.parent)
        os.close(fd)
        temporary = Path(temp_name)
        try:
            with zipfile.ZipFile(temporary, "w") as output:
                for entry in archive.infolist():
                    output.writestr(entry, changes.get(entry.filename, archive.read(entry)))
            with zipfile.ZipFile(temporary) as check:
                if check.testzip() is not None or any(check.read(n) != data for n, data in changes.items()):
                    raise RuntimeError("Resources-ready ZIP verification failed.")
            # Exclusive creation: do not overwrite an existing derived archive.
            import shutil
            with target.open("xb") as out, temporary.open("rb") as inp:
                shutil.copyfileobj(inp, out)
        finally:
            temporary.unlink(missing_ok=True)
    print(f"Prepared resource-ready client: {target}")
    return target

def verify_retention_client(path: Path) -> None:
    """Check the actual archive, not just the derived filename or build version."""
    with zipfile.ZipFile(path) as archive:
        manager = archive.read("lua/ge/extensions/MPModManager.lua")
        network = archive.read("lua/ge/extensions/MPCoreNetwork.lua")
        if (b"Shutdown: skipping multiplayer ZIP deletion" not in manager or
                b"Startup: launcher owns cold resource cleanup" not in manager or
                b"Process exit: retaining mounted server resources" not in network or
                b"M.onExit = cleanUpSessionMods" in manager):
            raise RuntimeError(f"v15 resource-retention patch missing from {path}")
        if (b"CareerMP040 warm map transfer" not in manager or
                b"CareerMP040 warm map transfer" not in network):
            raise RuntimeError(f"v16 warm transfer patch missing from {path}")
    print(f"PASS: v16 resource retention and warm transfer verified in {path}", flush=True)


def install(source: Path, built: Path) -> None:
    """Install an already-built test ZIP, backing up the exact current client."""
    import hashlib
    import os
    import shutil
    import csv

    source = resolve_client_zip(source).resolve()
    built = built.resolve()
    if source == built or not built.is_file():
        raise RuntimeError("The separate built test ZIP must exist before installation.")
    if any(p.name.lower() == "mods" for p in built.parents):
        raise RuntimeError("Keep the build and backups outside the game's mods folder.")
    if os.name == "nt":
        rows = subprocess.check_output(["tasklist", "/FO", "CSV", "/NH"],
                                       text=True, errors="replace")
        if any(row and row[0].lower().startswith(("beamng", "beammp")) and
               row[0].lower().endswith(".exe") for row in csv.reader(rows.splitlines())):
            raise RuntimeError("Close BeamNG and BeamMP Launcher before installing.")

    def digest(path: Path) -> str:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    built = with_resources_ready_hook(built)
    verify_retention_client(built)
    print(f"Installing into: {source}", flush=True)
    before = digest(source)
    expected = digest(built)
    if before == expected:
        verify_retention_client(source)
        print(f"Already installed: {source}")
        seed_local_map_directory(source)
        return
    with zipfile.ZipFile(source) as stock, zipfile.ZipFile(built) as test:
        if test.testzip() is not None:
            raise RuntimeError("Built ZIP failed CRC verification.")
        names = set(stock.namelist())
        if (names != set(test.namelist()) or
                len(names) != len(stock.namelist()) or
                len(names) != len(test.namelist()) or not FILES <= names):
            raise RuntimeError("Client archive entries differ from the build; rebuild against this client.")
        for name in names - FILES - {"lua/ge/extensions/MPVehicleGE.lua"}:
            if stock.read(name) != test.read(name):
                raise RuntimeError(f"Stock version differs at {name}; rebuild before installation.")
        vehicle_path = "lua/ge/extensions/MPVehicleGE.lua"
        expected_vehicle = patch_vehicle_paints(stock.read(vehicle_path).decode("utf-8")).encode("utf-8")
        if test.read(vehicle_path) != expected_vehicle:
            raise RuntimeError("Installed MPVehicleGE version differs from the reviewed paint patch; rebuild against this client.")
        manager = test.read("lua/ge/extensions/MPModManager.lua")
        network = test.read("lua/ge/extensions/MPCoreNetwork.lua")
        if (b"alreadyLoaded" not in manager or
                b"startDeferringModManagerState" not in manager or
                b"updateUiTimer >= 0.016" not in network):
            raise RuntimeError("Test ZIP lacks the expected upstream performance changes.")
    backup_root = built.parent / "backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="stock-", dir=backup_root)) / source.name
    shutil.copy2(source, backup)
    if digest(backup) != before:
        raise RuntimeError("Backup verification failed; installed client unchanged.")
    print(f"Verified backup: {backup}", flush=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".beammp-perf-", suffix=".tmp", dir=source.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        shutil.copyfile(built, tmp)
        if digest(tmp) != expected or digest(source) != before:
            raise RuntimeError("Archive changed during staging; installation cancelled.")
        os.replace(tmp, source)
        if digest(source) != expected:
            raise RuntimeError(f"Installed file verification failed. Restore from {backup}")
    finally:
        tmp.unlink(missing_ok=True)
    verify_retention_client(source)
    seed_local_map_directory(source)
    print(f"Installed verified test ZIP: {source}")
    print(f"SHA-256: {expected}")
    print("To restore, close BeamNG and copy the backup over the installed ZIP.")
    print("Launch BeamMP with --no-download to retain the modified client.")

def launcher_source(out: Path) -> None:
    if out.exists():
        raise RuntimeError("Launcher checkout already exists; not overwriting.")
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.check_call(["git", "clone", "--branch", "faster-cached-mod-sync",
                           "--single-branch", "--recurse-submodules", LAUNCHER, str(out)])
    sha = git(out, "rev-parse", "HEAD").decode().strip()
    print(f"Launcher source: {out.resolve()}")
    print(f"Launcher revision: {sha}")
    print("Source only: review and compile separately before using it.")

def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--client-zip", type=Path,
                   default=Path(r"D:\beamng stuff\current\mods"),
                   help="BeamMP client ZIP or folder to search recursively")
    p.add_argument("--output", type=Path,
                   default=Path("built-beammp-perf/BeamMP.zip"))
    p.add_argument("--launcher-source", action="store_true",
                   help="Clone the optional upstream launcher experiment instead")
    p.add_argument("--launcher-dir", type=Path,
                   default=Path("built-beammp-perf/BeamMP-Launcher"))
    p.add_argument("--install-existing", action="store_true",
                   help="Back up and install an existing verified test ZIP")
    a = p.parse_args()
    if a.launcher_source:
        launcher_source(a.launcher_dir)
    else:
        try:
            if a.install_existing:
                install(a.client_zip, a.output)
            else:
                prepare(a.client_zip, a.output)
        except (RuntimeError, OSError, zipfile.BadZipFile) as exc:
            p.exit(1, f"ERROR: {exc}\n")

if __name__ == "__main__":
    main()
, network))
    if len(matches) < 3:
        raise RuntimeError("Unexpected travel guard count")
    declaration = re.search(r"(?m)^(?:local[ \t]+function[ \t]+leaveServer|leaveServer[ \t]*=[ \t]*function)[^\n]*", network)
    if not declaration:
        raise RuntimeError("Missing warm leave declaration")
    pos = network.index("    if travelExiting or travelTicket then return end", declaration.end())
    network = network[:pos] + network[pos:].replace("    if travelExiting or travelTicket then return end",
        '    if (travelExiting or travelTicket) and warmPhase ~= "leaving" then return end', 1)
    network = replace(network, 'log("I", "CareerMP040", "Game mode ended; retaining server resources at main menu")',
        '''log("I", "CareerMP040", "Game mode ended; retaining server resources at main menu")
        if warmPhase == "leaving" then warmPhase = "menu" end''')
    # Wait for the actual game-mode exit callback AND absence of MissionGroup.
    anchor = "    tryRestartTravel()"
    network = replace(network, anchor, anchor + """
    if warmPhase == "stopping" then
        local mode, career = overhaul_shell_gameMode, overhaul_career_career
        if mode and mode.isActive and mode.isActive() then
            local ok, result, reason = pcall(mode.stop)
            if not ok or (result == false and reason ~= "save_pending") then
                warmFailure("Career mode stop failed: " .. tostring(ok and reason or result))
            end
        elseif not career or not career.isActive or not career.isActive() then
            warmPhase = "leaving"
            careerLeavePhase = "ready"
            M.leaveServer(true)
        end
    elseif warmPhase == "menu" and launcherConnected and loggedIn
        and not isMpSession and not isGoingMpSession and not missionGroupPresent()
        and os.time() >= warmRetryAt then
        local r = travelTicket
        if not r then warmFailure("Missing committed ticket"); return end
        careerRedirect = r
        setCurrentServer(r.address, r.port, r.name, false)
        warmPhase = "joining"
        warmVerified, warmListVerified = false, false
        status = "waitingForResources"
        send("H" .. r.address .. ":" .. tostring(r.port))
        log("I", "CareerMP040", "Warm connecting to " .. r.map)
    end
    if warmPhase and warmPhase ~= "failed" and warmPhase ~= "arriving"
        and os.time() - warmStarted > 180 then
        warmFailure("Warm connection timed out")
    end""")
    # Insert reply dispatch using the actual upstream packet table.
    network = replace(network, "local HandleNetwork = {", """local HandleNetwork = {
    ['H'] = function(params) handleWarmReply(params) end,""")
    network = replace(network, "onLauncherConnected = function()", """onLauncherConnected = function()
    warmSupported = false
    send("Hprobe")""")
    # L list follows Hverified in the same ordered launcher TCP stream.
    network = replace(network, "setMods(params) status = \"LoadingResources\" end,",
        """if warmPhase == "joining" then
        if not warmVerified then warmFailure("Unverified resource list"); return end
        local ok, reason = MPModManager.careerMP040VerifyWarmMods(params)
        if not ok then warmFailure(reason); send("QS"); return end
        warmListVerified = true
        isMpSession, isGoingMpSession = true, true
        status = "LoadingResources"
    elseif not warmPhase then setMods(params); status = "LoadingResources" end end,""")
    # The original handleU branch still waits for Uldone / server map ready.
    network = replace(network, "MPModManager.loadServerMods()", """if warmPhase == "joining" then
                if not warmVerified or not warmListVerified then warmFailure("Warm resource verification incomplete"); return end
                warmPhase = "arriving"
                travelExiting = false
                log("I", "CareerMP040", "Warm resource reconciliation skipped; requesting destination map")
                M.requestMap()
            elseif not warmPhase then
                MPModManager.loadServerMods()
            end""")
    network = replace(network, 'log("I", "CareerMP040", "Restart travel arrived on " .. r.map)',
        '''log("I", "CareerMP040", "Travel arrived on " .. r.map)
            warmPhase = nil
            warmVerified, warmListVerified = false, false
            travelExiting = false''')
    # Do not permit cold join or accidental old-session reconnection mid-handoff.
    network = replace(network, "if processExiting then return end\n    if not isMpSession",
        "if processExiting or warmPhase then return end\n    if not isMpSession")
    manager = replace(manager, "M.loadServerMods = loadServerMods", """-- CareerMP040 warm map transfer
function M.careerMP040VerifyWarmMods(names)
    local required = {}
    for file in names:gmatch("([^;]+)") do
        local id = "multiplayer" .. file:lower():gsub("%.zip$", "")
        if required[id] then return false, "Duplicate server mod: " .. id end
        required[id] = true
    end
    local mods = getModList()
    for id in pairs(required) do
        local mod = mods[id]
        if not mod or mod.active ~= true or mod.dirname ~= "/mods/multiplayer/" then
            return false, "Required mod is not mounted: " .. id
        end
    end
    for id, mod in pairs(mods) do
        if mod.active and mod.dirname == "/mods/multiplayer/"
            and id ~= "multiplayerbeammp" and not required[id] then
            return false, "Unexpected active mod: " .. id
        end
    end
    setServerMods(names)
    stopDeferringModManagerState()
    return true
end
M.loadServerMods = loadServerMods""")
    return network, manager


def with_resources_ready_hook(built: Path) -> Path:
    """Upgrade existing experimental builds without reapplying upstream PRs."""
    import os
    manager_path = "lua/ge/extensions/MPModManager.lua"
    marker = 'extensions.hook("onCareerMP040ResourcesReady")'
    anchor = "        MPCoreNetwork.requestMap()"
    if not built.is_file():
        raise RuntimeError("Build the performance test ZIP before installing.")
    with zipfile.ZipFile(built) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("Test ZIP failed CRC verification.")
        source = archive.read(manager_path).decode("utf-8")
        network_path = "lua/ge/extensions/MPCoreNetwork.lua"
        network = patch_map_readiness(archive.read(network_path).decode("utf-8"))
        if ("stopDeferringModManagerState()" not in source or
                "alreadyLoaded" not in source or source.count(anchor) != 1):
            raise RuntimeError("Unexpected performance client layout; refusing hook injection.")
        if marker not in source:
            source = source.replace(anchor, '''        -- CareerMP040: all mod activation/deactivation is complete.
        local ok, err = pcall(function()
            extensions.hook("onCareerMP040ResourcesReady")
        end)
        if not ok then log('E', 'CareerMP040', 'Resources-ready hook failed: '..tostring(err)) end
''' + anchor, 1)
        source = patch_final_mod_check(source)
        network, source = patch_safe_leave(network, source)
        network = patch_map_redirect(network)
        network = patch_prejoin_map_redirect(network)
        network = patch_intentional_map_travel(network)
        network, source = patch_retained_session_resources(network, source)
        vehicle_path = "lua/ge/extensions/MPVehicleGE.lua"
        vehicle = patch_vehicle_paints(archive.read(vehicle_path).decode("utf-8"))
        changes = {manager_path: source.encode("utf-8"), network_path: network.encode("utf-8"),
                   vehicle_path: vehicle.encode("utf-8")}
        if all(archive.read(n) == data for n, data in changes.items()):
            return built
        target = built.with_name(built.stem + "-map-ready-v15.zip")
        # Reuse our previous derived archive only if it is exactly the expected
        # upgrade of this build. Never overwrite an unrelated existing file.
        if target.exists():
            with zipfile.ZipFile(target) as previous:
                if (previous.namelist() == archive.namelist() and
                    previous.testzip() is None and
                    all(previous.read(n) == changes.get(n, archive.read(n)) for n in archive.namelist())):
                    return target
            raise RuntimeError(f"Stale derived archive: {target}. Move it aside before installing.")
        fd, temp_name = tempfile.mkstemp(prefix=".resources-ready-", suffix=".tmp", dir=built.parent)
        os.close(fd)
        temporary = Path(temp_name)
        try:
            with zipfile.ZipFile(temporary, "w") as output:
                for entry in archive.infolist():
                    output.writestr(entry, changes.get(entry.filename, archive.read(entry)))
            with zipfile.ZipFile(temporary) as check:
                if check.testzip() is not None or any(check.read(n) != data for n, data in changes.items()):
                    raise RuntimeError("Resources-ready ZIP verification failed.")
            # Exclusive creation: do not overwrite an existing derived archive.
            import shutil
            with target.open("xb") as out, temporary.open("rb") as inp:
                shutil.copyfileobj(inp, out)
        finally:
            temporary.unlink(missing_ok=True)
    print(f"Prepared resource-ready client: {target}")
    return target

def verify_retention_client(path: Path) -> None:
    """Check the actual archive, not just the derived filename or build version."""
    with zipfile.ZipFile(path) as archive:
        manager = archive.read("lua/ge/extensions/MPModManager.lua")
        network = archive.read("lua/ge/extensions/MPCoreNetwork.lua")
        if (b"Shutdown: skipping multiplayer ZIP deletion" not in manager or
                b"Startup: launcher owns cold resource cleanup" not in manager or
                b"Process exit: retaining mounted server resources" not in network or
                b"M.onExit = cleanUpSessionMods" in manager):
            raise RuntimeError(f"v15 resource-retention patch missing from {path}")
    print(f"PASS: v15 resource retention verified in {path}", flush=True)


def install(source: Path, built: Path) -> None:
    """Install an already-built test ZIP, backing up the exact current client."""
    import hashlib
    import os
    import shutil
    import csv

    source = resolve_client_zip(source).resolve()
    built = built.resolve()
    if source == built or not built.is_file():
        raise RuntimeError("The separate built test ZIP must exist before installation.")
    if any(p.name.lower() == "mods" for p in built.parents):
        raise RuntimeError("Keep the build and backups outside the game's mods folder.")
    if os.name == "nt":
        rows = subprocess.check_output(["tasklist", "/FO", "CSV", "/NH"],
                                       text=True, errors="replace")
        if any(row and row[0].lower().startswith(("beamng", "beammp")) and
               row[0].lower().endswith(".exe") for row in csv.reader(rows.splitlines())):
            raise RuntimeError("Close BeamNG and BeamMP Launcher before installing.")

    def digest(path: Path) -> str:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    built = with_resources_ready_hook(built)
    verify_retention_client(built)
    print(f"Installing into: {source}", flush=True)
    before = digest(source)
    expected = digest(built)
    if before == expected:
        verify_retention_client(source)
        print(f"Already installed: {source}")
        seed_local_map_directory(source)
        return
    with zipfile.ZipFile(source) as stock, zipfile.ZipFile(built) as test:
        if test.testzip() is not None:
            raise RuntimeError("Built ZIP failed CRC verification.")
        names = set(stock.namelist())
        if (names != set(test.namelist()) or
                len(names) != len(stock.namelist()) or
                len(names) != len(test.namelist()) or not FILES <= names):
            raise RuntimeError("Client archive entries differ from the build; rebuild against this client.")
        for name in names - FILES - {"lua/ge/extensions/MPVehicleGE.lua"}:
            if stock.read(name) != test.read(name):
                raise RuntimeError(f"Stock version differs at {name}; rebuild before installation.")
        vehicle_path = "lua/ge/extensions/MPVehicleGE.lua"
        expected_vehicle = patch_vehicle_paints(stock.read(vehicle_path).decode("utf-8")).encode("utf-8")
        if test.read(vehicle_path) != expected_vehicle:
            raise RuntimeError("Installed MPVehicleGE version differs from the reviewed paint patch; rebuild against this client.")
        manager = test.read("lua/ge/extensions/MPModManager.lua")
        network = test.read("lua/ge/extensions/MPCoreNetwork.lua")
        if (b"alreadyLoaded" not in manager or
                b"startDeferringModManagerState" not in manager or
                b"updateUiTimer >= 0.016" not in network):
            raise RuntimeError("Test ZIP lacks the expected upstream performance changes.")
    backup_root = built.parent / "backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="stock-", dir=backup_root)) / source.name
    shutil.copy2(source, backup)
    if digest(backup) != before:
        raise RuntimeError("Backup verification failed; installed client unchanged.")
    print(f"Verified backup: {backup}", flush=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".beammp-perf-", suffix=".tmp", dir=source.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        shutil.copyfile(built, tmp)
        if digest(tmp) != expected or digest(source) != before:
            raise RuntimeError("Archive changed during staging; installation cancelled.")
        os.replace(tmp, source)
        if digest(source) != expected:
            raise RuntimeError(f"Installed file verification failed. Restore from {backup}")
    finally:
        tmp.unlink(missing_ok=True)
    verify_retention_client(source)
    seed_local_map_directory(source)
    print(f"Installed verified test ZIP: {source}")
    print(f"SHA-256: {expected}")
    print("To restore, close BeamNG and copy the backup over the installed ZIP.")
    print("Launch BeamMP with --no-download to retain the modified client.")

def launcher_source(out: Path) -> None:
    if out.exists():
        raise RuntimeError("Launcher checkout already exists; not overwriting.")
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.check_call(["git", "clone", "--branch", "faster-cached-mod-sync",
                           "--single-branch", "--recurse-submodules", LAUNCHER, str(out)])
    sha = git(out, "rev-parse", "HEAD").decode().strip()
    print(f"Launcher source: {out.resolve()}")
    print(f"Launcher revision: {sha}")
    print("Source only: review and compile separately before using it.")

def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--client-zip", type=Path,
                   default=Path(r"D:\beamng stuff\current\mods"),
                   help="BeamMP client ZIP or folder to search recursively")
    p.add_argument("--output", type=Path,
                   default=Path("built-beammp-perf/BeamMP.zip"))
    p.add_argument("--launcher-source", action="store_true",
                   help="Clone the optional upstream launcher experiment instead")
    p.add_argument("--launcher-dir", type=Path,
                   default=Path("built-beammp-perf/BeamMP-Launcher"))
    p.add_argument("--install-existing", action="store_true",
                   help="Back up and install an existing verified test ZIP")
    a = p.parse_args()
    if a.launcher_source:
        launcher_source(a.launcher_dir)
    else:
        try:
            if a.install_existing:
                install(a.client_zip, a.output)
            else:
                prepare(a.client_zip, a.output)
        except (RuntimeError, OSError, zipfile.BadZipFile) as exc:
            p.exit(1, f"ERROR: {exc}\n")

if __name__ == "__main__":
    main()
