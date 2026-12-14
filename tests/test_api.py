"""API tests. They need Stockfish, but not ollama."""

import json

import pytest
from fastapi.testclient import TestClient

from chess_coach import app as server
from chess_coach.store import Store

pytestmark = pytest.mark.skipif(not server.cfg.engines, reason="no chess engine installed")

# 4...h6 allows Nxf7, forking queen and rook.
BLUNDER = ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "f3g5", "h7h6"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", Store(tmp_path))
    monkeypatch.setattr(server.cfg, "coach_depth", 12)
    monkeypatch.setattr(server.cfg, "review_depth", 10)

    async def no_models(_cfg):
        return []

    monkeypatch.setattr(server.llm, "list_models", no_models)
    with TestClient(server.app) as test_client:
        yield test_client


def events(response):
    return [json.loads(line) for line in response.text.splitlines()]


def test_position(client):
    data = client.post("/api/position", json={"moves": ["e2e4"]}).json()
    assert data["san"] == "e4" and data["turn"] == "black"
    assert client.post("/api/position", json={"moves": ["e2e5"]}).status_code == 400


def test_foreign_host_is_rejected(client):
    assert client.get("/api/meta", headers={"host": "evil.example"}).status_code == 400


def test_facts_work_without_a_model(client):
    reply = events(client.post("/api/coach", json={"task": "explain", "moves": BLUNDER}))
    found = next(e for e in reply if e["type"] == "facts")
    assert "BLUNDER" in found["facts"] and "Nxf7" in found["facts"]
    assert reply[-1]["type"] == "error"


def test_review_then_train(client):
    reply = events(client.post("/api/review", json={"moves": BLUNDER}))
    assert reply[-1]["type"] == "summary" and 8 in reply[-1]["key_moments"]
    assert reply[-1]["puzzles_added"] >= 1
    puzzle = client.get("/api/train/next").json()["puzzle"]
    assert puzzle["played"] == "h6"
    result = client.post("/api/train/answer", json={"id": puzzle["id"], "uci": "d7d5"}).json()
    assert result["solved"] and result["days"] == 1
    assert client.get("/api/train/next").json()["puzzle"] is None


def test_live_analysis(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "analyze", "id": 7, "start_fen": server.chess.STARTING_FEN,
                      "moves": []})
        message = ws.receive_json()
        assert message["id"] == 7 and message["lines"]
        ws.send_json({"type": "stop"})
