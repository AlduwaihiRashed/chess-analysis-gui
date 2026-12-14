"""Check the model's text against what is actually on the board.

This catches invented moves and pieces on the wrong squares. It cannot judge
whether the reasoning is good.
"""

import re

import chess

SAN_RE = re.compile(
    r"(?<![A-Za-z0-9-])(O-O-O|O-O|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8](?:=[QRBN])?"
    r"|[a-h][18]=[QRBN])[+#]?(?![A-Za-z0-9])"
)
PAWN_RE = re.compile(r"\d+\.(?:\.\.)? ?([a-h][1-8])(?![A-Za-z0-9])")
CLAIM_RE = re.compile(r"\b(pawn|knight|bishop|rook|queen|king) (?:on|at) ([a-h][1-8])\b", re.I)


def strip(san: str) -> str:
    return san.rstrip("+#!?")


class Evidence:
    """Every position and move that the facts given to the model came from."""

    def __init__(self):
        self.moves: dict[str, dict] = {}       # SAN -> where it can be shown
        self.pieces: set[tuple[int, int]] = set()
        self.legal: set[str] = set()

    def add_position(self, board: chess.Board) -> None:
        self.pieces |= {(p.piece_type, sq) for sq, p in board.piece_map().items()}
        self.legal |= {strip(board.san(m)) for m in board.legal_moves}

    def add_line(self, board: chess.Board, pv: list[chess.Move], plies: int = 8) -> None:
        probe = board.copy(stack=False)
        self.add_position(probe)
        for move in pv[:plies]:
            self.moves.setdefault(strip(probe.san(move)),
                                  {"fen": probe.fen(), "uci": move.uci()})
            probe.push(move)
            self.pieces |= {(p.piece_type, sq) for sq, p in probe.piece_map().items()}

    def check(self, text: str, facts_text: str = "") -> dict:
        """Sort the moves in ``text`` into shown, unchecked and invalid."""
        in_facts = {strip(m.group(1)) for m in SAN_RE.finditer(facts_text)}
        shown, unchecked, invalid = {}, [], []
        for match in SAN_RE.finditer(text):
            san = match.group(1)
            if san in self.moves:
                shown[san] = self.moves[san]
            elif san in in_facts:
                continue
            elif san in self.legal:
                unchecked.append(san)
            else:
                invalid.append(san)
        # A bare square is only a move when it carries a move number.
        for match in PAWN_RE.finditer(text):
            if match.group(1) in self.moves:
                shown[match.group(1)] = self.moves[match.group(1)]
        wrong = []
        for match in CLAIM_RE.finditer(text):
            kind = chess.PIECE_NAMES.index(match.group(1).lower())
            if (kind, chess.parse_square(match.group(2).lower())) not in self.pieces:
                wrong.append(match.group(0))
        return {
            "shown": shown,
            "unchecked": sorted(set(unchecked)),
            "invalid": sorted(set(invalid)),
            "wrong_claims": sorted(set(wrong)),
        }
