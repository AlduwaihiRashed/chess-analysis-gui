#!/usr/bin/env python3
"""Check a course against Stockfish, to catch chess mistakes in what was written.

    python scripts/check_course.py [course-id] [--depth 14]

For every move the player makes, the position after it must not be clearly
worse for the player. At the end of every variation the player must not be
worse, and in a trap the player must be clearly better. Comment coverage is
reported too.
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import chess
import chess.engine

from chess_coach import course as courses
from chess_coach.config import load_config
from chess_coach.grading import win_percent


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("course", nargs="?")
    parser.add_argument("--depth", type=int, default=14)
    parser.add_argument("--chapter")
    args = parser.parse_args()
    cfg = load_config()
    if not cfg.engines:
        sys.exit("No engine found. Run: python scripts/get_stockfish.py")
    lib = courses.Library()
    wanted = [lib.get(args.course)] if args.course else list(lib.courses().values())
    _, engine = await chess.engine.popen_uci(next(iter(cfg.engines.values()))["path"])
    await engine.configure({"Hash": 256})
    cache: dict[str, float] = {}
    problems = 0

    async def score(board: chess.Board, player: bool) -> float:
        key = board.fen() + str(player)
        if key not in cache:
            info = await engine.analyse(board, chess.engine.Limit(depth=args.depth))
            cache[key] = win_percent(info["score"], player)
        return cache[key]

    for course in wanted:
        player = course.side == "white"
        total = commented = 0
        for chapter in course.chapters:
            if args.chapter and chapter.id != args.chapter:
                continue
            seen: set[str] = set()

            async def walk(node, board, trail, trap):
                nonlocal problems, total, commented
                for kid in courses.study_children(node, player):
                    move = chess.Move.from_uci(kid.uci)
                    step = f"{(kid.ply + 1) // 2}{'.' if kid.by_white else '...'}{board.san(move)}"
                    board.push(move)
                    is_trap = trap or kid.kind == "trap"
                    if kid.by_white != player:
                        total += 1
                        commented += bool(kid.comment)
                    fen = board.fen()
                    if fen not in seen:
                        seen.add(fen)
                        win = await score(board, player)
                        if kid.by_white == player and win < 35:
                            problems += 1
                            print(f"{chapter.id}: {trail} {step}: the player's own move scores {win:.0f}%")
                        if not kid.children and not is_trap and win < 38:
                            problems += 1
                            print(f"{chapter.id}: {trail} {step}: line ends at {win:.0f}%, not equal")
                        if not kid.children and is_trap and win < 52:
                            problems += 1
                            print(f"{chapter.id}: {trail} {step}: trap ends at only {win:.0f}%")
                    await walk(kid, board, f"{trail} {step}".strip(), is_trap)
                    board.pop()

            await walk(chapter.root, chess.Board(), "", False)
            print(f"checked {chapter.id}: {len(chapter.lines)} variations")
        print(f"{course.id}: {commented}/{total} opponent moves have a comment")
    await engine.quit()
    print("problems:", problems)
    return 1 if problems else 0


sys.exit(asyncio.run(main()))
