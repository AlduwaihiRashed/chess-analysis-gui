"""Compare installed ollama models on the coaching task.

    python scripts/eval_models.py                     # every installed model
    python scripts/eval_models.py gemma4:e4b -o out.md

The automatic score only catches invented moves and pieces, missing sections and
speed. Read the answers in the report to judge whether the teaching is any good.
"""

import argparse
import asyncio
import re
import sys
import time
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chess_coach import coach, llm  # noqa: E402
from chess_coach.config import load_config  # noqa: E402
from chess_coach.engine import Engines  # noqa: E402

# (name, moves from the start; the last move is the one to explain)
CASES = [
    ("fork on f7 allowed", "e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 h6"),
    ("mate in one allowed", "e4 e5 Qh5 Nc6 Bc4 Nf6"),
    ("queen left hanging", "e4 e5 Nf3 Nc6 d4 exd4 Nxd4 Qh4 Nc3 Bb4 Qd3 Qxe4+ Be3 Qxg2"),
    ("queen out early", "e4 e5 Qf3"),
    ("Englund trap", "d4 e5 dxe5 Nc6 Nf3 Qe7 Bf4 Qb4+ Bd2 Qxb2 Bc3"),
    ("free pawn taken", "e4 d5 exd5"),
    ("good developing move", "e4 e5 Nf3 Nc6 Bb5"),
    ("weakening the king", "f3 e5 g4"),
]
HEADINGS = ["What happened", "Why", "Ask yourself"]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("models", nargs="*")
    parser.add_argument("-o", "--output", default="eval-report.md")
    args = parser.parse_args()

    cfg = load_config()
    engines = Engines(cfg.engines)
    models = args.models or await llm.list_models(cfg)
    if not models:
        sys.exit("No models found. Is ollama running?")

    briefs = []
    for name, line in CASES:
        board, moves = chess.Board(), []
        for san in line.split():
            moves.append(board.push_san(san))
        briefs.append((name, line, await coach.build_brief(
            engines, cfg, "explain", chess.Board(), moves)))
    await engines.close()

    rows, answers = [], []
    for model in models:
        illegal = claims = sections = words = 0
        seconds = first = 0.0
        for name, line, brief in briefs:
            messages = coach.build_messages(brief, "explain", "intermediate")
            start, text, first_token = time.time(), "", None
            async for kind, chunk in llm.chat(cfg, model, messages):
                if kind == "token":
                    first_token = first_token or time.time() - start
                    text += chunk
            seconds += time.time() - start
            first += first_token or 0
            result = brief.evidence.check(text, brief.facts)
            illegal += len(result["invalid"])
            claims += len(result["wrong_claims"])
            sections += sum(bool(re.search(h, text, re.I)) for h in HEADINGS)
            words += len(text.split())
            answers.append(f"### {model}: {name}\n`{line}`\n\n{text}\n\nFlags: "
                           f"illegal={result['invalid']} wrong={result['wrong_claims']} "
                           f"unchecked={result['unchecked']}\n")
            print(f"{model:14} {name:24} {time.time() - start:5.1f}s", flush=True)
        n = len(briefs)
        rows.append(f"| {model} | {illegal} | {claims} | {sections}/{n * len(HEADINGS)} "
                    f"| {words // n} | {first / n:.1f} | {seconds / n:.1f} |")

    table = "\n".join([
        "| Model | Illegal moves | Wrong piece claims | Sections | Words | First token s | Total s |",
        "|---|---|---|---|---|---|---|", *rows])
    Path(args.output).write_text(f"# Model comparison\n\n{table}\n\n" + "\n".join(answers))
    print(table)


if __name__ == "__main__":
    asyncio.run(main())
