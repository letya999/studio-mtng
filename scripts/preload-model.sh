#!/usr/bin/env bash
set -euo pipefail
MODEL="${1:-gigaam-v3-e2e-rnnt}"
uv run lws-preload-model --model "$MODEL" --quantization "${LWS_QUANTIZATION:-int8}"
