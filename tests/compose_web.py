"""Run explicitly against the locally built web image. No models or real accounts."""

import json
import os
import re
import secrets
import subprocess
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest
from test_web import ID, client

from local_whisper_studio.desktop.processing_auth import create_account
from local_whisper_studio.desktop.remote import ArchiveConflict, Remote


def test_web_image():
    with TemporaryDirectory(prefix="studio-") as folder:
        root = Path(folder)
        login = {"username": "studio", "password": secrets.token_urlsafe()}
        (root / "login").write_text(create_account(**login), encoding="utf-8")
        (root / "db_password").write_text(secrets.token_urlsafe(), encoding="utf-8")
        for name in ("files", "models"):
            (root / name).mkdir()
        env = dict(os.environ, STUDIO_SECRETS=folder, STUDIO_DATA=str(root / "files"),
                   STUDIO_MODELS=str(root / "models"), STUDIO_PORT="0",
                   STUDIO_UID=str(os.getuid() if os.name == "posix" else 10001),
                   STUDIO_GID=str(os.getgid() if os.name == "posix" else 10001))
        # Small private networks keep this test usable when Docker's default pools are full.
        networks = root / "networks.json"
        prefix = f"10.253.{secrets.randbelow(256)}"
        networks.write_text(json.dumps({"networks": {
            name: {"ipam": {"config": [{"subnet": f"{prefix}.{start}/28"}]}}
            for name, start in (("backend", 0), ("frontend", 16))
        }}), encoding="utf-8")
        compose = ["docker", "compose", "-p", "studio-test-" + uuid4().hex,
                   "-f", "deploy/compose.yaml", "-f", str(networks)]

        def run(*args):
            return subprocess.check_output([*compose, *args], env=env)

        try:
            run("up", "--no-build", "--wait", "--wait-timeout", "120")
            host, port = run("port", "web", "8079").decode().strip().split(":")
            assert host == "127.0.0.1"
            browser = partial(client, int(port))
            browser("/ready")
            index, _ = browser("/")
            assets = re.findall(rb'"(/assets/[^"]+\.(?:js|css))"', index)
            assert len(assets) >= 2 and all(browser(path.decode())[0] for path in assets)
            browser("/api/list", {}, status=401)
            _, cookie = browser("/api/login", login)
            cookie = cookie.split(";")[0]

            def api(action, data):
                return json.loads(browser("/api/" + action, data, cookie)[0])

            catalog = api("summarySettings", {})
            assert catalog["harnessPackages"][0]["kind"] == "api"
            for kind in ("calendar", "harness"):
                for package in catalog[kind + "Packages"]:
                    target = {"type": kind, "id": package["id"]}
                    review = api("previewStudioPlugin", {**target, "packaged": True})
                    api("installStudioPlugin", {"digest": review["digest"]})
                    installed = (api("list", {})["profile"]["calendar_plugins"]
                                 if kind == "calendar" else api("summarySettings", {})["harnesses"])
                    assert installed[0]["id"] == target["id"]
                    api("removeStudioPlugin", target)

            desktop = Remote(f"http://{host}:{port}", **login)
            sample = root / "sample.flac"
            sample.write_bytes(run("exec", "-T", "web", "ffmpeg", "-v", "error", "-f", "lavfi",
                                   "-i", "anullsrc=r=16000:cl=mono", "-t", "1", "-f", "flac", "-"))
            audio = desktop.upload(sample, "audio", lambda _: None)
            item = desktop.request("/api/import", {
                "id": ID, "title": "Demo", "audio": audio, "summary": "",
                "segments": [{"start": 0, "end": 1, "speaker": "A", "text": "Meeting"}],
            })
            assert browser(f"/media/{ID}/audio", None, cookie, 206, Range="bytes=0-3")[0] == b"fLaC"
            browser("/api/save", {**item, "summary": "Итоги"}, cookie)
            with pytest.raises(ArchiveConflict):
                desktop.request("/api/save", item)
            edited = desktop.request("/api/get", {"id": ID})
            assert edited["summary"] == "Итоги"
            assert desktop.request("/api/versions", edited) == {"items": [1]}
            assert run("exec", "-T", "db", "psql", "-U", "studio", "-Atc",
                       "SELECT revision FROM meetings").strip() == b"2"
        finally:
            run("down", "--volumes", "--timeout", "5")
