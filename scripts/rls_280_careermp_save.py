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

def patch_pause_save(entries: dict[str, bytes]) -> None:
    patch_save_api(entries)
    if PAUSE not in entries:
        raise RuntimeError("RLS pause menu extension missing")
    s = entries[PAUSE].decode("utf-8")
    if "-- CareerMP040 Save Career button:" in s:
        return
    if s.count(ANCHOR) != 1 or s.count(OLD_END) != 1:
        raise RuntimeError("RLS pause menu structure changed")
    s = s.replace(ANCHOR, INSERT, 1).replace(OLD_END, NEW_END, 1)
    entries[PAUSE] = s.encode("utf-8")
