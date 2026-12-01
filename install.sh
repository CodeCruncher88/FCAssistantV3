#!/usr/bin/env bash
# Install the FCAssistantV3 addon into the FreeCAD Mod directory.
#
# FreeCAD 1.1.x only scans the VERSIONED user Mod dir
#   ~/.local/share/FreeCAD/v1-1/Mod/
# (the legacy ~/.local/share/FreeCAD/Mod/ is ignored by 1.1.x). This
# script installs real files into the highest versioned dir when one
# exists, falling back to the legacy dir otherwise. It is idempotent:
# re-running replaces the FCAssistantV3 folder completely (a clean
# install, so removed/renamed files — e.g. the old panel/ package, now
# panel_v3/ — never linger as stale copies).
#
# NOTE: this only touches the FCAssistantV3 Mod dir; the FCAssistant (V1)
# and FCAssistantV2 installs are left untouched.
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

# Safety: never rm anything but an FCAssistantV3 folder.
case "${DEST}" in
    */FCAssistantV3) ;;
    *) echo "Refusing unexpected DEST: ${DEST}" >&2; exit 1 ;;
esac

# Clean install (also replaces a stale symlink from old workarounds).
rm -rf "${DEST}"
mkdir -p "${DEST}/panel_v3"
cp -f "${SRC}/InitGui.py" "${DEST}/"
cp -f "${SRC}/state_collector.py" "${DEST}/"
cp -f "${SRC}/executor.py" "${DEST}/"
cp -f "${SRC}/package.xml" "${DEST}/"
cp -f "${SRC}/panel_v3/__init__.py" "${DEST}/panel_v3/"
cp -f "${SRC}/panel_v3/bridge_client.py" "${DEST}/panel_v3/"
cp -f "${SRC}/panel_v3/AssistantPanel.py" "${DEST}/panel_v3/"

echo "Installed FCAssistantV3 addon -> ${DEST} (real files)"
ls -R "${DEST}"
