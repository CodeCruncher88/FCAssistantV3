"""FCAssistantV3 addon — GUI entry point (FreeCAD 1.1.1, PySide6).

Registers the global 'FCAssistantV3_Open' command plus a PERMANENT
'AI Assistant v3' menu and toolbar on the main window (plain Qt, visible
in every workbench). The addon intentionally does NOT register a
workbench, so nothing is added to the workbench selector dropdown.
The QAction carries Ctrl+Shift+B with ApplicationShortcut context, so
the shortcut works from any workbench too.

The command opens/focuses the detachable assistant panel (verified-facts
blueprint rendering, float/re-dock with persistence).

Design notes:
- The panel is imported from the uniquely-named 'panel_v3' package. V1
  and V2 both ship a package literally named 'panel'; whichever addon
  imported first wins sys.modules['panel'], so a plain
  'from panel.AssistantPanel import ...' in V3 silently instantiated the
  V2 panel (observed 2026-12-01: clicking "AI Assistant v3" opened the
  V2 interface). Unique package name = no collision.
- Everything needed at call time is imported INSIDE the methods or kept
  in class attributes. FreeCAD 1.1.1 exec()s Mod InitGui files in a way
  that can drop module-level names from the globals that function bodies
  resolve later; attribute/default-arg lookups and local imports are
  immune. (Two real casualties of exec-time quirks on 2026-12-01: a bare
  QtCore global, and QtWidgets.QAction — QAction lives in QtGui in Qt6.)
- The menu/toolbar install RETRIES on a QTimer: at InitGui-exec time
  Gui.getMainWindow() can still return None (the main window is not up
  yet), which silently skipped the install in v1.0.2/1.0.3.
- This file is only imported by FreeCAD when the GUI is up; headless
  console runs never load it.
"""

import os
import sys

import FreeCADGui as Gui

try:
    _ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
except NameError:
    # FreeCAD 1.1.1 exec()s Mod/*/InitGui.py at startup WITHOUT defining
    # __file__ in the globals. The exec'd code object still carries the
    # real source filename, so recover the addon dir from the frame.
    _ADDON_DIR = os.path.dirname(
        os.path.abspath(sys._getframe(0).f_code.co_filename))
if _ADDON_DIR not in sys.path:
    sys.path.insert(0, _ADDON_DIR)


class _OpenAssistantV3Command:
    """Opens (or focuses) the AI Assistant v3 dock widget, and installs
    the permanent menu/toolbar (classmethod, retry-deferred).

    The dock reference is a CLASS attribute accessed via cls — never a
    module global (see file docstring for the exec-globals quirk).
    """

    _dock = None  # class-level singleton panel

    def GetResources(self):
        return {
            "MenuText": "AI Assistant v3",
            "ToolTip": "Open the FreeCAD AI Assistant v3 panel "
                       "(detachable, verified-facts view)",
            "Accel": "Ctrl+Shift+B",
        }

    @classmethod
    def _dock_alive(cls):
        if cls._dock is None:
            return False
        try:
            cls._dock.objectName()  # RuntimeError if C++ object deleted
            return True
        except RuntimeError:
            return False

    def Activated(self):
        import FreeCADGui as _Gui
        from PySide6 import QtCore as _QtCore
        cls = type(self)
        mw = _Gui.getMainWindow()
        if not cls._dock_alive():
            from panel_v3.AssistantPanel import AssistantPanel
            cls._dock = AssistantPanel(mw)
            mw.addDockWidget(_QtCore.Qt.RightDockWidgetArea, cls._dock)
        cls._dock.show()
        cls._dock.raise_()

    def IsActive(self):
        return True

    @classmethod
    def install_menu(cls):
        """Install the permanent menu + toolbar + shortcut.

        Deferred-retry: at InitGui-exec time the main window may not
        exist yet — re-check every 500 ms until it does. All imports are
        local to the method (exec-globals-proof)."""
        import FreeCADGui as _Gui
        from PySide6 import QtCore as _QtCore
        from PySide6 import QtGui as _QtGui
        mw = _Gui.getMainWindow()
        if mw is None:
            _QtCore.QTimer.singleShot(500, cls.install_menu)
            return
        if mw.findChild(_QtGui.QAction, "FCAssistantV3_Action"):
            return  # already installed (InitGui re-exec)
        action = _QtGui.QAction("AI Assistant v3", mw)
        action.setObjectName("FCAssistantV3_Action")
        action.setToolTip("Open the FreeCAD AI Assistant v3 panel "
                          "(detachable, verified-facts view)")
        action.setShortcut("Ctrl+Shift+B")
        action.setShortcutContext(_QtCore.Qt.ApplicationShortcut)
        action.triggered.connect(
            lambda *args, g=_Gui: g.runCommand("FCAssistantV3_Open"))
        menu = mw.menuBar().addMenu("AI Assistant v3")
        menu.setObjectName("FCAssistantV3Menu")
        menu.addAction(action)
        toolbar = mw.addToolBar("AI Assistant v3")
        toolbar.setObjectName("FCAssistantV3Toolbar")
        toolbar.addAction(action)


Gui.addCommand("FCAssistantV3_Open", _OpenAssistantV3Command())
_OpenAssistantV3Command.install_menu()
