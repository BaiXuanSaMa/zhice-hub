# -*- coding: utf-8 -*-
"""CR-03 配置测试：EMBED_DIM / dimensions 请求 / .env.example 口径。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_settings_embed_dim_defaults():
    from config.settings import EMBED_DIM, EMBED_SEND_DIMENSIONS

    assert EMBED_DIM == 1024
    assert EMBED_SEND_DIMENSIONS is True


def test_env_example_documents_embed_dim():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "EMBED_DIM=1024" in text
    assert "EMBED_SEND_DIMENSIONS=1" in text


def _fake_response(dim: int):
    class Response:
        status_code = 200
        text = "ok"

        def json(self):
            return {"data": [{"index": 0, "embedding": [0.1] * dim}]}

    return Response()


def test_embedding_request_sends_dimensions(monkeypatch):
    from rag import embedding

    captured: dict = {}

    def fake_post(url, json=None, headers=None, timeout=None):  # noqa: A002
        captured["payload"] = json
        return _fake_response(8)

    monkeypatch.setattr(embedding.requests, "post", fake_post)
    monkeypatch.setattr(embedding, "EMBED_SEND_DIMENSIONS", True)
    monkeypatch.setattr(embedding, "EMBED_DIM", 8)
    vectors = embedding._call_api(["测试文本"])
    assert captured["payload"]["dimensions"] == 8
    assert vectors and len(vectors[0]) == 8


def test_embedding_dim_mismatch_degrades(monkeypatch):
    from rag import embedding

    def fake_post(url, json=None, headers=None, timeout=None):  # noqa: A002
        return _fake_response(4)

    monkeypatch.setattr(embedding.requests, "post", fake_post)
    monkeypatch.setattr(embedding, "EMBED_SEND_DIMENSIONS", False)
    monkeypatch.setattr(embedding, "EMBED_DIM", 8)
    assert embedding._call_api(["测试文本"]) is None
    assert "维度" in (embedding.last_error() or "")


def test_embedding_stats_reports_dim(monkeypatch):
    from rag import embedding

    stats = embedding.stats()
    assert stats["dim"] == embedding.EMBED_DIM
    assert "send_dimensions" in stats
