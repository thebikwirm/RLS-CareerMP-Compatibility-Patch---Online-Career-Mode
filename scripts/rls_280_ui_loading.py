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

def patch_ui_loading(entries: dict[str, bytes]) -> None:
    for path, patch in ((ROUTES, patch_routes), (HOST, patch_host), (PROXY, patch_proxy)):
        if path not in entries:
            raise RuntimeError("Missing required RLS source: " + path)
        entries[path] = patch(entries[path].decode("utf-8-sig")).encode("utf-8")
    print("PASS: RLS route coalescing, FRE guard and per-target map readiness")
