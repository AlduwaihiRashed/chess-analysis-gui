"""Course loading, validation and the progress rules. No engine needed."""

import json

import pytest
from fastapi.testclient import TestClient

from chess_coach import app as server
from chess_coach import course
from chess_coach.store import Store

HOUR = 3600


def make_course(tmp_path, pgn, side="white"):
    folder = tmp_path / "c"
    folder.mkdir()
    (folder / "course.json").write_text(json.dumps({
        "id": "c", "title": "C", "side": side,
        "chapters": [{"id": "ch", "title": "Chapter", "file": "ch.pgn"}]}))
    (folder / "ch.pgn").write_text(pgn)
    return folder


def test_bundled_courses_are_valid():
    library = course.Library()
    assert library.courses(), "no course found"
    for found in library.courses().values():
        keys = [line.key for line in found.lines]
        assert len(keys) == len(set(keys))
        assert all(line.names for line in found.lines), "every variation needs a [name=]"
        assert not found.warnings


def test_games_merge_into_one_tree_and_comments_are_shared(tmp_path):
    folder = make_course(tmp_path, """
1. e4 {King pawn.} e5 {[name=Open game] Copies.} 2. Nf3 Nc6 *

1. e4 e5 2. Nf3 Nf6 {[name=Petrov] Counter.} *
""")
    loaded = course.load_course(folder)
    root = loaded.chapters[0].root
    assert [n.san for n in root.children] == ["e4"]
    knight = root.children[0].children[0].children[0]
    assert [n.san for n in knight.children] == ["Nc6", "Nf6"]
    assert [line.names for line in loaded.lines] == [["Open game"], ["Open game", "Petrov"]]


def test_player_alternatives_need_a_kind_and_are_not_variations(tmp_path):
    ok = """1. e4 {x.} e5 {[name=A] y.} 2. Nf3 Nc6 (2... d6 {z.}) *"""
    # 2...d6 is the opponent's reply, so it is a variation; 2.Nc3 is White's alternative.
    assert len(course.load_course(make_course(tmp_path, ok)).lines) == 2
    folder = tmp_path / "again"
    folder.mkdir()
    bad = "1. e4 e5 2. Nf3 (2. Nc3 {Fine.}) Nc6 *"
    with pytest.raises(course.CourseError, match="needs"):
        course.load_course(make_course(folder, bad))
    folder2 = tmp_path / "third"
    folder2.mkdir()
    good = "1. e4 {x.} e5 {[name=A] y.} 2. Nf3 (2. Nc3 {[niche] Rare.}) Nc6 *"
    loaded = course.load_course(make_course(folder2, good))
    assert len(loaded.lines) == 1


def test_illegal_moves_and_long_comments_are_rejected(tmp_path):
    with pytest.raises(course.CourseError):
        course.load_course(make_course(tmp_path, "1. e4 e5 2. Ke3 *"))
    other = tmp_path / "o"
    other.mkdir()
    with pytest.raises(course.CourseError, match="too long"):
        course.load_course(make_course(other, "1. e4 {One. Two. Three.} e5 *"))


def test_sentence_counting_ignores_move_numbers():
    assert course.sentences("White plays 1.e4 and O-O. Then more.") == 2
    assert course.sentences("One. Two. Three.") == 3


def test_black_courses_have_the_opponent_move_first(tmp_path):
    folder = make_course(tmp_path, "1. e4 {x.} c5 {[name=Sicilian] y.} 2. Nf3 *", side="black")
    loaded = course.load_course(folder)
    # Black's own move c5 is the course move, and White's 2.Nf3 is a studied reply.
    assert len(loaded.lines) == 1 and loaded.side == "black"


def test_memorizing_cannot_happen_in_one_sitting():
    now = 1_000_000.0
    row = None
    assert course.judge_stage(row, "test", 0, 0, now)[0] is False        # not learned
    assert course.judge_stage(row, "memorize", 0, 0, now)[0] is False
    row = {"learn_at": now - HOUR, "test_at": now}
    assert course.judge_stage(row, "memorize", 0, 0, now + HOUR)[0] is False
    assert "unlocks in" in course.judge_stage(row, "memorize", 0, 0, now + HOUR)[1]
    later = now + course.MEMORIZE_DELAY + 1
    assert course.judge_stage(row, "memorize", 0, 0, later) == (True, "")
    assert course.judge_stage(row, "memorize", 1, 0, later)[0] is False   # a hint was used
    assert course.judge_stage(row, "memorize", 0, 1, later)[0] is False   # a mistake


def test_percent_counts_three_steps_per_variation():
    rows = {"a": {"learn_at": 1, "test_at": 1, "memorize_at": 1}, "b": {"learn_at": 1}}
    assert course.percent(rows, ["a", "b"]) == 66.7
    assert course.percent(rows, []) == 0.0
    assert course.percent({}, ["a"]) == 0.0


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "store", Store(tmp_path))
    with TestClient(server.app) as test_client:
        yield test_client


def test_course_api_enforces_the_stage_order(client):
    listing = client.get("/api/courses").json()["courses"]
    cid = listing[0]["id"]
    chapter = client.get(f"/api/courses/{cid}").json()["chapters"][0]["id"]
    data = client.get(f"/api/courses/{cid}/{chapter}").json()
    line = data["lines"][0]["key"]
    assert data["tree"] and data["percent"] == 0

    def post(stage, **extra):
        return client.post(f"/api/courses/{cid}/progress", json={"line": line, "stage": stage, **extra}).json()

    assert post("test")["accepted"] is False
    assert post("learn")["accepted"] is True
    assert post("test")["accepted"] is True
    result = post("memorize")
    assert result["accepted"] is False and "unlocks" in result["reason"]
    assert client.post(f"/api/courses/{cid}/progress", json={"line": "nope", "stage": "learn"}).status_code == 404
    assert client.get(f"/api/courses/{cid}").json()["percent"] > 0
