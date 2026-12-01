"""Pure-stdlib HTTP client for the FCAssistant bridge (http://127.0.0.1:8741).

PINNED PROTOCOL (implemented by fc-assistant/bridge/server.py — consume EXACTLY):

  POST {base}/v1/chat
      request:  {"mode": "ask|guide|plan|build|tutorial", "query": str,
                 "state": dict|null, "screenshot_b64": str|null,
                 "branch_id": str, "parent_message_id": str|null}
      response: {"message_id": str, "text": str,
                 "citations": [{chunk_id, source, page_title, section}],
                 "images": [{"path": str, "caption": str}],
                 "confidence": "strong|weak|none", "mode": str,
                 "methodology_findings": [{id, severity, message}],
                 "code": str|null, "grounded": bool,
                 "blueprint": [{command_id, menu_text,
                                menu_paths: [{workbench, menu_path}],
                                toolbars: [{workbench, toolbar, position}],
                                icon_path: str|null, tooltip: str}],
                 "fact_violations": [str]}

  (v2) "blueprint" / "fact_violations" are verified FreeCAD 1.1.1 blueprint
  DB facts served by the bridge; the v3 panel renders them verbatim.
  POST {base}/v1/conversation/branch    {parent_message_id, new_branch_id}
                                        -> {ok, branch_id}
  POST {base}/v1/conversation/switch    {branch_id} -> {ok, messages: [...]}
  POST {base}/v1/conversation/summarize {branch_id, into_branch_id}
                                        -> {ok, summary_message_id, text}
  GET  {base}/v1/health                 -> {ok, lm_studio}

FreeCAD's bundled Python has NO httpx/websockets and we may NOT install
packages into it, so this module uses only urllib.request / urllib.error +
json. These functions BLOCK — the Qt panel wraps them in QThread workers
(panel/AssistantPanel.py); never call them from the GUI thread.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

DEFAULT_BASE_URL = "http://127.0.0.1:8741"

# Chat calls can take 10-90 s depending on model/mode (see bridge test
# report); health is a quick probe.
CHAT_TIMEOUT = 180.0
SHORT_TIMEOUT = 5.0


class BridgeError(Exception):
    """Raised for transport-level failures or non-200 bridge responses."""


def _request(method: str, url: str, payload: dict | None,
             timeout: float) -> dict:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="replace")
        except Exception:
            detail = ""
        raise BridgeError(
            f"HTTP {exc.code} from {url}: {detail[:300]}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise BridgeError(f"bridge unreachable at {url}: {exc}") from exc
    try:
        out = json.loads(body)
    except json.JSONDecodeError as exc:
        raise BridgeError(f"non-JSON response from {url}: {body[:200]!r}"
                          ) from exc
    if not isinstance(out, dict):
        raise BridgeError(f"unexpected response type from {url}: "
                          f"{type(out).__name__}")
    return out


def health(base_url: str = DEFAULT_BASE_URL) -> dict:
    """GET /v1/health -> {ok, lm_studio}. Raises BridgeError when down."""
    return _request("GET", f"{base_url}/v1/health", None, SHORT_TIMEOUT)


def chat(mode: str, query: str, state: dict | None,
         screenshot_b64: str | None, branch_id: str,
         parent_message_id: str | None,
         base_url: str = DEFAULT_BASE_URL) -> dict:
    """POST /v1/chat with the pinned request shape."""
    payload = {
        "mode": mode,
        "query": query,
        "state": state,
        "screenshot_b64": screenshot_b64,
        "branch_id": branch_id,
        "parent_message_id": parent_message_id,
    }
    return _request("POST", f"{base_url}/v1/chat", payload, CHAT_TIMEOUT)


def branch(parent_message_id: str, new_branch_id: str,
           base_url: str = DEFAULT_BASE_URL) -> dict:
    """POST /v1/conversation/branch -> {ok, branch_id}."""
    return _request("POST", f"{base_url}/v1/conversation/branch",
                    {"parent_message_id": parent_message_id,
                     "new_branch_id": new_branch_id}, SHORT_TIMEOUT)


def switch_branch(branch_id: str,
                  base_url: str = DEFAULT_BASE_URL) -> dict:
    """POST /v1/conversation/switch -> {ok, messages: [...]}."""
    return _request("POST", f"{base_url}/v1/conversation/switch",
                    {"branch_id": branch_id}, SHORT_TIMEOUT)


def summarize(branch_id: str, into_branch_id: str = "main",
              base_url: str = DEFAULT_BASE_URL) -> dict:
    """POST /v1/conversation/summarize -> {ok, summary_message_id, text}."""
    return _request("POST", f"{base_url}/v1/conversation/summarize",
                    {"branch_id": branch_id,
                     "into_branch_id": into_branch_id}, CHAT_TIMEOUT)
