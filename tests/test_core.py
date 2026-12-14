import chess
import chess.engine
import pytest

from chess_coach import coach, facts, games, grading
from chess_coach.review import MoveReview, tag_mistake
from chess_coach.verify import Evidence


def play(*sans, fen=chess.STARTING_FEN):
    board = chess.Board(fen)
    for san in sans:
        board.push_san(san)
    return board


def test_exchange_evaluation():
    defended = play("e4", "d5")
    assert facts.see(defended, chess.Move.from_uci("e4d5")) == 0
    queen_takes_defended_pawn = chess.Board("4k3/2p5/3p4/8/8/8/8/3QK3 w - - 0 1")
    assert facts.see(queen_takes_defended_pawn, chess.Move.from_uci("d1d6")) == -8


def test_hanging_piece_is_reported():
    board = play("e4", "e5", "Qh5", "Nc6", "Bc4", "Nf6")
    assert "White can checkmate immediately with Qxf7#" in facts.position_facts(board)
    assert [board.san(m) for _, _, m in facts.winnable_pieces(board)] == ["Qxf7#"]


def test_mate_threat():
    board = play("e4", "e5", "Qh5", "Nc6", "Bc4")
    assert "White threatens checkmate with Qxf7#" in facts.threats(board)


def test_threats_belong_to_the_opponent():
    board = play("e4", "d5")   # White to move: the threat listed must be Black's
    assert any(note.startswith("Black threatens dxe4") for note in facts.threats(board))


def test_fork_is_described():
    board = play("e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6", "Ng5", "h6")
    text = facts.describe_move(board, board.parse_san("Nxf7"))
    assert "Black queen on d8" in text and "Black rook on h8" in text


def test_good_move_has_reasons():
    board = play("e4", "e5", "Nf3", "Nc6")
    ideas = facts.move_ideas(board, board.parse_san("Bb5"))
    assert "it develops a bishop" in ideas and "it clears the way to castle" in ideas
    assert any("Black knight on c6" in idea for idea in ideas)
    assert not any("pin" in idea for idea in ideas)


def test_line_captures():
    board = play("e4", "d5")
    pv = [chess.Move.from_uci("e4d5"), chess.Move.from_uci("d8d5")]
    assert facts.line_captures(board, pv) == (
        "White takes the pawn on d5; then Black takes the pawn on d5")


@pytest.mark.parametrize("loss,grade", [(0.5, "excellent"), (3, "good"), (7, "inaccuracy"),
                                        (12, "mistake"), (40, "blunder")])
def test_grades(loss, grade):
    assert grading.classify(loss, False) == grade


def test_mate_scores_from_both_sides():
    mated = chess.engine.PovScore(chess.engine.Mate(-0), chess.BLACK)
    assert grading.win_percent(mated, chess.WHITE) == 100
    assert grading.win_percent(mated, chess.BLACK) == 0
    given = chess.engine.PovScore(chess.engine.MateGiven, chess.WHITE)
    assert grading.win_percent(given, chess.WHITE) == 100


def test_verifier_flags_inventions():
    board = play("e4", "e5")
    evidence = Evidence()
    evidence.add_line(board, [chess.Move.from_uci("g1f3"), chess.Move.from_uci("b8c6")])
    result = evidence.check("Nf3 is good, then ...Nc6. Avoid Qxa8, try Bc4. "
                            "The knight on d4 is strong. Castling O-O-O helps.")
    assert set(result["shown"]) == {"Nf3", "Nc6"}
    assert result["unchecked"] == ["Bc4"]
    assert result["invalid"] == ["O-O-O", "Qxa8"]
    assert result["wrong_claims"] == ["knight on d4"]


def test_numbered_pawn_moves_are_linked():
    board = play("e4")
    evidence = Evidence()
    evidence.add_line(board, [chess.Move.from_uci("d7d5")])
    assert "d5" in evidence.check("Play 1... d5 here.")["shown"]


def test_scorecard_gives_no_credit_for_blank_answers():
    board = play("e4", "d5")
    best = board.parse_san("exd5")
    cp = chess.engine.PovScore(chess.engine.Cp(50), chess.WHITE)
    review = MoveReview(board=board, move=board.parse_san("a3"), san="a3", grade="mistake",
                        loss=12, best=best, best_san="exd5", best_pv=[best],
                        played_pv=[board.parse_san("a3")], score_before=cp, score_after=cp)
    text = " ".join(coach.scorecard(board, review, "not sure", "", ""))
    assert "MISSED" in text and "listed: none" in text and "NOT among" in text
    text = " ".join(coach.scorecard(board, review, "they take on e4", "exd5", "exd5"))
    assert "SAW" in text and "listed: exd5" in text and "was among" in text


def test_tags():
    board = play("e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6", "Ng5")
    move, best = board.parse_san("h6"), board.parse_san("d5")
    even = chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE)
    bad = chess.engine.PovScore(chess.engine.Cp(700), chess.WHITE)
    review = MoveReview(board=board, move=move, san="h6", grade="blunder", loss=40, best=best,
                        best_san="d5", best_pv=[best], played_pv=[move],
                        score_before=even, score_after=bad)
    assert "left a piece hanging" in tag_mistake(review)


def test_pgn_keeps_variations():
    data = games.parse_pgn("1. e4 (1. d4 d5) e5 2. Nf3")
    assert [c["san"] for c in data["children"]] == ["e4", "d4"]


@pytest.mark.parametrize("bad", ["", "hello world", "1. e5"])
def test_bad_pgn(bad):
    with pytest.raises(ValueError):
        games.parse_pgn(bad)


def test_replay_rejects_illegal():
    with pytest.raises(ValueError):
        games.replay(chess.STARTING_FEN, ["e2e5"])
    with pytest.raises(ValueError):
        games.replay("8/8/8/8/8/8/8/8 w - - 0 1", [])
