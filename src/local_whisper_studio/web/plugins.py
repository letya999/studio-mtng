"""Server plugin review. Browser requests never select paths or executable commands."""
import base64
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from ..desktop.plugin_package import MAX_PACKAGE, read_plugin
from .workspace import required


def api_harness(manifest):
    if (manifest.get("api") != 1 or manifest.get("kind") != "api"
            or not re.fullmatch(r"[a-z][a-z0-9-]{0,29}", manifest["id"])
            or not re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])
            or manifest.keys() - {"id", "name", "api", "kind", "version", "models",
                                  "description", "description_ru", "reasoningLevels"}):
        raise ValueError("Only API harnesses are supported.")
    required(manifest["name"], 100)
    models = manifest.get("models", {})
    levels = manifest.get("reasoningLevels", [])
    if not isinstance(models, dict) or not isinstance(levels, list):
        raise ValueError
    for item in [*models, *models.values(), *levels]:
        required(item, 160)
    for field in ("description", "description_ru"):
        if field in manifest:
            required(manifest[field], 320)
    return {**manifest, "reasoning": True}


class Plugins:
    def __init__(self, commands, directory: Path):
        self.commands = commands
        self.calendars = commands.calendars
        self.store = commands.store
        self.lock = Lock()
        self.pending = None
        self.supplied = {}
        for path in sorted(directory.resolve().glob("*.stplug")):
            package = read_plugin(str(path))
            self.supplied[(package.type, package.manifest["id"])] = (path, package.manifest)

    def catalog(self):
        return {
            "harnesses": list(self.store.settings().get("harnesses", {}).values()),
            "harnessPackages": [api_harness(m) for (t, _), (_, m) in self.supplied.items()
                                if t == "harness"],
            "calendarPackages": [m for (t, _), (_, m) in self.supplied.items() if t == "calendar"],
        }

    def preview(self, data):
        self.pending = None
        target = data.get("type"), data.get("id")
        if data.get("packaged") is True:
            path = self.supplied[target][0]
            content, suffix = path.read_bytes(), ".stplug"
        else:
            suffix = data["suffix"]
            if suffix not in (".stplug", ".studioplugin", ".studioharness"):
                raise ValueError
            content = base64.b64decode(data["content"], validate=True)
        if len(content) > MAX_PACKAGE:
            raise ValueError
        with NamedTemporaryFile(suffix=suffix, delete_on_close=False) as file:
            file.write(content)
            file.close()
            review = self.commands.inspect_plugin(file.name)
        key = review["manifest"]["id"]
        if target != (None, None) and target != (review["type"], key):
            raise ValueError
        if review["type"] == "harness":
            installed = self.store.settings().get("harnesses", {}).get(key)
            review.update(manifest=api_harness(review["manifest"]), environment=[], update={
                "previous": installed["version"] if installed else "",
                "additions": [], "reconnect": False,
            })
        self.pending = (review, content, suffix)
        return review

    def change(self, action, data):
        with self.lock:
            if action == "previewStudioPlugin":
                return self.preview(data)
            harnesses = self.store.settings().get("harnesses", {})
            if action == "removeStudioPlugin":
                self.pending = None
                if data["type"] == "calendar":
                    return self.calendars.remove_calendar_plugin(data["id"])
                if data["type"] != "harness":
                    raise ValueError
                del harnesses[data["id"]]
            else:
                if not self.pending or self.pending[0]["digest"] != data["digest"]:
                    raise ValueError
                review, content, suffix = self.pending
                if action == "cancelStudioPlugin":
                    self.pending = None
                    return
                if action != "installStudioPlugin":
                    raise ValueError
                if review["type"] == "calendar":
                    expected = dict(review["update"])
                    expected.pop("blocked", None)
                    with NamedTemporaryFile(suffix=suffix, delete_on_close=False) as file:
                        file.write(content)
                        file.close()
                        self.calendars.install_calendar_plugin(
                            file.name, review["digest"], data.get("approve") is True, expected,
                        )
                    self.pending = None
                    return
                manifest = review["manifest"]
                harnesses[manifest["id"]] = manifest
                self.pending = None
            self.store.save_settings({"harnesses": harnesses})
