"""Positions, move lists and PGN."""

import io

import chess
import chess.pgn

MAX_PGN_NODES = 4000


def replay(start_fen: str, moves: list[str]) -> tuple[chess.Board, chess.Board, list[chess.Move]]:
    """Return (start, current, moves), raising ValueError for anything illegal."""
    start = chess.Board(start_fen)
    if not start.is_valid():
        raise ValueError("That FEN is not a legal position.")
    board = start.copy()
    parsed = []
    for uci in moves:
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            raise ValueError(f"Illegal move: {uci}")
        board.push(move)
        parsed.append(move)
    return start, board, parsed


def position_json(board: chess.Board) -> dict:
    dests: dict[str, list[str]] = {}
    for move in board.legal_moves:
        targets = dests.setdefault(chess.square_name(move.from_square), [])
        name = chess.square_name(move.to_square)
        if name not in targets:
            targets.append(name)
    return {
        "fen": board.fen(),
        "turn": "white" if board.turn else "black",
        "dests": dests,
        "check": board.is_check(),
        "result": board.result() if board.is_game_over() else None,
    }


def parse_pgn(text: str) -> dict:
    """Parse the first game of a PGN, keeping its variations."""
    game = chess.pgn.read_game(io.StringIO(text))
    if game is None:
        raise ValueError("No game found in that text.")
    if game.errors:
        raise ValueError(f"Could not read the PGN: {game.errors[0]}")
    start = game.board()
    count = 0

    def children(node, board):
        nonlocal count
        result = []
        for child in node.variations:
            count += 1
            if count > MAX_PGN_NODES:
                raise ValueError("That game is too large.")
            san = board.san(child.move)
            board.push(child.move)
            result.append({"uci": child.move.uci(), "san": san, "fen": board.fen(),
                           "children": children(child, board)})
            board.pop()
        return result

    try:
        tree = children(game, start.copy())
    except RecursionError as exc:
        raise ValueError("That game is too long.") from exc
    if not tree:
        raise ValueError("No moves found in that text.")
    headers = {k: v for k, v in game.headers.items() if v and v != "?"}
    return {"start_fen": start.fen(), "headers": headers, "children": tree}
