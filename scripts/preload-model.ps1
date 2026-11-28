param(
  [string]$Model = "gigaam-v3-e2e-rnnt",
  [string]$Quantization = "int8"
)
. "$PSScriptRoot\install-uv.ps1"
uv run lws-preload-model --model $Model --quantization $Quantization
