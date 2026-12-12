#!/usr/bin/env sh
set -eu

export PYTHONUNBUFFERED=1
exec python3 -m app.main
