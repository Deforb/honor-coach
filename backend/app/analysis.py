"""Two-stage video analysis pipeline with cache-aware structured outputs."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

from .config import Settings
from .database import Database
from .models import (
    AnalysisMode,
    AnalysisResult,
    AnalysisStatus,
    DecisionAnalysis,
    EvidenceFrame,
    GameState,
)
from .providers import build_provider
from .video import ExtractedFrame, extract_frames

DATA_STRUCTURE_VERSION = "1.0"


def _sha256_text(value: str) -> str:
    """Return a short stable digest for cache configuration."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def build_cache_key(
    video_sha256: str,
    target_seconds: float,
    player_hero: str,
    player_lane: str,
    mode: AnalysisMode,
    provider_namespace: str,
) -> str:
    """Build a cache key containing every input that changes the result."""
    root = Path(__file__).resolve().parents[1]
    perception_prompt = (root / "prompts" / "perception.md").read_text(encoding="utf-8")
    decision_prompt = (root / "prompts" / "decision.md").read_text(encoding="utf-8")
    payload = {
        "video_sha256": video_sha256,
        "target_seconds": round(target_seconds, 3),
        "frame_offsets": (
            [0, -1, -3, -8, -15, -30, -60]
            if mode == AnalysisMode.STANDARD
            else [0, -3, -15]
        ),
        "crop_config": "normalized-v1",
        "player_hero": player_hero,
        "player_lane": player_lane,
        "mode": mode.value,
        "provider_namespace": provider_namespace,
        "perception_prompt": _sha256_text(perception_prompt),
        "decision_prompt": _sha256_text(decision_prompt),
        "data_structure_version": DATA_STRUCTURE_VERSION,
    }
    return _sha256_text(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def _evidence_metadata(frames: list[ExtractedFrame]) -> list[EvidenceFrame]:
    """Convert extracted frames into model-facing evidence metadata."""
    return [
        EvidenceFrame(
            filename=frame.filename,
            timestamp_seconds=frame.timestamp_seconds,
            label="目标时间点前的全局画面",
        )
        for frame in frames
    ]


class AnalysisPipeline:
    """Coordinate extraction, perception, decision, validation, and storage."""

    def __init__(self, settings: Settings, database: Database) -> None:
        """Store runtime dependencies for one application process."""
        self.settings = settings
        self.database = database

    def run(
        self,
        analysis_id: str,
        video_id: str,
        target_seconds: float,
        player_hero: str,
        player_lane: str,
        mode: AnalysisMode,
    ) -> None:
        """Run one analysis and persist either a complete result or a failure."""
        try:
            video = self.database.get_video(video_id)
            if video is None:
                raise ValueError("视频记录不存在")
            self.settings.ensure_directories()
            self.database.update_analysis_status(
                analysis_id, AnalysisStatus.EXTRACTING, "正在提取目标时间点之前的画面"
            )
            frame_dir = self.settings.frame_dir / analysis_id
            frames = extract_frames(
                Path(video["stored_path"]),
                frame_dir,
                target_seconds,
                mode.value,
            )
            evidence_metadata = _evidence_metadata(frames)
            full_paths = [frame_dir / frame.filename for frame in frames]
            model_paths = list(full_paths)
            if mode == AnalysisMode.STANDARD:
                target_frame = next(
                    frame for frame in frames if frame.timestamp_seconds == target_seconds
                )
                model_paths.extend(
                    frame_dir / target_frame.crops[name] for name in target_frame.crops
                )

            provider = build_provider(self.settings)
            self.database.update_analysis_status(
                analysis_id, AnalysisStatus.PERCEIVING, "正在从画面提取游戏状态"
            )
            game_state = provider.perceive(
                model_paths,
                evidence_metadata,
                player_hero,
                player_lane,
                target_seconds,
            )
            self.database.update_analysis_status(
                analysis_id, AnalysisStatus.DECIDING, "正在根据 GameState 评估候选决策"
            )
            decision = provider.decide(game_state, model_paths, target_seconds)
            self.database.update_analysis_status(
                analysis_id, AnalysisStatus.VALIDATING, "正在校验结构化结果和证据引用"
            )
            result = self._validate_result(
                video_id,
                target_seconds,
                player_hero,
                player_lane,
                mode,
                provider.namespace,
                game_state,
                decision,
                evidence_metadata,
            )
            self.database.complete_analysis(analysis_id, result.model_dump(mode="json"))
        except Exception as error:
            self.database.update_analysis_status(
                analysis_id,
                AnalysisStatus.FAILED,
                "分析失败",
                str(error),
            )

    @staticmethod
    def _validate_result(
        video_id: str,
        target_seconds: float,
        player_hero: str,
        player_lane: str,
        mode: AnalysisMode,
        provider_namespace: str,
        game_state: GameState,
        decision: DecisionAnalysis,
        evidence_metadata: list[EvidenceFrame],
    ) -> AnalysisResult:
        """Validate evidence references and normalize the complete result."""
        evidence_names = {frame.filename for frame in evidence_metadata}
        all_references = set(decision.recommended.evidence_frames)
        for alternative in decision.alternatives:
            all_references.update(alternative.evidence_frames)
        all_references.update(frame.filename for frame in game_state.evidence_frames)
        unknown_references = all_references - evidence_names
        if unknown_references:
            raise ValueError(f"模型引用了不存在的证据帧: {', '.join(sorted(unknown_references))}")
        return AnalysisResult(
            video_id=video_id,
            target_seconds=target_seconds,
            mode=mode,
            player_hero=player_hero,
            player_lane=player_lane,
            game_state=game_state,
            decision=decision,
            evidence_frames=evidence_metadata,
            provider_namespace=provider_namespace,
            generated_at=datetime.now(UTC),
        )

    def copy_video_for_storage(self, source: Path, destination: Path) -> None:
        """Copy an uploaded video into the configured storage directory."""
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
