"""Markdown export for completed analysis results."""

from __future__ import annotations

from .models import AnalysisResult


def _bullet_lines(values: list[str]) -> str:
    """Format a list as readable Markdown bullets."""
    if not values:
        return "- 暂无记录"
    return "\n".join(f"- {value}" for value in values)


def render_markdown(result: AnalysisResult) -> str:
    """Render a completed analysis result into a Chinese Markdown report."""
    recommended = result.decision.recommended
    alternatives = "\n".join(
        f"### {option.title}\n\n{option.reason}\n\n执行步骤：\n{_bullet_lines(option.execution)}"
        for option in result.decision.alternatives
    )
    if not alternatives:
        alternatives = "暂无备选决策。"
    evidence = "\n".join(
        f"- `{frame.filename}`，录像时间 {frame.timestamp_seconds:.2f}s，{frame.label}"
        for frame in result.evidence_frames
    )
    return f"""# HonorCoach 决策分析报告

## 分析信息

- 视频 ID：`{result.video_id}`
- 视频时间点：`{result.target_seconds:.2f}s`
- 英雄：{result.player_hero or "未指定"}
- 分路：{result.player_lane or "未指定"}
- 模式：{result.mode.value}
- 分析来源：{result.provider_namespace}

## 推荐决策

### {recommended.title}

{recommended.reason}

执行步骤：
{_bullet_lines(recommended.execution)}

## 评估维度

- 生存风险：{recommended.survival_risk}
- 资源收益：{recommended.resource_gain}
- 团队收益：{recommended.team_gain}
- 执行可行性：{recommended.feasibility}
- 时间窗口：{recommended.time_window}
- 机会成本：{recommended.opportunity_cost}
- 未知信息依赖：{recommended.unknown_dependency}

## 判断依据

{_bullet_lines(result.decision.basis)}

## 风险与未知信息

{_bullet_lines(result.decision.risks + result.decision.unknowns)}

## 备选决策

{alternatives}

## 视觉感知

### 可观察事实

 {_bullet_lines(
     result.game_state.observable_facts
     + result.game_state.map_facts
     + result.game_state.team_facts
 )}

### 未知信息

{_bullet_lines(result.game_state.unknowns)}

## 关键帧

{evidence}
"""
