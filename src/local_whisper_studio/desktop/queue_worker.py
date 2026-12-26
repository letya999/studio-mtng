from __future__ import annotations

import contextlib
import os
import sqlite3
from threading import Thread
from typing import TYPE_CHECKING

from .remote import Offline
from .speakers import prepare_voice_profiles

if TYPE_CHECKING:
    from .jobs import Jobs


class Cancelled(Exception):
    pass


def _heartbeat(jobs: Jobs) -> None:
    while not jobs.closed.wait(20):
        if jobs.processing:
            with contextlib.suppress(sqlite3.Error):
                jobs.store.renew_lease()


def work(jobs: Jobs) -> None:
    Thread(target=_heartbeat, args=(jobs,), daemon=True).start()
    reported = ""
    while not jobs.closed.is_set():
        try:
            # Only this thread claims jobs, so a job it still owns here was interrupted.
            jobs.store.recover(stopped=os.getpid())
            _run_queue(jobs)
        except Exception as exc:
            # One failed database call must not leave every recording queued until restart.
            message = f"{type(exc).__name__}: {exc}"
            if message != reported:
                reported = message
                jobs.emit("queueInterrupted", {
                    "message": message, "errorType": type(exc).__name__,
                })
            jobs.closed.wait(1)


def _run_queue(jobs: Jobs) -> None:
    catch_up = True
    while not jobs.closed.is_set():
        foreign = jobs.store.has_foreign_work()
        if catch_up and not foreign:
            # An engine that outlived its app cannot ask the app for these summaries.
            for id in jobs.store.summaries_due():
                jobs.emit("summaryDue", {"id": id, "summarize": True})
        catch_up = foreign
        with jobs.material_lock:
            job = None if foreign else jobs.store.claim()
            if job is not None:
                jobs.processing.add(job["id"])
        if job is not None:
            try:
                jobs.inference.process(job)
            except Offline:
                jobs.store.wait_for_server(job["id"])
                jobs.emit("sync", {})
            except Cancelled:
                continue
            except Exception as exc:
                message = str(exc)
                if jobs.store.patch(
                    job["id"], expected="running", state="failed", error=message
                ):
                    failed = jobs.store.job(job["id"])
                    jobs.emit("jobFailed", {
                        "id": job["id"], "message": message, "stage": failed["stage"],
                        "errorType": type(exc).__name__, "model": job["model"],
                    })
            finally:
                with jobs.material_lock:
                    jobs.processing.discard(job["id"])
            continue
        with jobs.material_lock:
            diarization = None if foreign else jobs.store.claim_diarization()
            if diarization is not None:
                jobs.processing.add(diarization["id"])
        if diarization is not None:
            try:
                jobs.inference.diarize(diarization)
            finally:
                with jobs.material_lock:
                    jobs.processing.discard(diarization["id"])
            continue
        with jobs.process_lock:
            recognition = None if foreign else next(iter(jobs.recognition_jobs), None)
        if recognition:
            jobs.inference.recognize_saved(recognition)
            continue
        if not foreign and not jobs.wake.is_set() and jobs.voice_profiles_dirty.is_set():
            jobs.voice_profiles_dirty.clear()
            with contextlib.suppress(ImportError, OSError, RuntimeError, ValueError):
                if not prepare_voice_profiles(jobs.store, jobs.paths, jobs.wake.is_set):
                    jobs.voice_profiles_dirty.set()
        jobs.store.recover()
        jobs.wake.wait(1)
        jobs.wake.clear()
