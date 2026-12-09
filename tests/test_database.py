from app.database import Database
from app.models import AnalysisMode, AnalysisStatus


def test_database_persists_analysis_lifecycle(tmp_path):
    database = Database(tmp_path / "honorcoach.sqlite3")
    video_id = database.insert_video(
        "match.mp4",
        str(tmp_path / "match.mp4"),
        "sha",
        100,
        1920,
        1080,
        30,
    )
    analysis_id = database.create_analysis(
        video_id,
        20,
        "貂蝉",
        "中路",
        AnalysisMode.STANDARD,
        "cache",
    )
    database.update_analysis_status(analysis_id, AnalysisStatus.EXTRACTING, "正在提取")
    database.complete_analysis(analysis_id, {"provider_namespace": "mock"})

    row = database.get_analysis(analysis_id)
    assert row["status"] == AnalysisStatus.COMPLETED.value
    assert database.find_completed_cache("cache")["id"] == analysis_id
