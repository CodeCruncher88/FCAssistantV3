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

    _menu = None      # class-level refs so removed widgets can be
    _toolbar = None   # detected (RuntimeError) and re-created
    _watching = False

    @classmethod
    def _alive(cls, widget):
        if widget is None:
            return None
        try:
            widget.objectName()  # RuntimeError if C++ object deleted
            return widget
        except RuntimeError:
            return None

    @classmethod
    def install_menu(cls):
        """Install (and keep installed) the permanent menu + toolbar +
        shortcut.

        Two startup realities handled here:
        - Deferred-retry: at InitGui-exec time the main window may not
          exist yet — re-check every 500 ms until it does.
        - Watchdog: FreeCAD rebuilds the menu bar on workbench switches
          and DROPS foreign QMenus (observed 2026-12-01: toolbar and
          shortcut survived, menu vanished) — so a 2 s watch re-adds the
          menu whenever it falls off the bar.
        All imports are local (exec-globals-proof)."""
        import FreeCADGui as _Gui
        from PySide6 import QtCore as _QtCore
        from PySide6 import QtGui as _QtGui
        from PySide6 import QtWidgets as _QtW
        mw = _Gui.getMainWindow()
        if mw is None:
            _QtCore.QTimer.singleShot(500, cls.install_menu)
            return
        act = mw.findChild(_QtGui.QAction, "FCAssistantV3_Action")
        if act is None:
            act = _QtGui.QAction("AI Assistant v3", mw)
            act.setObjectName("FCAssistantV3_Action")
            act.setToolTip("Open the FreeCAD AI Assistant v3 panel "
                           "(detachable, verified-facts view)")
            act.setShortcut("Ctrl+Shift+B")
            act.setShortcutContext(_QtCore.Qt.ApplicationShortcut)
            act.triggered.connect(
                lambda *args, g=_Gui: g.runCommand("FCAssistantV3_Open"))
        mb = mw.menuBar()
        menu = cls._alive(cls._menu)
        if menu is None:
            menu = _QtW.QMenu("AI Assistant v3", mw)
            menu.setObjectName("FCAssistantV3Menu")
            cls._menu = menu
        if menu.menuAction() not in mb.actions():
            mb.addMenu(menu)  # (re-)append after FreeCAD menu rebuilds
        if act not in menu.actions():
            menu.addAction(act)
        toolbar = cls._alive(cls._toolbar)
        if toolbar is None:
            toolbar = mw.addToolBar("AI Assistant v3")
            toolbar.setObjectName("FCAssistantV3Toolbar")
            cls._toolbar = toolbar
        if act not in toolbar.actions():
            toolbar.addAction(act)
        if not cls._watching:
            cls._watching = True
            cls._schedule_watch()

    @classmethod
    def _schedule_watch(cls):
        from PySide6 import QtCore as _QtCore
        _QtCore.QTimer.singleShot(2000, cls._watch_tick)

    @classmethod
    def _watch_tick(cls):
        cls.install_menu()
        if cls._watching:
            cls._schedule_watch()


Gui.addCommand("FCAssistantV3_Open", _OpenAssistantV3Command())
_OpenAssistantV3Command.install_menu()
