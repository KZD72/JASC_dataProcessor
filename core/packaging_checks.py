"""Explicit release diagnostics, including a real spawn-based formula workload.

This is a local CLI diagnostic, separate from restricted macro playback. Workers
are importable functions and receive only data frames and multiprocessing handles.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
import os
from pathlib import Path
import sys
import time
import traceback

_barrier = None


def _initialize_probe(barrier: object) -> None:
    global _barrier
    _barrier = barrier


def _formula_probe(task: object) -> dict:
    from core.batch_processing import _run_formula_batch_task
    _barrier.wait(timeout=90)
    result = _run_formula_batch_task(task)
    if result.status != "ok":
        raise RuntimeError(result.error)
    return {"pid": os.getpid(), "sheet": result.source_sheet,
            "rows": result.updated_rows, "sum": float(result.values.sum())}


def check_parallel() -> dict:
    import numpy as np
    import pandas as pd
    from core.batch_processing import FormulaBatchTask
    context = multiprocessing.get_context("spawn")
    tasks = [FormulaBatchTask(f"Probe {index}", "result", "col('x') * 3 + 7",
                              pd.DataFrame({"x": np.arange(120_000, dtype=float) + index}))
             for index in range(8)]
    with ProcessPoolExecutor(max_workers=2, mp_context=context,
                             initializer=_initialize_probe, initargs=(context.Barrier(2),)) as executor:
        results = list(executor.map(_formula_probe, tasks))
    for index, result in enumerate(results):
        expected = float((tasks[index].frame["x"]*3 + 7).sum())
        if result["rows"] != 120_000 or result["sum"] != expected:
            raise RuntimeError(f"Incorrect parallel formula output: {result}")
    pids = sorted({result["pid"] for result in results})
    if len(pids) != 2 or os.getpid() in pids:
        raise RuntimeError(f"Two completing child processes were required, observed {pids}")
    return {"start_method": "spawn", "parent_pid": os.getpid(), "child_pids": pids,
            "completed_jobs": results, "total_rows": sum(row["rows"] for row in results)}


def check_assets_and_gui() -> dict:
    from io import BytesIO
    import pandas as pd
    import scienceplots  # noqa: F401 - registers bundled scientific plot styles
    import matplotlib.pyplot as plt
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtGui import QIcon
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication
    from ui.main_window import MainWindow
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    application_root = Path(sys.executable).parent if getattr(sys, "frozen", False) else root
    required = [root/"resources/logo.png", root/"JASC_Manual.pdf"]
    required.extend(root/"ui/assets/theme"/name for name in (
        "check_black.svg", "check_white.svg", "dash_black.svg", "dash_white.svg",
        "up_black.svg", "up_white.svg", "down_black.svg", "down_white.svg"))
    # Catalog input names are read from the shipped directory, not assumed.
    samples = list((application_root/"Test_Data/Macro_Example/input").glob("*.csv"))
    if len(samples) != 3:
        raise RuntimeError("The three curated macro example inputs are missing.")
    required.extend(samples)
    for path in required:
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"Missing packaged asset: {path}")
    if (root/"JASC_Manual.pdf").read_bytes()[:5] != b"%PDF-":
        raise RuntimeError("The packaged manual is not a PDF.")
    if "science" not in plt.style.available:
        raise RuntimeError("SciencePlots styles are not available.")
    stream = BytesIO()
    pd.DataFrame({"x": [1, 2], "y": [3, 4]}).to_excel(stream, index=False, engine="openpyxl")
    stream.seek(0)
    if pd.read_excel(stream, engine="openpyxl")["y"].tolist() != [3, 4]:
        raise RuntimeError("The frozen Excel engine failed its round-trip.")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication.instance() or QApplication([sys.argv[0]])
    if QIcon(str(root/"resources/logo.png")).isNull():
        raise RuntimeError("The packaged application icon cannot be loaded.")
    for path in required:
        if path.suffix == ".svg" and not QSvgRenderer(str(path)).isValid():
            raise RuntimeError(f"The theme SVG cannot be rendered: {path}")
    window = MainWindow()
    window.show()
    app.processEvents()
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    return {"root": str(root), "application_root": str(application_root),
            "checked_files": [str(path.relative_to(root if path.is_relative_to(root) else application_root)) for path in required],
            "gui_constructed": True, "svg_rendering": True, "excel_round_trip": True,
            "scienceplots_registered": True}


def main(output: str) -> int:
    started = time.perf_counter()
    report = {"frozen": bool(getattr(sys, "frozen", False)), "executable": sys.executable,
              "python": sys.version, "cwd": str(Path.cwd()), "passed": False}
    try:
        report["parallel"] = check_parallel()
        report["assets"] = check_assets_and_gui()
        report["passed"] = True
    except Exception:
        report["error"] = traceback.format_exc()
    report["seconds"] = round(time.perf_counter()-started, 3)
    Path(output).write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    return 0 if report["passed"] else 1
