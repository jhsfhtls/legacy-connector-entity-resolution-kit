#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${REPO_ROOT}/.venv"
VENV_PYTHON="${VENV_DIR}/bin/python"

if [[ ! -x "${VENV_PYTHON}" ]]; then
  echo "[bootstrap] Creating isolated .venv at ${VENV_DIR}"
  python3 -m venv "${VENV_DIR}"
fi

echo "[bootstrap] Installing pinned dependencies into .venv"
"${VENV_PYTHON}" -m pip install --upgrade pip
"${VENV_PYTHON}" -m pip install -e "${REPO_ROOT}[dev]"

LCE_HOME="${LCE_KIT_HOME:-${HOME}/.lce-kit}"
mkdir -p "${LCE_HOME}/staging" "${LCE_HOME}/quarantine" "${LCE_HOME}/state"

"${VENV_DIR}/bin/lce" --help >/dev/null
echo "[bootstrap] Ready. Runtime home: ${LCE_HOME}"
