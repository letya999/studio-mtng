from pathlib import Path

import pytest

from local_whisper_studio.desktop.store import Store
from local_whisper_studio.desktop.summaries import Summaries

JOB = "a" * 32


@pytest.fixture
def archive(tmp_path):
    store = Store(tmp_path / "data.db")
    outputs = tmp_path / "outputs"
    folder = outputs / JOB
    folder.mkdir(parents=True)
    transcript = folder / "recording.md"
    transcript.write_text("# Transcript\n", encoding="utf-8")
    store.add_job(
        id=JOB, source=str(tmp_path / "recording.wav"), title="Recording",
        started="2026-11-28T15:00:00+00:00", ended=None, origin="file",
        state="ready", stem="recording", result=str(transcript),
    )
    return Summaries(store, outputs), transcript


def test_generation_with_prompt_file_and_failed_retry_keeps_the_previous_summary(archive):
    summaries, transcript = archive
    summaries.save_prompt("Planning", "List the decisions.", id="planning")
    summaries.defaults("prompt", "planning")
    output = transcript.with_name("planning-notes.md")
    task = summaries.prepare(
        transcript_path=str(transcript), summary_path=str(output),
        agent_id="cli:codex", comment="Focus on deadlines.",
    )
    assert task["prompt"] == "List the decisions.\n\nAdditional instructions:\nFocus on deadlines."
    assert summaries.get(JOB)["output_path"] == str(output)
    with pytest.raises(ValueError, match="already running"):
        summaries.prepare(JOB, agent_id="cli:codex")
    ready = summaries.finish(JOB, task["token"], markdown="# Decisions\n\nГотово")
    assert ready["path"] == str(output) and ready["available"]
    assert "token" not in ready and output.read_text(encoding="utf-8").endswith("Готово\n")
    retry = summaries.prepare(JOB, agent_id="cli:codex", prompt="Write in English.")
    assert retry["prompt"] == "Write in English."
    failed = summaries.finish(JOB, retry["token"], error="Unavailable")
    assert failed["status"] == "failed" and failed["available"]
    summaries.store.remove_transcript(summaries.store.job(JOB), keep_recording=False)
    assert summaries.get(JOB)["path"] == str(output)
    assert output.is_file()


def test_summary_paths_cannot_overwrite_transcript_or_unrelated_files(archive, tmp_path):
    summaries, transcript = archive
    outside = tmp_path / "other.md"
    outside.write_text("Other document", encoding="utf-8")
    for invalid in (str(outside), str(transcript), str(transcript.with_name("AUX.md:stream"))):
        with pytest.raises(ValueError, match="separate Markdown"):
            summaries.set(JOB, invalid, "# Summary")
    with pytest.raises(ValueError, match="completed Markdown"):
        summaries.prepare(JOB, transcript_path=str(outside), agent_id="cli:codex")
    task = summaries.prepare(JOB, agent_id="cli:codex")
    target = Path(task["summary"]["output_path"])
    target.write_text("# Existing file", encoding="utf-8")
    assert summaries.finish(JOB, task["token"], markdown="# New file")["status"] == "failed"
    assert target.read_text(encoding="utf-8") == "# Existing file"
    saved = summaries.set(JOB, str(target))
    assert saved["status"] == "ready" and Path(saved["path"]) == target


def test_api_key_ciphertext_is_private_and_bound_to_the_configured_endpoint(archive):
    summaries, _ = archive
    url = "https://one.example/v1/chat/completions"
    other = "https://two.example/v1/chat/completions"
    agent = {"id": "api", "kind": "api", "base_url": url}
    summaries.save_agent(dict(agent), "encrypted-example")
    assert summaries.agent_secret("api", url) == "encrypted-example"
    assert summaries.settings()["agents"] == [{**agent, "has_key": True}]
    with pytest.raises(ValueError, match="requires replacing"):
        summaries.save_agent({**agent, "base_url": other})
    with pytest.raises(ValueError, match="address changed"):
        summaries.agent_secret("api", other)
    summaries.save_agent({**agent, "base_url": other}, "encrypted-replacement")
    assert summaries.agent_secret("api", other) == "encrypted-replacement"
