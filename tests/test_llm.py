import asyncio

from chess_coach import llm
from chess_coach.config import Config


def test_models_from_both_servers(monkeypatch):
    async def names(url, _key, _field):
        return ["big"] if "8080" in url else ["small"]

    monkeypatch.setattr(llm, "_names", names)
    cfg = Config(llm_url="http://127.0.0.1:8080/v1")
    assert asyncio.run(llm.list_models(cfg)) == ["big", "small"]
    assert llm.default_model(Config(default_model="big"), ["small", "big"]) == "big"
