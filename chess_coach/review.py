"""Judging single moves and whole games. No language model involved."""

from dataclasses import dataclass, field

import chess
import chess.engine

from . import facts, grading
from .config import Config
from .engine import Engines


@dataclass
class MoveReview:
    board: chess.Board                 # position before the move
    move: chess.Move
    san: str
    grade: str
    loss: float
    best: chess.Move
    best_san: str
    best_pv: list[chess.Move]
    played_pv: list[chess.Move]
    score_before: chess.engine.PovScore
    score_after: chess.engine.PovScore
    tags: list[str] = field(default_factory=list)


def _mated_score(board_after: chess.Board) -> chess.engine.PovScore:
    return chess.engine.PovScore(chess.engine.Mate(-0), board_after.turn)


def tag_mistake(review: MoveReview) -> list[str]:
    """Label what kind of mistake it was, to track recurring weaknesses."""
    if review.loss < grading.MISTAKE:
        return []
    before, mover = review.board, review.board.turn
    after = before.copy(stack=False)
    after.push(review.move)
    tags = []
    best_mate = review.score_before.pov(mover).mate()
    after_mate = review.score_after.pov(mover).mate()
    if best_mate is not None and best_mate > 0 and not (after_mate or 0) > 0:
        tags.append("missed checkmate")
    if after_mate is not None and after_mate < 0 and not (best_mate or 0) < 0:
        tags.append("allowed checkmate")
    if facts.winnable_pieces(after):
        tags.append("left a piece hanging")
    if before.is_capture(review.best) and facts.see(before, review.best) > 0:
        tags.append("missed free material")
    if not tags:
        phase = facts.phase(before)
        tags.append({"opening": "opening principles", "endgame": "endgame technique"}
                    .get(phase, "positional or tactical judgement"))
    return tags


# The thinking routine that would have prevented each kind of mistake.
HABITS = {
    "allowed checkmate": "Before moving, ask: after my move, which checks does my opponent have?",
    "missed checkmate": "On every turn, look at all your checks first and follow each one to the end.",
    "left a piece hanging": "Before moving, ask: what is my opponent's strongest check or capture "
                            "after this move, and is anything of mine left undefended?",
    "missed free material": "Before making a plan, scan every capture you have, including ones that "
                            "look like they lose the capturing piece.",
    "opening principles": "Ask: does this move develop a piece, fight for the centre or make my king safer?",
    "endgame technique": "Ask: how does this move help my king get active or a pawn advance, "
                         "and what is my opponent's idea?",
    "positional or tactical judgement": "Ask: what does my opponent want to do next, "
                                        "and does my move deal with it?",
}


async def review_move(
    engines: Engines, cfg: Config, board: chess.Board, move: chess.Move
) -> MoveReview:
    """Compare a move with the engine's choice, searching from the same position."""
    limits = {"depth": cfg.coach_depth, "time": cfg.coach_time}
    infos = await engines.analyse(board, multipv=1, **limits)
    best_info = infos[0]
    best = best_info["pv"][0]
    mover = board.turn
    after = board.copy()
    after.push(move)

    if move == best:
        played_score, played_pv = best_info["score"], best_info["pv"]
    else:
        only = (await engines.analyse(board, root_moves=[move], **limits))[0]
        played_score, played_pv = only["score"], only["pv"]
    if after.is_checkmate():
        played_score, played_pv, best, best_info = _mated_score(after), [move], move, None

    score_before = best_info["score"] if best_info else played_score
    loss = max(0.0, grading.win_percent(score_before, mover)
               - grading.win_percent(played_score, mover))
    review = MoveReview(
        board=board, move=move, san=board.san(move),
        grade=grading.classify(loss, move == best), loss=round(loss, 1),
        best=best, best_san=board.san(best),
        best_pv=best_info["pv"] if best_info else [move], played_pv=played_pv,
        score_before=score_before, score_after=played_score,
    )
    review.tags = tag_mistake(review)
    return review


async def review_game(engines: Engines, cfg: Config, start: chess.Board,
                      moves: list[chess.Move]):
    """Yield one result per ply, then a summary."""
    board = start.copy()
    limits = {"depth": cfg.review_depth, "time": cfg.review_time, "role": "review"}

    async def evaluate(position: chess.Board):
        if position.is_checkmate():
            return _mated_score(position), []
        if position.is_game_over():
            return chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE), []
        info = (await engines.analyse(position, **limits))[0]
        return info["score"], info["pv"]

    score, pv = await evaluate(board)
    totals = {chess.WHITE: [], chess.BLACK: []}
    plies = []
    for index, move in enumerate(moves):
        mover = board.turn
        before, best_pv = board.copy(), pv
        best = best_pv[0]
        san = board.san(move)
        board.push(move)
        next_score, next_pv = await evaluate(board)
        loss = max(0.0, grading.win_percent(score, mover)
                   - grading.win_percent(next_score, mover))
        if move == best or board.is_checkmate():
            loss = 0.0
        result = {
            "type": "ply", "ply": index + 1, "total": len(moves), "san": san,
            "color": "white" if mover else "black",
            "grade": grading.classify(loss, move == best or board.is_checkmate()),
            "loss": round(loss, 1),
            "best_san": before.san(best), "best_uci": best.uci(), "uci": move.uci(),
            "fen_before": before.fen(),
            "white_win": round(grading.win_percent(next_score, chess.WHITE), 1),
            **grading.score_json(next_score),
        }
        if loss >= grading.MISTAKE:
            detail = MoveReview(
                board=before, move=move, san=san, grade=result["grade"], loss=loss,
                best=best, best_san=result["best_san"], best_pv=best_pv,
                played_pv=[move, *next_pv], score_before=score, score_after=next_score,
            )
            result["tags"] = tag_mistake(detail)
        totals[mover].append(grading.accuracy(loss))
        plies.append(result)
        yield result
        score, pv = next_score, next_pv

    yield {
        "type": "summary",
        "accuracy": {
            "white" if color else "black":
                round(sum(v) / len(v), 1) if v else None
            for color, v in totals.items()
        },
        "key_moments": [
            p["ply"] for p in sorted(plies, key=lambda p: -p["loss"])[:3]
            if p["loss"] >= grading.INACCURACY
        ],
    }
