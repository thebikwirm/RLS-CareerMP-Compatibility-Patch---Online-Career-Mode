"""Keep phone negotiation results explicit across RLS 2.8 release variants.

The phone only opens its chat after the Lua start call succeeds. Some source
variants may not return a boolean. A newly initialized negotiation token is
required before treating a nil return as success; never override a refusal.
"""
from __future__ import annotations
import re

NEGOTIATION = "lua/ge/extensions/overhaul/career/market/marketplace/negotiation.lua"
SHOPPING = "lua/ge/extensions/overhaul/career/market/vehicleShopping.lua"
MARKER = "-- CareerMP040 phone offer result"

def patch_negotiation(source: str) -> str:
    if MARKER in source:
        return source
    source = source.replace("\r\n", "\n")
    # Insert in the negotiation instance's scope, immediately before its
    # public export table. Validate the state variables we rely on.
    for name in ("negotiationToken", "negotiationActive", "shopId", "amISelling"):
        if not re.search(r"(?m)^[ \t]*local[ \t]+" + name + r"\b", source):
            raise RuntimeError("RLS negotiation state changed: " + name)
    if not re.search(r"(?m)^[ \t]*local function startNegotiateSellingOffer\(", source):
        raise RuntimeError("RLS startNegotiateSellingOffer declaration missing")
    exports = list(re.finditer(r"(?m)^([ \t]*)return[ \t]*\{[ \t]*\n(?=(?:[^\n]*\n){0,20}[ \t]*startNegotiateSellingOffer[ \t]*=[ \t]*startNegotiateSellingOffer,)", source))
    if len(exports) != 1:
        raise RuntimeError(f"RLS negotiation export table changed: {len(exports)} matches")
    start = exports[0].start()
    wrapper = """  -- CareerMP040 phone offer result
  local function startPhoneAwareSellingOffer(requestedShopId, fromPhone)
    if fromPhone ~= true then return startNegotiateSellingOffer(requestedShopId, fromPhone) end
    local before = negotiationToken
    local id = tonumber(requestedShopId)
    local listing = id and overhaul_career_market_vehicleShopping.getVehicleInfoByShopId(id)
    log("I", "RLSCareerMP040", "Phone offer requested; shopId=" .. tostring(requestedShopId)
      .. ", listing=" .. tostring(listing ~= nil)
      .. ", negotiable=" .. tostring(listing and listing.negotiationPossible)
      .. ", discount=" .. tostring(listing and listing.discountPercentage)
      .. ", reason=" .. tostring(listing and listing.negotiationDisabledReason))
    local ok, result = pcall(startNegotiateSellingOffer, requestedShopId, fromPhone)
    if not ok then
      log("E", "RLSCareerMP040", "Phone offer failed: " .. tostring(result))
      guihooks.trigger("toastrMsg", {type = "error", title = "Marketplace", msg = "Could not open negotiation. See beamng.log."})
      return false
    end
    local started = id ~= nil and negotiationToken ~= before and negotiationActive == true
      and tonumber(shopId) == id and amISelling == false
    if result ~= false and started then
      log("I", "RLSCareerMP040", "Phone negotiation initialized; shopId=" .. tostring(id) .. ", original result=" .. tostring(result))
      return true
    end
    log("W", "RLSCareerMP040", "Phone negotiation not opened; result=" .. tostring(result)
      .. ", newSession=" .. tostring(started))
    if not listing then
      guihooks.trigger("toastrMsg", {type = "warning", title = "Marketplace", msg = "Listing no longer available. Refresh the marketplace."})
    end
    return false
  end

"""
    source = source[:start] + wrapper + source[start:]
    old = "startNegotiateSellingOffer = startNegotiateSellingOffer,"
    if source.count(old) != 1:
        raise RuntimeError("Ambiguous RLS negotiation export")
    return source.replace(old, "startNegotiateSellingOffer = startPhoneAwareSellingOffer,", 1)

def patch_listing_diagnostics(source: str) -> str:
    if "-- CareerMP040 phone listing diagnostics" in source:
        return source
    # getListing is the phone's selected-listing API. Log eligibility even
    # when Vue disables the CTA and never calls startNegotiateSellingOffer.
    anchor = "M.getListing = parts.ui.getListing"
    if source.count(anchor) != 1:
        print("NOTE: phone listing diagnostic export differs; skipping optional listing probe")
        return source
    return source.replace(anchor, """-- CareerMP040 phone listing diagnostics
M.getListing = function(id)
  local listing = parts.ui.getListing(id)
  log("I", "RLSCareerMP040", "Phone listing; shopId=" .. tostring(id)
    .. ", available=" .. tostring(listing ~= nil)
    .. ", negotiable=" .. tostring(listing and listing.negotiationPossible)
    .. ", discount=" .. tostring(listing and listing.discountPercentage)
    .. ", reason=" .. tostring(listing and listing.negotiationDisabledReason))
  return listing
end""", 1)

INSPECTION = "lua/ge/extensions/overhaul/career/market/inspectVehicle.lua"

def patch_travel(source: str) -> str:
    if "-- CareerMP040 wait for inspection spawn" in source:
        return source
    source = source.replace("\r\n", "\n")
    # The ordinary RLS inspection job owns parking, routing, and cleanup.
    # Do not hail a taxi until the selected inspection exists and has survived
    # BeamMP's server acknowledgment. Never resurrect a server-rejected car.
    anchor = re.compile(r"(?m)^([ \t]*)job\.sleep\(INSPECTION_SETTLE_S\)[ \t]*$")
    matches = list(anchor.finditer(source))
    if len(matches) != 1:
        print("NOTE: RLS taxi settle callback differs; skipping optional taxi readiness guard")
        return source
    match = matches[0]
    indent = match.group(1)
    guard = """job.sleep(INSPECTION_SETTLE_S)
-- CareerMP040 wait for inspection spawn
if MPCoreNetwork and MPCoreNetwork.isMPSession and MPCoreNetwork.isMPSession() then
  local ready = false
  local stableId, stableTime
  local elapsed = 0
  while elapsed < 12 do
    if not MPCoreNetwork.isMPSession() then return end
    local inspection = overhaul_career_market_inspectVehicle
    local info = inspection and inspection.getSpawnedVehicleInfo()
    local id = info and tonumber(info.shopId) == tonumber(_shopId) and info.vehId
    local tracked = id and MPVehicleGE and MPVehicleGE.getVehicleByGameID
      and MPVehicleGE.getVehicleByGameID(id)
    if id and getObjectByID(id) and tracked and tracked.isLocal and not tracked.isDeleted then
      if stableId == id then
        stableTime = (stableTime or 0) + 0.25
      else
        stableId, stableTime = id, 0
      end
      if stableTime >= 1 then ready = true; break end
    else
      stableId, stableTime = nil, 0
    end
    job.sleep(0.25)
    elapsed = elapsed + 0.25
  end
  if not ready then
    log("W", "RLSCareerMP040", "Taxi not hailed: inspection vehicle missing or not accepted by BeamMP; shopId=" .. tostring(_shopId))
    guihooks.trigger("toastrMsg", {type = "warning", title = "Marketplace", msg = "Inspection vehicle unavailable. Check the server vehicle limit or try another listing."})
    return
  end
  log("I", "RLSCareerMP040", "Inspection vehicle confirmed before taxi; shopId=" .. tostring(_shopId))
end"""
    return source[:match.start()] + "\n".join(indent + line for line in guard.splitlines()) + source[match.end():]

def patch_inspection_diagnostics(source: str) -> str:
    if "-- CareerMP040 inspection destruction diagnostics" in source:
        return source
    source = source.replace("\r\n", "\n")
    # Do not retain stale route markers or change vehicle deletion semantics.
    anchor = re.compile(r"(?m)^([ \t]*)if vehId == state\.testDriveVehInfo\.vehId then[ \t]*\n([ \t]*)resetInspectionData\(\)")
    matches = list(anchor.finditer(source))
    if len(matches) != 1:
        print("NOTE: inspection destruction callback differs; skipping optional removal diagnostics")
        return source
    match = matches[0]
    indent = match.group(2)
    replacement = match.group(1) + "if vehId == state.testDriveVehInfo.vehId then\n" + "\n".join(indent + line for line in (
        '-- CareerMP040 inspection destruction diagnostics',
        'if MPCoreNetwork and MPCoreNetwork.isMPSession and MPCoreNetwork.isMPSession() then',
        '  log("W", "RLSCareerMP040", "Inspection vehicle destroyed; clearing route; shopId="',
        '    .. tostring(state.testDriveVehInfo.shopId) .. ", vehicleId=" .. tostring(vehId))',
        'end',
        'resetInspectionData()'))
    return source[:match.start()] + replacement + source[match.end():]

def patch_phone_marketplace(entries: dict[str, bytes]) -> None:
    for path, patch in ((NEGOTIATION, lambda source: patch_travel(patch_negotiation(source))), (SHOPPING, patch_listing_diagnostics), (INSPECTION, patch_inspection_diagnostics)):
        if path not in entries:
            raise RuntimeError("Missing RLS phone marketplace source: " + path)
        entries[path] = patch(entries[path].decode("utf-8-sig")).encode("utf-8")
    print("PASS: phone marketplace negotiation and inspection travel diagnostics")
