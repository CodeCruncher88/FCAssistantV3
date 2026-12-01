"""Guarded executor for assistant-generated FreeCAD code.

Safety contract (the panel enforces the mode gate — see
panel/AssistantPanel.py):
  * execute() is NEVER called automatically: the panel only invokes it after
    an explicit user confirmation dialog, and refuses when mode != 'build'.
  * Snapshot FIRST: if the document has a file path, a timestamped copy is
    written to ~/.local/share/FreeCAD/FCAssistantSnapshots/ before any code
    runs.
  * The code runs inside a document undo transaction ('AI Assistant'); on
    exception the transaction is aborted and the traceback returned.
  * stdout printed by the script is captured and returned.
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import time
import traceback

try:
    import FreeCAD as App
except ImportError:  # allow py_compile / import outside FreeCAD
    App = None

try:
    import FreeCADGui as Gui
except ImportError:
    Gui = None

SNAPSHOT_DIR = os.path.expanduser(
    "~/.local/share/FreeCAD/FCAssistantSnapshots")


def snapshot_document(doc) -> str | None:
    """Copy the document's file to the snapshots dir; returns copy path.

    Returns None when the document has never been saved (no FileName) or
    the copy fails (logged to the report-view console via print).
    """
    path = getattr(doc, "FileName", "") or ""
    if not path or not os.path.isfile(path):
        return None
    try:
        os.makedirs(SNAPSHOT_DIR, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        base = os.path.basename(path)
        name, ext = os.path.splitext(base)
        dest = os.path.join(SNAPSHOT_DIR, f"{name}-{stamp}{ext or '.FCStd'}")
        shutil.copy2(path, dest)
        return dest
    except Exception as exc:  # snapshot failure must not block execution
        print(f"FCAssistant: snapshot failed: {exc}")
        return None


def execute(code: str, doc=None) -> dict:
    """Run `code` against `doc` (default: active document) with guards.

    Returns {"ok": bool, "stdout_captured": str, "error": str|None,
             "snapshot": str|None}.
    """
    result = {"ok": False, "stdout_captured": "", "error": None,
              "snapshot": None}
    if App is None:
        result["error"] = "FreeCAD module not available"
        return result
    if doc is None:
        doc = getattr(App, "ActiveDocument", None)
    if doc is None:
        result["error"] = "no active document"
        return result

    result["snapshot"] = snapshot_document(doc)

    namespace = {
        "App": App,
        "doc": doc,
        "__name__": "__assistant__",
    }
    if Gui is not None:
        namespace["Gui"] = Gui

    buf = io.StringIO()
    # A crashed prior run (or the caller) may have left a transaction open;
    # nested openTransaction raises and would mask the real error. Document
    # has no public "in transaction" probe on 1.1.1, so probe cheaply.
    try:
        doc.openTransaction("FCAssistant_probe")
        doc.abortTransaction()
    except Exception:
        try:
            doc.abortTransaction()  # close the pre-existing one
        except Exception:
            pass
    doc.openTransaction("AI Assistant")
    # Headless console mode has NO undo stack (UndoNames stays empty and
    # abortTransaction is a no-op — verified on 1.1.1). Track objects present
    # before execution so a failure can remove anything the code added.
    pre_objects = {o.Name for o in doc.Objects}
    try:
        with contextlib.redirect_stdout(buf):
            exec(code, namespace)  # noqa: S102 - guarded by panel flow
    except Exception:
        result["error"] = traceback.format_exc()
        try:
            doc.abortTransaction()
        except Exception as exc:
            result["error"] += f"\n(abortTransaction failed: {exc})"
        # Explicit rollback for the headless no-undo case: remove objects the
        # failed code added so the document is left unchanged.
        for o in list(doc.Objects):
            if o.Name not in pre_objects:
                try:
                    doc.removeObject(o.Name)
                except Exception as exc:
                    result["error"] += (
                        f"\n(rollback removeObject {o.Name} failed: {exc})")
        result["stdout_captured"] = buf.getvalue()
        return result
    else:
        try:
            doc.commitTransaction()
        except Exception as exc:
            result["error"] = f"commitTransaction failed: {exc}"
            result["stdout_captured"] = buf.getvalue()
            return result

    result["ok"] = True
    result["stdout_captured"] = buf.getvalue()
    return result


def introspect(name: str, doc=None) -> dict:
    """Debug helper: dir()/PropertiesList info for a named document object.

    Used by the panel's collapsible debug view. Returns
    {"name", "type_id", "properties": [...], "members": [...]} or
    {"name", "error"} when the object doesn't exist.
    """
    if App is None:
        return {"name": name, "error": "FreeCAD module not available"}
    if doc is None:
        doc = getattr(App, "ActiveDocument", None)
    if doc is None:
        return {"name": name, "error": "no active document"}
    obj = doc.getObject(name)
    if obj is None:
        return {"name": name, "error": f"no object named '{name}'"}
    info = {"name": obj.Name, "type_id": getattr(obj, "TypeId", "?")}
    try:
        info["properties"] = list(obj.PropertiesList)
    except Exception as exc:
        info["properties"] = []
        info["properties_error"] = str(exc)
    try:
        info["members"] = sorted(dir(obj))
    except Exception as exc:
        info["members"] = []
        info["members_error"] = str(exc)
    return info
