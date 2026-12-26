"""HTTP and WebSocket API, plus the static frontend."""

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import chess
import chess.engine
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import coach, course, facts, games, grading, llm
from .config import ROOT, load_config
from .engine import Engines
from .review import review_game, review_move
from .store import Store

cfg = load_config()
engines = Engines(cfg.engines)
store = Store(cfg.data_dir)
library = course.Library()


@asynccontextmanager
async def lifespan(_app):
    yield
    await engines.close()


app = FastAPI(lifespan=lifespan)
# Only answer to our own host names, so other websites cannot reach the app
# through DNS rebinding. Set CHESS_ALLOWED_HOSTS to serve it on a network.
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"] + [
    h.strip() for h in os.environ.get("CHESS_ALLOWED_HOSTS", "").split(",") if h.strip()
]
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)


def error(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


@app.exception_handler(ValueError)
async def bad_request(_request: Request, exc: ValueError):
    return error(str(exc))


@app.exception_handler(RuntimeError)
async def unavailable(_request: Request, exc: RuntimeError):
    return error(str(exc), 503)


def ndjson(events):
    """Stream events one JSON object per line, reporting failures in-band."""
    async def body():
        try:
            async for event in events:
                yield json.dumps(event) + "\n"
        except (ValueError, RuntimeError, OSError, llm.LLMError,
                chess.engine.EngineError) as exc:
            yield json.dumps({"type": "error", "message": str(exc)}) + "\n"
    return StreamingResponse(body(), media_type="application/x-ndjson")


class Position(BaseModel):
    start_fen: str = chess.STARTING_FEN
    moves: list[str] = Field(default_factory=list, max_length=1000)


@app.get("/api/meta")
async def meta():
    installed = await llm.list_models(cfg)
    return {
        "engines": [{"id": k, "label": v.get("label", k)} for k, v in cfg.engines.items()],
        "ollama": installed is not None,
        "models": installed or [],
        "default_model": llm.default_model(cfg, installed or []),
    }


@app.post("/api/position")
async def position(req: Position):
    _, board, moves = games.replay(req.start_fen, req.moves)
    result = games.position_json(board)
    if moves:
        before = board.copy()
        last = before.pop()
        result["san"] = before.san(last)
    return result


class Pgn(BaseModel):
    pgn: str = Field(max_length=200_000)


@app.post("/api/pgn")
def pgn(req: Pgn):
    return games.parse_pgn(req.pgn)


# --------------------------------------------------------------------- coach


class CoachRequest(Position):
    task: str = "ask"
    question: str = Field(default="", max_length=2000)
    level: str = "intermediate"
    model: str | None = None
    think: bool = False
    history: list[dict] = Field(default_factory=list)


async def explain(brief: coach.Brief, messages: list[dict], model: str | None, think: bool):
    """Stream the model's answer, then what checking it found."""
    if not model:
        yield {"type": "error", "message": "No language model available. The facts above "
               "come from the engine and are still valid."}
        return
    text, announced = "", False
    async for kind, chunk in llm.chat(cfg, model, messages, think):
        if kind == "thinking":
            if not announced:
                announced = True
                yield {"type": "thinking"}
        else:
            text += chunk
            yield {"type": "token", "text": chunk}
    yield {"type": "done", **brief.evidence.check(text, brief.facts)}


async def pick_model(requested: str | None) -> str | None:
    return requested or llm.default_model(cfg, await llm.list_models(cfg) or [])


@app.post("/api/coach")
async def coach_endpoint(req: CoachRequest):
    start, _, moves = games.replay(req.start_fen, req.moves)

    async def events():
        yield {"type": "status", "text": "Analysing with the engine..."}
        brief = await coach.build_brief(engines, cfg, req.task, start, moves, req.question)
        yield {"type": "facts", "facts": brief.facts, "arrows": brief.arrows}
        messages = coach.build_messages(brief, req.task, req.level, req.question, req.history)
        async for event in explain(brief, messages, await pick_model(req.model), req.think):
            yield event

    return ndjson(events())


class ThinkRequest(CoachRequest):
    choice: str                                   # the move the student would play
    threat: str = Field(default="", max_length=500)
    forcing: str = Field(default="", max_length=500)
    worst: str = Field(default="", max_length=500)
    candidates: str = Field(default="", max_length=500)


@app.post("/api/think")
async def think_first(req: ThinkRequest):
    start, board, moves = games.replay(req.start_fen, req.moves)
    choice = chess.Move.from_uci(req.choice)
    if choice not in board.legal_moves:
        raise ValueError("Choose a legal move on the board first.")

    async def events():
        yield {"type": "status", "text": "Checking your thinking..."}
        brief = await coach.build_brief(engines, cfg, "best", start, moves)
        review = await review_move(engines, cfg, board, choice)
        seen = facts.candidate_moves(board)
        # threats() reports the side not to move, which here is the opponent.
        their_threats = ["You are in check."] if board.is_check() else facts.threats(board)
        yield {
            "type": "reveal",
            "threats": their_threats,
            "checks": seen["checks"],
            "captures": seen["captures"],
            "choice": review.san,
            "grade": review.grade,
            "best": review.best_san,
            "eval": grading.eval_text(review.score_before),
            "arrows": brief.arrows,
        }
        extra = [
            "",
            f"Opponent's threats before the student's move: {'; '.join(their_threats) or 'none found'}.",
            f"Checks the student had: {', '.join(seen['checks']) or 'none'}.",
            f"Captures the student had: {', '.join(seen['captures']) or 'none'}.",
            "",
            "The student's chosen move:",
            *coach.review_block(review, brief.evidence),
            "",
            "SCORECARD",
            *coach.scorecard(board, review, req.threat, req.forcing, req.candidates),
        ]
        brief.facts += "\n" + "\n".join(extra)
        answers = "\n".join(
            f"{label}: {value.strip() or '(left blank)'}" for label, value in (
                ("Their threat", req.threat), ("My checks and captures", req.forcing),
                ("My worst piece", req.worst), ("Candidate moves", req.candidates),
                ("My choice", review.san))
        )
        yield {"type": "facts", "facts": brief.facts, "arrows": brief.arrows}
        messages = coach.build_messages(brief, "think", req.level, "My thinking:\n" + answers)
        async for event in explain(brief, messages, await pick_model(req.model), req.think):
            yield event

    return ndjson(events())


# ------------------------------------------------------- review and training


class ReviewRequest(Position):
    puzzles_for: str = "both"      # "white", "black", "both" or "none"


@app.post("/api/review")
async def review(req: ReviewRequest):
    start, _, moves = games.replay(req.start_fen, req.moves)
    if not moves:
        raise ValueError("Load or play a game first.")

    async def events():
        added = 0
        async for event in review_game(engines, cfg, start, moves):
            wanted = req.puzzles_for in ("both", event.get("color"))
            if event["type"] == "ply" and wanted and event.get("tags"):
                added += store.add(event["fen_before"], event["uci"], event["best_san"],
                                   event["loss"], event["tags"])
            if event["type"] == "summary":
                event["puzzles_added"] = added
            yield event

    return ndjson(events())


@app.get("/api/train/next")
def train_next():
    puzzle = store.next_due()
    if puzzle is None:
        return {"puzzle": None, **store.stats()}
    board = chess.Board(puzzle["fen"])
    return {
        "puzzle": {
            "id": puzzle["id"],
            "played": board.san(chess.Move.from_uci(puzzle["played"])),
            **games.position_json(board),
        },
        **store.stats(),
    }


class Answer(BaseModel):
    id: int
    uci: str


@app.post("/api/train/answer")
async def train_answer(req: Answer):
    puzzle = store.get(req.id)
    if puzzle is None:
        return error("That puzzle no longer exists.", 404)
    board = chess.Board(puzzle["fen"])
    move = chess.Move.from_uci(req.uci)
    if move not in board.legal_moves:
        return error("Illegal move.")
    result = await review_move(engines, cfg, board, move)
    solved = result.loss < grading.INACCURACY
    days = store.record(req.id, solved)
    return {"solved": solved, "grade": result.grade, "san": result.san,
            "best": result.best_san, "best_uci": result.best.uci(), "days": days,
            "tags": json.loads(puzzle["tags"])}


# ------------------------------------------------------------------ courses


def find_course(course_id: str) -> course.Course:
    try:
        return library.get(course_id)
    except course.CourseError as exc:
        raise ValueError(str(exc)) from exc


@app.get("/api/courses")
def list_courses():
    return {"courses": [course.summary_json(c, store.course_rows(c.id))
                        for c in library.courses().values()]}


@app.get("/api/courses/{course_id}")
def get_course(course_id: str):
    found = find_course(course_id)
    return course.summary_json(found, store.course_rows(found.id))


@app.get("/api/courses/{course_id}/{chapter_id}")
def get_chapter(course_id: str, chapter_id: str):
    found = find_course(course_id)
    chapter = next((c for c in found.chapters if c.id == chapter_id), None)
    if chapter is None:
        return error("No such chapter.", 404)
    return course.chapter_json(found, chapter, store.course_rows(found.id))


class StageResult(BaseModel):
    line: str
    stage: str
    hints: int = 0
    mistakes: int = 0


@app.post("/api/courses/{course_id}/progress")
def course_progress(course_id: str, req: StageResult):
    found = find_course(course_id)
    if req.line not in {line.key for line in found.lines}:
        return error("No such variation.", 404)
    rows = store.course_rows(found.id)
    accepted, reason = course.judge_stage(rows.get(req.line), req.stage, req.hints, req.mistakes)
    if accepted:
        store.course_mark(found.id, req.line, req.stage, time.time())
        rows = store.course_rows(found.id)
    return {"accepted": accepted, "reason": reason,
            "course": course.summary_json(found, rows),
            "line": {"done": course.stages_done(rows.get(req.line)),
                     "memorize_in": round(course.memorize_wait(rows.get(req.line), time.time()))}}


class MoveCheck(Position):
    uci: str


@app.post("/api/courses/grade")
async def grade_course_move(req: MoveCheck):
    """Rate a move the course does not contain, for either side.

    Says how good the move is, who is better afterwards and what a good reply
    would be, so the chat can say something honest about it.
    """
    _, board, _ = games.replay(req.start_fen, req.moves)
    move = chess.Move.from_uci(req.uci)
    if move not in board.legal_moves:
        return error("Illegal move.")
    san = board.san(move)
    after = board.copy()
    after.push(move)
    result = {"san": san, "uci": req.uci, "grade": None, "eval": None, "reply": None,
              "reply_uci": None, "best": None}
    if after.is_checkmate():
        return {**result, "grade": "best", "eval": "checkmate"}
    if not engines.specs or after.is_game_over():
        return {**result, "eval": "a draw" if after.is_game_over() else None}
    limits = {"depth": 12, "time": 0.35, "role": "course"}
    best_info = (await engines.analyse(board, **limits))[0]
    best = best_info["pv"][0]
    reply_info = (await engines.analyse(after, **limits))[0]
    reply = reply_info["pv"][0]
    loss = 0.0 if move == best else max(
        0.0, grading.win_percent(best_info["score"], board.turn)
        - grading.win_percent(reply_info["score"], board.turn))
    return {**result, "grade": grading.classify(loss, move == best), "loss": round(loss, 1),
            "best": board.san(best), "best_uci": best.uci(),
            "eval": grading.eval_text(reply_info["score"]),
            "reply": after.san(reply), "reply_uci": reply.uci()}


# ------------------------------------------------------------- live analysis


def format_line(board: chess.Board, info: chess.engine.InfoDict) -> dict | None:
    pv, score = info.get("pv"), info.get("score")
    if not pv or score is None:
        return None
    try:
        san = board.variation_san(pv[:14])
    except (ValueError, AssertionError):
        return None
    return {"rank": info.get("multipv", 1), "depth": info.get("depth", 0), "san": san,
            "uci": pv[0].uci(), "win": grading.win_percent(score, chess.WHITE),
            **grading.score_json(score)}


async def live_analysis(ws: WebSocket, request: dict) -> None:
    request_id = request.get("id")
    try:
        _, board, _ = games.replay(request["start_fen"], request["moves"])
        if board.is_game_over():
            await ws.send_json({"type": "analysis", "id": request_id, "lines": [],
                                "over": True})
            return
        name = request.get("engine") or engines.default
        async with engines.lock("live", name):
            engine = await engines.get("live", name)
            lines: dict[int, dict] = {}
            clock = asyncio.get_running_loop().time
            sent = 0.0
            with await engine.analysis(
                board, chess.engine.Limit(depth=30),
                multipv=min(cfg.multipv, board.legal_moves.count()),
            ) as analysis:
                async for info in analysis:
                    line = format_line(board, info)
                    if line and not (info.get("lowerbound") or info.get("upperbound")):
                        lines[line["rank"]] = line
                    if lines and clock() - sent > 0.3:
                        sent = clock()
                        await ws.send_json({"type": "analysis", "id": request_id,
                                            "lines": [lines[k] for k in sorted(lines)]})
            await ws.send_json({"type": "analysis", "id": request_id,
                                "lines": [lines[k] for k in sorted(lines)]})
    except (ValueError, KeyError, RuntimeError, OSError, chess.engine.EngineError) as exc:
        try:
            await ws.send_json({"type": "error", "id": request_id, "message": str(exc)})
        except (RuntimeError, WebSocketDisconnect):
            pass


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    origin = ws.headers.get("origin")
    if origin and urlsplit(origin).netloc != ws.headers.get("host"):
        await ws.close(code=1008)
        return
    await ws.accept()
    task: asyncio.Task | None = None

    async def stop():
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    try:
        while True:
            message = await ws.receive_json()
            await stop()
            task = None
            if message.get("type") == "analyze":
                task = asyncio.create_task(live_analysis(ws, message))
    except (WebSocketDisconnect, RuntimeError, ValueError):
        pass
    finally:
        await stop()


app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
