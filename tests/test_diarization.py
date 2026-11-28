from local_whisper_studio.diarization import rename_speakers
from local_whisper_studio.models import Segment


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
