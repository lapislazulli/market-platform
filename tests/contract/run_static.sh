#!/usr/bin/env bash
# contract test in a throwaway container (same python and libraries as the services)   ->  make contract-test
set -euo pipefail
cd "$(dirname "$0")/../.."
docker run --rm -v "$PWD":/repo -w /repo python:3.12-slim sh -c \
  "pip install -q -r services/requirements.txt -r services/orders/requirements.txt -r tests/contract/requirements.txt >/dev/null 2>&1 && python -m pytest tests/contract/test_static.py -q $*"
