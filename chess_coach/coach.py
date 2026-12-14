"""Builds the facts for a question and the prompt that explains them."""

from dataclasses import dataclass

import chess

from . import facts, grading
from .config import Config
from .engine import Engines
from .review import HABITS, MoveReview, review_move
from .verify import SAN_RE, Evidence, strip

LEVELS = {
    "beginner": "a beginner (under 1000). Use everyday words, no jargon, one idea at a time.",
    "intermediate": "a club player (1000-1600). Name tactical motifs and simple plans.",
    "advanced": "a strong player (over 1600). Discuss structure, piece play and long-term plans.",
}

SYSTEM = """You are a patient chess coach. You teach the student how to think, not just what to play.
The student is {level}

Rules:
- A chess engine and a program already analysed the position. Their findings are in FACTS.
- You cannot calculate. Use ONLY what FACTS says. Never invent a move, threat, tactic or piece location.
- Write moves exactly as they appear in FACTS.
- If FACTS does not answer the question, say so plainly.
- Explain the reason behind a move in terms of ideas: threats, undefended pieces, king safety, development, pawns.
- Do not add your own analysis of the continuations. State only the consequences written in FACTS.
- Be concise: at most 150 words."""

TASKS = {
    "explain": """Explain the move that was just played. Use exactly these headings:
**What happened** - what the move did and how good it was.
**Why** - the concrete consequence.
**Better idea** - what to play instead and what it achieves (skip if the move was already best).
**Ask yourself next time** - one short question for use during a game. If FACTS has a HABIT TO TEACH, base it on that.""",
    "praise": """Explain the move that was just played. It was a good move. Use exactly these headings:
**What happened** - what the move did and how good it was.
**Why it works** - the ideas listed under "achieves" in FACTS, in plain words. Add no others.
**Ask yourself next time** - one short question that leads a player to find moves like this.""",
    "best": """Explain why the top engine move is best in the current position. Use exactly these headings:
**The move** - what it does.
**Why it works** - the concrete point, using the "achieves" line when there is one.
**How to find it** - the thinking steps that would lead a player to consider it.""",
    "plans": """Explain the plans for both sides in the current position. Use exactly these headings:
**White's plan**
**Black's plan**
**What matters most right now**""",
    "ask": "Answer the student's question directly.",
    "think": """The student wrote down their thinking before seeing the analysis. FACTS ends with a SCORECARD.
Praise only what the SCORECARD says the student saw. If they saw nothing, say that kindly in one sentence.
Use exactly these headings:
**What you saw well**
**What you missed**
**A better thinking habit** - one concrete step to add to their routine.
Be honest and encouraging. Do not praise something they got wrong.""",
}


@dataclass
class Brief:
    facts: str
    evidence: Evidence
    arrows: list[dict]     # moves to draw on the board
    praise: bool = False   # explaining a move that was not a mistake


def history_text(start: chess.Board, moves: list[chess.Move], limit: int = 30) -> str:
    if not moves:
        return "No moves yet."
    text = start.variation_san(moves)
    words = text.split()
    if len(words) > limit * 2:
        text = "... " + " ".join(words[-limit * 2:])
    return "Moves so far: " + text


def position_block(board: chess.Board) -> list[str]:
    return [
        f"{facts.side(board.turn)} to move, move {board.fullmove_number}, {facts.phase(board)}.",
        facts.piece_list(board, chess.WHITE),
        facts.piece_list(board, chess.BLACK),
        facts.material_text(board),
    ]


def review_block(review: MoveReview, evidence: Evidence) -> list[str]:
    board = review.board
    after = board.copy()
    after.push(review.move)
    opponent = facts.side(after.turn)
    evidence.add_position(board)
    evidence.add_line(board, review.played_pv)
    evidence.add_line(board, review.best_pv)

    notes = [
        f"MOVE PLAYED: {review.san}. {facts.describe_move(board, review.move)}",
        f"Engine grade: {review.grade.upper()} "
        f"(lost {review.loss:.0f}% winning chances).",
        f"Before the move: {grading.eval_text(review.score_before)}.",
        f"After the move: {grading.eval_text(review.score_after)}.",
    ]
    if after.is_checkmate():
        return notes + ["The move ends the game by checkmate."]

    # Order matters: small models treat the first consequence as the main one.
    bad = review.loss >= grading.INACCURACY
    if len(review.played_pv) > 1:
        reply = review.played_pv[1]
        label = "MAIN PROBLEM" if bad else "Expected answer"
        notes.append(f"{label}: {opponent} can answer {after.san(reply)}. "
                     f"{facts.describe_move(after, reply)}")
        notes.append(f"Expected continuation: {after.variation_san(review.played_pv[1:5])}")
        captures = facts.line_captures(after, review.played_pv[1:])
        if captures:
            notes.append(f"Captures in that continuation: {captures}.")
        outcome = facts.line_outcome(board, review.played_pv)
        if outcome:
            notes.append(f"At the end of that continuation, {outcome}.")

    if review.move != review.best:
        verb = "BETTER MOVE" if bad else "The engine slightly prefers"
        notes.append(f"{verb}: {review.best_san}. {facts.describe_move(board, review.best)}")
        notes.append(f"With {review.best_san} instead, {grading.eval_text(review.score_before)}.")
        notes.append(f"Line after {review.best_san}: {board.variation_san(review.best_pv[:4])}")
        notes += [f"Before the move, {facts.side(board.turn)} could have played "
                  f"{board.san(m)} to win the {facts.piece_at(board, sq)}."
                  for sq, _, m in facts.winnable_pieces(board)[:2] if m != review.move]
    else:
        notes.append("This was the engine's first choice.")

    if not bad:
        ideas = facts.move_ideas(board, review.move)
        if ideas:
            notes.append(f"What {review.san} achieves: {'; '.join(ideas)}.")

    for threat in facts.threats(after):
        if bad:
            notes.append(f"Minor detail: {review.san} also creates a threat ({threat}), "
                         "but the opponent moves first, so it does not help.")
        else:
            notes.append(f"After the move, {threat}.")
    if review.tags:
        notes.append(f"Type of mistake: {', '.join(review.tags)}.")
        notes.append(f"HABIT TO TEACH: {HABITS[review.tags[0]]}")
    return notes


async def lines_block(engines: Engines, cfg: Config, board: chess.Board,
                      evidence: Evidence) -> tuple[list[str], list[dict]]:
    infos = await engines.analyse(board, depth=cfg.coach_depth, time=cfg.coach_time, multipv=3)
    if not infos:
        return ["The game is over."], []
    notes = [f"Engine evaluation now: {grading.eval_text(infos[0]['score'])}.",
             "Top engine moves, best first:"]
    mover = board.turn
    top = grading.win_percent(infos[0]["score"], mover)
    for rank, info in enumerate(infos, 1):
        pv = info["pv"]
        evidence.add_line(board, pv)
        gap = top - grading.win_percent(info["score"], mover)
        quality = ("best" if rank == 1 else
                   "about as good" if gap < 3 else "clearly worse than the first")
        row = (f"{rank}. {board.san(pv[0])} ({quality}). {facts.describe_move(board, pv[0])} "
               f"Line: {board.variation_san(pv[:4])}.")
        ideas = facts.move_ideas(board, pv[0])
        if ideas:
            row += f" It achieves: {'; '.join(ideas)}."
        outcome = facts.line_outcome(board, pv)
        if outcome:
            row += f" Result: {outcome}."
        notes.append(row)
    after = board.copy()
    after.push(infos[0]["pv"][0])
    notes += [f"After {board.san(infos[0]['pv'][0])}, {t}." for t in facts.threats(after)]
    return notes, [{"uci": infos[0]["pv"][0].uci(), "color": "green"}]


def mentioned_moves(question: str, board: chess.Board) -> list[chess.Move]:
    """Legal moves the student names, so they can be analysed too."""
    found = []
    words = [m.group(1) for m in SAN_RE.finditer(question)]
    words += [w for w in question.replace("?", " ").replace(",", " ").split()
              if len(w) == 2 and w[0] in "abcdefgh" and w[1] in "12345678"]
    for word in words:
        try:
            move = board.parse_san(strip(word))
        except ValueError:
            continue
        if move not in found:
            found.append(move)
    return found[:3]


def _named(board: chess.Board, text: str) -> set[chess.Move]:
    """Legal moves written in a student's answer, however loosely."""
    found = set()
    for word in text.replace(",", " ").replace(";", " ").split():
        word = strip(word.strip(".()"))
        for candidate in (word, word.capitalize(), word.lower()):
            try:
                found.add(board.parse_san(candidate))
                break
            except ValueError:
                continue
    return found


def scorecard(board: chess.Board, review: MoveReview, threat: str, forcing: str,
              candidates: str) -> list[str]:
    """Mark the student's answers in code, so the model cannot invent praise."""
    notes = []
    theirs = facts.threats(board)
    probe = facts.flipped(board)
    if theirs and probe:
        squares = set()
        for square, _, move in facts.winnable_pieces(probe):
            squares |= {chess.square_name(square), chess.square_name(move.from_square)}
        saw = any(name in threat.lower() for name in squares)
        notes.append(f"Opponent's threat: the student {'SAW' if saw else 'MISSED'} it.")

    forcing_moves = [m for m in board.legal_moves if board.gives_check(m) or board.is_capture(m)]
    named = _named(board, forcing)
    seen = [board.san(m) for m in forcing_moves if m in named]
    missed = [board.san(m) for m in forcing_moves if m not in named]
    if forcing_moves:
        notes.append(f"Checks and captures the student listed: {', '.join(seen) or 'none'}. "
                     f"Not listed: {', '.join(missed[:8]) or 'none'}.")
    considered = review.best in _named(board, candidates) or review.best == review.move
    notes.append(f"The engine's move {review.best_san} was "
                 f"{'among' if considered else 'NOT among'} the student's ideas.")
    return notes


async def build_brief(engines: Engines, cfg: Config, task: str, start: chess.Board,
                      moves: list[chess.Move], question: str = "") -> Brief:
    board = start.copy()
    for move in moves:
        board.push(move)
    evidence = Evidence()
    evidence.add_position(board)
    notes, arrows = position_block(board), []
    notes.append(history_text(start, moves))

    praise = False
    previous = None
    if moves:
        previous = board.copy()
        previous.pop()

    if task == "explain":
        if previous is None:
            raise ValueError("Play a move first, then I can explain it.")
        review = await review_move(engines, cfg, previous, moves[-1])
        notes = [history_text(start, moves), "Position before the move:",
                 *position_block(previous), *review_block(review, evidence)]
        praise = review.loss < grading.INACCURACY
        if review.best != review.move:
            arrows = [{"uci": review.move.uci(), "color": "red"},
                      {"uci": review.best.uci(), "color": "green"}]
        else:
            arrows = [{"uci": review.move.uci(), "color": "green"}]
    else:
        lines, arrows = await lines_block(engines, cfg, board, evidence)
        notes += lines
        notes += facts.position_facts(board)
        if task == "ask":
            asked = mentioned_moves(question, board)
            for move in asked:
                review = await review_move(engines, cfg, board, move)
                notes += ["", f"The student asks about {review.san}, not yet played:",
                          *review_block(review, evidence)]
            if previous is not None and not asked:
                review = await review_move(engines, cfg, previous, moves[-1])
                notes += ["", "About the previous move:", *review_block(review, evidence)]

    return Brief(facts="\n".join(notes), evidence=evidence, arrows=arrows, praise=praise)


def build_messages(brief: Brief, task: str, level: str, question: str = "",
                   history: list[dict] | None = None) -> list[dict]:
    system = SYSTEM.format(level=LEVELS.get(level, LEVELS["intermediate"]))
    if task == "explain" and brief.praise:
        task = "praise"
    request = TASKS.get(task, TASKS["ask"])
    if question:
        request += f"\n\nStudent: {question}"
    past = [{"role": m["role"], "content": m["content"]}
            for m in (history or [])[-6:] if m.get("role") in ("user", "assistant")]
    return [
        {"role": "system", "content": system},
        *past,
        {"role": "user", "content": f"FACTS\n{brief.facts}\n\nTASK\n{request}"},
    ]
