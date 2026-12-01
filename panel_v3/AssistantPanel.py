"""FCAssistantV3 dockable chat panel (PySide6, FreeCAD 1.1.1).

Features (per pinned spec):
  1. Chat view (QListWidget): user/assistant/summary messages; assistant
     entries show text + inline manual images (QPixmap from response.images
     'path', caption below, max-width scaled, warning label if missing) +
     citations line (page_title — section).
  2. Mode selector (ask/guide/plan/build/tutorial); Run-code controls are
     enabled ONLY in build mode.
  3. Code preview (read-only QPlainTextEdit) + "Run in FreeCAD" button
     (build mode only) -> confirmation dialog -> executor.execute().
  4. "Attach viewport screenshot" checkbox + "Attach image file" button
     (file dialog -> base64). Null/disabled in headless.
  5. State awareness bar auto-refreshed on a QTimer (~2 s); full state dict
     collected fresh at each send; collapsible live state debug view.
  6. Conversation controls: Branch / branch switch dropdown / Summarize-back.
  7. Health indicator: GET /v1/health once on start.
  8. (v2) Verified-facts block: response.blueprint entries (FreeCAD 1.1.1
     blueprint DB facts — command icon, "command_id — menu_text", exact
     menu path(s) with workbench, toolbar placement, tooltip) rendered
     under the assistant answer; a warning line is shown when
     response.fact_violations is non-empty. These come from the bridge
     payload verbatim, never parsed from LLM text.
  9. (v3) Detachable window: a Detach/Re-dock toggle in the header floats
     the dock into an independent window (all features keep working — it
     is the same widget); float state + geometry persist across FreeCAD
     restarts via the FreeCAD user-parameter store.

ALL HTTP calls run off the GUI thread via QThread workers with Qt signals.
"""

from __future__ import annotations

import base64
import json
import os
import time

from PySide6 import QtCore, QtGui, QtWidgets

from . import bridge_client

try:
    import FreeCAD as App
except ImportError:
    App = None
try:
    import FreeCADGui as Gui
    _HAS_GUI = True
except ImportError:
    Gui = None
    _HAS_GUI = False

import importlib.util  # noqa: E402
import sys  # noqa: E402

_ADDON_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ADDON_ROOT not in sys.path:
    sys.path.insert(0, _ADDON_ROOT)


def _load_sibling(mod_name, filename):
    """Load a sibling module BY FILE under a unique sys.modules name.

    FCAssistant V1/V2/V3 all ship same-named top-level modules
    (executor, state_collector); a plain `import executor` here would
    silently return whichever addon's copy is already in sys.modules."""
    path = os.path.join(_ADDON_ROOT, filename)
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


executor = _load_sibling("fcassistant_v3_executor", "executor.py")
state_collector = _load_sibling(
    "fcassistant_v3_state_collector", "state_collector.py")

MODES = ("ask", "guide", "plan", "build", "tutorial")
MAX_IMAGE_WIDTH = 420
STATE_REFRESH_MS = 2000
FLOAT_DEFAULT_SIZE = (460, 700)
PARAM_GROUP = "User parameter:BaseApp/FCAssistantV3"


# --- QThread workers (never block the GUI thread) ---------------------------

class _Worker(QtCore.QThread):
    """Runs one bridge_client call off the GUI thread."""
    succeeded = QtCore.Signal(object)
    failed = QtCore.Signal(str)

    def __init__(self, fn, *args, parent=None, **kwargs):
        super().__init__(parent)
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self):  # noqa: D102 - Qt override
        try:
            self.succeeded.emit(self._fn(*self._args, **self._kwargs))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


# --- chat message widgets ----------------------------------------------------

class _MessageWidget(QtWidgets.QWidget):
    """One chat entry: role header, text, optional images + citations,
    plus (v2) a 'Verified facts' blueprint block and a fact-violations
    warning line."""

    def __init__(self, role: str, text: str, images=None, citations=None,
                 blueprint=None, fact_violations=None, parent=None):
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(3)

        header = QtWidgets.QLabel(role.upper())
        font = header.font()
        font.setBold(True)
        header.setFont(font)
        if role == "user":
            header.setStyleSheet("color: #2a6fb0;")
        elif role == "assistant":
            header.setStyleSheet("color: #2e7d32;")
        else:  # summary / system
            header.setStyleSheet("color: #8d6e63;")
        layout.addWidget(header)

        body = QtWidgets.QTextBrowser()
        body.setPlainText(text)
        body.setOpenExternalLinks(False)
        body.setMaximumHeight(220)
        body.setSizeAdjustPolicy(
            QtWidgets.QAbstractScrollArea.AdjustToContents)
        layout.addWidget(body)

        for img in images or []:
            path = (img or {}).get("path") or ""
            caption = (img or {}).get("caption") or ""
            if path and os.path.isfile(path):
                pix = QtGui.QPixmap(path)
                if not pix.isNull() and pix.width() > MAX_IMAGE_WIDTH:
                    pix = pix.scaledToWidth(
                        MAX_IMAGE_WIDTH,
                        QtCore.Qt.SmoothTransformation)
                lbl = QtWidgets.QLabel()
                lbl.setPixmap(pix)
                layout.addWidget(lbl)
            else:
                warn = QtWidgets.QLabel(
                    f"[image missing: {path or 'no path'}]")
                warn.setStyleSheet("color: #b26a00; font-style: italic;")
                layout.addWidget(warn)
            if caption:
                cap = QtWidgets.QLabel(caption)
                cap.setWordWrap(True)
                cap.setStyleSheet("color: #666; font-size: 11px;")
                layout.addWidget(cap)

        if citations:
            line = " · ".join(
                f"{c.get('page_title', '?')} — {c.get('section', '')}"
                for c in citations)
            cit = QtWidgets.QLabel(f"Sources: {line}")
            cit.setWordWrap(True)
            cit.setStyleSheet("color: #777; font-size: 11px;")
            layout.addWidget(cit)

        # (v2) verified-facts block from response.blueprint (verified DB
        # facts, rendered from the payload — never parsed from LLM text).
        if blueprint:
            layout.addWidget(self._build_facts_block(blueprint))
        if fact_violations:
            warn = QtWidgets.QLabel(
                f"⚠ {len(fact_violations)} unverified command "
                "reference(s) were removed")
            warn.setWordWrap(True)
            warn.setStyleSheet("color: #b26a00; font-size: 11px;")
            layout.addWidget(warn)

    @staticmethod
    def _build_facts_block(entries) -> QtWidgets.QWidget:
        """Compact 'Verified facts' block for response.blueprint entries.

        Each entry: command icon (SVG via QIcon, fallback placeholder),
        "command_id — menu_text", exact menu path(s) with workbench,
        toolbar placement, and the tooltip (visible + on-hover).
        """
        box = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(box)
        v.setContentsMargins(8, 2, 0, 2)
        v.setSpacing(2)

        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.HLine)
        sep.setStyleSheet("color: #dddddd;")
        v.addWidget(sep)

        title = QtWidgets.QLabel("Verified facts")
        title.setStyleSheet(
            "color: #555; font-size: 11px; font-weight: bold;")
        v.addWidget(title)

        for entry in entries:
            entry = entry or {}
            row = QtWidgets.QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)

            # Command icon (~20 px) from the blueprint icon_path (SVG);
            # subtle placeholder glyph when missing/unreadable.
            icon_label = QtWidgets.QLabel()
            icon_label.setFixedSize(22, 22)
            pix = QtGui.QPixmap()
            icon_path = entry.get("icon_path") or ""
            if icon_path and os.path.isfile(icon_path):
                icon = QtGui.QIcon(icon_path)
                if not icon.isNull():
                    pix = icon.pixmap(20, 20)
            if not pix.isNull():
                icon_label.setPixmap(pix)
            else:
                icon_label.setText("◇")
                icon_label.setAlignment(QtCore.Qt.AlignCenter)
                icon_label.setStyleSheet("color: #999; font-size: 14px;")
            row.addWidget(icon_label, 0, QtCore.Qt.AlignTop)

            text_col = QtWidgets.QVBoxLayout()
            text_col.setSpacing(1)

            tooltip = entry.get("tooltip") or ""
            head = QtWidgets.QLabel(
                f"{entry.get('command_id', '?')} — "
                f"{entry.get('menu_text', '')}")
            head.setStyleSheet("font-size: 11px;")
            if tooltip:
                head.setToolTip(tooltip)
            text_col.addWidget(head)

            for mp in entry.get("menu_paths") or []:
                mp = mp or {}
                lbl = QtWidgets.QLabel(
                    f"Menu: {mp.get('menu_path', '?')}  "
                    f"[{mp.get('workbench', '?')}]")
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #666; font-size: 11px;")
                text_col.addWidget(lbl)

            for tb in entry.get("toolbars") or []:
                tb = tb or {}
                pos = tb.get("position")
                pos_txt = f" (position: {pos})" if pos is not None else ""
                lbl = QtWidgets.QLabel(
                    f"Toolbar: {tb.get('toolbar', '?')}  "
                    f"[{tb.get('workbench', '?')}]{pos_txt}")
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #666; font-size: 11px;")
                text_col.addWidget(lbl)

            if tooltip:
                tip = QtWidgets.QLabel(tooltip)
                tip.setWordWrap(True)
                tip.setStyleSheet(
                    "color: #888; font-size: 11px; font-style: italic;")
                text_col.addWidget(tip)

            row.addLayout(text_col, stretch=1)
            v.addLayout(row)

        return box


# --- main panel ----------------------------------------------------------------

class AssistantPanel(QtWidgets.QDockWidget):
    """Detachable dockable assistant panel; owned by the AIAssistantV3
    workbench."""

    def __init__(self, parent=None):
        super().__init__("AI Assistant v3", parent)
        self.setObjectName("FCAssistantV3Dock")
        self.setAllowedAreas(QtCore.Qt.LeftDockWidgetArea
                             | QtCore.Qt.RightDockWidgetArea)
        self.setFeatures(QtWidgets.QDockWidget.DockWidgetClosable
                         | QtWidgets.QDockWidget.DockWidgetMovable
                         | QtWidgets.QDockWidget.DockWidgetFloatable)

        self.branch_id = "main"
        self.last_message_id: str | None = None
        self._pending_code: str | None = None
        self._attached_image_b64: str | None = None
        self._busy = False
        self._workers: list[_Worker] = []  # keep refs so threads aren't GC'd

        root = QtWidgets.QWidget(self)
        self.setWidget(root)
        v = QtWidgets.QVBoxLayout(root)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(4)

        # (7) health indicator + (9) detach toggle
        self.health_label = QtWidgets.QLabel("bridge: checking…")
        self.health_label.setStyleSheet("font-size: 11px;")
        header_row = QtWidgets.QHBoxLayout()
        header_row.addWidget(self.health_label, stretch=1)
        self.detach_button = QtWidgets.QToolButton()
        self.detach_button.setText("Detach")
        self.detach_button.setCheckable(True)
        self.detach_button.setToolTip(
            "Detach the panel into a floating window / re-dock it. "
            "All features keep working while floating; position and "
            "float state are remembered across restarts.")
        self.detach_button.toggled.connect(self._on_detach_toggled)
        header_row.addWidget(self.detach_button)
        v.addLayout(header_row)

        # (5) state awareness bar
        self.state_label = QtWidgets.QLabel("state: —")
        self.state_label.setStyleSheet("font-size: 11px; color: #555;")
        v.addWidget(self.state_label)

        # (5b) collapsible live state debug view
        self.debug_toggle = QtWidgets.QToolButton()
        self.debug_toggle.setText("Live state (debug)")
        self.debug_toggle.setCheckable(True)
        self.debug_toggle.setChecked(False)
        self.debug_toggle.setToolButtonStyle(
            QtCore.Qt.ToolButtonTextBesideIcon)
        self.debug_toggle.setArrowType(QtCore.Qt.RightArrow)
        self.debug_view = QtWidgets.QPlainTextEdit()
        self.debug_view.setReadOnly(True)
        self.debug_view.setMaximumHeight(140)
        self.debug_view.setVisible(False)
        self.debug_toggle.toggled.connect(self._on_debug_toggled)
        v.addWidget(self.debug_toggle)
        v.addWidget(self.debug_view)

        # (1) chat view
        self.chat_list = QtWidgets.QListWidget()
        self.chat_list.setWordWrap(True)
        self.chat_list.setResizeMode(QtWidgets.QListView.Adjust)
        v.addWidget(self.chat_list, stretch=1)

        # (3) code preview + run controls
        self.code_group = QtWidgets.QGroupBox("Generated code (build mode)")
        cg = QtWidgets.QVBoxLayout(self.code_group)
        self.code_view = QtWidgets.QPlainTextEdit()
        self.code_view.setReadOnly(True)
        self.code_view.setMaximumHeight(160)
        cg.addWidget(self.code_view)
        self.run_button = QtWidgets.QPushButton("Run in FreeCAD")
        self.run_button.clicked.connect(self._on_run_clicked)
        cg.addWidget(self.run_button)
        self.code_group.setVisible(False)
        v.addWidget(self.code_group)

        # (2) mode selector + (4) screenshot controls
        controls = QtWidgets.QHBoxLayout()
        controls.addWidget(QtWidgets.QLabel("Mode:"))
        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItems(MODES)
        self.mode_combo.currentTextChanged.connect(self._on_mode_changed)
        controls.addWidget(self.mode_combo)
        self.screenshot_check = QtWidgets.QCheckBox(
            "Attach viewport screenshot")
        self.screenshot_check.setEnabled(_HAS_GUI)
        controls.addWidget(self.screenshot_check)
        self.attach_button = QtWidgets.QPushButton("Attach image…")
        self.attach_button.clicked.connect(self._on_attach_image)
        controls.addWidget(self.attach_button)
        controls.addStretch(1)
        v.addLayout(controls)

        # input row
        input_row = QtWidgets.QHBoxLayout()
        self.input_edit = QtWidgets.QLineEdit()
        self.input_edit.setPlaceholderText("Ask the assistant…")
        self.input_edit.returnPressed.connect(self._on_send)
        input_row.addWidget(self.input_edit, stretch=1)
        self.send_button = QtWidgets.QPushButton("Send")
        self.send_button.clicked.connect(self._on_send)
        input_row.addWidget(self.send_button)
        v.addLayout(input_row)

        # (6) conversation controls
        conv = QtWidgets.QHBoxLayout()
        self.branch_button = QtWidgets.QPushButton("Branch")
        self.branch_button.clicked.connect(self._on_branch)
        conv.addWidget(self.branch_button)
        conv.addWidget(QtWidgets.QLabel("Branch:"))
        self.branch_combo = QtWidgets.QComboBox()
        self.branch_combo.setEditable(True)
        self.branch_combo.addItem("main")
        self.branch_combo.activated.connect(self._on_branch_switch)
        conv.addWidget(self.branch_combo)
        self.summarize_button = QtWidgets.QPushButton("Summarize → main")
        self.summarize_button.clicked.connect(self._on_summarize)
        conv.addWidget(self.summarize_button)
        conv.addStretch(1)
        v.addLayout(conv)

        self.status_label = QtWidgets.QLabel("")
        self.status_label.setStyleSheet("font-size: 11px; color: #888;")
        v.addWidget(self.status_label)

        # (5) state refresh timer
        self._state_timer = QtCore.QTimer(self)
        self._state_timer.timeout.connect(self._refresh_state_bar)
        self._state_timer.start(STATE_REFRESH_MS)
        self._refresh_state_bar()

        self._on_mode_changed(self.mode_combo.currentText())
        self._check_health()

        # (9) detachable window: keep the button in sync when the user
        # drags the title bar, and restore the saved float state after
        # InitGui finishes addDockWidget() (hence the deferred call).
        self.topLevelChanged.connect(self._on_top_level_changed)
        QtCore.QTimer.singleShot(0, self._restore_window_state)

    # -- helpers ---------------------------------------------------------------

    def _run_worker(self, fn, on_ok, *args, **kwargs):
        worker = _Worker(fn, *args, parent=self, **kwargs)
        worker.succeeded.connect(on_ok)
        worker.failed.connect(self._on_worker_error)
        worker.finished.connect(lambda w=worker: self._reap_worker(w))
        self._workers.append(worker)
        worker.start()

    def _reap_worker(self, worker):
        if worker in self._workers:
            self._workers.remove(worker)
        worker.deleteLater()

    def _on_worker_error(self, message: str):
        self._busy = False
        self._set_sending_ui(True)
        self.status_label.setText(f"error: {message}")
        self._add_message("system", f"Bridge error: {message}")

    def _set_sending_ui(self, enabled: bool):
        self.send_button.setEnabled(enabled)
        self.input_edit.setEnabled(enabled)
        self.branch_button.setEnabled(enabled)
        self.summarize_button.setEnabled(enabled)

    def _add_message(self, role, text, images=None, citations=None,
                     blueprint=None, fact_violations=None):
        widget = _MessageWidget(role, text, images=images,
                                citations=citations, blueprint=blueprint,
                                fact_violations=fact_violations)
        item = QtWidgets.QListWidgetItem(self.chat_list)
        item.setSizeHint(widget.sizeHint())
        self.chat_list.addItem(item)
        self.chat_list.setItemWidget(item, widget)
        self.chat_list.scrollToBottom()

    # -- (9) detachable window ---------------------------------------------------

    def _params(self):
        if App is None:
            return None
        try:
            return App.ParamGet(PARAM_GROUP)
        except Exception:
            return None

    def _on_detach_toggled(self, checked: bool):
        if checked == self.isFloating():
            return
        self.setFloating(checked)
        if checked:
            self._apply_float_geometry()
        self.show()
        self._sync_detach_button()
        self._save_window_state()

    def _on_top_level_changed(self, floating: bool):
        # User floated/re-docked via the title bar — keep UI in sync.
        if floating:
            self._apply_float_geometry()
        self._sync_detach_button()
        self._save_window_state()

    def _sync_detach_button(self):
        floating = self.isFloating()
        self.detach_button.blockSignals(True)
        self.detach_button.setChecked(floating)
        self.detach_button.setText("Re-dock" if floating else "Detach")
        self.detach_button.blockSignals(False)

    def _apply_float_geometry(self):
        p = self._params()
        if p is not None:
            geo = p.GetString("FloatGeometry", "")
            if geo:
                try:
                    if self.restoreGeometry(
                            QtCore.QByteArray.fromHex(
                                geo.encode("ascii"))):
                        return
                except Exception:
                    pass
        self.resize(*FLOAT_DEFAULT_SIZE)

    def _save_window_state(self):
        p = self._params()
        if p is None:
            return
        try:
            p.SetBool("Floating", bool(self.isFloating()))
            if self.isFloating():
                p.SetString(
                    "FloatGeometry",
                    self.saveGeometry().toHex().data().decode("ascii"))
        except Exception:
            pass

    def _restore_window_state(self):
        p = self._params()
        if p is None:
            return
        try:
            if p.GetBool("Floating", False):
                self.setFloating(True)
                self._apply_float_geometry()
                self.show()
                self._sync_detach_button()
        except Exception:
            pass

    # -- (7) health ------------------------------------------------------------

    def _check_health(self):
        self._run_worker(bridge_client.health, self._on_health)

    def _on_health(self, data):
        ok = bool(data.get("ok"))
        lms = bool(data.get("lm_studio"))
        self.health_label.setText(
            f"bridge: {'up' if ok else 'down'} · LM Studio: "
            f"{'up' if lms else 'down'}")
        self.health_label.setStyleSheet(
            "font-size: 11px; color: %s;" % ("#2e7d32" if ok else "#c62828"))

    # -- (5) state bar ----------------------------------------------------------

    def _refresh_state_bar(self):
        state = state_collector.collect()
        doc = state.get("active_document") or "—"
        wb = state.get("active_workbench") or ("headless"
                                               if not _HAS_GUI else "—")
        n_obj = len(state.get("objects") or [])
        sel = state.get("selection")
        if sel is None:
            sel_txt = "n/a"
        elif not sel:
            sel_txt = "none"
        else:
            sel_txt = ", ".join(s.get("object", "?") for s in sel[:3])
        undo = state.get("undo_names") or []
        last_undo = undo[-1] if undo else "—"
        self.state_label.setText(
            f"doc: {doc} · wb: {wb} · objects: {n_obj} · "
            f"sel: {sel_txt} · last undo: {last_undo}")
        if self.debug_view.isVisible():
            self.debug_view.setPlainText(
                json.dumps(state, indent=2, default=str)[:8000])

    def _on_debug_toggled(self, checked: bool):
        self.debug_view.setVisible(checked)
        self.debug_toggle.setArrowType(
            QtCore.Qt.DownArrow if checked else QtCore.Qt.RightArrow)
        if checked:
            self._refresh_state_bar()

    # -- (2) mode gating ---------------------------------------------------------

    def _on_mode_changed(self, mode: str):
        is_build = mode == "build"
        self.run_button.setEnabled(is_build and bool(self._pending_code))
        if not is_build:
            self.status_label.setText(
                "Run-code controls disabled outside build mode.")

    # -- (4) attachments -----------------------------------------------------------

    def _on_attach_image(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Attach image", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if not path:
            return
        try:
            with open(path, "rb") as fh:
                self._attached_image_b64 = base64.b64encode(
                    fh.read()).decode("ascii")
            self.status_label.setText(
                f"attached image: {os.path.basename(path)}")
        except OSError as exc:
            self.status_label.setText(f"image read failed: {exc}")

    def _gather_screenshot_b64(self) -> str | None:
        if self._attached_image_b64:
            b64, self._attached_image_b64 = self._attached_image_b64, None
            return b64
        if not self.screenshot_check.isChecked() or not _HAS_GUI:
            return None
        path = state_collector.capture_screenshot()
        if not path:
            return None
        try:
            with open(path, "rb") as fh:
                return base64.b64encode(fh.read()).decode("ascii")
        except OSError:
            return None
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    # -- (1) send / chat -----------------------------------------------------------

    def _on_send(self):
        query = self.input_edit.text().strip()
        if not query or self._busy:
            return
        mode = self.mode_combo.currentText()
        state = state_collector.collect()
        screenshot = self._gather_screenshot_b64()
        self._add_message("user", query)
        self.input_edit.clear()
        self._busy = True
        self._set_sending_ui(False)
        self.status_label.setText("waiting for bridge…")
        self._run_worker(
            bridge_client.chat, self._on_chat_response,
            mode, query, state, screenshot, self.branch_id,
            self.last_message_id)

    def _on_chat_response(self, resp: dict):
        self._busy = False
        self._set_sending_ui(True)
        self.status_label.setText(
            f"confidence: {resp.get('confidence')} · grounded: "
            f"{resp.get('grounded')}")
        self.last_message_id = resp.get("message_id")
        self._add_message("assistant", resp.get("text") or "",
                          images=resp.get("images"),
                          citations=resp.get("citations"),
                          blueprint=resp.get("blueprint"),
                          fact_violations=resp.get("fact_violations"))
        findings = resp.get("methodology_findings") or []
        if findings:
            lines = [f"[{f.get('id')}/{f.get('severity')}] "
                     f"{f.get('message')}" for f in findings]
            self._add_message("system",
                              "Methodology findings:\n" + "\n".join(lines))
        code = resp.get("code")
        self._pending_code = code or None
        self.code_view.setPlainText(code or "")
        self.code_group.setVisible(bool(code))
        self.run_button.setEnabled(
            bool(code) and self.mode_combo.currentText() == "build")

    # -- (3) executor ----------------------------------------------------------------

    def _on_run_clicked(self):
        if self.mode_combo.currentText() != "build":
            QtWidgets.QMessageBox.warning(
                self, "AI Assistant v3",
                "Code execution is only allowed in build mode.")
            return
        code = self._pending_code
        if not code:
            return
        answer = QtWidgets.QMessageBox.question(
            self, "Run generated code?",
            "A snapshot of the current document will be taken, then the "
            "code runs inside an undo transaction.\n\nProceed?",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No)
        if answer != QtWidgets.QMessageBox.Yes:
            return
        result = executor.execute(code)
        if result["ok"]:
            msg = "Execution OK."
            if result.get("snapshot"):
                msg += f"\nSnapshot: {result['snapshot']}"
            if result.get("stdout_captured"):
                msg += f"\nOutput:\n{result['stdout_captured'][:2000]}"
            self._add_message("system", msg)
        else:
            self._add_message(
                "system",
                "Execution FAILED (transaction aborted):\n"
                + (result.get("error") or "unknown error"))
        self._refresh_state_bar()

    # -- (6) conversation controls ------------------------------------------------

    def _on_branch(self):
        if not self.last_message_id:
            self.status_label.setText("nothing to branch from yet")
            return
        new_id = f"branch-{int(time.time())}"
        self._run_worker(
            bridge_client.branch,
            lambda resp, nid=new_id: self._on_branched(resp, nid),
            self.last_message_id, new_id)

    def _on_branched(self, resp, new_id):
        if resp.get("ok"):
            self.branch_id = resp.get("branch_id") or new_id
            if self.branch_combo.findText(self.branch_id) < 0:
                self.branch_combo.addItem(self.branch_id)
            self.branch_combo.setCurrentText(self.branch_id)
            self.status_label.setText(f"branched to {self.branch_id}")
        else:
            self.status_label.setText("branch failed")

    def _on_branch_switch(self, index):
        branch_id = self.branch_combo.itemText(index).strip()
        if not branch_id or branch_id == self.branch_id:
            return
        self._run_worker(bridge_client.switch_branch,
                         lambda resp, bid=branch_id:
                         self._on_switched(resp, bid),
                         branch_id)

    def _on_switched(self, resp, branch_id):
        if not resp.get("ok"):
            self.status_label.setText("switch failed")
            return
        self.branch_id = branch_id
        self.chat_list.clear()
        for msg in resp.get("messages") or []:
            role = msg.get("role") or "user"
            self._add_message(role, msg.get("content") or "")
            self.last_message_id = msg.get("id", self.last_message_id)
        self.status_label.setText(f"switched to {branch_id}")

    def _on_summarize(self):
        if self.branch_id == "main":
            self.status_label.setText("already on main")
            return
        self._set_sending_ui(False)
        self._run_worker(bridge_client.summarize, self._on_summarized,
                         self.branch_id, "main")

    def _on_summarized(self, resp):
        self._set_sending_ui(True)
        if resp.get("ok"):
            self._add_message("summary",
                              resp.get("text") or "(empty summary)")
            self.status_label.setText("summary folded into main")
        else:
            self.status_label.setText("summarize failed")


def create_dock(parent=None) -> AssistantPanel:
    """Factory used by the workbench's command."""
    return AssistantPanel(parent)
