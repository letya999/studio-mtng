"""Check release metadata and smoke-test an unpacked native installer payload."""

import argparse
import json
import re
import subprocess
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def version() -> str:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    desktop = json.loads((ROOT / "apps/desktop/package.json").read_text(encoding="utf-8"))
    python_version = project["project"]["version"]
    if python_version != desktop["version"] or not re.fullmatch(
        r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", python_version
    ):
        raise SystemExit("The Python and desktop versions must match in MAJOR.MINOR.PATCH form.")
    compose = (ROOT / "deploy/compose.yaml").read_text(encoding="utf-8")
    if not re.search(rf"^ +image: studio-meeting-web:{re.escape(python_version)}$", compose, re.M):
        raise SystemExit("The web image tag must match the project version.")
    return python_version


def release_notes(tag: str) -> str:
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    for section in re.split(r"^## ", changelog, flags=re.MULTILINE):
        heading, _, body = section.partition("\n")
        if heading.startswith(f"{tag} - ") and body.strip():
            return body.strip()
    raise SystemExit(f"Add non-empty release notes for {tag} to CHANGELOG.md.")


def smoke(payload: Path) -> None:
    workers = [
        path
        for path in payload.rglob("studio-mtng-engine*")
        if path.name in {"studio-mtng-engine", "studio-mtng-engine.exe"}
        and path.parent.name == "studio-mtng-engine"
        and path.is_file()
    ]
    if len(workers) != 1:
        raise SystemExit(f"Expected a single packaged worker, found {len(workers)}.")
    resources = workers[0].parents[2]
    for name in ("LICENSE.md", "NOTICE.md"):
        if not (resources / name).is_file():
            raise SystemExit(f"Installer is missing {name}.")
    with TemporaryDirectory(prefix="studio-release-") as data:
        health = subprocess.run(
            [str(workers[0]), "--data", data, "--health"],
            capture_output=True, check=True, text=True, timeout=120,
        )
        result = json.loads(health.stdout)
    if result.get("protocol") != 1 or any(
        result.get(key) is not True for key in ("ffmpeg", "cpu", "asr", "diarization")
    ):
        raise SystemExit(f"Packaged worker health check failed: {result}")
    print(json.dumps(result))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("check", choices=("smoke", "notes", "version"))
    parser.add_argument("ref", nargs="?")
    parser.add_argument("--payload", type=Path, default=ROOT / "apps/desktop/release")
    args = parser.parse_args()
    if args.check == "smoke":
        smoke(args.payload)
        return
    tag = f"v{version()}"
    notes = release_notes(tag)
    if args.ref and args.ref.startswith("refs/tags/") and args.ref != f"refs/tags/{tag}":
        raise SystemExit(f"Tag must match the source version ({tag}).")
    print(notes if args.check == "notes" else f"tag={tag}")


if __name__ == "__main__":
    main()
