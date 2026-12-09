import time
from io import BytesIO
from pathlib import Path

import av
from fastapi.testclient import TestClient
from PIL import Image

from app.api import create_app
from app.config import Settings


def _create_flv(path: Path) -> None:
    """Create a small valid FLV fixture for the preview regression test."""
    container = av.open(path, mode="w", format="flv")
    stream = container.add_stream("flv1", rate=4)
    stream.width = 160
    stream.height = 90
    stream.pix_fmt = "yuv420p"
    for _ in range(4):
        frame = av.VideoFrame.from_image(Image.new("RGB", (160, 90), "navy"))
        for packet in stream.encode(frame):
            container.mux(packet)
    for packet in stream.encode():
        container.mux(packet)
    container.close()


def _create_mpeg4(path: Path) -> None:
    """Create a valid MP4 using a codec that needs browser preview conversion."""
    container = av.open(path, mode="w")
    stream = container.add_stream("mpeg4", rate=4)
    stream.width = 160
    stream.height = 90
    stream.pix_fmt = "yuv420p"
    for _ in range(4):
        frame = av.VideoFrame.from_image(Image.new("RGB", (160, 90), "navy"))
        for packet in stream.encode(frame):
            container.mux(packet)
    for packet in stream.encode():
        container.mux(packet)
    container.close()


def _settings(tmp_path: Path) -> Settings:
    """Build isolated test settings for video preview requests."""
    return Settings(
        provider="mock",
        openai_api_key="",
        openai_base_url="https://api.openai.com/v1",
        perception_model="",
        decision_model="",
        database_path=tmp_path / "data" / "db.sqlite3",
        upload_dir=tmp_path / "data" / "uploads",
        frame_dir=tmp_path / "data" / "frames",
        max_upload_bytes=10_000_000,
    )


def _wait_for_preview(client: TestClient, video_id: str) -> None:
    """Wait for the background preview job to become ready."""
    started = client.post(f"/api/videos/{video_id}/preview")
    assert started.status_code == 200, started.text
    state = started.json()
    for _ in range(30):
        if state["status"] in {"ready", "failed"}:
            break
        time.sleep(0.05)
        state = client.get(f"/api/videos/{video_id}/preview").json()
    assert state["status"] == "ready", state


def test_flv_preview_returns_browser_playable_mp4(tmp_path):
    """Ensure FLV uploads expose an MP4 preview to native browser video."""
    source = tmp_path / "sample.flv"
    _create_flv(source)
    with TestClient(create_app(_settings(tmp_path))) as client:
        with source.open("rb") as file:
            upload = client.post(
                "/api/videos",
                files={"file": ("sample.flv", file, "video/x-flv")},
            )
        assert upload.status_code == 200, upload.text
        video_id = upload.json()["id"]
        _wait_for_preview(client, video_id)
        preview = client.get(f"/api/videos/{video_id}/file")

    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("video/mp4")


def test_incompatible_mp4_preview_is_transcoded_to_h264(tmp_path):
    """Ensure MP4 files with unsupported codecs get a browser-safe preview."""
    source = tmp_path / "sample.mp4"
    _create_mpeg4(source)

    with TestClient(create_app(_settings(tmp_path))) as client:
        with source.open("rb") as file:
            upload = client.post(
                "/api/videos",
                files={"file": ("sample.mp4", file, "video/mp4")},
            )
        assert upload.status_code == 200, upload.text
        video_id = upload.json()["id"]
        _wait_for_preview(client, video_id)
        preview = client.get(f"/api/videos/{video_id}/file")

    assert preview.status_code == 200
    with av.open(BytesIO(preview.content), format="mp4") as container:
        assert container.streams.video[0].codec_context.name == "h264"
