"""Pydantic models used by the API and analysis pipeline."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class AnalysisMode(StrEnum):
    """Supported analysis modes."""

    FAST = "fast"
    STANDARD = "standard"


class AnalysisStatus(StrEnum):
    """Lifecycle states persisted for an analysis run."""

    QUEUED = "queued"
    EXTRACTING = "extracting"
    PERCEIVING = "perceiving"
    DECIDING = "deciding"
    VALIDATING = "validating"
    COMPLETED = "completed"
    FAILED = "failed"


class EvidenceFrame(BaseModel):
    """A saved frame that supports a fact or recommendation."""

    filename: str
    timestamp_seconds: float
    label: str
    region: str = "full"


class HeroState(BaseModel):
    """Observed state for one hero or unit."""

    name: str = "未知"
    team: str = "unknown"
    visible_position: str = "未知"
    last_visible_position: str = "未知"
    last_seen_seconds: float | None = None
    health: str = "未知"
    alive: str = "未知"
    behavior: str = "未知"
    visibility: str = "unknown"
    evidence_frames: list[str] = Field(default_factory=list)


class GameState(BaseModel):
    """Structured visual perception result."""

    observed_at_seconds: float
    in_game_time_text: str = "未识别"
    player_hero: str = "未指定"
    player_lane: str = "未指定"
    heroes: list[HeroState] = Field(default_factory=list)
    map_facts: list[str] = Field(default_factory=list)
    team_facts: list[str] = Field(default_factory=list)
    observable_facts: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    evidence_frames: list[EvidenceFrame] = Field(default_factory=list)
    source: str = "model"


class DecisionOption(BaseModel):
    """One candidate action evaluated by the decision model."""

    action_type: str
    title: str
    reason: str
    execution: list[str] = Field(default_factory=list)
    survival_risk: str = "未知"
    resource_gain: str = "未知"
    team_gain: str = "未知"
    feasibility: str = "未知"
    time_window: str = "未知"
    opportunity_cost: str = "未知"
    unknown_dependency: str = "未知"
    evidence_frames: list[str] = Field(default_factory=list)


class DecisionAnalysis(BaseModel):
    """Final recommendation generated from GameState."""

    target_seconds: float
    recommended: DecisionOption
    alternatives: list[DecisionOption] = Field(default_factory=list)
    basis: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    source: str = "model"


class AnalysisResult(BaseModel):
    """Complete result returned to the frontend and report exporter."""

    schema_version: str = "1.0"
    video_id: str
    target_seconds: float
    mode: AnalysisMode
    player_hero: str
    player_lane: str
    game_state: GameState
    decision: DecisionAnalysis
    evidence_frames: list[EvidenceFrame] = Field(default_factory=list)
    provider_namespace: str
    generated_at: datetime


class VideoResponse(BaseModel):
    """Video metadata returned to the client."""

    id: str
    filename: str
    sha256: str
    duration_seconds: float
    width: int
    height: int
    fps: float
    created_at: datetime
    stream_url: str


class PreviewResponse(BaseModel):
    """Browser preview preparation state."""

    status: str
    url: str | None = None
    error: str | None = None


class AnalysisSummary(BaseModel):
    """Compact analysis history row."""

    id: str
    video_id: str
    filename: str
    target_seconds: float
    player_hero: str
    player_lane: str
    mode: AnalysisMode
    status: AnalysisStatus
    stage: str
    source: str
    created_at: datetime


class AnalysisResponse(BaseModel):
    """Analysis lifecycle response."""

    id: str
    video_id: str
    target_seconds: float
    player_hero: str
    player_lane: str
    mode: AnalysisMode
    status: AnalysisStatus
    stage: str
    error: str | None = None
    result: AnalysisResult | None = None
    created_at: datetime
