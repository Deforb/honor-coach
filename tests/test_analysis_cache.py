from pathlib import Path

from app.analysis import build_cache_key
from app.models import AnalysisMode


def test_cache_key_changes_with_target_and_mode(tmp_path, monkeypatch):
    prompt_dir = tmp_path / "backend" / "prompts"
    prompt_dir.mkdir(parents=True)
    (prompt_dir / "perception.md").write_text("perception", encoding="utf-8")
    (prompt_dir / "decision.md").write_text("decision", encoding="utf-8")
    monkeypatch.setattr(Path, "resolve", lambda self: tmp_path / "backend" / "app" / "analysis.py")

    standard_key = build_cache_key("video", 20, "妲己", "中路", AnalysisMode.STANDARD, "mock")
    fast_key = build_cache_key("video", 20, "妲己", "中路", AnalysisMode.FAST, "mock")
    other_time_key = build_cache_key("video", 21, "妲己", "中路", AnalysisMode.STANDARD, "mock")

    assert standard_key != fast_key
    assert standard_key != other_time_key
