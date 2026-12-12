cmake_minimum_required(VERSION 3.21)
project(CareerMP_RLS_040 LANGUAGES NONE)

# The root project orchestrates ZIP/Lua/Python builds. The C++ launcher has
# its own nested CMake project and vcpkg manifest.
find_package(Python3 3.11 REQUIRED COMPONENTS Interpreter)
set(CAREERMP_CLIENT_ZIP "D:/beamng stuff/current/mods/multiplayer/BeamMP.zip" CACHE FILEPATH "Installed BeamMP client ZIP")
set(CAREERMP_MAP_INFO "${CMAKE_SOURCE_DIR}/rls-map-info.json" CACHE FILEPATH "Reviewed RLS map metadata")
set(CAREERMP_SERVER_ADDRESS "127.0.0.1" CACHE STRING "Client-reachable server address")

function(career_target name action)
    # Explicit targets only for operations that modify live installations.
    add_custom_target(${name} ${ARGN}
        COMMAND "${CMAKE_COMMAND}" -E env "CAREERMP_SERVER_ADDRESS=${CAREERMP_SERVER_ADDRESS}"
            "${Python3_EXECUTABLE}" -u "${CMAKE_SOURCE_DIR}/scripts/studio_build.py"
            "${action}" --client-zip "${CAREERMP_CLIENT_ZIP}" --map-info "${CAREERMP_MAP_INFO}"
        WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
        USES_TERMINAL VERBATIM)
endfunction()

career_target(Build_RLS_CareerMP build-patches ALL)
career_target(Deploy_Both_Servers deploy)
career_target(Build_BeamMP_Client build-client)
career_target(Install_BeamMP_Client install-client)
career_target(Build_BeamMP_Launcher build-launcher)
career_target(Check_Shared_Resources check-pools)
career_target(Sync_Shared_Map_Resources sync-map-resources)
career_target(Audit_Duplicate_Mods audit-mods)
career_target(Check_Map_Info check-map-info)
career_target(Install_Map_Info install-map-info)
career_target(Update_All update-all)
career_target(Launch_BeamMP launch)
career_target(Run_Tests test)
