"""FCAssistantV3 addon — GUI entry point (FreeCAD 1.1.1, PySide6).

Registers the 'AIAssistantV3' workbench with a single command that
opens/focuses the detachable assistant panel (verified-facts blueprint
rendering, float/dock persistence). This file is only imported by
FreeCAD when the GUI is up; headless console runs never load it.

This v3 addon coexists with the original FCAssistant addon (workbench
'AIAssistant', command 'FCAssistant_Open') and the FCAssistantV2 addon
(workbench 'AIAssistantV2', command 'FCAssistantV2_Open') — all
names/commands/dock object names here are distinct so all three can be
installed side by side.
"""

import os
import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtWidgets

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

_dock = None  # module-level singleton panel


class _OpenAssistantV3Command:
    """Opens (or focuses) the AI Assistant v3 dock widget."""

    def GetResources(self):
        return {
            "MenuText": "AI Assistant v3",
            "ToolTip": "Open the FreeCAD AI Assistant v3 panel "
                       "(verified-facts view)",
            "Accel": "Ctrl+Shift+B",
        }

    def Activated(self):
        global _dock
        mw = Gui.getMainWindow()
        if _dock is None:
            from panel.AssistantPanel import AssistantPanel
            _dock = AssistantPanel(mw)
            mw.addDockWidget(
                # RightDockWidgetArea == 0x2; use Qt enum via the widget.
                __import__("PySide6.QtCore", fromlist=["Qt"]).Qt
                .RightDockWidgetArea,
                _dock)
        _dock.show()
        _dock.raise_()

    def IsActive(self):
        return True


# FreeCAD 1.1.1 exec()s Mod/*/InitGui.py with SEPARATE globals/locals dicts:
# module-level definitions land in locals, so they are invisible from class
# bodies and methods (which use LOAD_GLOBAL) — e.g. "name
# '_OpenAssistantV3Command' is not defined" in Initialize(). Re-publish the
# names the workbench/command need into the real globals dict. Harmless
# no-op under a normal single-dict exec.
globals()["_OpenAssistantV3Command"] = _OpenAssistantV3Command
globals()["_dock"] = _dock
globals()["_ADDON_DIR"] = _ADDON_DIR


class AIAssistantV3Workbench(Gui.Workbench):
    """Minimal workbench hosting the assistant v3 panel command."""

    MenuText = "AIAssistantV3"
    ToolTip = "FreeCAD AI Assistant v3 (blueprint verified facts)"
    # Class-attribute reference: on FreeCAD 1.1.1 the globals dict of an
    # exec()d InitGui.py can lose module-level names by the time the
    # workbench is activated ("name '_OpenAssistantV3Command' is not
    # defined" in Initialize). Attribute lookup bypasses module globals.
    _command_class = _OpenAssistantV3Command

    def Initialize(self):
        Gui.addCommand("FCAssistantV3_Open", self._command_class())
        self.appendToolbar("AI Assistant v3", ["FCAssistantV3_Open"])
        self.appendMenu("AI Assistant v3", ["FCAssistantV3_Open"])

    def Activated(self):
        # Auto-open the panel when the workbench is activated.
        try:
            Gui.runCommand("FCAssistantV3_Open")
        except Exception as exc:
            App.Console.PrintWarning(
                f"FCAssistantV3: auto-open failed: {exc}\n")

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addCommand("FCAssistantV3_Open", _OpenAssistantV3Command())
Gui.addWorkbench(AIAssistantV3Workbench())
