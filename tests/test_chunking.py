from local_whisper_studio.chunking import normalize_text, split_into_semantic_chunks
from local_whisper_studio.models import Segment


def test_normalize_text():
    assert normalize_text("  Привет   мир \n test ") == "Привет мир test"


def test_split_by_gap():
    segments = [
        Segment(0, 1, "Первый кусок."),
        Segment(2, 3, "Второй кусок."),
        Segment(10, 11, "Третий кусок."),
    ]
    chunks = split_into_semantic_chunks(segments, max_gap_seconds=4)
    assert len(chunks) == 2
    assert chunks[0].text == "Первый кусок. Второй кусок."
    assert chunks[1].text == "Третий кусок."


def test_split_by_chars():
    segments = [Segment(0, 1, "а" * 10), Segment(1, 2, "б" * 10), Segment(2, 3, "в" * 10)]
    chunks = split_into_semantic_chunks(segments, max_chars=15, prefer_sentence_boundary=False)
    assert len(chunks) == 3
