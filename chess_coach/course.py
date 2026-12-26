"""Opening courses: a tree of moves with comments, and the progress rules.

A course is a folder under ``chess_coach/courses/`` holding ``course.json`` and
one PGN file per chapter. A chapter PGN is an ordinary game with variations,
so moves are checked for legality by python-chess while it is parsed.

Inside a ``{comment}`` you may start with directives in square brackets:

    [name=Berlin Defence]   names the variation that starts at this move
    [trap]                  an opponent mistake the course punishes
    [niche] [ok] [bad]      on the *player's* alternatives: a rare but sound
                            line we do not study, a fine move, or a mistake

At the player's turn the first child is the course move and every other child
is such an alternative. At the opponent's turn every child is a studied reply.
A *variation* is one path from the start to a leaf, and it is what progress
is counted in.
"""

import hashlib
import io
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import chess
import chess.pgn

COURSES_DIR = Path(__file__).resolve().parent / "courses"

STAGES = ("learn", "test", "memorize")
# Memorizing only unlocks this long after the test, so it cannot be finished
# in one sitting. That is the point: recall after a break is the real test.
MEMORIZE_DELAY = 6 * 3600
ALT_KINDS = {"niche", "ok", "bad"}
MAX_COMMENT_CHARS = 330
DIRECTIVE = re.compile(r"\[(\w+)(?:=([^\]]*))?\]")


class CourseError(ValueError):
    pass


@dataclass
class Node:
    uci: str
    san: str
    comment: str = ""
    kind: str | None = None
    name: str | None = None
    ply: int = 0                    # 1 for White's first move
    children: list["Node"] = field(default_factory=list)
    line: str | None = None         # key of the variation ending here
    key: str = ""                   # position before the move + the move

    @property
    def by_white(self) -> bool:
        return self.ply % 2 == 1


@dataclass
class Line:
    key: str
    names: list[str]
    trap: bool
    plies: int
    node: Node
    sans: list[str] = field(default_factory=list)


@dataclass
class Chapter:
    id: str
    title: str
    group: str
    intro: str
    root: Node
    lines: list[Line]


@dataclass
class Course:
    id: str
    title: str
    side: str                       # "white" or "black": the player's colour
    description: str
    chapters: list[Chapter]
    warnings: list[str]

    @property
    def lines(self) -> list[Line]:
        return [line for chapter in self.chapters for line in chapter.lines]


def split_comment(raw: str) -> tuple[str, dict[str, str]]:
    """Separate ``[directive]`` markers from the text of a comment."""
    directives = {m.group(1): (m.group(2) or "").strip() for m in DIRECTIVE.finditer(raw)}
    text = " ".join(DIRECTIVE.sub("", raw).split())
    return text, directives


def sentences(text: str) -> int:
    # "1.e4" and "O-O." must not count as sentence ends.
    return len(re.findall(r"[.!?](?:\s+(?=[A-Z0-9\"'(])|$)", re.sub(r"\b\d+\.(?=\.?\s*[A-Za-z])", "", text)))


def _position_key(board: chess.Board, move: chess.Move) -> str:
    return " ".join(board.fen().split()[:4]) + " " + move.uci()


def parse_chapter(text: str, where: str) -> Node:
    """Read a chapter PGN into a tree rooted at the starting position.

    The file may hold several games. Each is one line of play (and may have
    variations of its own); they are merged, so shared moves are written
    once in the tree and a comment written anywhere sticks to its move.
    """
    root = Node("", "")
    handle = io.StringIO(text)

    def build(pgn_node: chess.pgn.GameNode, board: chess.Board, parent: Node, ply: int) -> None:
        for child in pgn_node.variations:
            comment, directives = split_comment(" ".join(child.comments))
            uci = child.move.uci()
            node = next((n for n in parent.children if n.uci == uci), None)
            if node is None:
                node = Node(uci=uci, san=board.san(child.move), ply=ply, key=_position_key(board, child.move))
                parent.children.append(node)
            node.comment = node.comment or comment
            node.kind = node.kind or next((k for k in (*ALT_KINDS, "trap") if k in directives), None)
            node.name = node.name or directives.get("name") or None
            board.push(child.move)
            build(child, board, node, ply + 1)
            board.pop()

    count = 0
    while True:
        game = chess.pgn.read_game(handle)
        if game is None:
            break
        count += 1
        if game.errors:
            raise CourseError(f"{where}, game {count}: {game.errors[0]}")
        # Deep variations are fine, but make the recursion limit a clean error.
        try:
            build(game, game.board(), root, 1)
        except RecursionError as exc:
            raise CourseError(f"{where}: lines are too long") from exc
    if not count or not root.children:
        raise CourseError(f"{where}: no moves found")
    return root


def study_children(node: Node, player_is_white: bool) -> list[Node]:
    """The children that belong to the course (not the player's alternatives)."""
    if not node.children:
        return []
    next_by_white = node.children[0].by_white
    if next_by_white == player_is_white:
        return node.children[:1]
    return node.children


def collect_lines(root: Node, player_is_white: bool) -> list[Line]:
    lines: list[Line] = []

    def walk(node: Node, ucis: list[str], names: list[str], trap: bool, sans: list[str]) -> None:
        kids = study_children(node, player_is_white)
        if not kids:
            if node is root:
                return
            key = hashlib.sha1(" ".join(ucis).encode()).hexdigest()[:12]
            node.line = key
            lines.append(Line(key, names, trap, len(ucis), node, sans))
            return
        for kid in kids:
            walk(kid, [*ucis, kid.uci], names + ([kid.name] if kid.name else []),
                 trap or kid.kind == "trap", [*sans, kid.san])

    walk(root, [], [], False, [])
    return lines


def _check_tree(root: Node, player_is_white: bool, where: str, errors: list[str],
                warnings: list[str]) -> None:
    def walk(node: Node, trail: str) -> None:
        if not node.children:
            return
        player_turn = node.children[0].by_white == player_is_white
        label = f"{where} after {trail or 'the start'}"
        if player_turn:
            if node.children[0].kind:
                errors.append(f"{label}: the course move {node.children[0].san} must not be marked "
                              f"[{node.children[0].kind}]")
            for alt in node.children[1:]:
                if alt.kind not in ALT_KINDS:
                    errors.append(f"{label}: alternative {alt.san} needs [niche], [ok] or [bad]")
                if not alt.comment:
                    errors.append(f"{label}: alternative {alt.san} needs a comment")
            kids = node.children[:1]
        else:
            for kid in node.children:
                if kid.kind in ALT_KINDS:
                    errors.append(f"{label}: opponent reply {kid.san} cannot be [{kid.kind}]")
            sans = [k.san for k in node.children]
            if len(set(sans)) != len(sans):
                errors.append(f"{label}: duplicate reply {sans}")
            kids = node.children
        for kid in kids:
            step = f"{(kid.ply + 1) // 2}{'.' if kid.by_white else '...'}{kid.san}"
            walk(kid, f"{trail} {step}".strip())

    walk(root, "")

    def comments(node: Node) -> None:
        for kid in node.children:
            if sentences(kid.comment) > 2 or len(kid.comment) > MAX_COMMENT_CHARS:
                errors.append(f"{where}: comment on {kid.san} (ply {kid.ply}) is too long: {kid.comment[:50]}…")
            comments(kid)

    comments(root)


def _fill_shared_comments(chapters: list[Chapter]) -> None:
    """A move with no comment borrows the one written for the same move in the
    same position elsewhere, so transpositions and shared openings are written once."""
    known: dict[str, str] = {}

    def gather(node: Node) -> None:
        for kid in node.children:
            if kid.comment and not kid.kind:
                known.setdefault(kid.key, kid.comment)
            gather(kid)

    def fill(node: Node) -> None:
        for kid in node.children:
            if not kid.comment and kid.key in known:
                kid.comment = known[kid.key]
            fill(kid)

    for chapter in chapters:
        gather(chapter.root)
    for chapter in chapters:
        fill(chapter.root)


def load_course(folder: Path) -> Course:
    meta = json.loads((folder / "course.json").read_text(encoding="utf-8"))
    side = meta.get("side", "white")
    if side not in ("white", "black"):
        raise CourseError(f"{folder.name}: side must be white or black")
    player_is_white = side == "white"
    errors: list[str] = []
    warnings: list[str] = []
    chapters = []
    for entry in meta["chapters"]:
        path = folder / entry["file"]
        where = f"{folder.name}/{entry['file']}"
        root = parse_chapter(path.read_text(encoding="utf-8"), where)
        _check_tree(root, player_is_white, where, errors, warnings)
        lines = collect_lines(root, player_is_white)
        if not lines:
            errors.append(f"{where}: no variations")
        chapters.append(Chapter(entry["id"], entry["title"], entry.get("group", ""),
                                entry.get("intro", ""), root, lines))
    if errors:
        raise CourseError("\n".join(errors))
    _fill_shared_comments(chapters)
    keys = [line.key for chapter in chapters for line in chapter.lines]
    if len(set(keys)) != len(keys):
        raise CourseError(f"{folder.name}: two variations are identical")
    for chapter in chapters:
        for line in chapter.lines:
            if not line.names:
                warnings.append(f"{chapter.id}: a {line.plies}-ply variation has no [name=]")
    return Course(meta["id"], meta["title"], side, meta.get("description", ""), chapters, warnings)


class Library:
    """All courses on disk, reloaded when a file changes (handy while writing one)."""

    def __init__(self, root: Path = COURSES_DIR):
        self.root = root
        self._stamp: tuple | None = None
        self._courses: dict[str, Course] = {}

    def _signature(self) -> tuple:
        return tuple(sorted((str(p), p.stat().st_mtime_ns) for p in self.root.rglob("*")
                            if p.is_file())) if self.root.exists() else ()

    def courses(self) -> dict[str, Course]:
        stamp = self._signature()
        if stamp != self._stamp:
            courses = {}
            for folder in sorted(p for p in self.root.glob("*") if (p / "course.json").is_file()):
                course = load_course(folder)
                courses[course.id] = course
            self._courses, self._stamp = courses, stamp
        return self._courses

    def get(self, course_id: str) -> Course:
        try:
            return self.courses()[course_id]
        except KeyError:
            raise CourseError(f"No such course: {course_id}") from None


# ---------------------------------------------------------------- progress

def stages_done(row: dict | None) -> dict[str, bool]:
    row = row or {}
    return {stage: bool(row.get(f"{stage}_at")) for stage in STAGES}


def memorize_wait(row: dict | None, now: float, delay: float = MEMORIZE_DELAY) -> float:
    """Seconds until memorizing unlocks (0 if it is open or not yet reachable)."""
    if not row or not row.get("test_at") or row.get("memorize_at"):
        return 0.0
    return max(0.0, row["test_at"] + delay - now)


def judge_stage(row: dict | None, stage: str, hints: int, mistakes: int,
                now: float | None = None, delay: float = MEMORIZE_DELAY) -> tuple[bool, str]:
    """Decide whether finishing a line counts toward ``stage``."""
    now = time.time() if now is None else now
    if stage not in STAGES:
        raise ValueError(f"Unknown stage: {stage}")
    done = stages_done(row)
    if stage == "learn":
        return True, ""
    if stage == "test":
        if not done["learn"]:
            return False, "Learn this variation first."
        return True, ""
    if not done["test"]:
        return False, "Pass the test for this variation first."
    wait = memorize_wait(row, now, delay)
    if wait > 0:
        hours = wait / 3600
        when = f"{hours:.1f} hours" if hours >= 1 else f"{max(1, round(wait / 60))} minutes"
        return False, f"Memorizing unlocks in {when}. Come back after a break."
    if hints or mistakes:
        return False, "Memorizing needs a run with no hints and no mistakes."
    return True, ""


def percent(rows: dict[str, dict], line_keys: list[str]) -> float:
    """Each variation is worth three steps; the course is done at 100."""
    if not line_keys:
        return 0.0
    steps = sum(sum(stages_done(rows.get(key)).values()) for key in line_keys)
    return round(100 * steps / (3 * len(line_keys)), 1)


# ---------------------------------------------------------------- JSON

def node_json(node: Node, player_is_white: bool, alt_depth: bool = False) -> dict:
    data: dict = {"u": node.uci, "s": node.san}
    for short, value in (("c", node.comment), ("k", node.kind), ("n", node.name), ("l", node.line)):
        if value:
            data[short] = value
    if not alt_depth:
        kids = node.children
        data["ch"] = [node_json(k, player_is_white, k.kind in ALT_KINDS) for k in kids]
        if not data["ch"]:
            del data["ch"]
    return data


def numbered(sans: list[str]) -> str:
    """['e4', 'e5', 'Nf3'] -> '1.e4 e5 2.Nf3'"""
    return " ".join(f"{i // 2 + 1}.{san}" if i % 2 == 0 else san for i, san in enumerate(sans))


def chapter_json(course: Course, chapter: Chapter, rows: dict[str, dict],
                 now: float | None = None) -> dict:
    now = time.time() if now is None else now
    player_is_white = course.side == "white"
    lines = []
    for line in chapter.lines:
        row = rows.get(line.key)
        lines.append({
            "key": line.key, "name": " › ".join(line.names) or chapter.title,
            "trap": line.trap, "plies": line.plies, "moves": numbered(line.sans),
            "done": stages_done(row),
            "memorize_in": round(memorize_wait(row, now)),
        })
    return {
        "id": chapter.id, "title": chapter.title, "group": chapter.group, "intro": chapter.intro,
        "lines": lines, "percent": percent(rows, [line.key for line in chapter.lines]),
        "tree": [node_json(n, player_is_white) for n in chapter.root.children],
    }


def summary_json(course: Course, rows: dict[str, dict], now: float | None = None) -> dict:
    now = time.time() if now is None else now
    chapters = []
    for chapter in course.chapters:
        keys = [line.key for line in chapter.lines]
        chapters.append({
            "id": chapter.id, "title": chapter.title, "group": chapter.group,
            "lines": len(keys), "percent": percent(rows, keys),
            "learn": sum(stages_done(rows.get(k))["learn"] for k in keys),
            "test": sum(stages_done(rows.get(k))["test"] for k in keys),
            "memorize": sum(stages_done(rows.get(k))["memorize"] for k in keys),
            "ready": sum(1 for k in keys if stages_done(rows.get(k))["test"]
                         and not stages_done(rows.get(k))["memorize"]
                         and memorize_wait(rows.get(k), now) == 0),
        })
    keys = [line.key for line in course.lines]
    return {
        "id": course.id, "title": course.title, "side": course.side,
        "description": course.description, "lines": len(keys),
        "percent": percent(rows, keys), "chapters": chapters,
        "memorize_hours": MEMORIZE_DELAY / 3600,
    }
