from local_whisper_studio.timecode import format_range, format_timestamp


def test_format_timestamp_without_hours():
    assert format_timestamp(65.4321) == "01:05.432"


def test_format_timestamp_with_hours():
    assert format_timestamp(3661.2) == "01:01:01.200"


def test_format_range():
    assert format_range(0, 1.5) == "00:00.000 → 00:01.500"
