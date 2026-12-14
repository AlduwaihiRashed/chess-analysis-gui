# Chess Coach

A chess analysis board that teaches you how to think about a position. It runs
entirely on your computer: Stockfish does the calculating, and a small language
model in [ollama](https://ollama.com) puts the findings into plain English.

## Quick start

You need Python 3.11+ and, for the coach's explanations,
[ollama](https://ollama.com).

```bash
ollama pull gemma4:e4b      # or a smaller model, see below
git clone <this-repo>
cd chess-analysis-gui
python run.py               # opens http://127.0.0.1:8000
```

The first start installs the Python packages into `.venv` and, if you have no
Stockfish, downloads the official release into `engines/`. There is no build
step and no Node. Without ollama you still get the board, engine, game review,
puzzles and the facts the coach would have used.

## What you can do

- **Explain last move.** What happened, why, what was better, and a question to
  ask yourself during your next game.
- **Ask anything**, such as "why not Nf3?". Moves you name are analysed too.
- **Think first.** Say what your opponent threatens, which checks and captures
  you have and what you would play. Then see what you missed.
- **Game review.** Import a PGN, find the mistakes and see accuracy for both
  sides.
- **Train.** Your mistakes come back as puzzles, spaced further apart each time
  you solve them.
- Variations, PGN import and export, arrows (right-drag), keyboard navigation.

## How the coach avoids making things up

Small models cannot read a chess board reliably, so they are not asked to.

1. Stockfish analyses the position before and after the move.
2. The program works out the facts: what is attacked or undefended, forks,
   pins, threats, captures in the main line, king safety, pawn structure.
3. The model only explains those facts.
4. The answer is checked, and moves that are illegal or pieces that are not
   there are flagged.

**It can still be wrong.** The check catches invented moves and pieces, not bad
reasoning. Open "What the engine and the program found" under any answer to see
exactly what the model was given.

## Choosing a model

Any ollama model works; pick one in the coach panel. You can also use an
OpenAI-compatible server such as llama.cpp or LM Studio. Set `llm_url` in
`config.json` (or the `CHESS_LLM_URL` environment variable) and its models
appear in the same list:

```json
{ "llm_url": "http://127.0.0.1:8080/v1" }
```
 To compare the ones you
have on your own hardware:

```bash
.venv/bin/python scripts/eval_models.py     # writes eval-report.md
```

On a laptop with a 6 GB GPU, `gemma4:e4b` (the default) answered in about 11
seconds and `gemma4:e2b` in about 6.

## Configuration

None is required. To change engine paths, search depth or the ollama address,
copy `config.example.json` to `config.json`. `OLLAMA_URL` and `STOCKFISH_PATH`
environment variables also work.

Puzzles and progress are stored in `data/coach.db`.

## Running it on a server

The app has **no login**, so only expose it to a network you trust. Name the
address you will type in the browser, or requests are refused:

```bash
CHESS_ALLOWED_HOSTS=192.168.1.20 python run.py --host 0.0.0.0 --no-browser
```

## Development

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

```
chess_coach/
  app.py       HTTP and WebSocket API
  facts.py     what is true about a position
  review.py    grading moves and games
  coach.py     facts and prompts for each question
  verify.py    checking the model's answer
  llm.py       ollama client
  engine.py    UCI engine processes
  store.py     puzzles (SQLite)
static/        plain HTML, CSS and JavaScript modules
```

## Licence

GPL-3.0-or-later. The board is
[chessground](https://github.com/lichess-org/chessground) (GPL-3.0) and the
pieces are Colin Burnett's cburnett set, both as used by lichess.
