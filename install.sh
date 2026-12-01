#!/usr/bin/env bash
# Install the FCAssistantV3 addon into the FreeCAD Mod directory.
#
# FreeCAD 1.1.x only scans the VERSIONED user Mod dir
#   ~/.local/share/FreeCAD/v1-1/Mod/
# (the legacy ~/.local/share/FreeCAD/Mod/ is ignored by 1.1.x — discovered
# during E2E verification 2026-11-30). This script installs real files into
# the versioned dir when it exists (highest v*-* dir wins), falling back to
# the legacy dir otherwise. It is idempotent: re-running overwrites the
# FCAssistantV3 files in place, and a stale symlink at the destination
# (e.g. from the E2E manual-symlink workaround) is replaced with real files.
#
# NOTE: this only touches the FCAssistantV3 Mod dir; the original
# FCAssistant install is left untouched.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FC_USER_DIR="${HOME}/.local/share/FreeCAD"

# Pick the Mod dir: highest versioned v*/ dir if present, else legacy.
VERSIONED_MOD=""
if compgen -G "${FC_USER_DIR}/v*" > /dev/null; then
    VERSIONED_DIR="$(ls -d "${FC_USER_DIR}"/v*/ 2>/dev/null | sort -V | tail -n1)"
    VERSIONED_MOD="${VERSIONED_DIR}Mod"
fi

if [[ -n "${VERSIONED_MOD}" ]]; then
    MOD_BASE="${VERSIONED_MOD}"
else
    MOD_BASE="${FC_USER_DIR}/Mod"
fi
DEST="${MOD_BASE}/FCAssistantV3"

# Replace a stale symlink (E2E workaround) with a real directory.
if [[ -L "${DEST}" ]]; then
    rm -f "${DEST}"
fi

mkdir -p "${DEST}"
cp -f "${SRC}/InitGui.py" "${DEST}/"
cp -f "${SRC}/state_collector.py" "${DEST}/"
cp -f "${SRC}/executor.py" "${DEST}/"
mkdir -p "${DEST}/panel"
cp -f "${SRC}/panel/__init__.py" "${DEST}/panel/"
cp -f "${SRC}/panel/bridge_client.py" "${DEST}/panel/"
cp -f "${SRC}/panel/AssistantPanel.py" "${DEST}/panel/"

echo "Installed FCAssistantV3 addon -> ${DEST} (real files)"
ls -R "${DEST}"
