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

def patch_phone_marketplace(entries: dict[str, bytes]) -> None:
    for path, patch in ((NEGOTIATION, patch_negotiation), (SHOPPING, patch_listing_diagnostics)):
        if path not in entries:
            raise RuntimeError("Missing RLS phone marketplace source: " + path)
        entries[path] = patch(entries[path].decode("utf-8-sig")).encode("utf-8")
    print("PASS: phone marketplace negotiation result and diagnostics")
