import pytest

from app.config import Settings
from app.models import DecisionAnalysis, GameState
from app.providers import OpenAICompatibleProvider, _parse_json_payload, _strict_json_schema


def test_parse_json_payload_accepts_plain_object():
    assert _parse_json_payload('{"a": 1}') == {"a": 1}


def test_parse_json_payload_accepts_fenced_object():
    assert _parse_json_payload('```json\n{"a": 1}\n```') == {"a": 1}


def test_parse_json_payload_ignores_trailing_prose():
    content = '{"a": 1, "nested": {"b": "}{"}}\n以上是分析结果，仅供参考。'
    assert _parse_json_payload(content) == {"a": 1, "nested": {"b": "}{"}}


def test_parse_json_payload_skips_leading_prose():
    assert _parse_json_payload('结果如下：\n{"a": 1}\n如需调整请告知。') == {"a": 1}


def test_parse_json_payload_rejects_non_object():
    with pytest.raises(ValueError):
        _parse_json_payload("[1, 2]")


def test_parse_json_payload_rejects_missing_object():
    with pytest.raises(ValueError):
        _parse_json_payload("没有 JSON")


def _walk_schema_objects(node):
    if not isinstance(node, dict):
        return
    yield node
    for keyword in ("properties", "patternProperties", "$defs", "definitions"):
        children = node.get(keyword)
        if isinstance(children, dict):
            for child in children.values():
                yield from _walk_schema_objects(child)
    for keyword in ("items", "additionalProperties", "contains", "not"):
        yield from _walk_schema_objects(node.get(keyword))
    for keyword in ("prefixItems", "allOf", "anyOf", "oneOf"):
        children = node.get(keyword)
        if isinstance(children, list):
            for child in children:
                yield from _walk_schema_objects(child)


@pytest.mark.parametrize("model", [GameState, DecisionAnalysis])
def test_strict_schema_satisfies_openai_rules(model):
    schema = _strict_json_schema(model)
    for node in _walk_schema_objects(schema):
        assert "default" not in node
        assert "title" not in node
        if "properties" in node:
            assert node["additionalProperties"] is False
            assert node["required"] == list(node["properties"])
        if "$ref" in node:
            assert set(node) == {"$ref"}


def _provider(tmp_path):
    return OpenAICompatibleProvider(
        Settings(
            provider="openai_compatible",
            openai_api_key="test-key",
            openai_base_url="https://example.invalid/v1",
            perception_model="vision-model",
            decision_model="text-model",
            database_path=tmp_path / "db.sqlite3",
            upload_dir=tmp_path / "uploads",
            frame_dir=tmp_path / "frames",
            max_upload_bytes=1000,
        )
    )


def test_schema_rejected_only_for_schema_related_errors(tmp_path):
    import httpx

    provider = _provider(tmp_path)
    schema_error = httpx.Response(
        400, text='{"error": "response_format json_schema is not supported"}'
    )
    other_error = httpx.Response(400, text='{"error": "invalid api key"}')
    server_error = httpx.Response(500, text="json_schema unsupported")
    assert provider._schema_rejected(schema_error) is True
    assert provider._schema_rejected(other_error) is False
    assert provider._schema_rejected(server_error) is False


def test_response_format_uses_json_schema_when_available(tmp_path):
    provider = _provider(tmp_path)
    schema = _strict_json_schema(GameState)
    strict = provider._response_format("game_state", schema)
    assert strict == {
        "type": "json_schema",
        "json_schema": {"name": "game_state", "strict": True, "schema": schema},
    }
    assert provider._response_format("game_state", None) == {"type": "json_object"}
