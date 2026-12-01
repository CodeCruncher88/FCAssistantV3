"""Collects the FreeCAD document state snapshot consumed by the bridge's
methodology checks (fc-assistant/bridge/methodology.py).

EXACT state dict keys (pinned):
  {"freecad_version": str, "active_document": str|None,
   "active_workbench": str|None, "objects": [{"name","label","type_id"}],
   "selection": [{"object","subelements"}],
   "undo_names": [str], "spreadsheets": [{"name","aliases": {alias: value}}],
   "expressions": [{"object","property","expression"}],
   "tnp_risks": [{"object","detail"}],
   "sketches": [{"name","fully_constrained": bool|None}],
   "datum_objects": [str], "timestamp": float}

Design rules:
  * Every probe is wrapped in try/except; failures are appended to the
    module-level DEBUG_LOG list (visible via the panel's debug view) and
    never abort collection.
  * Headless-safe: when FreeCADGui is unavailable, active_workbench and
    selection are None and capture_screenshot() returns None.

Spreadsheet alias capture on FreeCAD 1.1.1 (verified headless via
fc-assistant/tests/_probe_spreadsheet.py, see data/addon_test_report.md):
  A cell alias is set with ``sheet.setAlias('A1', 'width')``; the value with
  ``sheet.set('A1', '42')`` then ``doc.recompute()``. Read-back on 1.1.1:
  ``sheet.getAlias('A1') -> 'width'`` (None for alias-less cells),
  ``sheet.getCellFromAlias('width') -> 'A1'``, and ``sheet.get('width')``
  returns the computed value (int/float, or a Quantity with .Value when the
  cell carries a unit — e.g. '10 mm' -> 10.0 mm). There is NO public
  "list all aliases" API and ``getContents()`` requires an address argument
  on 1.1.1, so aliases are enumerated by scanning a bounded cell grid
  (default 40 rows x 12 cols, 480 cells) and calling ``sheet.getAlias(addr)``
  per cell. Cells without an alias return None quickly, so the scan is cheap.
  Other verified 1.1.1 facts this module relies on:
    * Sketcher::SketchObject exposes a ``FullyConstrained`` property.
    * ``pad.setExpression('Length', 'Vars.width')`` populates
      ``pad.ExpressionEngine == [('Length', 'Vars.width')]``.
    * Attachment uses ``AttachmentSupport = [(obj, ('Face6',))]`` on 1.1.1
      (the old ``Support`` attribute no longer exists on sketches).
    * Datum TypeIds: 'PartDesign::Plane', 'PartDesign::CoordinateSystem'
      (caught by the _datum_objects checks below: 'Datum' substring matches
      the Label/Name fallback, 'Design::' matches Plane/Line/Point/
      CoordinateSystem TypeIds, 'App::Origin' covers Body origins).
"""

from __future__ import annotations

import re
import time

try:
    import FreeCAD as App
except ImportError:  # allow py_compile / import outside FreeCAD
    App = None

try:
    import FreeCADGui as Gui
except ImportError:
    Gui = None

# FreeCADGui is importable even in 1.1.1 CONSOLE mode, but it is a hollow
# module there (no activeWorkbench / Selection / ActiveDocument). Probe for a
# real GUI attribute; treat the module as absent when it is hollow.
_HAS_GUI = Gui is not None and hasattr(Gui, "ActiveDocument")

# Matches raw topological subelement names (TNP risk): Face3, Edge12, Vertex1.
_TNP_RE = re.compile(r"^(Face|Edge|Vertex)\d+$")

# Debug log: every swallowed probe failure lands here (method, object, error).
DEBUG_LOG: list[str] = []


def _log(where: str, exc: Exception) -> None:
    DEBUG_LOG.append(f"{where}: {type(exc).__name__}: {exc}")


def _freecad_version() -> str:
    try:
        v = App.Version()
        return ".".join(str(x) for x in v[0:3])
    except Exception as exc:  # pragma: no cover - defensive
        _log("version", exc)
        return "unknown"


def _objects(doc) -> list[dict]:
    out = []
    for obj in doc.Objects:
        try:
            out.append({
                "name": obj.Name,
                "label": obj.Label,
                "type_id": obj.TypeId,
            })
        except Exception as exc:
            _log("objects", exc)
    return out


def _selection() -> list[dict] | None:
    """[{object, subelements}] — None when headless (no Gui)."""
    if not _HAS_GUI:
        return None
    out = []
    try:
        for sel in Gui.Selection.getSelectionEx():
            try:
                out.append({
                    "object": sel.ObjectName,
                    "subelements": list(sel.SubElementNames or []),
                })
            except Exception as exc:
                _log("selection.item", exc)
    except Exception as exc:
        _log("selection", exc)
    return out


def _active_workbench() -> str | None:
    if not _HAS_GUI:
        return None
    try:
        wb = Gui.activeWorkbench()
        return wb.__class__.__name__ if wb is not None else None
    except Exception as exc:
        _log("workbench", exc)
        return None


def _undo_names(doc) -> list[str]:
    try:
        names = doc.UndoNames
        return [str(n) for n in (names or [])]
    except Exception as exc:
        _log("undo_names", exc)
        return []


def _cell_addr(col: int, row: int) -> str:
    """0-based (col,row) -> spreadsheet address like 'B3'."""
    letters = ""
    c = col
    while True:
        letters = chr(ord("A") + c % 26) + letters
        c = c // 26 - 1
        if c < 0:
            break
    return f"{letters}{row + 1}"


def _spreadsheet_aliases(sheet, max_rows: int = 40, max_cols: int = 12
                         ) -> dict:
    """Enumerate {alias: value} for a Spreadsheet::Sheet.

    FreeCAD 1.1.1 exposes per-cell alias queries but NO alias listing, and
    getContents() requires an address argument (verified by probe):
      sheet.getAlias('A1')        -> 'width' or None
      sheet.getCellFromAlias('w') -> 'A1' or None
      sheet.get('width')          -> value (alias works in get())
    We scan a bounded grid (max_rows x max_cols) calling getAlias() per
    cell; alias-less cells return None quickly.
    """
    aliases: dict = {}
    try:
        for row in range(max_rows):
            for col in range(max_cols):
                addr = _cell_addr(col, row)
                try:
                    alias = sheet.getAlias(addr)
                except Exception:
                    continue
                if not alias:
                    continue
                try:
                    value = sheet.get(alias)
                except Exception:
                    try:
                        value = sheet.get(addr)
                    except Exception:
                        value = None
                if hasattr(value, "Value"):  # Quantity -> plain float
                    try:
                        value = value.Value
                    except Exception:
                        pass
                aliases[str(alias)] = value
    except Exception as exc:
        _log("spreadsheet.aliases", exc)
    return aliases


def _spreadsheets(doc) -> list[dict]:
    out = []
    for obj in doc.Objects:
        try:
            if obj.TypeId != "Spreadsheet::Sheet":
                continue
            out.append({
                "name": obj.Name,
                "aliases": _spreadsheet_aliases(obj),
            })
        except Exception as exc:
            _log("spreadsheets", exc)
    return out


def _expressions(doc) -> list[dict]:
    out = []
    for obj in doc.Objects:
        try:
            engine = getattr(obj, "ExpressionEngine", None)
            if not engine:
                continue
            for path, expr in engine:  # list of (path, expression) tuples
                out.append({
                    "object": obj.Name,
                    "property": str(path),
                    "expression": str(expr),
                })
        except Exception as exc:
            _log("expressions", exc)
    return out


def _linksub_tnp(obj, prop_name: str) -> list[str]:
    """Extract subelement names from a LinkSub/AttachmentSupport property.

    LinkSub values are (linked_object, [subelement_names]) tuples.
    """
    details = []
    try:
        value = getattr(obj, prop_name, None)
        if value is None:
            return details
        targets = value if isinstance(value, (list, tuple)) else [value]
        for entry in targets:
            subs = []
            if isinstance(entry, tuple) and len(entry) == 2:
                _, subs = entry
                if isinstance(subs, str):
                    subs = [subs]
            for sub in subs or []:
                if _TNP_RE.match(str(sub)):
                    details.append(
                        f"{prop_name} references raw subelement '{sub}'")
    except Exception as exc:
        _log(f"tnp.{prop_name}", exc)
    return details


def _tnp_risks(doc) -> list[dict]:
    out = []
    for obj in doc.Objects:
        try:
            details: list[str] = []
            props = []
            try:
                props = list(obj.PropertiesList)
            except Exception:
                pass
            for pname in ("AttachmentSupport", "Support"):
                if pname in props:
                    details += _linksub_tnp(obj, pname)
            # Sketch ExternalGeometry: (link, subelement) pairs stored in
            # the ExternalGeometry property on 1.1.1.
            if obj.TypeId.startswith("Sketcher::"):
                try:
                    for entry in (getattr(obj, "ExternalGeometry", None)
                                  or []):
                        sub = None
                        if isinstance(entry, tuple) and len(entry) >= 2:
                            sub = entry[1]
                        if sub and _TNP_RE.match(str(sub)):
                            details.append(
                                "ExternalGeometry references raw subelement "
                                f"'{sub}'")
                except Exception as exc:
                    _log("tnp.external", exc)
            if details:
                out.append({"object": obj.Name,
                            "detail": "; ".join(details)})
        except Exception as exc:
            _log("tnp", exc)
    return out


def _sketches(doc) -> list[dict]:
    out = []
    for obj in doc.Objects:
        try:
            if not obj.TypeId.startswith("Sketcher::SketchObject"):
                continue
            fully = None
            try:
                if "FullyConstrained" in obj.PropertiesList:
                    fully = bool(obj.FullyConstrained)
            except Exception as exc:
                _log("sketch.fully", exc)
                fully = None
            out.append({"name": obj.Name, "fully_constrained": fully})
        except Exception as exc:
            _log("sketches", exc)
    return out


def _datum_objects(doc) -> list[str]:
    out = []
    for obj in doc.Objects:
        try:
            tid = obj.TypeId or ""
            # 1.1.1 datum TypeIds contain 'PartDesign::' (Plane, Line, Point,
            # ShapeBinder, CoordinateSystem, SubShapeBinder) or live under
            # App:: (Origin planes/lines). Older docs may use 'Datum' in
            # the TypeId. Fall back to a Label/Name substring check too.
            if ("Datum" in tid
                    or tid.startswith("PartDesign::") and tid.rsplit("::", 1)[-1]
                    in ("Plane", "Line", "Point", "CoordinateSystem",
                        "ShapeBinder", "SubShapeBinder")
                    or "Design::CoordinateSystem" in tid
                    or tid.startswith("App::Origin")
                    or tid in ("App::Plane", "App::Line")
                    or "Datum" in str(getattr(obj, "Label", ""))
                    or "Datum" in str(getattr(obj, "Name", ""))):
                out.append(obj.Name)
        except Exception as exc:
            _log("datum", exc)
    return out


def collect() -> dict:
    """Collect the full pinned state dict for the active document.

    Safe to call with no document open (returns mostly-empty dict) and in
    headless console mode (workbench/selection become None).
    """
    state = {
        "freecad_version": "unknown",
        "active_document": None,
        "active_workbench": None,
        "objects": [],
        "selection": None,
        "undo_names": [],
        "spreadsheets": [],
        "expressions": [],
        "tnp_risks": [],
        "sketches": [],
        "datum_objects": [],
        "timestamp": time.time(),
    }
    if App is None:
        _log("collect", RuntimeError("FreeCAD module not available"))
        return state

    state["freecad_version"] = _freecad_version()
    state["active_workbench"] = _active_workbench()
    state["selection"] = _selection()

    doc = getattr(App, "ActiveDocument", None)
    if doc is None:
        return state

    try:
        state["active_document"] = doc.Name
    except Exception as exc:
        _log("active_document", exc)

    state["objects"] = _objects(doc)
    state["undo_names"] = _undo_names(doc)
    state["spreadsheets"] = _spreadsheets(doc)
    state["expressions"] = _expressions(doc)
    state["tnp_risks"] = _tnp_risks(doc)
    state["sketches"] = _sketches(doc)
    state["datum_objects"] = _datum_objects(doc)
    return state


def capture_screenshot(width: int = 1024, height: int = 768) -> str | None:
    """Save the active 3D view to a temp PNG; returns the path or None.

    Returns None in headless mode (no Gui) or when no active view exists.
    """
    if not _HAS_GUI:
        return None
    try:
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if view is None:
            return None
        import tempfile
        fd, path = tempfile.mkstemp(prefix="fcassistant_view_",
                                    suffix=".png")
        import os
        os.close(fd)
        view.saveImage(path, width, height, "Current")
        return path
    except Exception as exc:
        _log("screenshot", exc)
        return None
