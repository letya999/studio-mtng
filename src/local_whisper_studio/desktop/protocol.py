from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock, Thread

from .service import Studio
from .store import Record


def serve(data: Path) -> None:
    stdout = sys.stdout
    sys.stdout = sys.stderr
    lock = Lock()
    detached = False

    def send(row: Record) -> None:
        if detached:
            return
        try:
            with lock:
                stdout.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                stdout.flush()
        except (BrokenPipeError, OSError):
            pass

    studio = Studio(data, lambda event, payload: send({"event": event, "data": payload}))
    studio.start()
    def respond(message: Record) -> None:
        try:
            result = studio.dispatch(message["method"], message.get("args") or {})
            send({"id": message["id"], "result": result})
        except Exception as exc:
            send({"id": message.get("id"), "error": str(exc)})

    calendar_commands = {
        "inspectStudioPlugin", "calendarPluginPreview", "calendarPluginInstall",
        "calendarPluginRemove",
        "calendarPluginConnect", "calendarPluginAuthorize", "calendarPluginAuthCancel",
        "calendarWrite", "calendarLink", "calendarConnection",
        "calendarRemoveConnection", "disconnect",
    }
    with (
        ThreadPoolExecutor(max_workers=1, thread_name_prefix="calendar") as calendar_worker,
        ThreadPoolExecutor(max_workers=1, thread_name_prefix="live") as live_worker,
        ThreadPoolExecutor(max_workers=1, thread_name_prefix="archive") as archive_worker,
    ):
        for line in sys.stdin:
            try:
                message = json.loads(line)
                method = message["method"]
                if not isinstance(method, str):
                    raise ValueError("Expected a desktop command name.")
            except (ValueError, KeyError, TypeError) as exc:
                send({"id": None, "error": str(exc)})
                continue
            if method in {"archive", "exportArchive"}:
                archive_worker.submit(respond, message)
            elif method in {"remoteLive", "configureProcessing"}:
                live_worker.submit(respond, message)
            elif method == "verifiedVideos":
                Thread(target=respond, args=(message,), daemon=True).start()
            elif method in calendar_commands:
                calendar_worker.submit(respond, message)
            else:
                respond(message)
    detached = True
    devnull = os.open(os.devnull, os.O_WRONLY)
    try:
        for fd in {1, 2}:
            os.dup2(devnull, fd)
    finally:
        os.close(devnull)
    studio.detach()
    while (studio.store.has_active_work() or studio.obs.recording
           or studio.obs.started or studio.exports.uploading):
        time.sleep(1)
    studio.close()
    os._exit(0)
