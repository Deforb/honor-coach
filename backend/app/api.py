"""FastAPI routes for video upload, analysis, history, and reports."""

from __future__ import annotations

import tempfile
from pathlib import Path
from threading import Lock
from typing import Annotated

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from .analysis import AnalysisPipeline, build_cache_key
from .config import Settings
from .database import Database
from .models import (
    AnalysisMode,
    AnalysisResponse,
    AnalysisResult,
    AnalysisStatus,
    AnalysisSummary,
    PreviewResponse,
    VideoResponse,
)
from .providers import build_provider
from .report import render_markdown
from .timecode import parse_timecode
from .video import (
    SUPPORTED_EXTENSIONS,
    ensure_mp4_preview,
    needs_browser_preview,
    read_metadata,
    sha256_file,
)


class AnalysisRequest(BaseModel):
    """Request body for starting an analysis."""

    video_id: str
    target_time: str = Field(min_length=1)
    player_hero: str = ""
    player_lane: str = ""
    mode: AnalysisMode = AnalysisMode.STANDARD
    force_refresh: bool = False


def _video_response(row) -> VideoResponse:
    """Convert a database row into the public video response."""
    return VideoResponse(
        id=row["id"],
        filename=row["filename"],
        sha256=row["sha256"],
        duration_seconds=row["duration_seconds"],
        width=row["width"],
        height=row["height"],
        fps=row["fps"],
        created_at=row["created_at"],
        stream_url=f"/api/videos/{row['id']}/file",
    )


def _analysis_response(row) -> AnalysisResponse:
    """Convert a database row into the public analysis response."""
    result = AnalysisResult.model_validate_json(row["result_json"]) if row["result_json"] else None
    return AnalysisResponse(
        id=row["id"],
        video_id=row["video_id"],
        target_seconds=row["target_seconds"],
        player_hero=row["player_hero"],
        player_lane=row["player_lane"],
        mode=row["mode"],
        status=row["status"],
        stage=row["stage"],
        error=row["error"],
        result=result,
        created_at=row["created_at"],
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the application with isolated runtime dependencies."""
    runtime_settings = settings or Settings.from_environment()
    runtime_settings.ensure_directories()
    database = Database(runtime_settings.database_path)
    pipeline = AnalysisPipeline(runtime_settings, database)
    app = FastAPI(title="HonorCoach API", version="0.1.0")
    app.state.settings = runtime_settings
    app.state.database = database
    app.state.pipeline = pipeline
    preview_jobs: set[str] = set()
    preview_errors: dict[str, str] = {}
    preview_lock = Lock()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        """Return service health and configured provider namespace."""
        return {"status": "ok", "provider": runtime_settings.provider}

    @app.post("/api/videos", response_model=VideoResponse)
    async def upload_video(file: Annotated[UploadFile, File()]) -> VideoResponse:
        """Validate, hash, store, and inspect an uploaded video."""
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise HTTPException(status_code=400, detail="仅支持 MP4、MOV、MKV、WebM 视频")

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                delete=False,
                suffix=suffix,
                dir=runtime_settings.upload_dir,
            ) as temp_file:
                temp_path = Path(temp_file.name)
                size = 0
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > runtime_settings.max_upload_bytes:
                        raise HTTPException(status_code=413, detail="视频文件超过大小限制")
                    temp_file.write(chunk)
            digest = sha256_file(temp_path)
            existing = database.find_video_by_sha(digest)
            if existing is not None and Path(existing["stored_path"]).exists():
                return _video_response(existing)
            metadata = read_metadata(temp_path)
            stored_path = runtime_settings.upload_dir / f"{digest}{suffix}"
            temp_path.replace(stored_path)
            temp_path = None
            video_id = database.insert_video(
                file.filename or stored_path.name,
                str(stored_path),
                digest,
                metadata.duration_seconds,
                metadata.width,
                metadata.height,
                metadata.fps,
            )
            row = database.get_video(video_id)
            if row is None:
                raise HTTPException(status_code=500, detail="视频保存后无法读取记录")
            return _video_response(row)
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(status_code=400, detail=f"视频无法读取：{error}") from error
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    @app.get("/api/videos/{video_id}", response_model=VideoResponse)
    def get_video(video_id: str) -> VideoResponse:
        """Return metadata for an uploaded video."""
        row = database.get_video(video_id)
        if row is None:
            raise HTTPException(status_code=404, detail="视频不存在")
        return _video_response(row)

    @app.get("/api/videos/{video_id}/file")
    def stream_video(video_id: str) -> FileResponse:
        """Serve the uploaded video to the browser video element."""
        row = database.get_video(video_id)
        if row is None or not Path(row["stored_path"]).exists():
            raise HTTPException(status_code=404, detail="视频文件不存在")
        source_path = Path(row["stored_path"])
        if needs_browser_preview(source_path):
            stream_path = runtime_settings.upload_dir / f"{video_id}_preview.mp4"
            if not stream_path.exists():
                raise HTTPException(status_code=409, detail="浏览器预览仍在生成中")
            media_type = "video/mp4"
            filename = f"{source_path.stem}.mp4"
        else:
            stream_path = source_path
            media_type = {
                ".mp4": "video/mp4",
                ".webm": "video/webm",
                ".mov": "video/quicktime",
                ".mkv": "video/x-matroska",
                ".flv": "video/x-flv",
            }.get(source_path.suffix.lower(), "application/octet-stream")
            filename = row["filename"]
        return FileResponse(
            stream_path,
            media_type=media_type,
            filename=filename,
            content_disposition_type="inline",
        )

    def _preview_path(video_id: str) -> Path:
        """Return the cached browser preview path for one video."""
        return runtime_settings.upload_dir / f"{video_id}_preview.mp4"

    def _preview_response(video_id: str, source_path: Path) -> PreviewResponse:
        """Build the current preview state without starting work."""
        if not needs_browser_preview(source_path):
            return PreviewResponse(status="ready", url=f"/api/videos/{video_id}/file")
        preview_path = _preview_path(video_id)
        if preview_path.exists() and preview_path.stat().st_size > 0:
            return PreviewResponse(status="ready", url=f"/api/videos/{video_id}/file")
        with preview_lock:
            error = preview_errors.get(video_id)
            status = "failed" if error else "processing"
        return PreviewResponse(status=status, error=error)

    def _generate_preview(video_id: str, source_path: Path) -> None:
        """Generate one cached browser preview in a background worker."""
        try:
            ensure_mp4_preview(source_path, _preview_path(video_id))
            with preview_lock:
                preview_errors.pop(video_id, None)
        except Exception as error:
            with preview_lock:
                preview_errors[video_id] = str(error)
        finally:
            with preview_lock:
                preview_jobs.discard(video_id)

    @app.post("/api/videos/{video_id}/preview", response_model=PreviewResponse)
    def start_preview(video_id: str, background_tasks: BackgroundTasks) -> PreviewResponse:
        """Start browser preview preparation without blocking the upload response."""
        row = database.get_video(video_id)
        if row is None or not Path(row["stored_path"]).exists():
            raise HTTPException(status_code=404, detail="视频文件不存在")
        source_path = Path(row["stored_path"])
        current = _preview_response(video_id, source_path)
        if current.status != "processing" or not needs_browser_preview(source_path):
            return current
        with preview_lock:
            preview_errors.pop(video_id, None)
            if video_id not in preview_jobs:
                preview_jobs.add(video_id)
                background_tasks.add_task(_generate_preview, video_id, source_path)
        return PreviewResponse(status="processing")

    @app.get("/api/videos/{video_id}/preview", response_model=PreviewResponse)
    def get_preview(video_id: str) -> PreviewResponse:
        """Return browser preview preparation state."""
        row = database.get_video(video_id)
        if row is None or not Path(row["stored_path"]).exists():
            raise HTTPException(status_code=404, detail="视频文件不存在")
        return _preview_response(video_id, Path(row["stored_path"]))

    @app.post("/api/analysis", response_model=AnalysisResponse)
    def start_analysis(
        request: AnalysisRequest, background_tasks: BackgroundTasks
    ) -> AnalysisResponse:
        """Create or reuse an analysis run and schedule real processing."""
        video = database.get_video(request.video_id)
        if video is None:
            raise HTTPException(status_code=404, detail="视频不存在")
        try:
            target_seconds = parse_timecode(request.target_time)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if target_seconds > video["duration_seconds"]:
            raise HTTPException(
                status_code=400,
                detail=f"时间点超过视频长度 {video['duration_seconds']:.2f} 秒",
            )
        try:
            provider = build_provider(runtime_settings)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        cache_key = build_cache_key(
            video["sha256"],
            target_seconds,
            request.player_hero.strip(),
            request.player_lane.strip(),
            request.mode,
            provider.namespace,
        )
        if not request.force_refresh:
            cached = database.find_completed_cache(cache_key)
            if cached is not None:
                return _analysis_response(cached)
        analysis_id = database.create_analysis(
            request.video_id,
            target_seconds,
            request.player_hero.strip(),
            request.player_lane.strip(),
            request.mode,
            cache_key,
        )
        background_tasks.add_task(
            pipeline.run,
            analysis_id,
            request.video_id,
            target_seconds,
            request.player_hero.strip(),
            request.player_lane.strip(),
            request.mode,
        )
        row = database.get_analysis(analysis_id)
        if row is None:
            raise HTTPException(status_code=500, detail="分析任务创建失败")
        return _analysis_response(row)

    @app.get("/api/analysis", response_model=list[AnalysisSummary])
    def list_analysis() -> list[AnalysisSummary]:
        """Return recent analysis history."""
        summaries: list[AnalysisSummary] = []
        for row in database.list_analysis():
            source = "真实模型"
            if row["result_json"]:
                result = AnalysisResult.model_validate_json(row["result_json"])
                source = "模拟数据" if result.provider_namespace == "mock" else "真实模型"
            summaries.append(
                AnalysisSummary(
                    id=row["id"],
                    video_id=row["video_id"],
                    filename=row["filename"],
                    target_seconds=row["target_seconds"],
                    player_hero=row["player_hero"],
                    player_lane=row["player_lane"],
                    mode=row["mode"],
                    status=row["status"],
                    stage=row["stage"],
                    source=source,
                    created_at=row["created_at"],
                )
            )
        return summaries

    @app.get("/api/analysis/{analysis_id}", response_model=AnalysisResponse)
    def get_analysis(analysis_id: str) -> AnalysisResponse:
        """Return one analysis lifecycle state and optional result."""
        row = database.get_analysis(analysis_id)
        if row is None:
            raise HTTPException(status_code=404, detail="分析记录不存在")
        return _analysis_response(row)

    @app.get("/api/analysis/{analysis_id}/frames/{frame_name}")
    def get_frame(analysis_id: str, frame_name: str) -> FileResponse:
        """Serve one extracted frame after validating its filename."""
        safe_name = Path(frame_name).name
        if safe_name != frame_name:
            raise HTTPException(status_code=400, detail="非法帧文件名")
        path = runtime_settings.frame_dir / analysis_id / safe_name
        if not path.exists():
            raise HTTPException(status_code=404, detail="证据帧不存在")
        return FileResponse(path, media_type="image/jpeg")

    @app.get("/api/analysis/{analysis_id}/report.md")
    def get_report(analysis_id: str) -> PlainTextResponse:
        """Export a completed analysis as Markdown."""
        row = database.get_analysis(analysis_id)
        if row is None:
            raise HTTPException(status_code=404, detail="分析记录不存在")
        if row["status"] != AnalysisStatus.COMPLETED.value or not row["result_json"]:
            raise HTTPException(status_code=409, detail="分析尚未完成，暂时无法导出报告")
        result = AnalysisResult.model_validate_json(row["result_json"])
        return PlainTextResponse(
            render_markdown(result),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="honorcoach-{analysis_id}.md"'},
        )

    return app
