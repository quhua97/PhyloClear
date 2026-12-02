#!/usr/bin/env python3
"""PhyloClear entry point.

An interactive phylogenetic tree viewer and editor.
Run with:  python main.py [tree_file]
"""

import os
import sys
import traceback
import multiprocessing

# Ensure the project root is on sys.path when run as a script.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication, QMessageBox

from phyloclear import __app_name__, __version__
from phyloclear import settings as settings_mod
from phyloclear.app_icon import app_icon
from phyloclear.i18n import Translator
from phyloclear.ui import MainWindow
from phyloclear.ui.theme import apply_theme  # 0.49: clean scientific A theme


def _log_dir():
    # Write the crash log next to the executable/source so it is easy to find.
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return base


def _excepthook(exc_type, exc_value, exc_tb):
    """Log any uncaught exception instead of silently exiting."""
    text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    try:
        with open(os.path.join(_log_dir(), "phyloclear_error.log"), "a",
                  encoding="utf-8") as fh:
            fh.write(text + "\n")
    except Exception:  # noqa: BLE001
        pass
    try:
        app = QApplication.instance()
        if app is not None:
            QMessageBox.critical(
                None, "PhyloClear",
                "An unexpected error occurred:\n\n%s\n\n"
                "Details were written to phyloclear_error.log" % exc_value,
            )
    except Exception:  # noqa: BLE001
        pass
    sys.__excepthook__(exc_type, exc_value, exc_tb)


sys.excepthook = _excepthook


def main():
    # Required for multiprocessing (EQP-IC quartet counting) to work in the
    # frozen Windows executable: without this, spawned worker processes re-run
    # main() and recursively spawn more, hanging the app.
    multiprocessing.freeze_support()

    app = QApplication(sys.argv)
    apply_theme(app)  # 0.49: one consistent cool-grey/cyan-blue shell
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(app_icon())

    # Default language is Chinese.
    translator = Translator()

    # 0.01: no global auto-restore. A settings file is opened explicitly
    # (File -> Open / Load settings / drag & drop / command line) and resumes
    # the tree it belongs to together with all of its settings.
    window = MainWindow(translator, persist=True)
    window.show()

    # 0.70: dismiss the PyInstaller native splash once the main window is up.
    # Use Win32 directly: importing pyi_splash in the GUI thread can block on
    # its IPC socket in some PyInstaller builds.
    if getattr(sys, "frozen", False):
        import threading
        def _dismiss_native_splash():
            import ctypes
            import ctypes.wintypes as wt
            import time as _t
            _u = ctypes.windll.user32
            _PROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
            _deadline = _t.time() + 45
            while _t.time() < _deadline:
                _hits = []
                def _cb(h, lp):
                    if _u.IsWindowVisible(h):
                        _n = _u.GetWindowTextLengthW(h)
                        _b = ctypes.create_unicode_buffer(_n + 1)
                        _u.GetWindowTextW(h, _b, _n + 1)
                        _cls = ctypes.create_unicode_buffer(256)
                        _u.GetClassNameW(h, _cls, 256)
                        if _cls.value == "TkTopLevel" and _b.value == "tk":
                            _hits.append(h)
                    return True
                _u.EnumWindows(_PROC(_cb), 0)
                if _hits:
                    for _h in _hits:
                        _u.PostMessageW(_h, 0x0010, 0, 0)  # WM_CLOSE
                    return
                _t.sleep(0.1)
        threading.Thread(target=_dismiss_native_splash, daemon=True).start()

    # optional: a tree OR a settings file passed on the command line
    if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
        arg = sys.argv[1]
        if settings_mod.is_project_path(arg):
            window.load_project(arg)
        else:
            window.load_file(arg)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
