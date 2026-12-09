"""Standalone command-line interface for HonorCoach."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .analysis import AnalysisPipeline, build_cache_key
from .config import Settings
from .database import Database
from .models import AnalysisMode, AnalysisResult
from .providers import build_provider
from .report import render_markdown
from .timecode import parse_timecode
from .video import SUPPORTED_EXTENSIONS, read_metadata, sha256_file


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser."""
    parser = argparse.ArgumentParser(prog="honorcoach", description="王者荣耀 AI 决策分析 CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)
    analyze = subparsers.add_parser("analyze", help="分析一个视频时间点")
    analyze.add_argument("--video", required=True, type=Path)
    analyze.add_argument("--time", required=True, dest="target_time")
    analyze.add_argument("--hero", default="")
    analyze.add_argument("--lane", default="")
    analyze.add_argument(
        "--mode",
        choices=[mode.value for mode in AnalysisMode],
        default="standard",
    )
    analyze.add_argument("--report", type=Path)
    return parser


def _ensure_video(database: Database, settings: Settings, source: Path) -> str:
    """Hash and register a local video for CLI analysis."""
    if not source.exists():
        raise ValueError(f"视频不存在：{source}")
    if source.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError("仅支持 MP4、MOV、MKV、WebM 视频")
    digest = sha256_file(source)
    existing = database.find_video_by_sha(digest)
    if existing is not None:
        return existing["id"]
    destination = settings.upload_dir / f"{digest}{source.suffix.lower()}"
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        destination.write_bytes(source.read_bytes())
    metadata = read_metadata(destination)
    return database.insert_video(
        source.name,
        str(destination),
        digest,
        metadata.duration_seconds,
        metadata.width,
        metadata.height,
        metadata.fps,
    )


def run_analyze(args: argparse.Namespace) -> int:
    """Execute the analyze command."""
    settings = Settings.from_environment()
    settings.ensure_directories()
    database = Database(settings.database_path)
    video_id = _ensure_video(database, settings, args.video)
    video = database.get_video(video_id)
    if video is None:
        raise ValueError("视频注册失败")
    target_seconds = parse_timecode(args.target_time)
    if target_seconds > video["duration_seconds"]:
        raise ValueError("时间点超过视频长度")
    mode = AnalysisMode(args.mode)
    provider = build_provider(settings)
    cache_key = build_cache_key(
        video["sha256"],
        target_seconds,
        args.hero,
        args.lane,
        mode,
        provider.namespace,
    )
    cached = database.find_completed_cache(cache_key)
    if cached is not None and cached["result_json"]:
        result = AnalysisResult.model_validate_json(cached["result_json"])
        output = render_markdown(result)
        analysis_id = cached["id"]
    else:
        analysis_id = database.create_analysis(
            video_id,
            target_seconds,
            args.hero,
            args.lane,
            mode,
            cache_key,
        )
        AnalysisPipeline(settings, database).run(
            analysis_id,
            video_id,
            target_seconds,
            args.hero,
            args.lane,
            mode,
        )
        row = database.get_analysis(analysis_id)
        if row is None or not row["result_json"]:
            raise ValueError(row["error"] if row else "分析失败")
        result = AnalysisResult.model_validate_json(row["result_json"])
        output = render_markdown(result)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(output, encoding="utf-8")
        print(f"报告已写入：{args.report}")
    else:
        print(output)
    print(f"分析记录：{analysis_id}", file=sys.stderr)
    return 0


def main() -> int:
    """Parse arguments and run the requested CLI command."""
    args = _build_parser().parse_args()
    if args.command == "analyze":
        try:
            return run_analyze(args)
        except Exception as error:
            print(f"分析失败：{error}", file=sys.stderr)
            return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
