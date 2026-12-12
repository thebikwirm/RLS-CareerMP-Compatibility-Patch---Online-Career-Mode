"""Build the patched BeamMP launcher locally on Windows with CMake/vcpkg.

Does not install or launch the executable, edit game files, or use GitHub Actions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# Microsoft vcpkg release 2025.10.17, not a moving HEAD.
VCPKG_BASELINE = "74e6536215718009aae747d86d84b78376bf9e09"


def ensure_vcpkg_baseline(source: Path) -> None:
    """Supply a registry baseline for the generated launcher checkout."""
    manifest = source / "vcpkg.json"
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise RuntimeError(f"Invalid dependency manifest: {manifest}")
    config = source / "vcpkg-configuration.json"
    embedded = data.get("vcpkg-configuration", {})
    if config.is_file() or (isinstance(embedded, dict) and "default-registry" in embedded):
        # Respect operator/upstream registry configuration, rather than
        # silently changing which registry supplies the packages.
        print(f"Using existing vcpkg registry configuration in {source}", flush=True)
        return
    if "builtin-baseline" in data:
        if not isinstance(data["builtin-baseline"], str) or not re.fullmatch(r"[0-9a-f]{40}", data["builtin-baseline"]):
            raise RuntimeError(f"Invalid builtin-baseline in {manifest}")
        print(f"Using existing vcpkg baseline: {data['builtin-baseline']}", flush=True)
        return
    data["builtin-baseline"] = VCPKG_BASELINE
    temporary = manifest.with_suffix(".json.careermp-tmp")
    # Only the generated launcher manifest changes. Retain the original
    # dependency list, version constraints and any other manifest fields.
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
        temporary.replace(manifest)
    finally:
        if temporary.exists():
            temporary.unlink()
    print(f"Added vcpkg baseline: {VCPKG_BASELINE}", flush=True)


def visual_studio():
    program_files = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    vswhere = Path(program_files) / "Microsoft Visual Studio/Installer/vswhere.exe"
    if not vswhere.is_file():
        return None
    result = subprocess.run(
        [str(vswhere), "-latest", "-products", "*", "-requires",
         "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
         "-property", "installationPath"],
        capture_output=True, text=True, check=True)
    return Path(result.stdout.strip()) if result.stdout.strip() else None


def find_cmake(explicit, vs):
    candidates = [explicit, os.environ.get("CMAKE_EXE"), shutil.which("cmake")]
    if vs:
        candidates.append(vs / "Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe")
    candidates.append(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "CMake/bin/cmake.exe")
    for value in candidates:
        if value and Path(value).is_file():
            return Path(value).resolve()
    raise RuntimeError("CMake not found. Set CMAKE_EXE to your cmake.exe path.")


def find_vcpkg(explicit, vs):
    configured = explicit or os.environ.get("VCPKG_ROOT") or os.environ.get("VCPKG_INSTALLATION_ROOT")
    if configured:
        root = Path(configured).expanduser()
        if (root / "scripts/buildsystems/vcpkg.cmake").is_file():
            return root.resolve()
        raise RuntimeError(f"Configured vcpkg directory has no CMake toolchain: {root}")
    executable = shutil.which("vcpkg")
    candidates = [
        Path(executable).parent if executable else None,
        ROOT / "vcpkg", Path.home() / "vcpkg", Path.home() / "source/repos/vcpkg",
        Path("C:/vcpkg"), Path("D:/vcpkg"),
        vs / "VC/vcpkg" if vs else None,
    ]
    for root in candidates:
        if root and (root / "scripts/buildsystems/vcpkg.cmake").is_file():
            return root.resolve()
    raise RuntimeError("vcpkg not found. Set VCPKG_ROOT to your existing vcpkg folder and retry.")


def run(args, cwd):
    args = [str(arg) for arg in args]
    print("\n> " + subprocess.list2cmdline(args), flush=True)
    subprocess.run(args, cwd=cwd, check=True)


def dependency_root(build_dir: Path) -> Path:
    """Keep dependency scratch/install paths short, separate per build."""
    base = Path(os.environ.get("CAREERMP_VCPKG_CACHE") or
                Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "cmp-vcpkg")
    key = hashlib.sha256(str(build_dir.resolve()).casefold().encode("utf-8")).hexdigest()[:12]
    root = (base / key).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def show_dependency_failure(root: Path) -> None:
    """Expose the port's detailed configure/build output in Visual Studio."""
    logs = [p for p in (root / "blds").glob("*/*.log")
            if p.name.endswith(("-out.log", "-err.log"))]
    logs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for path in logs[:4]:
        print(f"\n--- {path} (last 60 lines) ---", flush=True)
        print("\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]), flush=True)


def build(source, build_dir, cmake, vcpkg, generator=None):
    source = source.resolve()
    build_dir = build_dir.resolve()
    if source == build_dir:
        raise RuntimeError("Use an out-of-source build directory.")
    if not (source / "CMakeLists.txt").is_file() or not (source / "vcpkg.json").is_file():
        raise RuntimeError(f"Launcher source or dependency manifest missing: {source}")
    for name, marker in (
        ("Core.cpp", "// CareerMP040 verify-only map transfer"),
        ("Resources.cpp", "// CareerMP040 verify-only map transfer"),
        ("Resources.cpp", "// CareerMP040 local session hardlink reuse"),
        ("GlobalHandler.cpp", "// CareerMP040 join old ping worker"),
    ):
        if marker not in (source / "src/Network" / name).read_text(encoding="utf-8"):
            raise RuntimeError(f"Launcher patch missing in {name}. Run Option 2.")
    ensure_vcpkg_baseline(source)
    toolchain = vcpkg / "scripts/buildsystems/vcpkg.cmake"
    deps = dependency_root(build_dir)
    install_dir = deps / "installed"
    install_options = ";".join((
        f"--x-buildtrees-root={ (deps / 'blds').as_posix() }",
        f"--x-packages-root={ (deps / 'pkgs').as_posix() }",
    ))
    print(f"Short vcpkg dependency directory: {deps}", flush=True)
    print(f"Source: {source}\nBuild: {build_dir}\nCMake: {cmake}\nvcpkg: {vcpkg}", flush=True)
    args = [cmake, "-S", source, "-B", build_dir,
            f"-DCMAKE_TOOLCHAIN_FILE={toolchain.as_posix()}",
            "-DVCPKG_TARGET_TRIPLET=x64-windows-static",
            f"-DVCPKG_INSTALLED_DIR:PATH={install_dir.as_posix()}",
            f"-DVCPKG_INSTALL_OPTIONS={install_options}",
            "-DCMAKE_BUILD_TYPE=Release"]
    if generator:
        args.extend(["-G", generator])
    # CMake normally selects the installed Visual Studio generator on Windows.
    # Ninja/other explicitly selected generators use the developer environment.
    if not generator or generator.startswith("Visual Studio"):
        args.extend(["-A", "x64"])
    try:
        run(args, source)
    except subprocess.CalledProcessError:
        try:
            show_dependency_failure(deps)
        except OSError as exc:
            print(f"Could not read dependency logs: {exc}", flush=True)
        raise
    run([cmake, "--build", build_dir, "--config", "Release", "--parallel"], source)
    exe = build_dir / "Release/BeamMP-Launcher.exe"
    if not exe.is_file():
        exe = build_dir / "BeamMP-Launcher.exe"
    if not exe.is_file():
        raise RuntimeError("CMake succeeded but the expected launcher executable was not found.")
    print(f"\nCompiled launcher: {exe}", flush=True)
    print("Keep your original launcher. Close BeamNG and other BeamMP launchers before testing.")
    print(f'Test command: "{exe}" --no-download', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "built-beammp-perf/BeamMP-Launcher")
    parser.add_argument("--build-dir", type=Path)
    parser.add_argument("--cmake")
    parser.add_argument("--vcpkg", type=Path)
    parser.add_argument("--generator", default=os.environ.get("CMAKE_GENERATOR"))
    args = parser.parse_args()
    if os.name != "nt":
        parser.exit(1, "This helper targets the Windows launcher.\n")
    try:
        vs = visual_studio()
        cmake = find_cmake(args.cmake, vs)
        vcpkg = find_vcpkg(args.vcpkg, vs)
        build(args.source, args.build_dir or args.source / "build-windows",
              cmake, vcpkg, args.generator)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Launcher build failed: {exc}\n")


if __name__ == "__main__":
    main()
