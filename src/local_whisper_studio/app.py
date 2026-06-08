from __future__ import annotations

import os
import zipfile
from pathlib import Path

import streamlit as st

from .audio import extract_audio_16k_mono
from .chunking import split_into_semantic_chunks
from .diarization import apply_diarization
from .settings import (
    DEFAULT_COMPUTE_TYPE,
    DEFAULT_DEVICE,
    DEFAULT_LANGUAGE,
    DEFAULT_MODEL,
    MODELS_DIR,
    PATHS,
    SUPPORTED_EXTENSIONS,
)
from .storage import (
    create_job_dir,
    render_markdown,
    render_txt,
    save_upload,
    transcript_to_dict,
    write_outputs,
)
from .timecode import format_range
from .transcriber import transcribe_with_faster_whisper

MODEL_OPTIONS = ["tiny", "base", "small", "medium", "large-v3", "large-v3-turbo"]
COMPUTE_OPTIONS = ["int8", "float16", "float32", "int8_float16"]
DEVICE_OPTIONS = ["auto", "cpu", "cuda"]


def make_zip(paths: dict[str, Path], zip_path: Path) -> Path:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for label, path in paths.items():
            zf.write(path, arcname=path.name)
    return zip_path


def main() -> None:
    PATHS.ensure()
    st.set_page_config(page_title="Local Whisper Studio", layout="wide")
    st.title("Local Whisper Studio")
    st.caption(
        "Локальная транскрибация аудио/видео. Русский язык по умолчанию. Docker не обязателен."
    )

    with st.sidebar:
        st.header("Настройки")
        default_index = MODEL_OPTIONS.index(DEFAULT_MODEL) if DEFAULT_MODEL in MODEL_OPTIONS else 3
        model_name = st.selectbox("Whisper model", MODEL_OPTIONS, index=default_index)
        language = st.text_input(
            "Language", value=DEFAULT_LANGUAGE, help="Для русского оставь `ru`."
        )
        device = st.selectbox(
            "Device",
            DEVICE_OPTIONS,
            index=DEVICE_OPTIONS.index(DEFAULT_DEVICE) if DEFAULT_DEVICE in DEVICE_OPTIONS else 0,
        )
        compute_type = st.selectbox(
            "Compute type",
            COMPUTE_OPTIONS,
            index=COMPUTE_OPTIONS.index(DEFAULT_COMPUTE_TYPE)
            if DEFAULT_COMPUTE_TYPE in COMPUTE_OPTIONS
            else 0,
        )
        beam_size = st.slider("Beam size", min_value=1, max_value=10, value=5)
        vad_filter = st.checkbox("VAD filter", value=True)
        word_timestamps = st.checkbox("Word timestamps", value=True)
        use_diarization = st.checkbox("Определять разных спикеров", value=False)
        hf_token = ""
        if use_diarization:
            hf_token = st.text_input(
                "Hugging Face token",
                value=os.getenv("HF_TOKEN", ""),
                type="password",
                help="Нужен для pyannote. Без него транскрибация работает, но без speaker labels.",
            )
        st.divider()
        st.write("Папки")
        st.code(
            f"models: {MODELS_DIR}\nrecordings: {PATHS.recordings_dir}\noutputs: {PATHS.outputs_dir}"
        )

    uploaded = st.file_uploader(
        "Загрузи аудио или видео",
        type=[ext.lstrip(".") for ext in sorted(SUPPORTED_EXTENSIONS)],
        accept_multiple_files=False,
    )

    if uploaded is None:
        st.info("Загрузи mp3/mp4/wav/m4a/webm и нажми Transcribe.")
        return

    col1, col2 = st.columns([2, 1])
    with col1:
        st.write(f"Файл: `{uploaded.name}`")
    with col2:
        start = st.button("Transcribe", type="primary", use_container_width=True)

    if not start:
        return

    progress_bar = st.progress(0.0)
    status = st.empty()

    def progress(value: float, message: str) -> None:
        progress_bar.progress(max(0.0, min(1.0, value)))
        status.write(message)

    try:
        job_dir = create_job_dir(uploaded.name)
        source_path = save_upload(uploaded, uploaded.name, job_dir)
        progress(0.02, "Saved upload")
        audio_path = extract_audio_16k_mono(source_path, job_dir / "audio_16k_mono.wav")
        progress(0.06, "Extracted 16k mono audio")

        transcript = transcribe_with_faster_whisper(
            audio_path,
            model_name=model_name,
            language=language,
            device=device,
            compute_type=compute_type,
            beam_size=beam_size,
            vad_filter=vad_filter,
            word_timestamps=word_timestamps,
            progress=progress,
        )
        transcript.source_path = str(source_path)

        if use_diarization:
            progress(0.96, "Running diarization")
            transcript.segments = apply_diarization(
                transcript.segments, audio_path, hf_token=hf_token
            )

        outputs = write_outputs(transcript)
        zip_path = make_zip(outputs, outputs["json"].parent / "exports.zip")
        progress(1.0, "Done")
    except Exception as exc:  # noqa: BLE001 - UI should show actionable error
        st.error(str(exc))
        return

    chunks = split_into_semantic_chunks(transcript.segments)
    payload = transcript_to_dict(transcript, chunks)

    st.success("Готово")
    st.write(f"Запись лежит тут: `{source_path.parent}`")
    st.write(f"Экспорты лежат тут: `{outputs['json'].parent}`")

    tab_chunks, tab_segments, tab_full, tab_export, tab_json = st.tabs(
        ["Смысловые чанки", "Сегменты", "Полный текст", "Экспорт", "JSON"]
    )

    with tab_chunks:
        for idx, chunk in enumerate(chunks, start=1):
            with st.expander(
                f"Chunk {idx} · {format_range(chunk.start, chunk.end)} · {', '.join(chunk.speakers)}",
                expanded=idx == 1,
            ):
                st.text_area("Текст", value=chunk.text, height=140, key=f"chunk-{idx}")

    with tab_segments:
        for idx, segment in enumerate(transcript.segments, start=1):
            st.markdown(
                f"**{idx}. {format_range(segment.start, segment.end)} · {segment.speaker}**\n\n{segment.text}"
            )

    with tab_full:
        st.text_area("TXT", value=render_txt(transcript), height=500)
        st.text_area("Markdown", value=render_markdown(transcript, chunks), height=500)

    with tab_export:
        col_a, col_b, col_c = st.columns(3)
        with col_a:
            st.download_button("Скачать Markdown", outputs["md"].read_bytes(), "transcript.md")
            st.download_button("Скачать TXT", outputs["txt"].read_bytes(), "transcript.txt")
        with col_b:
            st.download_button(
                "Скачать segments.csv", outputs["segments_csv"].read_bytes(), "segments.csv"
            )
            st.download_button(
                "Скачать chunks.csv", outputs["chunks_csv"].read_bytes(), "chunks.csv"
            )
        with col_c:
            st.download_button("Скачать JSON", outputs["json"].read_bytes(), "transcript.json")
            st.download_button("Скачать всё ZIP", zip_path.read_bytes(), "exports.zip")

    with tab_json:
        st.json(payload)


if __name__ == "__main__":
    main()
