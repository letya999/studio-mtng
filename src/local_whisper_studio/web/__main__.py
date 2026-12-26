import json
import os
from pathlib import Path

from ..desktop.processing_auth import Account
from .integrations import Integrations
from .repository import Repository
from .server import WebServer


def main():
    base = Path("data")
    secrets = Path("/run/secrets")
    account = Account((secrets / "login").read_text(encoding="utf-8"))
    db = None
    if os.getenv("PGHOST"):
        db = {"password": (secrets / "db_password").read_text().strip()}
    repo = Repository(base / "archive.db", db)
    config = secrets / "integrations"
    integrations = Integrations(base, json.loads(config.read_text())) if config.is_file() else None
    with WebServer(8079, base / "files", account, repo, Path("public"),
                   host="0.0.0.0", integrations=integrations) as app:
        app.serve_forever()


if __name__ == "__main__":
    main()
