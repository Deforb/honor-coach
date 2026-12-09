"""Multimodal model providers and structured response validation."""

from __future__ import annotations

import base64
import json
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import TypeVar

import httpx
from pydantic import BaseModel

from .config import Settings
from .models import DecisionAnalysis, EvidenceFrame, GameState

T = TypeVar("T", bound=BaseModel)

_JSON_DECODER = json.JSONDecoder()


def _read_prompt(name: str) -> str:
    """Read a backend-owned prompt file."""
    prompt_path = Path(__file__).resolve().parents[1] / "prompts" / name
    return prompt_path.read_text(encoding="utf-8")


def _image_data_url(path: Path) -> str:
    """Encode a local image as a data URL for a multimodal request."""
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _decode_first_json_object(text: str) -> dict:
    """Decode the first JSON object in text and ignore trailing commentary."""
    start = text.find("{")
    while start != -1:
        try:
            payload, _ = _JSON_DECODER.raw_decode(text, start)
        except json.JSONDecodeError:
            start = text.find("{", start + 1)
            continue
        if isinstance(payload, dict):
            return payload
        start = text.find("{", start + 1)
    raise ValueError("模型响应中未找到合法的 JSON 对象")


def _parse_json_payload(content: str) -> dict:
    """Parse a JSON object returned directly, fenced, or with trailing prose."""
    text = content.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return _decode_first_json_object(text)
    if not isinstance(payload, dict):
        raise ValueError("模型返回的 JSON 顶层结构必须是对象")
    return payload


_SCHEMA_MAP_KEYWORDS = (
    "properties",
    "patternProperties",
    "$defs",
    "definitions",
    "dependentSchemas",
)
_SCHEMA_SINGLE_KEYWORDS = (
    "items",
    "contains",
    "additionalProperties",
    "propertyNames",
    "not",
    "if",
    "then",
    "else",
    "unevaluatedProperties",
    "unevaluatedItems",
)
_SCHEMA_LIST_KEYWORDS = ("prefixItems", "allOf", "anyOf", "oneOf")


def _normalize_json_schema(node: object) -> None:
    """Apply OpenAI strict-mode rules to every node of a JSON schema in place."""
    if not isinstance(node, dict):
        return
    for keyword in ("default", "title"):
        node.pop(keyword, None)
    if "$ref" in node:
        for key in list(node):
            if key != "$ref":
                del node[key]
        return
    properties = node.get("properties")
    if isinstance(properties, dict):
        node["additionalProperties"] = False
        node["required"] = list(properties)
    for keyword in _SCHEMA_MAP_KEYWORDS:
        children = node.get(keyword)
        if isinstance(children, dict):
            for child in children.values():
                _normalize_json_schema(child)
    for keyword in _SCHEMA_SINGLE_KEYWORDS:
        _normalize_json_schema(node.get(keyword))
    for keyword in _SCHEMA_LIST_KEYWORDS:
        children = node.get(keyword)
        if isinstance(children, list):
            for child in children:
                _normalize_json_schema(child)


def _strict_json_schema(model: type[BaseModel]) -> dict:
    """Build a strict JSON schema accepted by structured-output endpoints."""
    schema = model.model_json_schema()
    _normalize_json_schema(schema)
    return schema


class BaseModelProvider(ABC):
    """Provider contract for perception and decision stages."""

    namespace = "model"

    @abstractmethod
    def perceive(
        self,
        frame_paths: list[Path],
        frame_metadata: list[EvidenceFrame],
        player_hero: str,
        player_lane: str,
        target_seconds: float,
    ) -> GameState:
        """Produce structured game state from evidence frames."""
        raise NotImplementedError

    @abstractmethod
    def decide(
        self,
        game_state: GameState,
        frame_paths: list[Path],
        target_seconds: float,
    ) -> DecisionAnalysis:
        """Produce structured decision analysis from state and frames."""
        raise NotImplementedError


class MockProvider(BaseModelProvider):
    """Offline provider whose outputs are explicitly marked as simulated."""

    namespace = "mock"

    def perceive(
        self,
        frame_paths: list[Path],
        frame_metadata: list[EvidenceFrame],
        player_hero: str,
        player_lane: str,
        target_seconds: float,
    ) -> GameState:
        """Return a deterministic, clearly labelled offline perception."""
        evidence = [frame.filename for frame in frame_metadata[:2]]
        return GameState(
            observed_at_seconds=target_seconds,
            player_hero=player_hero or "未指定",
            player_lane=player_lane or "未指定",
            heroes=[
                {
                    "name": player_hero or "当前英雄",
                    "team": "ally",
                    "visible_position": "待模型确认",
                    "health": "待模型确认",
                    "alive": "待模型确认",
                    "behavior": "待模型确认",
                    "visibility": "visible",
                    "evidence_frames": evidence,
                }
            ],
            observable_facts=["当前使用的是离线 MockProvider，未调用真实多模态模型。"],
            unknowns=["需要配置真实模型后才能从画面识别英雄位置、技能状态和地图信息。"],
            evidence_frames=frame_metadata[:2],
            source="mock",
        )

    def decide(
        self,
        game_state: GameState,
        frame_paths: list[Path],
        target_seconds: float,
    ) -> DecisionAnalysis:
        """Return a deterministic offline recommendation labelled as simulated."""
        evidence = [frame.filename for frame in game_state.evidence_frames[:2]]
        option = {
            "action_type": "HOLD_POSITION",
            "title": "等待真实模型分析",
            "reason": "当前使用模拟 Provider，无法依据画面确认可执行的游戏决策。",
            "execution": ["配置 OpenAI 兼容多模态模型后重新分析。"],
            "survival_risk": "未知",
            "resource_gain": "未知",
            "team_gain": "未知",
            "feasibility": "高",
            "time_window": "当前时间点",
            "opportunity_cost": "无法判断",
            "unknown_dependency": "依赖真实视觉感知结果",
            "evidence_frames": evidence,
        }
        return DecisionAnalysis(
            target_seconds=target_seconds,
            recommended=option,
            alternatives=[],
            basis=["这是离线模拟结果，不能作为真实对局复盘结论。"],
            risks=["没有调用真实多模态模型，画面中的局势和决策依据尚未确认。"],
            unknowns=game_state.unknowns,
            source="mock",
        )


class OpenAICompatibleProvider(BaseModelProvider):
    """Provider for OpenAI-compatible multimodal chat completion APIs."""

    namespace = "openai_compatible"
    _SCHEMA_ERROR_HINTS = ("json_schema", "response_format", "schema", "unsupported")

    def __init__(self, settings: Settings) -> None:
        """Validate model settings and keep API configuration local."""
        if not settings.openai_api_key:
            raise ValueError("OPENAI_API_KEY 未配置")
        if not settings.perception_model or not settings.decision_model:
            raise ValueError("HC_PERCEPTION_MODEL 和 HC_DECISION_MODEL 必须配置")
        self.settings = settings
        self._supports_json_schema = True

    @staticmethod
    def _response_format(name: str, schema: dict | None) -> dict:
        """Build a structured-output response format, falling back to JSON mode."""
        if schema is None:
            return {"type": "json_object"}
        return {
            "type": "json_schema",
            "json_schema": {"name": name, "strict": True, "schema": schema},
        }

    def _schema_rejected(self, response: httpx.Response) -> bool:
        """Detect an endpoint that rejects the structured-output request shape."""
        if response.status_code not in {400, 404, 422}:
            return False
        body = response.text.lower()
        return any(hint in body for hint in self._SCHEMA_ERROR_HINTS)

    def _request_json(
        self,
        model: str,
        system_prompt: str,
        user_text: str,
        frame_paths: list[Path],
        response_schema: tuple[str, type[BaseModel]] | None = None,
    ) -> dict:
        """Send one multimodal request and parse its JSON response."""
        content: list[dict[str, str]] = [{"type": "text", "text": user_text}]
        content.extend(
            {
                "type": "image_url",
                "image_url": {"url": _image_data_url(path)},
            }
            for path in frame_paths
        )
        schema = _strict_json_schema(response_schema[1]) if response_schema else None
        schema_name = response_schema[0] if response_schema else ""
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": content},
            ],
            "temperature": 0.2,
            "response_format": self._response_format(schema_name, schema),
        }
        headers = {"Authorization": f"Bearer {self.settings.openai_api_key}"}
        with httpx.Client(timeout=180) as client:
            response = client.post(
                f"{self.settings.openai_base_url}/chat/completions",
                headers=headers,
                json=payload,
            )
            if schema is not None and self._schema_rejected(response):
                self._supports_json_schema = False
                payload["response_format"] = self._response_format(schema_name, None)
                response = client.post(
                    f"{self.settings.openai_base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
        response.raise_for_status()
        response_data = response.json()
        try:
            content_text = response_data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("模型响应缺少 choices[0].message.content") from error
        if not isinstance(content_text, str):
            raise ValueError("模型响应内容不是字符串")
        return _parse_json_payload(content_text)

    def perceive(
        self,
        frame_paths: list[Path],
        frame_metadata: list[EvidenceFrame],
        player_hero: str,
        player_lane: str,
        target_seconds: float,
    ) -> GameState:
        """Call the perception model and validate its structured result."""
        frame_metadata_json = json.dumps(
            [frame.model_dump() for frame in frame_metadata],
            ensure_ascii=False,
        )
        response_schema = ("game_state", GameState) if self._supports_json_schema else None
        payload = self._request_json(
            self.settings.perception_model,
            _read_prompt("perception.md"),
            (
                f"视频播放时间为 {target_seconds:.2f} 秒。"
                f"用户指定英雄为“{player_hero or '未指定'}”，"
                f"分路为“{player_lane or '未指定'}”。"
                "图片按时间从早到晚提供，不能使用未来信息。"
                "证据帧元数据为 "
                f"{frame_metadata_json}。"
            ),
            frame_paths,
            response_schema=response_schema,
        )
        payload.setdefault("observed_at_seconds", target_seconds)
        payload.setdefault("player_hero", player_hero or "未指定")
        payload.setdefault("player_lane", player_lane or "未指定")
        payload.setdefault("evidence_frames", [frame.model_dump() for frame in frame_metadata])
        payload["source"] = self.namespace
        return GameState.model_validate(payload)

    def decide(
        self,
        game_state: GameState,
        frame_paths: list[Path],
        target_seconds: float,
    ) -> DecisionAnalysis:
        """Call the decision model and validate its structured result."""
        response_schema = (
            ("decision_analysis", DecisionAnalysis) if self._supports_json_schema else None
        )
        payload = self._request_json(
            self.settings.decision_model,
            _read_prompt("decision.md"),
            (
                f"目标视频播放时间为 {target_seconds:.2f} 秒。以下是视觉感知结果："
                f"{game_state.model_dump_json(indent=2)}。只能使用当前时间点及之前的证据。"
            ),
            frame_paths,
            response_schema=response_schema,
        )
        payload.setdefault("target_seconds", target_seconds)
        payload.setdefault("unknowns", game_state.unknowns)
        payload["source"] = self.namespace
        return DecisionAnalysis.model_validate(payload)


def build_provider(settings: Settings) -> BaseModelProvider:
    """Build the configured provider without silently mixing namespaces."""
    if settings.provider == "mock":
        return MockProvider()
    if settings.provider in {"openai", "openai_compatible"}:
        return OpenAICompatibleProvider(settings)
    raise ValueError(f"不支持的 HC_PROVIDER: {settings.provider}")
