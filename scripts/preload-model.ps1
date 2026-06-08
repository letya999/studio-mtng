param(
  [string]$Model = "medium",
  [string]$Device = "auto",
  [string]$ComputeType = "int8"
)
. "$PSScriptRoot\install-uv.ps1"
uv run lws-preload-model --model $Model --device $Device --compute-type $ComputeType
