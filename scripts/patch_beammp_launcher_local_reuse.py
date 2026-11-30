"""Opt-in local archive reuse for stock or faster-cached-mod-sync BeamMP Launcher.

Scans the real game user directory's mods tree (including repo and root).
For a server SHA-256 match, makes a temporary session hardlink instead of
copying or downloading. Does not link the user's archive into persistent cache.
If hardlinks are unavailable or verification fails, normal BeamMP sync runs.
Do not update/edit repository mods while a multiplayer session is running.
Dry run by default; --apply writes launcher source with an original backup.
Requires a separately compiled launcher and BEAMMP_REUSE_LOCAL_MODS=1.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import shutil

MARKER = "// CareerMP040 local session hardlink reuse"
OLD_MARKER = "// CareerMP040 optional local ZIP reuse before download"
HELPER_ANCHOR = 'void NewSyncResources(SOCKET Sock, const std::string& Mods, const std::vector<ModInfo> ModInfos) {'
CACHE_ANCHORS = (
    '        if (fs::exists(PathToSaveTo) && Utils::GetSha256HashReallyFastFile(PathToSaveTo) == ModInfoIter->Hash) {',
    '        if (fs::exists(PathToSaveTo) && CachedSha256(PathToSaveTo) == ModInfoIter->Hash) {',
)
HELPER = r'''// CareerMP040 local session hardlink reuse
// Only packed mods are candidates. Do not recurse into managed multiplayer
// or unpacked mod trees, or directory symlinks. Never change a source ZIP.
static std::string CareerMP040Lower(std::string s) {
    std::transform(s.begin(), s.end(), s.begin(),
        [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return s;
}

static std::unordered_multimap<uintmax_t, fs::path> CareerMP040LocalZips() {
    std::unordered_multimap<uintmax_t, fs::path> result;
    const auto root = fs::path(GetGamePath()) / "mods";
    std::error_code ec;
    fs::recursive_directory_iterator it(root, fs::directory_options::skip_permission_denied, ec), end;
    while (it != end && !Terminate) {
        const auto path = it->path();
        const auto relative = path.lexically_relative(root);
        const auto first = relative.begin();
        if (first != relative.end()) {
            const auto top = CareerMP040Lower(first->string());
            if (top == "multiplayer" || top == "unpacked") {
                it.disable_recursion_pending();
            } else {
                ec.clear();
                const auto status = it->symlink_status(ec);
                if (!ec && fs::is_regular_file(status) &&
                    CareerMP040Lower(path.extension().string()) == ".zip") {
                    const auto size = fs::file_size(path, ec);
                    if (!ec) result.emplace(size, path);
                }
            }
        }
        ec.clear();
        it.increment(ec);
        if (ec) break; // normal launcher sync remains available
    }
    return result;
}

static bool CareerMP040LinkLocal(const fs::path& source, const fs::path& target,
                                const ModInfo& mod) {
    std::error_code ec;
    if (Terminate || mod.Protected || mod.HashAlgorithm != "sha256" ||
        mod.Hash.size() != 64 || mod.Hash.find_first_not_of("0123456789abcdef") != std::string::npos)
        return false;
    if (!fs::is_regular_file(source, ec) || fs::file_size(source, ec) != mod.FileSize || ec)
        return false;
    fs::create_directories(target.parent_path(), ec);
    if (ec) return false;
    // If the two paths already refer to the same file, still check its bytes.
    if (fs::equivalent(source, target, ec)) {
        return Utils::GetSha256HashReallyFastFile(target) == mod.Hash;
    }
    ec.clear();
    // Never overwrite a file through a hardlink. Verify the temporary link
    // before the game can see it as a .zip. No cache hardlink is created.
    auto temporary = target;
    temporary += ".localreuse.tmp";
    fs::remove(temporary, ec);
    if (ec) return false;
    fs::create_hard_link(source, temporary, ec);
    if (ec) return false;
    bool valid = false;
    try {
        valid = fs::file_size(temporary) == mod.FileSize &&
                Utils::GetSha256HashReallyFastFile(temporary) == mod.Hash;
    } catch (const std::exception&) {
        valid = false;
    }
    if (!valid || Terminate) {
        fs::remove(temporary, ec);
        return false;
    }
    fs::rename(temporary, target, ec);
    if (ec) {
        fs::remove(temporary, ec);
        return false;
    }
    return true;
}

'''
INIT = r'''
    const char* localReuseSetting = std::getenv("BEAMMP_REUSE_LOCAL_MODS");
    const bool careerMP040ReuseLocal = localReuseSetting && std::string(localReuseSetting) == "1";
    const auto careerMP040LocalZipsBySize = careerMP040ReuseLocal
        ? CareerMP040LocalZips() : std::unordered_multimap<uintmax_t, fs::path>{};
    if (careerMP040ReuseLocal)
        info("[CareerMP040] scanned local packed mods (including repo): " + std::to_string(careerMP040LocalZipsBySize.size()));
'''
CALL = r'''        // Prefer verified local archives over cache copies, but keep the
        // normal server filename, activation acknowledgement and fallback.
        if (careerMP040ReuseLocal && !ModInfoIter->Protected) {
            auto modname = ModInfoIter->FileName;
#if defined(__linux__)
            modname = CareerMP040Lower(modname);
#endif
            const auto target = fs::path(GetGamePath()) / "mods/multiplayer" / modname;
            const auto range = careerMP040LocalZipsBySize.equal_range(ModInfoIter->FileSize);
            bool reused = false;
            // Try same-name candidates first, then identical renamed ZIPs.
            const auto wanted = CareerMP040Lower(ModInfoIter->FileName);
            for (int pass = 0; pass < 2 && !reused && !Terminate; ++pass) {
                for (auto it = range.first; it != range.second && !Terminate; ++it) {
                    const auto& source = it->second;
                    try {
                        const bool sameName = CareerMP040Lower(source.filename().string()) == wanted;
                        if (sameName != (pass == 0)) continue;
                        if (CareerMP040LinkLocal(source, target, *ModInfoIter)) {
                            reused = true;
                            info("[CareerMP040] local hardlink verified: " + ModInfoIter->FileName);
                            break;
                        }
                    } catch (const std::exception& e) {
                        debug(std::string("[CareerMP040] local reuse skipped: ") + e.what());
                    }
                }
            }
            if (reused) {
                UpdateUl(false, std::to_string(ModNo) + "/" + std::to_string(TotalMods) + ": " + ModInfoIter->FileName);
                WaitForConfirm();
                continue;
            }
            if (Terminate) break;
        }
'''

def transform(source: str) -> str:
    if MARKER in source or OLD_MARKER in source:
        raise RuntimeError("Already patched; start from a clean launcher checkout.")
    matches = [a for a in CACHE_ANCHORS if source.count(a) == 1]
    if source.count(HELPER_ANCHOR) != 1 or len(matches) != 1:
        raise RuntimeError("Unknown launcher Resources.cpp layout; refusing patch.")
    if source.count("#include <atomic>") != 1:
        raise RuntimeError("Missing expected header anchor.")
    source = source.replace("#include <atomic>",
        "#include <atomic>\n#include <algorithm>\n#include <cctype>\n#include <cstdlib>\n#include <unordered_map>", 1)
    source = source.replace(HELPER_ANCHOR, HELPER + HELPER_ANCHOR, 1)
    anchor = '    info("Syncing...");'
    at = source.index(anchor, source.index(HELPER_ANCHOR))
    if at > source.index(matches[0]):
        raise RuntimeError("Unexpected sync order.")
    source = source[:at] + source[at:].replace(anchor, anchor + INIT, 1)
    return source.replace(matches[0], CALL + matches[0], 1)

def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("launcher", type=Path, help="Local BeamMP-Launcher source root")
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    path = args.launcher / "src" / "Network" / "Resources.cpp"
    if not path.is_file():
        p.error(f"Missing launcher source: {path}")
    patched = transform(path.read_text(encoding="utf-8"))
    print(f"Patch anchors matched: {path}")
    if not args.apply:
        print("DRY RUN; add --apply to write backed-up source.")
        return
    backup = path.with_suffix(".cpp.bak")
    if backup.exists():
        p.error(f"Backup exists; refusing overwrite: {backup}")
    shutil.copy2(path, backup)
    path.write_text(patched, encoding="utf-8")
    print(f"Patched: {path}; original: {backup}")
    print("Compile the launcher and set BEAMMP_REUSE_LOCAL_MODS=1 before launching.")
    print("This prevents duplicate allocated bytes when hardlinking succeeds, not duplicate mod identities.")

if __name__ == "__main__":
    main()
