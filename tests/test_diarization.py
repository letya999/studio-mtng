from local_whisper_studio.diarization import (
    SpeakerTimeline,
    assign_speaker_turns,
    rename_speakers,
    speech_supported_turns,
    split_speaker_segment,
)
from local_whisper_studio.models import Segment, Word


def _seg(start: float, end: float, speaker: str) -> Segment:
    return Segment(start=start, end=end, text="x", speaker=speaker)


def test_rename_speakers_assigns_by_airtime_desc() -> None:
    segments = [
        _seg(0, 10, "SPEAKER_01"),  # 10s
        _seg(10, 40, "SPEAKER_00"),  # 30s -> most airtime
        _seg(40, 45, "SPEAKER_01"),  # +5s -> 15s total
    ]
    rename_speakers(segments, ["Босс", "Коллега"])
    assert segments[0].speaker == "Коллега"
    assert segments[1].speaker == "Босс"
    assert segments[2].speaker == "Коллега"


def test_rename_speakers_keeps_rest_unnamed() -> None:
    segments = [_seg(0, 5, "SPEAKER_00"), _seg(5, 9, "SPEAKER_02")]
    rename_speakers(segments, ["Один"])
    assert segments[0].speaker == "Один"
    assert segments[1].speaker == "SPEAKER_02"


def test_rename_speakers_no_names_noop() -> None:
    segments = [_seg(0, 5, "SPEAKER_00")]
    assert rename_speakers(segments, []) is segments
    assert segments[0].speaker == "SPEAKER_00"


def test_fixed_voice_count_ignores_noise_and_does_not_invent_missing_speakers():
    text = [Segment(0, 5, "First"), Segment(5, 9, "Second"), Segment(9, 12, "Third"),
            Segment(12, 15, ""), Segment(15, 16, "Short reply")]
    turns = [
        (0, 5, "first"), (5, 9, "second"), (9, 12, "third"), (12, 15, "room noise"),
        (15, 15.2, "click"), (15.3, 15.5, "click"),
    ]
    chosen = speech_supported_turns(text, turns, 2)
    assert chosen == [(0, 5, "SPEAKER_00"), (5, 9, "SPEAKER_01"), (9, 12, "UNKNOWN")]
    assert [line.speaker for line in assign_speaker_turns(text, chosen)] == [
        "SPEAKER_00", "SPEAKER_01", "UNKNOWN", "UNKNOWN", "UNKNOWN",
    ]
    assert len(speech_supported_turns(text[:1], turns, 2)) == 1
    assert len(speech_supported_turns(text, turns, -1)) == 3


def test_token_timestamps_split_clear_changes_without_assigning_overlapping_speech():
    text = Segment(0, 4, "Да, готово. Спасибо всем!", words=[
        Word(0.1, 0.1, "Да"), Word(0.2, 0.2, ","), Word(0.5, 0.5, " готово."),
        Word(2.1, 2.1, " Спасибо"), Word(2.4, 2.4, " всем!"),
    ])
    turns = [(0, 1.65, "A"), (1.65, 4, "B")]
    assign_speaker_turns([text], turns)
    assert text.speaker == "UNKNOWN"
    pieces = split_speaker_segment(text, SpeakerTimeline(turns))
    assert [(p.text, p.start, p.end, p.speaker) for p in pieces] == [
        ("Да, готово.", 0, 2.1, "A"), ("Спасибо всем!", 2.1, 4, "B"),
    ]
    assert [token for p in pieces for token in p.words] == text.words
    assert SpeakerTimeline([(0, 4, "A"), (1, 3, "B")]).speaker(1.1, 2.9) == "UNKNOWN"
    text.text = "Вручную изменённый текст"
    assert split_speaker_segment(text, SpeakerTimeline(turns)) == [text]
