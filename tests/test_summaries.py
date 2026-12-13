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
    summaries.prompts.save("Planning", "List the decisions.", id="planning")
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



def test_moved_transcript_and_summary_remain_usable_for_regeneration(archive, tmp_path):
    summaries, transcript = archive
    saved = summaries.set(JOB, markdown="# Old summary")
    moved = tmp_path / "moved"
    moved.mkdir()
    moved_transcript = moved / "recording.md"
    moved_summary = moved / "meeting-summary.md"
    transcript.replace(moved_transcript)
    Path(saved["path"]).replace(moved_summary)
    summaries.store.patch(JOB, result=str(moved_transcript))
    row = summaries.store.record("meeting_summaries", JOB)
    row["path"] = str(moved_summary)
    summaries.store.put("meeting_summaries", row)

    task = summaries.prepare(JOB, agent_id="cli:codex")
    assert task["transcript"] == str(moved_transcript)
    ready = summaries.finish(JOB, task["token"], markdown="# New summary")
    assert ready["status"] == "ready"
    assert Path(ready["path"]) == moved_summary
    assert moved_summary.read_text(encoding="utf-8") == "# New summary\n"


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


def test_prompt_files_migrate_and_keep_distinct_revisions(archive):
    summaries, transcript = archive
    prompts = summaries.prompts
    summaries.store.put("summary_prompts", {"id": "legacy", "name": "Planning", "body": "Old"})
    item = next(item for item in prompts.list() if item["id"] == "legacy")
    path = Path(prompts.directory()) / item["filename"]
    assert path.read_text(encoding="utf-8") == "Old"
    path.write_text("| Plan |\n| --- |\n| Ship |", encoding="utf-8")
    with pytest.raises(ValueError, match="changed on disk"):
        prompts.save("Planning", "Stale", id=item["id"], version=1)
    history = prompts.history(item["id"])
    assert [(row["version"], row["body"]) for row in history] == [
        (2, "| Plan |\n| --- |\n| Ship |"), (1, "Old"),
    ]
    versions = path.parent / ".versions" / item["id"]
    assert (versions / "000001.md").read_text(encoding="utf-8") == "Old"
    assert (versions / "000002.md").read_text(encoding="utf-8") == history[0]["body"]
    summaries.defaults("prompt", item["id"])
    task = summaries.prepare(transcript_path=str(transcript), agent_id="cli:devin")
    assert "| Ship |" in task["prompt"]
    restored = prompts.save("Planning", history[1]["body"], id=item["id"], version=2)
    assert restored["version"] == 3
    assert prompts.get(item["id"])["version"] == 3
    path.unlink()
    assert prompts.get(item["id"])["body"] == "Old"
    assert path.read_text(encoding="utf-8") == "Old"
    assert [row["version"] for row in prompts.history(item["id"])] == [3, 2, 1]


def test_direct_prompt_file_import_and_summary_preview(archive):
    summaries, transcript = archive
    folder = Path(summaries.prompts.directory())
    (folder / "Launch plan.md").write_text("# Launch plan", encoding="utf-8")
    item = next(item for item in summaries.prompts.list() if item["filename"] == "Launch plan.md")
    assert summaries.prompts.get(item["id"])["name"] == "Launch plan"
    body = "# Next steps\n\n| Item |\n| --- |\n| Ship |"
    saved = summaries.set(JOB, markdown=body)
    assert summaries.markdown(JOB) == body + "\n"
    assert Path(saved["path"]).parent == transcript.parent


def test_folder_import_preserves_source_files_and_local_prompt_revisions(archive, tmp_path):
    summaries, transcript = archive
    source = tmp_path / "incoming"
    source.mkdir()
    markdown = source / "План.md"
    markdown.write_bytes("\ufeff# План\r\n\r\n- [ ] Отправить материалы".encode())
    original = markdown.read_bytes()
    (source / "Review.txt").write_text("Review action items.", encoding="utf-8")
    (source / "Broken.md").write_bytes(b"\xff")
    (source / "notes.json").write_text("{}", encoding="utf-8")
    (source / "nested").mkdir()
    (source / "nested" / "Ignored.md").write_text("Ignored", encoding="utf-8")

    prompts = summaries.prompts
    result = prompts.import_folder(str(source))
    assert len(set(result["imported"])) == 2
    assert (result["skipped"], result["failed"]) == (0, 1)
    imported = {prompts.get(id)["name"]: prompts.get(id) for id in result["imported"]}
    assert set(imported) == {"План", "Review"}
    plan = imported["План"]
    assert plan["body"] == "# План\n\n- [ ] Отправить материалы"
    assert prompts.history(plan["id"])[0]["body"] == plan["body"]
    saved = prompts.save("План", "# Локальные правки", plan["id"], plan["version"])
    assert prompts.import_folder(str(source)) == {"imported": [], "skipped": 2, "failed": 1}
    assert prompts.get(plan["id"])["body"] == saved["body"]
    task = summaries.prepare(
        transcript_path=str(transcript), prompt_id=plan["id"], agent_id="cli:devin",
    )
    assert task["prompt"].startswith(saved["body"])
    assert markdown.read_bytes() == original
