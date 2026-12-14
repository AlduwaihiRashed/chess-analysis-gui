"""Settings. Everything has a default, so config.json is optional."""

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Tried in order when no model is configured. See scripts/eval_models.py.
PREFERRED_MODELS = ["gemma4:e4b", "qwen3.5:4b", "gemma4:e2b", "qwen3:4b", "qwen3.5:2b"]


@dataclass
class Config:
    ollama_url: str = "http://localhost:11434"
    llm_url: str | None = None   # optional OpenAI-compatible server
    default_model: str | None = None
    multipv: int = 4
    coach_depth: int = 18
    coach_time: float = 3.0
    review_depth: int = 16
    review_time: float = 0.6
    num_ctx: int = 4096
    data_dir: Path = ROOT / "data"
    engines: dict = field(default_factory=dict)


def find_stockfish() -> str | None:
    env = os.environ.get("STOCKFISH_PATH")
    if env:
        return env
    for name in ("stockfish.exe", "stockfish"):
        local = ROOT / "engines" / name
        if local.is_file():
            return str(local)
    found = shutil.which("stockfish")
    if found:
        return found
    # Debian and Ubuntu install it outside PATH.
    return "/usr/games/stockfish" if Path("/usr/games/stockfish").is_file() else None


def load_config(path: Path = ROOT / "config.json") -> Config:
    raw = json.loads(path.read_text()) if path.exists() else {}
    cfg = Config()
    for key in ("ollama_url", "llm_url", "default_model", "multipv", "coach_depth",
                "coach_time", "review_depth", "review_time", "num_ctx"):
        if key in raw:
            setattr(cfg, key, raw[key])
    cfg.ollama_url = os.environ.get("OLLAMA_URL", cfg.ollama_url).rstrip("/")
    cfg.llm_url = os.environ.get("CHESS_LLM_URL", cfg.llm_url or "").rstrip("/") or None
    if "data_dir" in raw:
        cfg.data_dir = Path(raw["data_dir"]).expanduser()

    cfg.engines = dict(raw.get("engines", {}))
    stockfish = cfg.engines.get("stockfish")
    if stockfish is None or not Path(stockfish.get("path", "")).is_file():
        detected = find_stockfish()
        if detected:
            cfg.engines["stockfish"] = {
                "label": "Stockfish",
                "path": detected,
                "options": (stockfish or {}).get("options", {"Threads": "auto", "Hash": 256}),
            }
    cfg.engines = {k: v for k, v in cfg.engines.items() if Path(v.get("path", "")).is_file()}
    return cfg
