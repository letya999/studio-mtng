import json
import time
from contextlib import contextmanager
from threading import Thread

import pytest

from local_whisper_studio.desktop import processing_server, remote
from local_whisper_studio.desktop.processing_auth import Account, LoginBusy, create_account
from local_whisper_studio.desktop.processing_server import ProcessingServer
from local_whisper_studio.desktop.service import Studio
from local_whisper_studio.desktop.store import Store
from local_whisper_studio.models import Segment, Transcript
from local_whisper_studio.settings import DEFAULT_MODEL

KEY = "test-key" * 5


@contextmanager
def running(root):
    with ProcessingServer(0, root, KEY) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield remote.Remote(f"http://127.0.0.1:{server.server_port}", KEY)
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("url", [
    "http://example.org", "https://user:password@example.org", "https://example.org/api",
    "http://127.0.0.1@evil.example", "https://example.org?token=x", "file:///data",
])
def test_server_address_rejects_plaintext_and_credentials(url):
    with pytest.raises(ValueError):
        remote.Remote(url, KEY)


def test_upload_resumes_after_restart_and_rejects_corruption(tmp_path, monkeypatch):
    path = tmp_path / "meeting.webm"
    path.write_bytes(b"first-second")
    key = remote.digest(path)
    root = tmp_path / "storage"
    route = f"/files/video/{key}"
    with running(root) as client:
        with pytest.raises(ValueError, match="key"):
            remote.Remote(client.url, "z" * 32).request("/health")
        assert client.request(route + "/0/12", b"first") == {"offset": 5}
        with pytest.raises(ValueError):
            client.request(route + "/0/12", b"overlap")
    with running(root) as client:
        monkeypatch.setattr(remote, "CHUNK", 3)
        progress = []
        assert client.upload(path, "video", progress.append) == key
        assert progress[0] == 5 / 12
        assert (root / (key + ".video")).read_bytes() == path.read_bytes()
        assert client.request(route) == {"sha256": key}
        with pytest.raises(ValueError):
            client.request(f"/files/audio/{key}/0/5", b"other")
        assert not (root / (key + ".flac")).exists()
        (root / (key + ".video")).write_bytes(b"damaged")
        with pytest.raises(ValueError):
            client.request(route)


def test_inference_result_is_reused_after_disconnect(tmp_path, monkeypatch):
    calls = []
    path = tmp_path / "audio"
    path.write_bytes(b"controlled input")

    def infer(audio, *, model_name, quantization, progress):
        calls.append(model_name)
        return Transcript(str(audio), "ru", 4, model_name, [Segment(0, 4, "Привет")])

    monkeypatch.setattr(processing_server, "transcribe_audio", infer)
    monkeypatch.setattr(processing_server.subprocess, "run", lambda *a, **kw: None)
    monkeypatch.setattr(processing_server, "apply_diarization",
                        lambda *a, **kw: kw["on_turns"]([(0, 4, "0")]))
    root = tmp_path / "storage"
    with running(root) as client:
        key = client.upload(path, "audio", lambda *_: None)
        payload = {"audio": key, "model": DEFAULT_MODEL, "speakers": 0}
        assert "progress" in client.request("/process", payload)
    with running(root) as client:
        raw = client.request("/process", payload)
        assert raw["segments"][0]["text"] == "Привет"
        assert raw["source_path"] == key + ".flac"
        result = client.compute(key, DEFAULT_MODEL, 2, lambda *_: None)
        assert result["turns"] == [[0, 4, "0"]]
        with pytest.raises(ValueError):
            client.request("/process", {**payload, "model": "../model"})
        assert calls == [DEFAULT_MODEL]


def test_offline_queue_pins_destination_and_allows_local_fallback(tmp_path, monkeypatch):
    secrets = {}
    monkeypatch.setattr(remote, "save_secret", secrets.__setitem__)
    monkeypatch.setattr(remote, "secret", secrets.__getitem__)
    studio = Studio(tmp_path / "data", lambda *_: None)
    store = studio.store
    with running(tmp_path / "storage") as server:
        studio.dispatch("configureProcessing", {"url": server.url, "token": KEY})
    assert KEY not in json.dumps(store.settings())
    for letter in ("a", "b"):
        store.add_job(id=letter * 32, source="test.webm", title="Test", origin="file",
                      started="2026-12-24T10:00:00Z", ended=None)
    studio.jobs.queue("a" * 32)
    studio.dispatch("configureProcessing", {})
    studio.jobs.queue("b" * 32)
    job = store.claim()
    assert job["remote"]["url"] == server.url
    store.wait_for_server(job["id"])
    store = Store(store.path)
    assert store.claim()["id"] == "b" * 32
    store.patch("b" * 32, state="ready")
    assert store.claim() is None
    studio.dispatch("processHere", {"id": job["id"]})
    assert store.claim()["remote"] == {}
    with pytest.raises(ValueError):
        store.process_here(job["id"])


def test_retention_requires_matching_copies_and_explicit_native_policy(tmp_path, monkeypatch):
    monkeypatch.setattr(remote, "secret", lambda _: KEY)
    studio = Studio(tmp_path / "data", lambda *_: None)
    id = "a" * 32
    source = studio.paths.recordings_dir / id / "meeting.webm"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"synthetic")
    text = tmp_path / "result.txt"
    text.write_text("test")
    with running(tmp_path / "storage") as client:
        key = client.upload(source, "video", lambda _: None)
        policy = {"url": client.url, "video": True, "days": 1}
        studio.store.save_settings({"processing": policy})
        receipt = {**policy, "original": key, "verified": time.time()}
        studio.store.add_job(id=id, source=str(source), title="Test", origin="native",
                             started="2026-12-24T10:00:00Z", ended=None, state="ready",
                             result=str(text), remote=receipt)
        assert studio.exports.verified_videos() == []
        receipt["verified"] -= 86401
        studio.store.patch(id, remote=receipt)
        assert studio.exports.verified_videos() == [str(source)]
        studio.store.save_settings({"processing": {}})
        assert studio.exports.verified_videos() == []
        studio.store.save_settings({"processing": policy})
        source.write_bytes(b"changed")
        assert studio.exports.verified_videos() == []
        assert source.read_bytes() == b"changed"


def test_expired_lease_requeues_and_fences_the_previous_worker(tmp_path):
    a = Store(tmp_path / "jobs.sqlite3")
    b = Store(a.path)
    id = "f" * 32
    a.add_job(id=id, title="test", source="meeting.wav", origin="file", started="2026-01-01",
              ended=None, state="queued")
    a.claim()
    assert b.has_foreign_work()
    b.recover()
    assert b.claim() is None
    a.patch(id, lease_until=1)
    a.renew_lease()
    assert b.has_foreign_work()
    a.patch(id, lease_until=1)
    b.recover()
    assert b.claim()["id"] == id
    assert not a.patch(id, expected="running", state="failed")
    assert b.patch(id, expected="running", state="ready")


def test_server_summary_uses_only_configured_upstream(tmp_path, monkeypatch):
    monkeypatch.setattr(processing_server, "secret", lambda _: "upstream-only")
    received = []

    def post(self, path, data, timeout):
        received.append((self.url, self.token, path, data))
        return {"choices": [{"message": {"content": "Test"}}]}

    monkeypatch.setattr(remote.Remote, "request", post)
    data = {"model": "test", "messages": [
        {"role": "system", "content": "Summarize"}, {"role": "user", "content": "Hello"},
    ]}
    with ProcessingServer(0, tmp_path, KEY, "https://ai.example.org") as server:
        server.summary(json.dumps({**data, "url": "https://untrusted.example"}))
    assert received == [("https://ai.example.org", "upstream-only", "/v1/chat/completions", data)]


def test_password_login_is_scoped_to_account_and_renews_on_restart(tmp_path, monkeypatch):
    passwords = {}
    monkeypatch.setattr(remote, "save_secret", passwords.__setitem__)
    monkeypatch.setattr(remote, "secret", lambda name: passwords.get(name, ""))
    password = "a synthetic Пароль 42"
    record = create_account("studio", password)
    assert password not in record
    account = Account(record)
    studio = Studio(tmp_path / "profile", lambda *_: None)
    with ProcessingServer(0, tmp_path / "storage", account=account) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            settings = {"url": url, "username": "studio"}
            with pytest.raises(remote.Unauthorized):
                remote.Remote(url, KEY).request("/health")
            for invalid in ({"username": "guest"}, {"password": "incorrect password"}):
                with pytest.raises(remote.Unauthorized):
                    studio.dispatch("configureProcessing", {
                        **settings, "password": password, **invalid,
                    })
            assert not passwords and not studio.store.settings().get("processing")
            studio.dispatch("configureProcessing", {**settings, "password": password})
            assert list(passwords.values()) == [password]
            studio.dispatch("configureProcessing", settings)
            target = studio.store.settings()["processing"]
            assert target["username"] == "studio"
            client = remote.Remote.for_target(target)
            assert client.request("/health") == {"protocol": 1}
            old = client.token
            server.account = Account(record)
            assert client.request("/health") == {"protocol": 1}
            assert old != client.token
            with pytest.raises(remote.Unauthorized):
                remote.Remote(url, old).request("/health")
            studio.store.add_job(id="b" * 32, source="test.wav", title="Test", origin="file",
                                 started="2026-12-24T10:00:00Z", ended=None)
            studio.jobs.queue("b" * 32)
            job = studio.store.claim()
            assert job["remote"] == target
            assert password not in json.dumps(job, ensure_ascii=False)
            assert client.token not in json.dumps(studio.store.settings())
            with pytest.raises(ValueError):
                remote.Remote.for_target({**target, "username": "other"})
            with pytest.raises(ValueError):
                remote.Remote.for_target({**target, "url": "http://127.0.0.1:7777"})
        finally:
            server.shutdown()
            thread.join()


def test_expired_login_and_failed_attempt_limit(monkeypatch):
    from types import SimpleNamespace

    import local_whisper_studio.desktop.processing_auth as auth

    monkeypatch.setattr(auth, "_derive", lambda password, salt: password.encode().ljust(32))
    now = [42]
    monkeypatch.setattr(auth, "time", SimpleNamespace(monotonic=lambda: now[0]))
    creds = {"username": "user", "password": "only for testing"}
    account = Account(create_account(**creds))
    token = account.login(creds)
    assert account.valid(token)
    now[0] += 3601
    assert not account.valid(token)
    for _ in range(6):
        assert not account.login({**creds, "password": "wrong test password"})
    with pytest.raises(LoginBusy):
        account.login(creds)
    now[0] += 61
    assert account.login(creds)
