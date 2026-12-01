"""Opt-in server-side CareerMP / RLS 2.8 Overhaul session protocol.

Operate on the upstream CareerMP 0.39 server Lua SOURCE in memory. This does
not deploy or activate new events unless used by a future 0.40 build.
"""
from __future__ import annotations

EVENT_START = 'MP.RegisterEvent("careerModeHello", "careerModeHello")'
EVENT_READY = 'MP.RegisterEvent("careerModeReady", "careerModeReady")'

def patch_server(source: str) -> str:
    marker = "-- CareerMP040 explicit game-mode negotiation"
    if marker in source:
        return source
    register = '\tMP.RegisterEvent("careerSyncRequested","careerSyncRequested")'
    if source.count(register) != 1:
        raise RuntimeError("CareerMP server sync registration changed")
    source = source.replace(register, register + '\n\t' + EVENT_START + '\n\t' + EVENT_READY + '\n\tprint("[CareerMP040-DIAG] event registration executed: careerModeHello, careerModeReady")', 1)

    old = '''function careerSyncRequested(player_id)
\tMP.TriggerClientEventJson(player_id, "rxCareerSync", Config.client)
\t-- Guard: the entry is gone if the player disconnected between join and sync.
\tif pendingActivation[player_id] then
\t\tpendingActivation[player_id].careerActive = true
\tend
end'''
    new = '''-- CareerMP040 explicit game-mode negotiation
-- This server requires RLS Overhaul mode; only careerModeReady confirms
-- actual in-game activation. Legacy clients are not supported.
local supportedCareerModes = { overhaul = true }

-- CareerMP040 map server directory; configuration is owned by this server.
-- Read it afresh during negotiation. Invalid config never enables travel.
local function readMapServers()
  local ok, config = pcall(ReadJson, configPath .. "mapServers.json")
  if not ok or type(config) ~= "table" then return false end
  if config.enabled ~= true then return false end
  local function reject(reason)
    print("[CareerMP040] Map directory disabled: " .. reason)
    return false
  end
  if config.version ~= 1 or type(config.currentMap) ~= "string" or type(config.maps) ~= "table" then
    return reject("invalid version, currentMap or maps")
  end
  local maps, endpoints, count = {}, {}, 0
  for id, entry in pairs(config.maps) do
    if type(id) ~= "string" or #id > 100 or not id:match("^[%w_%-]+$") or type(entry) ~= "table" then
      return reject("invalid map entry")
    end
    if entry.enabled ~= nil and type(entry.enabled) ~= "boolean" then
      return reject("invalid enabled flag for " .. id)
    end
    if entry.enabled ~= false then
      if type(entry.name) ~= "string" or #entry.name == 0 or #entry.name > 100
        or type(entry.address) ~= "string" or #entry.address > 253
        or not entry.address:match("^[%w%.%-]+$")
        or type(entry.port) ~= "number" or entry.port % 1 ~= 0
        or entry.port < 1 or entry.port > 65535 then
        return reject("invalid name, address or port for " .. id)
      end
      local endpoint = string.lower(entry.address) .. ":" .. tostring(entry.port)
      if endpoints[endpoint] then return reject("duplicate endpoint: " .. endpoint) end
      endpoints[endpoint] = true
      maps[id] = {name = entry.name, address = entry.address, port = entry.port}
      count = count + 1
      if count > 128 then return reject("too many map entries") end
    end
  end
  if not maps[config.currentMap] then return reject("currentMap is missing or disabled") end
  return {version = 1, currentMap = config.currentMap, maps = maps}
end


function careerModeHello(player_id, data)
  print("[CareerMP040-DIAG] raw hello event received player=" .. tostring(player_id) .. " dataType=" .. type(data))
  local entry = pendingActivation[player_id]
  print("[CareerMP040-DIAG] hello player=" .. tostring(player_id) .. " pending=" .. tostring(entry ~= nil) .. " connected=" .. tostring(MP.IsPlayerConnected(player_id)))
  if not entry or not MP.IsPlayerConnected(player_id) then return end
  local ok, payload = pcall(Util.JsonDecode, data or "")
  if not ok or type(payload) ~= "table" or
     (payload.protocol ~= 1) or not supportedCareerModes[payload.mode] then
    print("[CareerMP040] Rejected invalid career mode hello from " .. tostring(player_id))
    return
  end
  entry.mode = payload.mode
  entry.careerActive = false
  entry.modeProtocol = 1
  print("[CareerMP040-DIAG] negotiated player=" .. tostring(player_id) .. " mode=" .. tostring(entry.mode) .. " careerActive=" .. tostring(entry.careerActive))
  MP.TriggerClientEventJson(player_id, "rxCareerModeConfig", {
    protocol = 1, mode = entry.mode, config = Config.client, mapServers = readMapServers()
  })
end

function careerModeReady(player_id, data)
  local entry = pendingActivation[player_id]
  print("[CareerMP040-DIAG] ready received player=" .. tostring(player_id) .. " pending=" .. tostring(entry ~= nil) .. " protocol=" .. tostring(entry and entry.modeProtocol) .. " mode=" .. tostring(entry and entry.mode) .. " connected=" .. tostring(MP.IsPlayerConnected(player_id)))
  if not entry or entry.modeProtocol ~= 1 or not MP.IsPlayerConnected(player_id) then return end
  local ok, payload = pcall(Util.JsonDecode, data or "")
  if not ok or type(payload) ~= "table" or payload.protocol ~= 1
     or payload.mode ~= entry.mode or payload.active ~= true then
    return
  end
  entry.careerActive = true
  print("[CareerMP040-DIAG] ready accepted player=" .. tostring(player_id) .. " careerActive=" .. tostring(entry.careerActive))
  MP.TriggerClientEventJson(player_id, "rxCareerModeReadyAck", { protocol = 1, mode = entry.mode, active = true })
  print("[CareerMP040] Player " .. tostring(player_id) ..
      " activated " .. tostring(entry.mode) .. " career")
end

function careerSyncRequested(player_id)
  local entry = pendingActivation[player_id]
  print("[CareerMP040-DIAG] sync requested player=" .. tostring(player_id) .. " pending=" .. tostring(entry ~= nil) .. " mode=" .. tostring(entry and entry.mode) .. " protocol=" .. tostring(entry and entry.modeProtocol))
  if not entry then return end
  if entry.mode ~= "overhaul" or entry.modeProtocol ~= 1 then return end
  MP.TriggerClientEventJson(player_id, "rxCareerSync", Config.client)
  -- No vanilla fallback: a successful sync is not an activated mode.
  -- Negotiation and mode readiness must be confirmed separately.
end'''
    if source.count(old) != 1:
        raise RuntimeError("CareerMP server activation handshake changed")
    source = source.replace(old, new, 1)
    # Preserve the activation timeout; log which handshake stage was missing.
    watchdog = '''\t\t\t\t\t\t\tMP.DropPlayer(id, "CareerMP failed to load!")'''
    watchdog_diag = '''\t\t\t\t\t\t\tlocal stage = pendingActivation[id].modeProtocol ~= 1 and "awaiting_mode_hello"
                              or pendingActivation[id].mode ~= "overhaul" and "invalid_mode"
                              or "awaiting_career_ready"
                            print("[CareerMP040-DIAG] activation timeout player=" .. tostring(id)
                              .. " stage=" .. stage .. " careerActive=" .. tostring(pendingActivation[id].careerActive)
                              .. " elapsed=" .. tostring(signalTimer:GetCurrent() - pendingActivation[id].joinTimestamp))
\t\t\t\t\t\t\tMP.DropPlayer(id, "CareerMP failed to load!")'''
    if source.count(watchdog) != 1:
        raise RuntimeError("CareerMP watchdog timeout layout changed")
    source = source.replace(watchdog, watchdog_diag, 1)
    # Do not allow the default upstream updater to replace our experimental
    # server code. Existing user config.json can override the default.
    if source.count("autoUpdate = true,") != 1:
        raise RuntimeError("CareerMP server autoUpdate default changed")
    source = source.replace("autoUpdate = true,", "autoUpdate = false,", 1)
    return source
