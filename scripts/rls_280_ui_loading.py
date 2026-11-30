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
    # The supplied ZIP may use CRLF or different horizontal whitespace
    # from the checked-in slim tree. Match the same Lua statements, not
    # their formatting; still require exactly one complete anchor.
    source = source.replace("\\r\\n", "\\n").replace("\\r", "\\n")
    if source.count(old) == 1:
        return source.replace(old, new, 1)
    lines = old.split("\\n")
    pattern = r"\\n".join(
        r"[ \\t]*" + re.sub(r"\\\\[ \\t]+", r"[ \\t]+", re.escape(line.strip()))
        + (r"[ \\t]*" if line else "")
        if line else "" for line in lines
    )
    matches = list(re.finditer(pattern, source))
    if len(matches) != 1:
        first = old.splitlines()[0].strip()
        name = re.search(r"(?:local function |function )([\\w.]+)", first)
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
  return MPCoreNetwork and MPCoreNetwork.isGoingMPSession
    and MPCoreNetwork.isGoingMPSession()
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
      log("I", "RLSCareerMP040", "Coalescing RLS UI route refreshes during multiplayer join")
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
    if "-- CareerMP040 per-target readiness" in source:
        return source
    source = replace_once(source, "local generatedLevels = {}", """local generatedLevels = {}
-- CareerMP040 per-target readiness: declared targets are not necessarily mounted yet.
local preparedLevels = {}""", "level proxy state")
    source = replace_once(source, """local function removeGeneratedLevel(recipe)
""", """local function removeGeneratedLevel(recipe)
  preparedLevels[recipe.definition.targetLevel] = nil
""", "level proxy removal")
    source = replace_once(source, """  status = {state = 'ready', files = #files}""", """  preparedLevels[recipe.definition.targetLevel] = true
  status = {state = 'ready', files = #files}""", "level proxy completion")
    source = replace_once(source, """  status = {state = 'ready', files = #(saved.files or {})}""", """  -- A valid stamp and metadata alone are insufficient for a BeamMP mission.
  -- Reject a damaged/incomplete cache and let the normal generation path rebuild it.
  if not FS:fileExists(recipe.target .. 'main/items.level.json') then
    log('W', logTag, 'Proxy cache missing mission objects; rebuilding ' .. recipe.target)
    return false
  end
  preparedLevels[recipe.definition.targetLevel] = true
  status = {state = 'ready', files = #(saved.files or {})}""", "level proxy cache reuse")
    source = replace_once(source, """  recipes = loadRecipes()
  local pending, failed = {}, false""", """  recipes = loadRecipes()
  preparedLevels = {}
  local pending, failed = {}, false""", "level proxy generation")
    source = replace_once(source, """M.getStatus = function() return status end""", """M.getStatus = function() return status end
function M.careerMP040MapReady(level)
  if type(level) ~= 'string' or not generatedLevels[level] then return false, 'unknown target' end
  if job then return false, 'generating' end
  if not preparedLevels[level] then return false, status.error or status.state end
  local root = '/levels/' .. level .. '/'
  if not FS:isMounted(MOUNT) or not FS:fileExists(root .. 'info.json')
      or not FS:fileExists(root .. 'main/items.level.json') then
    return false, 'generated mission files not mounted'
  end
  return true, 'ready'
end""", "level proxy public API")
    return source

def patch_ui_loading(entries: dict[str, bytes]) -> None:
    for path, patch in ((ROUTES, patch_routes), (HOST, patch_host), (PROXY, patch_proxy)):
        if path not in entries:
            raise RuntimeError("Missing required RLS source: " + path)
        entries[path] = patch(entries[path].decode("utf-8-sig")).encode("utf-8")
    print("PASS: RLS route coalescing, FRE guard and per-target map readiness")
