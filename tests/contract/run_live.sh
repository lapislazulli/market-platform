#!/usr/bin/env bash
# checks the RUNNING platform against the contracts (stack must be up)   ->  make contract-test-live
set -euo pipefail
cd "$(dirname "$0")/../.."
set -a; . ./.env; set +a
NET=$(docker inspect market-gateway -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{end}}')
docker run --rm --network "$NET" -e DEMO_PASSWORD="$DEMO_PASSWORD" -v "$PWD":/repo -w /repo python:3.12-slim sh -c \
  "pip install -q -r tests/contract/requirements.txt graphql-core==3.2.5 confluent-kafka==2.5.3 >/dev/null 2>&1 && python -m pytest tests/contract/test_runtime.py -q $*"
