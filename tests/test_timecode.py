import pytest

from app.timecode import parse_timecode


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("516", 516),
        ("08:36", 516),
        ("00:08:36", 516),
        (12.5, 12.5),
    ],
)
def test_parse_timecode(value, expected):
    assert parse_timecode(value) == expected


@pytest.mark.parametrize("value", ["", "-1", "01:60", "1:2:3:4", "abc"])
def test_parse_timecode_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        parse_timecode(value)
