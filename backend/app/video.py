"""Video metadata, frame extraction, and normalized game UI crops."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from threading import Lock

import av
from PIL import Image

SUPPORTED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".flv"}
_PREVIEW_LOCK = Lock()
BROWSER_VIDEO_CODECS = {
    ".mp4": {"h264"},
    ".mov": {"h264"},
    ".webm": {"vp8", "vp9", "av1"},
}


@dataclass(frozen=True)
class VideoMetadata:
    """Basic metadata needed by the analysis pipeline."""

    duration_seconds: float
    width: int
    height: int
    fps: float


@dataclass(frozen=True)
class ExtractedFrame:
    """One full frame and its optional normalized region crops."""

    timestamp_seconds: float
    filename: str
    crops: dict[str, str]


REGION_BOXES = {
    "minimap": (0.0, 0.0, 0.24, 0.36),
    "skill_panel": (0.70, 0.66, 1.0, 1.0),
    "scoreboard": (0.32, 0.0, 0.68, 0.16),
    "status_bar": (0.22, 0.76, 0.78, 1.0),
}


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Return the SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def read_metadata(path: Path) -> VideoMetadata:
    """Read video metadata through PyAV."""
    with av.open(path) as container:
        stream = container.streams.video[0]
        duration = float(container.duration or 0) / av.time_base
        fps = float(stream.average_rate or 0)
        width = int(stream.width or 0)
        height = int(stream.height or 0)
    return VideoMetadata(duration, width, height, fps)


def _crop_image(image: Image.Image, box: tuple[float, float, float, float]) -> Image.Image:
    """Crop an image using normalized coordinates."""
    width, height = image.size
    left, top, right, bottom = box
    return image.crop(
        (
            int(width * left),
            int(height * top),
            int(width * right),
            int(height * bottom),
        )
    )


def extract_frames(
    video_path: Path,
    output_dir: Path,
    target_seconds: float,
    mode: str,
) -> list[ExtractedFrame]:
    """Extract target and pre-target frames without reading future video content."""
    output_dir.mkdir(parents=True, exist_ok=True)
    offsets = [0.0, -1.0, -3.0, -8.0, -15.0, -30.0, -60.0]
    if mode == "fast":
        offsets = [0.0, -3.0, -15.0]
    requested = sorted({max(0.0, target_seconds + offset) for offset in offsets})
    frames: list[ExtractedFrame] = []
    next_index = 0

    with av.open(video_path) as container:
        stream = container.streams.video[0]
        for frame in container.decode(stream):
            frame_time = float(frame.time or 0)
            if next_index >= len(requested):
                break
            if frame_time + 0.02 < requested[next_index]:
                continue

            image = frame.to_image().convert("RGB")
            requested_time = requested[next_index]
            stem = f"frame_{int(round(requested_time * 1000)):010d}"
            full_path = output_dir / f"{stem}.jpg"
            image.save(full_path, quality=90)
            crops: dict[str, str] = {}
            for name, box in REGION_BOXES.items():
                crop_path = output_dir / f"{stem}_{name}.jpg"
                _crop_image(image, box).save(crop_path, quality=90)
                crops[name] = crop_path.name
            frames.append(ExtractedFrame(requested_time, full_path.name, crops))
            next_index += 1

    if not frames:
        raise ValueError("未能从视频中提取画面，请检查视频文件是否可解码")
    return frames


def ensure_mp4_preview(source: Path, destination: Path) -> Path:
    """Create and cache an H.264 MP4 preview for browser-incompatible video."""
    if destination.exists() and destination.stat().st_size > 0:
        return destination

    with _PREVIEW_LOCK:
        if destination.exists() and destination.stat().st_size > 0:
            return destination
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = destination.with_suffix(".preview.mp4")
        temporary_path.unlink(missing_ok=True)
        try:
            with av.open(source) as input_container, av.open(
                temporary_path,
                mode="w",
                format="mp4",
                options={"movflags": "+faststart"},
            ) as output_container:
                input_stream = input_container.streams.video[0]
                frame_rate = input_stream.average_rate or 30
                output_stream = output_container.add_stream("libx264", rate=frame_rate)
                output_stream.width = input_stream.width
                output_stream.height = input_stream.height
                output_stream.pix_fmt = "yuv420p"
                output_time_base = Fraction(frame_rate.denominator, frame_rate.numerator)

                # 统一输出为浏览器可播放的 H.264 视频帧。
                for frame_index, frame in enumerate(input_container.decode(input_stream)):
                    converted = frame.reformat(
                        width=output_stream.width,
                        height=output_stream.height,
                        format="yuv420p",
                    )
                    converted.pts = frame_index
                    converted.time_base = output_time_base
                    for packet in output_stream.encode(converted):
                        output_container.mux(packet)
                for packet in output_stream.encode():
                    output_container.mux(packet)
            temporary_path.replace(destination)
        finally:
            temporary_path.unlink(missing_ok=True)
    return destination


def needs_browser_preview(source: Path) -> bool:
    """Return whether a video needs conversion before native browser playback."""
    suffix = source.suffix.lower()
    if suffix in {".flv", ".mkv"}:
        return True
    allowed_codecs = BROWSER_VIDEO_CODECS.get(suffix)
    if allowed_codecs is None:
        return True
    with av.open(source) as container:
        stream = container.streams.video[0]
        codec_name = (stream.codec_context.name or "").lower()
    return codec_name not in allowed_codecs
