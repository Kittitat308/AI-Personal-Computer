#!/usr/bin/env bash
cd "$(dirname "${BASH_SOURCE[0]}")/.."
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
export PLAYWRIGHT_BROWSERS_PATH="${PWD}/.playwright"
