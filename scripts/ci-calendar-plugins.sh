#!/bin/bash
set -euo pipefail
bun install --cwd plugins/calendar --frozen-lockfile
(
asset=extism-js-x86_64-linux-v1.7.0.gz
curl --fail --silent --show-error --location \
  "https://github.com/extism/js-pdk/releases/download/v1.7.0/$asset" \
  --output "$RUNNER_TEMP/$asset"
cd "$RUNNER_TEMP"
printf '%s  %s\n' 63b72da2f5e88655522dc21477de549f238a2f40546a69ce4e0fce7e78654035 "$asset" | sha256sum -c
gzip -dc "$asset" > extism-js
chmod +x extism-js
binaryen=binaryen-version_134.a-x86_64-linux.tar.gz
curl --fail --silent --show-error --location \
  "https://github.com/WebAssembly/binaryen/releases/download/version_134.a/$binaryen" \
  --output "$binaryen"
printf '%s  %s\n' 1d36402f83ccef82f7d53ed5cc4a1f55b73b4e9e141e469397cdcdc33d46f6dd "$binaryen" | sha256sum -c
mkdir binaryen
tar -xzf "$binaryen" -C binaryen --strip-components=1
echo "$RUNNER_TEMP/binaryen/bin" >> "$GITHUB_PATH"
echo "$RUNNER_TEMP" >> "$GITHUB_PATH"
)
