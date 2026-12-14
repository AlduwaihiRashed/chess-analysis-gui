"""Deterministic facts about a position.

Small language models cannot read a board reliably, so everything that can be
computed is computed here and handed to the model as plain sentences.
"""

import chess

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
          chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
NAMES = chess.PIECE_NAMES


def side(color: chess.Color) -> str:
    return "White" if color == chess.WHITE else "Black"


def piece_at(board: chess.Board, square: chess.Square) -> str:
    piece = board.piece_at(square)
    return f"{side(piece.color)} {NAMES[piece.piece_type]} on {chess.square_name(square)}"


def _value_on(board: chess.Board, square: chess.Square) -> int:
    kind = board.piece_type_at(square)
    return VALUES[kind] if kind else 0


def see(board: chess.Board, move: chess.Move) -> int:
    """Static exchange evaluation: material won by capturing, in pawns."""
    gained = 1 if board.is_en_passant(move) else _value_on(board, move.to_square)
    if move.promotion:
        gained += VALUES[move.promotion] - 1
    after = board.copy(stack=False)
    after.push(move)
    replies = [m for m in after.legal_moves
               if m.to_square == move.to_square and after.is_capture(m)]
    if not replies:
        return gained
    reply = min(replies, key=lambda m: VALUES[after.piece_type_at(m.from_square)])
    return gained - max(0, see(after, reply))


def winnable_pieces(board: chess.Board) -> list[tuple[chess.Square, int, chess.Move]]:
    """Enemy pieces the side to move can capture with a material profit."""
    best: dict[chess.Square, tuple[int, chess.Move]] = {}
    for move in board.legal_moves:
        if not board.is_capture(move) or board.is_en_passant(move):
            continue
        gain = see(board, move)
        if gain > 0 and gain > best.get(move.to_square, (0, None))[0]:
            best[move.to_square] = (gain, move)
    return sorted(((sq, g, m) for sq, (g, m) in best.items()), key=lambda x: -x[1])


def flipped(board: chess.Board) -> chess.Board | None:
    """The same position with the other side to move, if that is legal."""
    if board.is_check():
        return None
    other = board.copy(stack=False)
    other.turn = not other.turn
    other.ep_square = None
    return other if other.is_valid() else None


def threats(board: chess.Board) -> list[str]:
    """What the side that just moved would do if it could move again."""
    probe = flipped(board)
    if probe is None:
        return []
    found = []
    for move in probe.legal_moves:
        probe.push(move)
        mate = probe.is_checkmate()
        probe.pop()
        if mate:
            found.append(f"{side(probe.turn)} threatens checkmate with {probe.san(move)}")
            break
    for square, gain, move in winnable_pieces(probe)[:3]:
        found.append(
            f"{side(probe.turn)} threatens {probe.san(move)}, winning the "
            f"{piece_at(probe, square)} (net {points(gain)})"
        )
    return found


def forks(board: chess.Board, square: chess.Square) -> list[str]:
    """Valuable targets attacked at once by the piece on ``square``."""
    piece = board.piece_at(square)
    if piece is None:
        return []
    targets = []
    for target in board.attacks(square):
        victim = board.piece_at(target)
        if victim is None or victim.color == piece.color:
            continue
        undefended = not board.attackers(victim.color, target)
        if (victim.piece_type == chess.KING or undefended
                or VALUES[victim.piece_type] > VALUES[piece.piece_type]):
            targets.append(piece_at(board, target))
    return targets if len(targets) >= 2 else []


def pins(board: chess.Board, color: chess.Color) -> list[str]:
    return [
        f"the {piece_at(board, sq)} is pinned to its king and cannot move freely"
        for sq, piece in board.piece_map().items()
        if piece.color == color and piece.piece_type != chess.KING and board.is_pinned(color, sq)
    ]


def points(n: int) -> str:
    return f"{n} point" if n == 1 else f"{n} points"


def material(board: chess.Board) -> int:
    """White's material minus Black's, in pawns."""
    return sum(
        (VALUES[p.piece_type] if p.color else -VALUES[p.piece_type])
        for p in board.piece_map().values() if p.piece_type != chess.KING
    )


def material_text(board: chess.Board) -> str:
    diff = material(board)
    if diff == 0:
        return "Material is equal."
    return f"{side(diff > 0)} is ahead in material by {points(abs(diff))}."


def piece_list(board: chess.Board, color: chess.Color) -> str:
    parts = []
    for kind in (chess.KING, chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN):
        squares = sorted(chess.square_name(s) for s in board.pieces(kind, color))
        if squares:
            plural = "s" if len(squares) > 1 else ""
            parts.append(f"{NAMES[kind]}{plural} {', '.join(squares)}")
    return f"{side(color)}: " + "; ".join(parts)


def pawn_structure(board: chess.Board, color: chess.Color) -> list[str]:
    pawns = board.pieces(chess.PAWN, color)
    enemy = board.pieces(chess.PAWN, not color)
    files = [chess.square_file(s) for s in pawns]
    doubled, isolated, passed = set(), [], []
    for square in pawns:
        file, rank = chess.square_file(square), chess.square_rank(square)
        name = chess.square_name(square)
        if files.count(file) > 1:
            doubled.add(chess.FILE_NAMES[file])
        if not any(f in files for f in (file - 1, file + 1)):
            isolated.append(name)
        ahead = (lambda r: r > rank) if color else (lambda r: r < rank)
        if not any(abs(chess.square_file(e) - file) <= 1 and ahead(chess.square_rank(e))
                   for e in enemy):
            passed.append(name)
    notes = []
    for label, items in (("doubled pawns on file", sorted(doubled)),
                         ("isolated pawns", sorted(isolated)),
                         ("passed pawns", sorted(passed))):
        if items:
            notes.append(f"{side(color)} has {label} {', '.join(items)}")
    return notes


def phase(board: chess.Board) -> str:
    heavy = sum(VALUES[p.piece_type] for p in board.piece_map().values()
                if p.piece_type not in (chess.PAWN, chess.KING))
    if heavy <= 20:
        return "endgame"
    return "opening" if board.fullmove_number <= 10 else "middlegame"


def king_safety(board: chess.Board, color: chess.Color) -> list[str]:
    if phase(board) == "endgame":
        return []
    king = board.king(color)
    file = chess.square_file(king)
    notes = []
    home = chess.E1 if color else chess.E8
    if king == home:
        can = board.has_castling_rights(color)
        notes.append(f"{side(color)}'s king is still in the centre"
                     + (" and can still castle" if can else " and can no longer castle"))
    own = board.pieces(chess.PAWN, color)
    open_files = [chess.FILE_NAMES[f] for f in (file - 1, file, file + 1)
                  if 0 <= f < 8 and not any(chess.square_file(s) == f for s in own)]
    if open_files:
        notes.append(f"{side(color)}'s king has no friendly pawn on file(s) {', '.join(open_files)}")
    return notes


def development(board: chess.Board, color: chess.Color) -> list[str]:
    if phase(board) != "opening":
        return []
    rank = 0 if color else 7
    waiting = []
    for file, kind in ((1, chess.KNIGHT), (2, chess.BISHOP), (5, chess.BISHOP), (6, chess.KNIGHT)):
        square = chess.square(file, rank)
        if board.piece_at(square) == chess.Piece(kind, color):
            waiting.append(f"{NAMES[kind]} on {chess.square_name(square)}")
    if not waiting:
        return []
    return [f"{side(color)} has not yet developed: {', '.join(waiting)}"]


def describe_move(board: chess.Board, move: chess.Move) -> str:
    """One sentence saying what a move physically does."""
    mover = side(board.turn)
    if board.is_castling(move):
        wing = "kingside" if board.is_kingside_castling(move) else "queenside"
        text = f"{mover} castles {wing}"
    else:
        piece = NAMES[board.piece_type_at(move.from_square)]
        text = (f"{mover} moves the {piece} from {chess.square_name(move.from_square)} "
                f"to {chess.square_name(move.to_square)}")
        if board.is_en_passant(move):
            text += ", capturing a pawn en passant"
        elif board.is_capture(move):
            text += f", capturing a {NAMES[board.piece_type_at(move.to_square)]}"
        if move.promotion:
            text += f", promoting to a {NAMES[move.promotion]}"
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        text += ", giving checkmate"
    elif after.is_check():
        text += ", giving check"
    else:
        forked = forks(after, move.to_square)
        if forked and see_safe(board, move):
            text += f", attacking at once: {' and '.join(forked)}"
    return text + "."


def see_safe(board: chess.Board, move: chess.Move) -> bool:
    """True if moving there does not lose material to an immediate capture."""
    after = board.copy(stack=False)
    after.push(move)
    gained = _value_on(board, move.to_square)
    return all(gained - see(after, reply) >= 0
               for reply in after.legal_moves
               if reply.to_square == move.to_square and after.is_capture(reply))


def line_outcome(board: chess.Board, pv: list[chess.Move], plies: int = 8) -> str | None:
    """What a line wins or loses, judged once the captures have stopped."""
    probe = board.copy(stack=False)
    start = material(probe)
    swing = 0
    for i, move in enumerate(pv):
        was_capture = probe.is_capture(move)
        probe.push(move)
        if probe.is_checkmate():
            return f"the line ends in checkmate by {side(not probe.turn)}"
        # Only count material after a quiet move, so trades are not half-done.
        if not was_capture and not probe.is_check():
            swing = material(probe) - start
            if i + 1 >= plies:
                break
    if swing == 0:
        return None
    return f"{side(swing > 0)} comes out {points(abs(swing))} of material ahead"


def line_captures(board: chess.Board, pv: list[chess.Move], plies: int = 6) -> str | None:
    """Who takes what in a line, in words, so the model need not decode notation."""
    probe = board.copy(stack=False)
    taken = []
    for move in pv[:plies]:
        if probe.is_capture(move):
            square = move.to_square
            kind = chess.PAWN if probe.is_en_passant(move) else probe.piece_type_at(square)
            taken.append(f"{side(probe.turn)} takes the {NAMES[kind]} on {chess.square_name(square)}")
        probe.push(move)
    return "; then ".join(taken) if taken else None


CENTRE = chess.SquareSet([chess.D4, chess.E4, chess.D5, chess.E5])


def move_ideas(board: chess.Board, move: chess.Move) -> list[str]:
    """What a move achieves: the reasons a good move is good."""
    mover = board.turn
    after = board.copy(stack=False)
    after.push(move)
    kind = board.piece_type_at(move.from_square)
    start, end = move.from_square, move.to_square
    ideas = []

    if board.is_castling(move):
        return ["it puts the king somewhere safer", "it brings a rook towards the centre"]
    home = 0 if mover else 7
    if kind in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(start) == home:
        ideas.append(f"it develops a {NAMES[kind]}")
        if board.has_castling_rights(mover):
            wing = (5, 6) if chess.square_file(start) > 3 else (1, 2, 3)
            if not any(after.piece_at(chess.square(f, home)) for f in wing):
                ideas.append("it clears the way to castle")

    if kind == chess.PAWN and end in CENTRE:
        ideas.append("it puts a pawn in the centre")
    elif kind != chess.KING:
        gained = [chess.square_name(s) for s in after.attacks(end) & CENTRE]
        if gained:
            ideas.append(f"it influences the central square(s) {', '.join(sorted(gained))}")

    for square in after.attacks(end):
        victim = after.piece_at(square)
        if victim and victim.color != mover and victim.piece_type != chess.KING:
            defended = bool(after.attackers(victim.color, square))
            state = "which is defended" if defended else "which is undefended"
            ideas.append(f"it attacks the {piece_at(after, square)}, {state}")

    # Own pieces that were attacked without enough defence and are safe now.
    probe = flipped(board)
    if probe is not None:
        endangered = {sq for sq, _, _ in winnable_pieces(probe)}
        still = {sq for sq, _, _ in winnable_pieces(after)}
        for square in sorted(endangered - still):
            if square == start and end not in still:
                ideas.append(f"it moves the threatened {NAMES[kind]} to safety")
            elif square != start:
                ideas.append(f"it protects the {piece_at(board, square)}, which was in danger")
    return ideas


def position_facts(board: chess.Board) -> list[str]:
    """Features of the current position, most urgent first."""
    notes = []
    mover = board.turn
    if board.is_check():
        notes.append(f"{side(mover)} is in check")
    for move in board.legal_moves:
        probe = board.copy(stack=False)
        probe.push(move)
        if probe.is_checkmate():
            notes.append(f"{side(mover)} can checkmate immediately with {board.san(move)}")
            break
    for square, gain, move in winnable_pieces(board)[:3]:
        notes.append(f"{side(mover)} can play {board.san(move)} and win the "
                     f"{piece_at(board, square)} (net {points(gain)})")
    notes += threats(board)
    for color in (chess.WHITE, chess.BLACK):
        notes += pins(board, color)
        notes += king_safety(board, color)
        notes += development(board, color)
        notes += pawn_structure(board, color)
    return notes


def candidate_moves(board: chess.Board) -> dict[str, list[str]]:
    """Checks and captures available to the side to move."""
    checks, captures = [], []
    for move in board.legal_moves:
        if board.gives_check(move):
            checks.append(board.san(move))
        if board.is_capture(move):
            captures.append(board.san(move))
    return {"checks": sorted(checks), "captures": sorted(captures)}
