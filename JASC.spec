# PyInstaller one-folder build: shared runtime, GUI and console entry points.
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, collect_dynamic_libs, copy_metadata

root = Path(SPECPATH)
data = [(str(root / "JASC_Manual.pdf"), "."),
        (str(root / "resources" / "logo.png"), "resources"),
        (str(root / "ui" / "assets"), "ui/assets")] + collect_data_files("scienceplots")
for distribution in ("PySide6", "PySide6_Essentials", "PySide6_Addons", "shiboken6",
                     "pandas", "polars", "polars-runtime-32", "openpyxl", "odrpack",
                     "matplotlib", "SciencePlots", "statsmodels", "pillow"):
    data += copy_metadata(distribution)
analysis = Analysis(
    [str(root / "main.py")], pathex=[str(root)],
    binaries=collect_dynamic_libs("odrpack"), datas=data,
    hiddenimports=["jasc_api", "core.packaging_checks", "matplotlib.backends.backend_qtagg",
                   "PySide6.QtSvg", "openpyxl", "pandas.io.excel._openpyxl"] + collect_submodules("polars", filter=lambda name: not name.startswith("polars.testing")),
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=["PyQt5", "PyQt6", "PySide2", "tkinter", "IPython", "jupyter", "notebook",
              "pytest", "tests", "torch", "tensorflow", "numba", "cupy"],
    noarchive=False,
)
archive = PYZ(analysis.pure)
gui = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="JASC", console=False,
          icon=str(root / "resources" / "logo.png"),
          debug=False, strip=False, upx=False)
cli = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="JASC-cli", console=True,
          debug=False, strip=False, upx=False)
bundle = COLLECT(gui, cli, analysis.binaries, analysis.datas, strip=False, upx=False, name="JASC")
