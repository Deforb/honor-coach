"""Video timecode parsing utilities."""

from __future__ import annotations

import re


def parse_timecode(value: str | int | float) -> float:
    """Parse seconds, MM:SS, or HH:MM:SS into non-negative seconds."""
    if isinstance(value, bool):
        raise ValueError("时间点必须是秒数或时间码")
    if isinstance(value, (int, float)):
        seconds = float(value)
        if seconds < 0:
            raise ValueError("时间点不能为负数")
        return seconds

    text = value.strip()
    if not text:
        raise ValueError("时间点不能为空")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)

    parts = text.split(":")
    if len(parts) not in (2, 3) or any(not re.fullmatch(r"\d+(?:\.\d+)?", part) for part in parts):
        raise ValueError("时间点格式应为秒数、MM:SS 或 HH:MM:SS")

    numbers = [float(part) for part in parts]
    if len(numbers) == 2:
        minutes, seconds = numbers
        if seconds >= 60:
            raise ValueError("MM:SS 中的秒数必须小于 60")
        return minutes * 60 + seconds

    hours, minutes, seconds = numbers
    if minutes >= 60 or seconds >= 60:
        raise ValueError("HH:MM:SS 中的分钟和秒数必须小于 60")
    return hours * 3600 + minutes * 60 + seconds
