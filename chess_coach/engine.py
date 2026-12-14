"""UCI engine processes.

A UCI engine can only run one search at a time, so each *role* (live panel,
coach, game review) gets its own process and they never cancel each other.
"""

import asyncio
import os

import chess
import chess.engine


class Engines:
    def __init__(self, specs: dict):
        self.specs = specs
        self._procs: dict[tuple[str, str], chess.engine.UciProtocol] = {}
        self._locks: dict[tuple[str, str], asyncio.Lock] = {}

    @property
    def default(self) -> str:
        if not self.specs:
            raise RuntimeError(
                "No chess engine found. Run: python scripts/get_stockfish.py"
            )
        return "stockfish" if "stockfish" in self.specs else next(iter(self.specs))

    def lock(self, role: str, name: str) -> asyncio.Lock:
        return self._locks.setdefault((role, name), asyncio.Lock())

    async def get(self, role: str, name: str | None = None) -> chess.engine.UciProtocol:
        """Return a running engine. Call while holding ``lock(role, name)``."""
        name = name or self.default
        if name not in self.specs:
            raise RuntimeError(f"Unknown engine: {name}")
        proc = self._procs.get((role, name))
        if proc is not None and not proc.returncode.done():
            return proc
        spec = self.specs[name]
        _, proc = await chess.engine.popen_uci(spec["path"])
        options = {}
        for key, value in spec.get("options", {}).items():
            if key not in proc.options:
                continue
            if key.lower() == "threads" and value == "auto":
                value = max(1, (os.cpu_count() or 4) // 2)
            options[key] = value
        await proc.configure(options)
        self._procs[(role, name)] = proc
        return proc

    async def analyse(
        self, board: chess.Board, *, depth: int, time: float,
        multipv: int = 1, role: str = "coach", root_moves: list[chess.Move] | None = None,
    ) -> list[chess.engine.InfoDict]:
        """Analyse a position. Returns [] when the game is already over."""
        if board.is_game_over():
            return []
        name = self.default
        async with self.lock(role, name):
            proc = await self.get(role, name)
            infos = await proc.analyse(
                board, chess.engine.Limit(depth=depth, time=time),
                multipv=min(multipv, board.legal_moves.count()),
                root_moves=root_moves, game=object(),
            )
        return [i for i in infos if i.get("pv") and i.get("score") is not None]

    async def close(self) -> None:
        for proc in self._procs.values():
            try:
                await asyncio.wait_for(proc.quit(), 2)
            except Exception:
                pass
        self._procs.clear()
