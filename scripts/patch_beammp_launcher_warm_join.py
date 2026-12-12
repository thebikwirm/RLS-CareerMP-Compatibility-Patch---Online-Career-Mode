"""Prepare the launcher-side, verify-only warm-map-join protocol.

H<address>:<port> is an explicit warm request. C remains a cold join.
This is a preparatory patch: do not send H from the game until its warm
join state machine and launcher capability negotiation are installed.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import shutil

MARKER = "// CareerMP040 verify-only map transfer"

def once(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise RuntimeError("Unexpected warm join anchor: " + old[:100])
    return source.replace(old, new, 1)

def patch_core(source: str) -> str:
    if MARKER in source:
        return source
    source = once(source, "#include <future>", "#include <future>\n#include <atomic>")
    source = once(source, "void StartSync(const std::string& Data) {", r'''// CareerMP040 verify-only map transfer
// Keep the mode immutable while the server worker is running.
std::atomic<bool> careerMP040WarmJoin{false};
static std::atomic<bool> careerMP040ServerWorker{false};

void StartSync(const std::string& Data) {
    if (careerMP040ServerWorker.load()) {
        CoreSend("Hbusy");
        return;
    }
    careerMP040WarmJoin.store(Data.at(0) == 'H');''')
    source = once(source,
        "    std::thread GS(TCPGameServer, IP, std::stoi(Data.substr(Data.find(':') + 1)));\n    GS.detach();",
        r'''    const int port = std::stoi(Data.substr(Data.find(':') + 1));
    careerMP040ServerWorker.store(true);
    try {
        std::thread GS([IP, port]() {
            try {
                TCPGameServer(IP, port);
            } catch (const std::exception& e) {
                error(std::string("[CareerMP040] server worker failed: ") + e.what());
            }
            careerMP040WarmJoin.store(false);
            careerMP040ServerWorker.store(false);
        });
        GS.detach();
    } catch (...) {
        careerMP040WarmJoin.store(false);
        careerMP040ServerWorker.store(false);
        throw;
    }''')
    return once(source, "    case 'C':\n        StartSync(Data);", r'''    case 'H': // Explicit verify-only warm map handoff
        if (Data == "Hprobe") {
            CoreSend("Hsupported:1");
        } else {
            // Do not let malformed custom requests reach stock stoi/DNS.
            static const std::regex endpoint(R"(^H[A-Za-z0-9.-]{1,253}:[0-9]{1,5}$)");
            if (!std::regex_match(Data, endpoint) ||
                std::stoi(Data.substr(Data.find(':') + 1)) < 1 ||
                std::stoi(Data.substr(Data.find(':') + 1)) > 65535) {
                CoreSend("Herror:Invalid destination endpoint");
            } else {
                StartSync(Data);
            }
        }
        Data.clear();
        break;
    case 'C':
        StartSync(Data);''')

VERIFY = r'''// CareerMP040 verify-only map transfer
extern std::atomic<bool> careerMP040WarmJoin;

static std::string CareerMP040WarmLower(std::string s) {
    std::transform(s.begin(), s.end(), s.begin(),
        [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return s;
}

// Reject the entire transfer before issuing the mod list or touching files.
// Check the actual retained ZIP bytes, not cached digest metadata.
static bool CareerMP040VerifyPool(const std::vector<ModInfo>& mods, std::string& why) {
    try {
        const auto root = fs::path(GetGamePath()) / "mods/multiplayer";
        std::map<std::string, fs::path> retained;
        for (const auto& entry : fs::directory_iterator(root)) {
            if (CareerMP040WarmLower(entry.path().extension().string()) != ".zip") continue;
            const auto name = CareerMP040WarmLower(entry.path().filename().string());
            if (name == "beammp.zip") continue;
            if (!entry.is_regular_file() || !retained.emplace(name, entry.path()).second) {
                why = "Invalid or duplicate retained archive: " + name;
                return false;
            }
        }
        std::set<std::string> seen;
        for (const auto& mod : mods) {
            if (Terminate) { why = "Transfer cancelled"; return false; }
            const auto name = CareerMP040WarmLower(mod.FileName);
            const auto path = fs::path(mod.FileName);
            if (name == "beammp.zip" || path.filename() != path ||
                mod.FileName.find_first_of("/\\:;") != std::string::npos ||
                CareerMP040WarmLower(path.extension().string()) != ".zip" ||
                !seen.insert(name).second || mod.HashAlgorithm != "sha256" ||
                mod.Hash.size() != 64 ||
                mod.Hash.find_first_not_of("0123456789abcdef") != std::string::npos) {
                why = "Invalid destination manifest: " + mod.FileName;
                return false;
            }
            const auto found = retained.find(name);
            if (found == retained.end() || fs::file_size(found->second) != mod.FileSize ||
                Utils::GetSha256HashReallyFastFile(found->second) != mod.Hash) {
                why = "Missing or changed archive: " + mod.FileName;
                return false;
            }
        }
        if (seen.size() != retained.size()) {
            why = "Destination does not approve every retained archive";
            return false;
        }
        return true;
    } catch (const std::exception& e) {
        why = e.what();
        return false;
    }
}

static void CareerMP040RejectWarm(const std::string& why) {
    error("[CareerMP040] warm join refused: " + why);
    CoreSend("Herror:" + why);
    Abord();
}

static void CareerMP040WarmSync(SOCKET sock, const std::vector<ModInfo>& mods) {
    std::string why;
    if (!CareerMP040VerifyPool(mods, why) || Terminate) {
        CareerMP040RejectWarm(why);
        return;
    }
    std::string names;
    for (const auto& mod : mods) names += mod.FileName + ";";
    // A future Lua client must confirm every listed archive is mounted
    // and approved before it requests the map. No copies or downloads.
    CoreSend("Hverified");
    CoreSend("L" + names);
    TCPSend("Done", sock);
    info("[CareerMP040] warm resource manifest verified; resource sync skipped");
}

'''

def patch_resources(source: str) -> str:
    if MARKER in source:
        return source
    source = once(source, "#include <atomic>",
        "#include <atomic>\n#include <algorithm>\n#include <cctype>\n#include <map>\n#include <set>")
    anchor = "void NewSyncResources(SOCKET Sock, const std::string& Mods, const std::vector<ModInfo> ModInfos) {"
    source = once(source, anchor, VERIFY + anchor + """
    if (careerMP040WarmJoin.load()) {
        CareerMP040WarmSync(Sock, ModInfos);
        return;
    }""")
    # Stock parser may return a partial result after a malformed entry.
    # Warm requests must parse the entire manifest before authorizing reuse.
    source = once(source, '    debug("Mod info: " + Ret);', '''    debug("Mod info: " + Ret);
    if (careerMP040WarmJoin.load()) {
        const auto json = nlohmann::json::parse(Ret, nullptr, false);
        const auto parsed = ModInfo::ParseModInfosFromPacket(Ret);
        if (Terminate || !json.is_array() || !parsed.has_value() ||
            !parsed->first || parsed->second.size() != json.size()) {
            CareerMP040RejectWarm("Destination manifest missing or malformed");
            return;
        }
        CareerMP040WarmSync(Sock, parsed->second);
        return;
    }''')
    # Legacy server replies cannot prove the hashes. Never fall through to
    # the copy/download path on a warm request.
    return once(source, "    if (Ret.empty())\n        return;\n\n    if (!SecurityWarning())",
        """    if (careerMP040WarmJoin.load()) {
        CareerMP040RejectWarm("Destination did not provide a SHA-256 resource manifest");
        return;
    }
    if (Ret.empty())
        return;

    if (!SecurityWarning())""")

def patch_worker(source: str) -> str:
    """Do not allow a detached old ping worker to survive a server handoff."""
    marker = "// CareerMP040 join old ping worker"
    if marker in source:
        return source
    source = once(source, "    Ping.detach();\n    UDPClientMain(IP, Port);", """    // CareerMP040 join old ping worker
    UDPClientMain(IP, Port);""")
    source = once(source, '    Terminate = true;\n    info("Connection Terminated!");\n}\nvoid TCPGameServer',
        '    Terminate = true;\n    Ping.join();\n    info("Connection Terminated!");\n}\nvoid TCPGameServer')
    # Closing the listener does not close its accepted proxy socket.
    # Shut down the latter to wake the reader; its owning worker closes it.
    source = once(source, '    GSocket = -1;\n}\n\nSOCKET SetupListener()', '''    GSocket = -1;
    if (CSocket != (SOCKET)-1)
        shutdown(CSocket, SD_BOTH);
}

SOCKET SetupListener()''')
    return once(source, '    if (CSocket != SOCKET_ERROR)\n        KillSocket(CSocket);\n    debug("END OF GAME SERVER");',
        '    if (CSocket != SOCKET_ERROR)\n        KillSocket(CSocket);\n    CSocket = -1;\n    debug("END OF GAME SERVER");')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("launcher", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    changes = []
    for name, transform in (("Core.cpp", patch_core), ("Resources.cpp", patch_resources), ("GlobalHandler.cpp", patch_worker)):
        path = args.launcher / "src/Network" / name
        original = path.read_text(encoding="utf-8")
        updated = transform(original)
        if updated != original:
            backup = path.with_suffix(".cpp.pre-warm")
            if backup.exists():
                raise RuntimeError(f"Backup already exists: {backup}")
            changes.append((path, backup, updated))
        print(f"Verified patch layout: {path}")
    if args.apply:
        for path, backup, updated in changes:
            shutil.copy2(path, backup)
            path.write_text(updated, encoding="utf-8")
    print("Launcher warm protocol source prepared; compilation and client integration still required." if args.apply else "Dry run only.")

if __name__ == "__main__":
    main()
