"""Turning engine scores into move grades (same scale as lichess)."""

import math

import chess
import chess.engine

# Loss of winning chances, in percentage points.
BLUNDER, MISTAKE, INACCURACY = 15.0, 10.0, 5.0


def win_percent(score: chess.engine.PovScore, color: chess.Color) -> float:
    """Chance of winning (0-100) from ``color``'s point of view."""
    pov = score.pov(color)
    mate = pov.mate()
    if mate is not None:
        if mate == 0:
            return 100.0 if pov == chess.engine.MateGiven else 0.0
        return 100.0 if mate > 0 else 0.0
    cp = max(-1500, min(1500, pov.score()))
    return 100.0 / (1.0 + math.exp(-0.00368208 * cp))


def classify(loss: float, is_best: bool) -> str:
    if is_best:
        return "best"
    if loss >= BLUNDER:
        return "blunder"
    if loss >= MISTAKE:
        return "mistake"
    if loss >= INACCURACY:
        return "inaccuracy"
    return "excellent" if loss < 2.0 else "good"


def accuracy(loss: float) -> float:
    return max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * max(loss, 0.0)) - 3.1669))


def score_json(score: chess.engine.PovScore) -> dict:
    white = score.white()
    return {"cp": white.score(), "mate": white.mate()}


def eval_text(score: chess.engine.PovScore) -> str:
    """A score in words, so the model never has to interpret signs."""
    white = score.white()
    mate = white.mate()
    if mate is not None:
        if mate == 0:
            return "checkmate"
        return f"{'White' if mate > 0 else 'Black'} can force mate in {abs(mate)}"
    cp = white.score()
    side = "White" if cp > 0 else "Black"
    size = abs(cp)
    if size < 30:
        verdict = "the position is equal"
    elif size < 90:
        verdict = f"{side} is slightly better"
    elif size < 250:
        verdict = f"{side} is clearly better"
    else:
        verdict = f"{side} is winning"
    return f"{verdict} ({cp / 100:+.2f})"
