"""Stage curated offline resources, notices, source and a hashed NSIS payload."""
from __future__ import annotations

import argparse
import hashlib
from importlib import metadata
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED

from packaging.requirements import Requirement
from release_tools.linux_package import release_sources

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT/"artifacts/windows_installer"
BUNDLE = ROOT/"artifacts/standalone/JASC"
OUTPUT = ROOT/"output/installers"
PACKAGES = ("PySide6", "pandas", "polars", "openpyxl", "numpy", "matplotlib", "scipy",
            "odrpack", "SciencePlots", "statsmodels", "cryptography")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def environment_inventory() -> list[dict]:
    pending, seen, result = list(PACKAGES), set(), []
    while pending:
        name = pending.pop()
        dist = metadata.distribution(name)
        key = dist.metadata["Name"].lower().replace("_", "-")
        if key in seen:
            continue
        seen.add(key)
        result.append({"name": dist.metadata["Name"], "version": dist.version,
                       "license": dist.metadata.get("License-Expression") or dist.metadata.get("License", ""),
                       "project_urls": dist.metadata.get_all("Project-URL", [])})
        for raw in dist.requires or []:
            requirement = Requirement(raw)
            if requirement.marker is None or requirement.marker.evaluate({"extra": ""}):
                pending.append(requirement.name)
    return sorted(result, key=lambda row: row["name"].lower())


def prepare() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    if sys.maxsize <= 2**32 or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise ValueError("Use the existing Windows x64 Python environment.")
    from PIL import Image
    with Image.open(ROOT/"resources/logo.png") as source:
        source.convert("RGBA").save(WORK/"JASC.ico", sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
    data = {"python_executable": sys.executable, "python_version": sys.version,
            "architecture": platform.machine(), "packages": environment_inventory(),
            "requirements_note": "Use the working build environment; NumPy/pandas installed versions exceed the older requirements.txt upper bounds. Exact versions are recorded here, not silently changed."}
    (WORK/"build-environment.json").write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
    print(f"Build Python: {sys.executable}; {platform.machine()}; {len(data['packages'])} runtime distributions")


def stage(version: str) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Version must have three numeric components.")
    if not (BUNDLE/"JASC.exe").is_file():
        raise ValueError("Build the PyInstaller bundle first.")
    sources = release_sources(ROOT)
    for name, data in sources.items():
        if name.startswith("Test_Data/") or name in {"LICENSE", "JASC_Manual.pdf"}:
            target = BUNDLE/name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    for name in ("WINDOWS_INSTALL.txt", "requirements.txt"):
        shutil.copy2(ROOT/name, BUNDLE/name)
    notice_root = BUNDLE/"THIRD_PARTY_LICENSES"
    notice_root.mkdir(exist_ok=True)
    inventory = environment_inventory()
    lines = ["JASC third-party notices", "========================", "",
             "JASC is provided under the GPLv3 text in LICENSE. Dependencies retain their own licences.",
             "Package licence/copyright files below are preserved from the actual build environment.", ""]
    for item in inventory:
        dist = metadata.distribution(item["name"])
        copied = []
        for member in dist.files or []:
            if not re.search(r"(?i)(licen[sc]e|copying|notice|copyright)", Path(str(member)).name):
                continue
            original = dist.locate_file(member)
            if not original.is_file():
                continue
            # Flatten distribution-owned paths so metadata cannot escape the notice directory.
            filename = str(member).replace("/", "__").replace("\\", "__").replace("..", "_")
            target = notice_root/item["name"]/filename
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(original, target)
            copied.append(target.relative_to(BUNDLE).as_posix())
        item["notice_files"] = copied
        lines.extend([f"{item['name']} {item['version']}",
                      "Licence: " + (str(item["license"]).splitlines() or ["See retained files"])[0],
                      *item["project_urls"], *copied, ""])
    vendor = WORK/"vendor_licenses"
    required_vendor = ("Python-LICENSE.txt", "Qt-LGPL-3.0.txt", "GCC-runtime-exception.txt", "LGPL-2.1.txt")
    for name in required_vendor:
        original = vendor/name
        if not original.is_file() or original.stat().st_size < 100:
            raise ValueError(f"Missing downloaded upstream notice: {original}")
        shutil.copy2(original, notice_root/name)
    shutil.copy2(ROOT/"LICENSE", notice_root/"Qt-GPL-3.0.txt")
    lines.extend(["Qt / PySide6: Copyright (C) The Qt Company Ltd. and contributors.",
                  "Qt has LGPLv3/GPLv3 licensing options; retained GPLv3 modules include Qt Virtual Keyboard.",
                  "GNU runtime libraries include libgcc/libgfortran/libstdc++/libgomp with the GCC runtime exception,",
                  "and libquadmath under LGPL. See retained GNU texts and the native binary inventory.",
                  "Native/transitive third-party source and attribution clearance is not certified by this inventory."])
    (BUNDLE/"THIRD_PARTY_NOTICES.txt").write_text("\n".join(lines)+"\n", encoding="utf-8")
    (BUNDLE/"dependency-versions.json").write_text(json.dumps({"python": sys.version, "packages": inventory}, indent=2)+"\n", encoding="utf-8")
    extra = ["main.py", "jasc_api.py", "JASC.spec", "build_windows.py", "build_windows_installer.ps1",
             "requirements-build.txt", "generate_pdf_manual.py", "JASC_Manual.md", "WINDOWS_INSTALL.txt"]
    for path in [ROOT/name for name in extra] + list((ROOT/"release_tools").glob("*.py")) + list((ROOT/"installer").glob("*")) + list((ROOT/"ui/assets").rglob("*.svg")):
        if path.is_file():
            sources[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    source_directory = BUNDLE/"Source"
    source_directory.mkdir(exist_ok=True)
    source_path = source_directory/f"JASC-{version}-source.zip"
    with ZipFile(source_path, "w", ZIP_DEFLATED) as archive:
        for name, content in sorted(sources.items()):
            archive.writestr(name, content)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    source_info = ["Source information", "==================", "",
                   f"The exact JASC source used for this payload is included in Source/{source_path.name}.",
                   f"Base checkout: {commit}; local build changes are included in the source archive.",
                   "Project: https://github.com/KZD72/JASC_dataProcessor", "",
                   "Exact runtime distribution versions and upstream project URLs: dependency-versions.json.",
                   "Qt/PySide6 source releases: https://download.qt.io/official_releases/QtForPython/",
                   "Qt module source releases: https://download.qt.io/official_releases/qt/",
                   "Python source releases: https://www.python.org/downloads/source/",
                   "GNU runtime sources: https://gcc.gnu.org/releases.html", "",
                   "These source references and retained licences do not replace a full native/transitive licensing review.",
                   "Running or installing this package does not require a network connection."]
    (BUNDLE/"SOURCE_INFORMATION.txt").write_text("\n".join(source_info)+"\n", encoding="utf-8")
    manifest = {"version": version, "base_commit": commit, "python": sys.version,
                "files": {path.relative_to(BUNDLE).as_posix(): {"sha256": digest(path), "bytes": path.stat().st_size}
                          for path in sorted(BUNDLE.rglob("*")) if path.is_file() and path.name != "payload-manifest.json"}}
    (BUNDLE/"payload-manifest.json").write_text(json.dumps(manifest, indent=2)+"\n", encoding="utf-8")
    write_uninstall_include()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_path, OUTPUT/source_path.name)
    print(f"Staged {len(manifest['files'])+1} files; notices for {len(inventory)} distributions; exact JASC source included.")


def nsis_quote(value: str) -> str:
    if "\n" in value or "\r" in value:
        raise ValueError("Newlines are not allowed in payload paths.")
    return value.replace("$", "$$").replace('"', '$\\"')


def write_uninstall_include() -> None:
    files = sorted(path.relative_to(BUNDLE) for path in BUNDLE.rglob("*") if path.is_file())
    directories = sorted({parent for path in files for parent in path.parents if parent != Path(".")},
                         key=lambda path: (-len(path.parts), str(path)))
    lines = ["; Generated from the exact payload. Delete owned files; never recursively delete user data."]
    for path in files:
        if str(path) == "JASC.exe":
            continue  # The uninstaller first removes this executable as its in-use check.
        lines.extend(['ClearErrors', f'Delete "$INSTDIR\\{nsis_quote(str(path))}"', 'IfErrors 0 +2', 'StrCpy $RemovalErrors 1'])
    for path in directories:
        lines.append(f'RMDir "$INSTDIR\\{nsis_quote(str(path))}"')
    (WORK/"uninstall_files.nsh").write_text("\n".join(lines)+"\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("prepare", "stage"))
    parser.add_argument("--version", default="0.1.0")
    args = parser.parse_args()
    prepare() if args.action == "prepare" else stage(args.version)


if __name__ == "__main__":
    main()
