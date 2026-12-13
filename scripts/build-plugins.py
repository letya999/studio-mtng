"""Build distributable .stplug packages for Studio."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from local_whisper_studio.desktop.plugin_package import EXTENSION, pack_plugin  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", default="extism-js")
    parser.add_argument("--out", type=Path, default=ROOT / "apps/desktop/release/plugins")
    parser.add_argument("--type", choices=("calendar", "harness"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    if args.type != "calendar":
        for source in sorted((ROOT / "harness-plugins").glob("*.json")):
            manifest = json.loads(source.read_text(encoding="utf-8"))
            if source.stem != manifest["id"]:
                raise ValueError(f"Name the harness source {manifest['id']}.json")
            path = args.out / (source.stem + EXTENSION)
            path.write_bytes(pack_plugin("harness", manifest))
            print(path)

    if args.type == "harness":
        return
    calendar_plugins = ROOT / "calendar-plugins"
    with TemporaryDirectory(prefix="studio-calendar-build-") as directory:
        js = Path(directory) / "connector.cjs"
        wasm = Path(directory) / "connector.wasm"
        for manifest in sorted(calendar_plugins.glob("*/manifest.json")):
            adapter = manifest.parent
            subprocess.run([
                "bun", "build", str(adapter / "index.ts"), "--target=browser", "--format=cjs",
                "--outfile", str(js),
            ], cwd=calendar_plugins, check=True)
            subprocess.run([
                args.compiler, str(js), "-i", str(calendar_plugins / "connector.d.ts"),
                "-o", str(wasm), "--skip-opt",
            ], check=True)
            path = args.out / (adapter.name + EXTENSION)
            path.write_bytes(pack_plugin(
                "calendar", json.loads(manifest.read_text(encoding="utf-8")), wasm.read_bytes(),
            ))
            print(path)


if __name__ == "__main__":
    main()
