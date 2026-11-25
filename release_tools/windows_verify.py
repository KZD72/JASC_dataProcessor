"""Verify real frozen executables and an actual per-user NSIS installation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import time
import uuid

from release_tools.windows_payload import ROOT, WORK, BUNDLE, OUTPUT

UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\JASCDataProcessor"


def run(command: list[str] | str, cwd: Path, *, timeout: int = 240) -> subprocess.CompletedProcess:
    environment = dict(os.environ, PATH=str(Path(os.environ["WINDIR"])/"System32"),
                       PYTHONHOME=str(cwd/"no external python"), PYTHONPATH=str(cwd/"no site packages"),
                       QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1",
                       MPLCONFIGDIR=str(cwd/"matplotlib"))
    for name in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "VIRTUAL_ENV"):
        environment.pop(name, None)
    result = subprocess.run(command, cwd=cwd, env=environment, capture_output=True, text=True,
                            timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError(f"Command failed ({result.returncode}): {command}\n{result.stdout}\n{result.stderr}")
    return result


def verify_manifest(directory: Path) -> dict:
    manifest = json.loads((directory/"payload-manifest.json").read_text(encoding="utf-8"))
    for name, expected in manifest["files"].items():
        path = directory/name
        if not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError(f"Unsafe manifest path: {name}")
        if path.stat().st_size != expected["bytes"] or hashlib.sha256(path.read_bytes()).hexdigest() != expected["sha256"]:
            raise ValueError(f"Payload differs: {name}")
    return {"files_verified": len(manifest["files"]), "bytes": sum(row["bytes"] for row in manifest["files"].values())}


def verify_bundle(directory: Path, label: str) -> dict:
    cwd = WORK/"verification"/f"{label} unrelated working directory"
    cwd.mkdir(parents=True, exist_ok=True)
    evidence = {"payload": verify_manifest(directory), "executables": {}}
    for name in ("JASC.exe", "JASC-cli.exe"):
        image = (directory/name).read_bytes()
        offset = struct.unpack_from("<I", image, 0x3c)[0]
        machine = struct.unpack_from("<H", image, offset+4)[0]
        subsystem = struct.unpack_from("<H", image, offset+24+68)[0]
        if machine != 0x8664 or subsystem != (2 if name == "JASC.exe" else 3):
            raise RuntimeError(f"Wrong PE architecture/subsystem: {name}, {machine}, {subsystem}")
        report_path = cwd/(name+".json")
        run([str(directory/name), "--packaging-check", str(report_path)], cwd)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if not report["passed"] or not report["frozen"] or len(report["parallel"]["child_pids"]) != 2:
            raise RuntimeError(f"Frozen diagnostics failed: {report}")
        evidence["executables"][name] = report
        report["pe_machine"] = "AMD64"
        report["pe_subsystem"] = "Windows GUI" if subsystem == 2 else "Console"
        print(f"{label}: {name}: two child processes, eight formula jobs, assets/GUI/Excel passed", flush=True)
    return evidence


def inspect_shortcut(path: Path) -> dict:
    script = WORK/"inspect-shortcut.ps1"
    script.write_text("param([string]$ShortcutPath)\n$ErrorActionPreference = 'Stop'\n"
                      "$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($ShortcutPath)\n"
                      "@{TargetPath=$shortcut.TargetPath;WorkingDirectory=$shortcut.WorkingDirectory} | ConvertTo-Json\n", encoding="utf-8")
    powershell = Path(os.environ["WINDIR"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    result = run([str(powershell), "-NoProfile", "-File", str(script), str(path)], WORK)
    return json.loads(result.stdout)


def registry_location() -> str | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as key:
            return winreg.QueryValueEx(key, "InstallLocation")[0]
    except FileNotFoundError:
        return None


def verify_extracted_payload(setup: Path) -> dict:
    """Decode the actual installer without performing its per-user integration."""
    before = registry_location()
    shortcuts = Path(os.environ["APPDATA"])/"Microsoft/Windows/Start Menu/Programs/JASC Data Processor"
    shortcuts_existed = shortcuts.exists()
    destination = (WORK/"verification"/("extracted payload "+uuid.uuid4().hex[:8])).resolve()
    if not destination.is_relative_to(WORK.resolve()) or destination.exists():
        raise RuntimeError("Payload extraction destination must be a fresh workspace folder.")
    cwd = WORK/"verification/extraction unrelated working directory"
    cwd.mkdir(parents=True, exist_ok=True)
    run(subprocess.list2cmdline([str(setup)])+" /S /EXTRACTONLY /D="+str(destination), cwd)
    if (destination/"Uninstall.exe").exists() or (destination/"install.ini").exists():
        raise RuntimeError("Extraction-only mode performed installation work.")
    if registry_location() != before or shortcuts.exists() != shortcuts_existed:
        raise RuntimeError("Extraction-only mode changed per-user integration.")
    if (destination/"payload-manifest.json").read_bytes() != (BUNDLE/"payload-manifest.json").read_bytes():
        raise RuntimeError("The embedded installer manifest differs from the staged payload.")
    return {"setup_sha256": hashlib.sha256(setup.read_bytes()).hexdigest(),
            "extraction_directory": str(destination), "no_registration_or_shortcuts_created": True,
            "frozen_checks": verify_bundle(destination, "extracted payload")}


def verify_install(setup: Path) -> dict:
    import winreg
    if registry_location():
        raise RuntimeError("A JASC installation already exists; refusing to alter it for testing.")
    shortcuts = Path(os.environ["APPDATA"])/"Microsoft/Windows/Start Menu/Programs/JASC Data Processor"
    if shortcuts.exists():
        raise RuntimeError("Existing JASC shortcuts found; refusing to replace them for testing.")
    destination = (WORK/"verification"/("installed app "+uuid.uuid4().hex[:8])).resolve()
    if not destination.is_relative_to(WORK.resolve()) or destination.exists():
        raise RuntimeError("Installer test destination is not a fresh workspace folder.")
    cwd = WORK/"verification/installer unrelated working directory"
    cwd.mkdir(parents=True, exist_ok=True)
    # NSIS requires /D to be last, without quotes around the path, even with spaces.
    command = subprocess.list2cmdline([str(setup)])+" /S /D="+str(destination)
    run(command, cwd)
    if registry_location() != str(destination):
        raise RuntimeError("Installed apps registration is missing or points to the wrong directory.")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as key:
        registration = {name: winreg.QueryValueEx(key, name)[0] for name in (
            "DisplayName", "DisplayVersion", "Publisher", "UninstallString", "QuietUninstallString")}
    shortcut_info = inspect_shortcut(shortcuts/"JASC.lnk")
    if Path(shortcut_info["TargetPath"]).resolve() != destination/"JASC.exe":
        raise RuntimeError(f"Wrong Start menu target: {shortcut_info}")
    if Path(shortcut_info["WorkingDirectory"]).resolve() != destination:
        raise RuntimeError(f"Wrong shortcut working directory: {shortcut_info}")
    if not all((shortcuts/name).is_file() for name in ("User Manual.lnk", "Examples.lnk", "Uninstall JASC.lnk")):
        raise RuntimeError("One of the documentation/uninstall shortcuts is missing.")
    frozen = verify_bundle(destination, "installed")
    sentinel = destination/"My personal project.txt"
    sentinel.write_text("Keep this user-created file.\n", encoding="utf-8")
    # Copy the uninstaller outside its target, using NSIS's documented _?= mode.
    # This allows an accurate process exit status without deleting a running image.
    uninstaller = cwd/"test-uninstaller.exe"
    shutil.copy2(destination/"Uninstall.exe", uninstaller)
    run(subprocess.list2cmdline([str(uninstaller)])+" /S _?="+str(destination), cwd)
    if registry_location() is not None or shortcuts.exists() or (destination/"JASC.exe").exists():
        raise RuntimeError("Uninstall did not remove the application/registration/shortcuts.")
    if sentinel.read_text(encoding="utf-8") != "Keep this user-created file.\n":
        raise RuntimeError("Uninstaller removed user-created data.")
    remaining = [path.relative_to(destination).as_posix() for path in destination.rglob("*") if path.is_file()]
    if remaining != [sentinel.name]:
        raise RuntimeError(f"Unexpected installed files left behind: {remaining}")
    return {"install_directory": str(destination), "registration": registration,
            "shortcut": shortcut_info, "frozen_checks": frozen,
            "uninstall_removed_payload_registration_shortcuts": True, "user_file_preserved": True}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("bundle", "payload", "install"))
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    path = OUTPUT/"verification.json"
    evidence = json.loads(path.read_text(encoding="utf-8")) if path.is_file() and args.action != "bundle" else {}
    started = time.perf_counter()
    if args.action == "bundle":
        evidence["bundle"] = verify_bundle(BUNDLE.resolve(), "bundle")
        evidence["installation_test_status"] = "not_run"
    elif args.action == "payload":
        evidence["installer_payload"] = verify_extracted_payload((OUTPUT/"Setup.exe").resolve())
    else:
        evidence["installation"] = verify_install((OUTPUT/"Setup.exe").resolve())
        evidence["installation_test_status"] = "passed"
    evidence["clean_windows_machine_tested"] = False
    evidence["code_signed"] = False
    evidence["nsis_filename_diagnostic"] = "Warning 9000 specifically acknowledged for the requested literal Setup.exe name; /WX remains enabled for all other diagnostics."
    evidence[args.action+"_seconds"] = round(time.perf_counter()-started, 3)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evidence, indent=2)+"\n", encoding="utf-8")
    print(f"Verified {args.action}; evidence: {path}", flush=True)


if __name__ == "__main__":
    main()
