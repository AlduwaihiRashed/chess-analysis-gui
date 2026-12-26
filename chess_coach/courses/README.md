# Writing a course

A course is a folder here:

```
courses/my-course/
  course.json
  chapter-one.pgn
  chapter-two.pgn
```

`course.json`:

```json
{
  "id": "my-course",
  "title": "My Course",
  "side": "white",
  "description": "One or two sentences for the course card.",
  "chapters": [
    {"id": "one", "title": "Chapter one", "group": "Heading in the list", "file": "chapter-one.pgn"}
  ]
}
```

`side` is the colour you play (`white` or `black`). Chapters with the same
`group` are listed under one heading.

## A chapter is a PGN file

Write one **game per line of play**, each ending in `*`. Games are merged into
one tree, so you can repeat the first moves in every game. A comment written
once is used wherever that move appears, even in another chapter, so only
write it the first time.

```
1. e4 {White claims the centre.}
e5 {Black copies.}
2. Nf3 Nc6 {[name=Open Game] Defends e5.} *

1. e4 e5 2. Nf3 Nf6 {[name=Petrov Defence] Counter-attacks e4.} *
```

At **your** turn the first move is the one the course teaches. Any other move
at that point is an alternative you can explain; mark it `[niche]` (sound but
rare), `[ok]` (fine, just not the course) or `[bad]` (a mistake), and write a
comment. Write alternatives as PGN variations: `2. Nf3 (2. Nc3 {[niche] ...})`.

At the **opponent's** turn every move is a reply you will be asked about.

## Directives in comments

Put these in square brackets at the start of a comment:

| Directive | Meaning |
|---|---|
| `[name=Berlin Defence]` | Names the variation from this move on. Shown above the board. |
| `[trap]` | The opponent's mistake. The variation is labelled *Trap*. |
| `[niche]` `[ok]` `[bad]` | On your own alternatives only (see above). |

Every variation needs at least one `[name=...]` on its path. Comments are at
most two sentences. A variation is a path from the first move to a last move,
so adding moves to the end of a line makes it a new variation and its progress
starts again.

## Check it

```bash
python scripts/check_course.py my-course
```

This needs Stockfish (`python scripts/get_stockfish.py`). It reports your own
moves that the engine thinks lose ground, lines that end clearly worse for you,
traps that do not win anything and how many opponent moves lack a comment.
`pytest` also loads every course, so a broken file is caught in the tests.
