"""Coalesce RLS route refreshes during BeamMP join and guard FRE child lifetimes.

Source-checked against the slim RLS 2.8 tree. Does not alter BeamMP's mod
allowlist, session protocol, or persistent career data.
"""
from __future__ import annotations

ROUTES = "lua/ge/extensions/overhaul/ui/routes.lua"
HOST = "lua/ge/extensions/overhaul/events/fre/host.lua"
MARKER = "-- CareerMP040 coalesced UI route refresh"

def replace_once(source: str, old: str, new: str, label: str) -> str:
    if source.count(old) != 1:
        raise RuntimeError(f"Unexpected RLS {label} source; review before patching.")
    return source.replace(old, new, 1)

def patch_routes(source: str) -> str:
    if MARKER in source:
        return source
    source = replace_once(source, "local enabled = false", """local enabled = false
local entrySnapshot
local pendingRefresh = false
local refreshQuiet = 0
local queuedEvents = 0

-- CareerMP040 coalesced UI route refresh
-- Route declarations are acyclic manifest data, not runtime UI instances.
local function sameValue(a, b)
  if a == b then return true end
  if type(a) ~= "table" or type(b) ~= "table" then return false end
  for k, v in pairs(a) do
    if not sameValue(v, b[k]) then return false end
  end
  for k in pairs(b) do
    if a[k] == nil then return false end
  end
  return true
end

local function joining()
  return MPCoreNetwork and MPCoreNetwork.isGoingMPSession
    and MPCoreNetwork.isGoingMPSession()
end""", "route state")
    source = replace_once(source, """  rememberEntryNames(routes)
  registered[ENTRY_SOURCE_ID] = true""", """  rememberEntryNames(routes)
  entrySnapshot = deepcopy(routes)
  registered[ENTRY_SOURCE_ID] = true""", "initial route registration")
    source = replace_once(source, """  declarations = nil
  local success = disable()""", """  declarations = nil
  entrySnapshot = nil
  pendingRefresh = false
  queuedEvents = 0
  local success = disable()""", "route teardown")
    source = replace_once(source, """  if callManager("registerModRoutes", ENTRY_SOURCE_ID, routes) then
    rememberEntryNames(routes)
    guihooks.trigger(OWNERS_EVENT, declarations.owners)
    return true
  end""", """  -- Even a real mod event need not replace an unchanged route tree.
  -- Owner changes still notify consumers independently of route changes.
  if entrySnapshot and sameValue(entrySnapshot, routes) then
    if not previous or not sameValue(previous.owners, declarations.owners) then
      guihooks.trigger(OWNERS_EVENT, declarations.owners)
    end
    return true
  end
  if callManager("registerModRoutes", ENTRY_SOURCE_ID, routes) then
    rememberEntryNames(routes)
    entrySnapshot = deepcopy(routes)
    guihooks.trigger(OWNERS_EVENT, declarations.owners)
    log("I", "RLSCareerMP040", "Registered changed RLS entry routes")
    return true
  end""", "route refresh")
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
  return refreshDeclarations()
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

def patch_ui_loading(entries: dict[str, bytes]) -> None:
    for path, patch in ((ROUTES, patch_routes), (HOST, patch_host)):
        if path not in entries:
            raise RuntimeError("Missing required RLS source: " + path)
        entries[path] = patch(entries[path].decode("utf-8-sig")).encode("utf-8")
    print("PASS: RLS route coalescing/deduplication and FRE update guard")
