# FCAssistantV3 — AI copilot for FreeCAD 1.1.1

A source-grounded, state-aware AI assistant that runs **inside** FreeCAD with
a **detachable** chat dock. It adds a permanent **AI Assistant v3** menu,
toolbar button and **Ctrl+Shift+B** shortcut that work from *any* workbench —
it deliberately does **not** register a workbench, so the workbench selector
stays clean. Successor to FCAssistant (V1) and FCAssistantV2 (its panel loads
from the uniquely-named `panel_v3` package, so it can never accidentally open
the V1/V2 interface — V1/V2 both use the colliding package name `panel`).

## Features

- **Detachable window** — click **Detach** in the panel header (or drag the
  dock title bar) to float the panel into an independent window; **Re-dock**
  puts it back. All features keep working while floating. Float state and
  window geometry persist across FreeCAD restarts.
- **Chat with citations** — answers are retrieved from an offline FreeCAD
  manual mirror + OCR'd handbook, with inline manual images and
  page/section citations.
- **Verified facts block** — command icon, exact menu path(s) with
  workbench, toolbar placement and tooltip, rendered verbatim from a
  FreeCAD 1.1.1 blueprint database (never parsed from LLM text); fact
  violations are flagged.
- **5 modes** — ask / guide / plan / build / tutorial; guarded "Run in
  FreeCAD" code execution is enabled only in build mode.
- **State awareness** — live bar with active document, workbench, object
  count, selection and last undo; collapsible debug view.
- **Conversation branching** — branch, switch branches, summarize back to
  main.
- **Vision** — attach a viewport screenshot or an image file.

## Prerequisites (required!)

The addon is a thin client — the "brain" is the separate **fc-assistant
bridge** (FastAPI on `127.0.0.1:8741`) with its retrieval/blueprint database
and an OpenRouter API key. Without it the panel shows
`bridge unreachable … Connection refused`.

```bash
cd /path/to/fc-assistant
.venv/bin/python -m bridge.server        # starts FastAPI on 127.0.0.1:8741
curl -s http://127.0.0.1:8741/v1/health  # -> {"ok":true,...}
```

The bridge reads `fc-assistant/config.yaml`; the OpenRouter key is loaded
from `openrouter_key.env` (or the `OPENROUTER_API_KEY` env var).

## Installation

### A. FreeCAD Addon Manager (recommended)

This is a **private** repository, so git must have credentials for it on
your machine (e.g. `git config --global credential.helper store` after one
authenticated clone, or a GitHub credential manager).

> **Known cosmetic quirk (private repos):** the Addon Manager's details
> pane fetches `README.md` over plain HTTPS *without* git credentials, so
> it shows a harmless
> `Failed to download data from …/raw/main/README.md … 404` message.
> Install and Update use git (with your stored credentials) and work
> normally.

1. In FreeCAD: **Edit → Preferences → Addon Manager**.
2. Under **Custom repositories**, add:
   - Repository URL: `https://github.com/CodeCruncher88/FCAssistantV3`
   - Branch: `main`
3. Open **Tools → Addon Manager**, refresh the cache, find **FCAssistantV3**,
   click **Install**, and restart FreeCAD.
4. Open the panel via the **AI Assistant v3** menu (top menu bar), the
   toolbar button, or **Ctrl+Shift+B** — from any workbench.

### B. Manual (offline / development)

```bash
./install.sh   # copies the addon into ~/.local/share/FreeCAD/v1-1/Mod/FCAssistantV3/
```

FreeCAD 1.1.x only scans the **versioned** `v1-1/Mod/` directory; the script
picks the highest versioned Mod dir automatically. The script is idempotent
and only touches the `FCAssistantV3` folder.

## Usage

- Open the panel: **AI Assistant v3** menu (always in the menu bar), toolbar
  button, or **Ctrl+Shift+B**.
- **Detach**: click the Detach button in the panel header; **Re-dock** to
  return. Position/size are remembered.
- Health indicator (top-left) shows bridge status; red = start the bridge.

## Repository layout

| Path | Purpose |
|---|---|
| `InitGui.py` | Global `FCAssistantV3_Open` command + permanent menu/toolbar (no workbench) |
| `panel_v3/AssistantPanel.py` | Detachable chat dock (all UI) |
| `panel_v3/bridge_client.py` | HTTP client for the bridge protocol |
| `state_collector.py` | Live FreeCAD state + viewport screenshot capture |
| `executor.py` | Guarded in-FreeCAD code execution (build mode) |
| `install.sh` | Manual Mod-dir installer |
| `package.xml` | FreeCAD Addon Manager metadata |

## License

MIT — see [LICENSE](LICENSE).
