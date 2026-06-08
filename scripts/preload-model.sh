#!/usr/bin/env bash
set -euo pipefail
MODEL="${1:-medium}"
uv run lws-preload-model --model "$MODEL" --device "${LWS_DEVICE:-auto}" --compute-type "${LWS_COMPUTE_TYPE:-int8}"
