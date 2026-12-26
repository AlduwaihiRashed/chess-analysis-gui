import { get, send, stream } from "./api.js";
import * as board from "./board.js";
import { ask, clearChat, isBusy } from "./coach.js";
import * as courses from "./course.js";
import { openThinkForm } from "./think.js";
import * as tree from "./tree.js";

const $ = (id) => document.getElementById(id);
const STORAGE = "chessCoach.game";

let game = tree.newGame();
let position = null;        // server's description of the current node
let mode = "analyze";       // "analyze" | "train"
let thinking = null;        // active think-first form
let previewing = false;
let puzzle = null;
let coachArrows = { key: null, arrows: [] };

function status(text, isError = false) {
  $("status").textContent = text || "";
  $("status").className = "status" + (isError ? " error" : "");
}

const context = (node = game.current) => ({
  start_fen: game.root.fen, moves: tree.uciPath(node), label: tree.label(node),
});
const contextKey = () => `${game.root.fen} ${tree.uciPath(game.current).join(" ")}`;

// ------------------------------------------------------------------ position
let loading = 0;

async function refresh() {
  const ticket = ++loading;
  const node = game.current;
  const pos = await send("/api/position", { start_fen: game.root.fen, moves: tree.uciPath(node) });
  if (ticket !== loading || mode !== "analyze") return;
  position = pos;
  previewing = false;
  draw();
  status(pos.result ? `Game over: ${pos.result}` : `${pos.turn === "white" ? "White" : "Black"} to move`);
  renderMoves();
  analyse();
  localStorage.setItem(STORAGE, tree.serialize(game));
}

function draw() {
  const arrows = coachArrows.key === contextKey() ? coachArrows.arrows : [];
  board.show(position, userMove, { lastMove: game.current.uci, arrows });
}

async function userMove(uci) {
  if (previewing) return;
  if (thinking) return thinking.choose(uci);
  const existing = game.current.children.find((c) => c.uci === uci);
  if (existing) return go(existing);
  try {
    const moves = [...tree.uciPath(game.current), uci];
    const data = await send("/api/position", { start_fen: game.root.fen, moves });
    go(tree.addChild(game.current, { uci, san: data.san, fen: data.fen }));
  } catch (err) {
    status(err.message, true);
    draw();
  }
}

function go(node) {
  if (mode !== "analyze") return;
  if (thinking) { thinking.close(); thinking = null; }
  game.current = node;
  refresh().catch((err) => status(err.message, true));
}

const back = () => game.current.parent && go(game.current.parent);
const forward = () => game.current.children[0] && go(game.current.children[0]);

/** Look at a line the coach mentioned without adding it to the game. */
function preview(info, san) {
  if (mode !== "analyze" || thinking) return;
  previewing = true;
  const turn = info.fen.split(" ")[1] === "w" ? "white" : "black";
  board.show({ fen: info.fen, turn }, null, { arrows: [{ uci: info.uci, color: "blue" }] });
  status(`Showing ${san}. Click a move or use ← → to return to the game.`);
}

// ---------------------------------------------------------------- move list
function renderMoves() {
  const root = $("moves");
  root.replaceChildren();
  const add = (parent, className, text) => {
    const span = document.createElement("span");
    span.className = className;
    span.textContent = text;
    parent.append(span);
    return span;
  };
  const token = (into, node, forceNumber) => {
    const { number, white } = tree.moveNumber(node);
    if (white || forceNumber) add(into, "num", `${number}${white ? "." : "..."}`);
    const grade = node.review?.grade;
    const mark = { inaccuracy: "?!", mistake: "?", blunder: "??" }[grade] || "";
    const span = add(into, `mv ${mark ? "g-" + grade : ""} ${node === game.current ? "current" : ""}`, node.san + mark);
    if (mark) span.title = `${grade}; better was ${node.review.best}`;
    span.onclick = () => go(node);
  };
  const walk = (into, parent, force) => {
    const [main, ...others] = parent.children;
    if (!main) return;
    token(into, main, force);
    for (const other of others) {
      const box = add(into, "variation", " (");
      token(box, other, true);
      walk(box, other, false);
      box.append(") ");
    }
    walk(into, main, others.length > 0);
  };
  walk(root, game.root, true);
  if (!root.childElementCount) add(root, "note", "Play a move on the board, or import a game.");
  root.querySelector(".current")?.scrollIntoView({ block: "nearest" });
}

// ------------------------------------------------------------------- engine
let ws;
let analysisId = 0;

function connect() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => analyse();
  ws.onclose = () => setTimeout(connect, 1500);
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id !== analysisId) return;
    if (msg.type === "error") return status(msg.message, true);
    showLines(msg);
  };
}

function analyse() {
  if (!position) return;
  analysisId++;
  showLines({ lines: [] });
  if (ws?.readyState !== WebSocket.OPEN) return;
  const on = $("engineOn").checked && mode === "analyze";
  ws.send(JSON.stringify(on
    ? { type: "analyze", id: analysisId, start_fen: game.root.fen, moves: tree.uciPath(game.current) }
    : { type: "stop" }));
}

const evalText = (line) => line.mate !== null
  ? `${line.mate > 0 ? "" : "-"}M${Math.abs(line.mate)}`
  : `${line.cp >= 0 ? "+" : ""}${(line.cp / 100).toFixed(2)}`;

function showLines(msg) {
  $("lines").replaceChildren(...msg.lines.map((line) => {
    const li = document.createElement("li");
    li.title = `depth ${line.depth}: ${line.san}`;
    for (const [className, text] of [["ev", evalText(line)], ["pv", line.san]]) {
      const span = document.createElement("span");
      span.className = className;
      span.textContent = text;
      li.append(span);
    }
    li.onclick = () => userMove(line.uci);
    return li;
  }));
  const best = msg.lines[0];
  $("evalFill").style.height = `${best ? best.win : 50}%`;
  $("evalLabel").textContent = best ? evalText(best).replace(/^\+/, "") : "";
}

// ------------------------------------------------------------------- review
function renderGraph() {
  const nodes = tree.mainline(game).filter((n) => n.review);
  const svg = $("graph");
  svg.hidden = !nodes.length;
  if (!nodes.length) return;
  const x = (i) => ((i + 1) / nodes.length) * 100;
  const y = (win) => 40 - win * 0.4;
  const points = nodes.map((n, i) => `${x(i)},${y(n.review.win)}`).join(" ");
  const colors = { inaccuracy: "#e0a33d", mistake: "#e8823d", blunder: "#e0605a" };
  svg.innerHTML =
    `<polygon points="0,40 0,20 ${points} 100,40" fill="#efeee9"/>` +
    `<line x1="0" y1="20" x2="100" y2="20" stroke="#888" stroke-width="0.3"/>` +
    nodes.map((n, i) => colors[n.review.grade]
      ? `<rect x="${x(i) - 0.6}" y="0" width="1.2" height="40" opacity="0.7" fill="${colors[n.review.grade]}"/>` : "").join("");
  svg.onclick = (e) => {
    const share = e.offsetX / svg.clientWidth;
    go(nodes[Math.max(0, Math.min(nodes.length - 1, Math.round(share * nodes.length) - 1))]);
  };
}

async function reviewGame() {
  const reviewed = game;
  const nodes = tree.mainline(reviewed);
  if (!nodes.length) return status("Load or play a game first.", true);
  $("btnReview").disabled = true;
  try {
    await stream("/api/review", {
      start_fen: reviewed.root.fen, moves: nodes.map((n) => n.uci), puzzles_for: $("reviewSide").value,
    }, (event) => {
      if (reviewed !== game) return;
      if (event.type === "ply") {
        nodes[event.ply - 1].review = { grade: event.grade, win: event.white_win, best: event.best_san };
        $("reviewText").textContent = `Analysing move ${event.ply} of ${event.total}...`;
        renderMoves();
        renderGraph();
      } else if (event.type === "summary") {
        const { white, black } = event.accuracy;
        const moments = event.key_moments.map((ply) => tree.label(nodes[ply - 1]).replace("after ", ""));
        $("reviewText").textContent =
          `Accuracy: White ${white ?? "–"}%, Black ${black ?? "–"}%. ` +
          (moments.length ? `Biggest mistakes: ${moments.join(", ")}. ` : "No serious mistakes. ") +
          `${event.puzzles_added} new puzzle(s).`;
        if (event.key_moments.length) go(nodes[event.key_moments[0] - 1]);
        loadStats();
      } else if (event.type === "error") $("reviewText").textContent = event.message;
    });
  } catch (err) {
    $("reviewText").textContent = err.message;
  } finally {
    $("btnReview").disabled = false;
  }
}

// -------------------------------------------------------------------- train
async function loadStats() {
  const data = await get("/api/train/next");
  $("dueBadge").textContent = data.due;
  $("dueBadge").hidden = !data.due;
  const rows = [`${data.total} puzzles, ${data.due} due now, ${data.learned} learned.`];
  if (data.weaknesses.length) {
    rows.push("Your most common mistakes:", ...data.weaknesses.map(([tag, n]) => `• ${tag}: ${n}`));
  }
  $("stats").replaceChildren(...rows.map((text) => Object.assign(document.createElement("div"), { textContent: text })));
  return data;
}

function puzzleBox(text, ...buttons) {
  const p = document.createElement("p");
  p.textContent = text;
  const nodes = buttons.map(([label, action]) => {
    const button = document.createElement("button");
    button.textContent = label;
    button.onclick = action;
    return button;
  });
  $("puzzle").replaceChildren(p, ...nodes);
}

async function nextPuzzle() {
  const data = await loadStats();
  if (mode !== "train") return;
  puzzle = data.puzzle;
  if (!puzzle) {
    status("");
    return puzzleBox(data.total
      ? "Nothing is due right now. Come back later."
      : "No puzzles yet. Import one of your games and press Review.");
  }
  board.orient(puzzle.turn);
  board.show(puzzle, answerPuzzle);
  status(`${puzzle.turn === "white" ? "White" : "Black"} to move`);
  puzzleBox(`You played ${puzzle.played} here. Find a better move.`);
}

async function answerPuzzle(uci) {
  const current = puzzle;
  board.show(current, null, { arrows: [{ uci, color: "blue" }] });
  puzzleBox("Checking...");
  try {
    const result = await send("/api/train/answer", { id: current.id, uci });
    if (mode !== "train" || puzzle !== current) return;
    const explain = () => ask({
      body: { task: "explain" },
      context: { start_fen: current.fen, moves: [uci], label: `puzzle: ${result.san}` },
      shown: `Explain ${result.san}`,
      hooks: {},
    });
    if (result.solved) {
      puzzleBox(`Correct: ${result.san} is ${result.grade}. You will see this again in ${result.days} day(s).`,
        ["Explain it", explain], ["Next puzzle", nextPuzzle]);
    } else {
      board.show(current, null, { arrows: [{ uci, color: "red" }] });
      puzzleBox(`${result.san} is a ${result.grade}. Look for checks, captures and threats again.`,
        ["Try again", () => { board.show(current, answerPuzzle); puzzleBox("Find a better move."); }],
        ["Explain my try", explain],
        ["Show the answer", () => board.show(current, null, { arrows: [{ uci: result.best_uci, color: "green" }] })],
        ["Next puzzle", nextPuzzle]);
    }
    loadStats();
  } catch (err) {
    puzzleBox(err.message, ["Next puzzle", nextPuzzle]);
  }
}

function setMode(next) {
  if (thinking) { thinking.close(); thinking = null; }
  const was = mode;
  mode = next;
  const training = mode === "train";
  const inCourses = mode === "courses";
  if (was === "courses" && !inCourses) courses.leave();
  document.body.classList.toggle("course-mode", inCourses);
  $("tabTrain").classList.toggle("active", training);
  $("tabAnalyze").classList.toggle("active", mode === "analyze");
  $("tabCourses").classList.toggle("active", inCourses);
  $("trainSide").hidden = !training;
  $("analyzeSide").hidden = mode !== "analyze";
  // The coach's buttons refer to the analysis board, not to the puzzle.
  document.querySelector(".quick").hidden = training;
  $("chatForm").hidden = training;
  if (inCourses) {
    analyse();
    courses.enter().catch((err) => status(err.message, true));
  } else if (training) {
    analyse();
    nextPuzzle().catch((err) => status(err.message, true));
  } else {
    refresh().catch((err) => status(err.message, true));
  }
}

// -------------------------------------------------------------------- coach
const hooks = {
  preview,
  arrows(arrows, key) {
    coachArrows = { key, arrows };
    if (mode === "analyze" && !previewing && !thinking && key === contextKey()) board.setArrows(arrows);
  },
};

function coach(task, shown, question = "") {
  if (thinking || mode !== "analyze") return;
  ask({ body: { task, question }, context: context(), shown, hooks });
}

document.querySelectorAll(".quick [data-task]").forEach((button) => {
  button.onclick = () => coach(button.dataset.task, button.textContent);
});

$("chatForm").onsubmit = (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  if (!question || isBusy() || thinking) return;
  $("question").value = "";
  coach("ask", question, question);
};

$("question").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    $("chatForm").requestSubmit();
  }
};

$("btnThink").onclick = () => {
  if (thinking || !position || position.result || isBusy()) return;
  if (previewing) { previewing = false; }
  coachArrows = { key: null, arrows: [] };
  draw();
  const at = context();
  thinking = openThinkForm($("thinkForm"), {
    onCancel() { thinking = null; draw(); },
    onSubmit(answers) {
      thinking = null;
      draw();
      ask({ url: "/api/think", body: answers, context: at, shown: "Here is my thinking", hooks });
    },
  });
  draw();
};

// ------------------------------------------------------------- import/export
function load(next) {
  game = next;
  coachArrows = { key: null, arrows: [] };
  clearChat();
  $("graph").hidden = true;
  $("reviewText").textContent = "Finds your mistakes and turns them into puzzles.";
  setMode("analyze");
}

async function importText() {
  const text = $("importText").value.trim();
  $("importError").textContent = "";
  if (!text) return;
  try {
    let next;
    if (/^([pnbrqkPNBRQK1-8]+\/){7}[pnbrqkPNBRQK1-8]+( |$)/.test(text)) {
      const pos = await send("/api/position", { start_fen: text, moves: [] });
      next = tree.newGame(pos.fen);
    } else {
      const data = await send("/api/pgn", { pgn: text });
      next = tree.newGame(data.start_fen, data.headers);
      tree.fill(next.root, data.children);
    }
    load(next);
    board.orient("white");
    $("evalBar").classList.remove("flipped");
    $("importDialog").close();
    $("importText").value = "";
  } catch (err) {
    $("importError").textContent = err.message;
  }
}

$("btnImport").onclick = () => $("importDialog").showModal();
$("importGo").onclick = importText;
$("importFile").onchange = async (e) => {
  const file = e.target.files[0];
  if (file) $("importText").value = await file.text();
};
$("btnExport").onclick = async () => {
  try {
    await navigator.clipboard.writeText(tree.toPgn(game));
    status("PGN copied to the clipboard.");
  } catch {
    $("importText").value = tree.toPgn(game);
    $("importDialog").showModal();
  }
};

// ----------------------------------------------------------------- controls
$("btnStart").onclick = () => go(game.root);
$("btnPrev").onclick = back;
$("btnNext").onclick = forward;
$("btnEnd").onclick = () => go(tree.lastOf(game.current));
$("btnFlip").onclick = () => $("evalBar").classList.toggle("flipped", board.flip() === "black");
$("btnNew").onclick = () => load(tree.newGame());
$("tabAnalyze").onclick = () => setMode("analyze");
$("tabTrain").onclick = () => setMode("train");
$("tabCourses").onclick = () => setMode("courses");
$("btnReview").onclick = reviewGame;
$("engineOn").onchange = analyse;

document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, textarea, select, dialog") || e.ctrlKey || e.metaKey || e.altKey) return;
  if (mode === "courses") {
    if (courses.key(e)) e.preventDefault();
    else if (e.key === "f") $("cFlip").click();
    return;
  }
  const actions = {
    ArrowLeft: back, ArrowRight: forward, f: () => $("btnFlip").click(),
    Home: () => go(game.root), End: () => go(tree.lastOf(game.current)),
  };
  // Up and down step through the alternatives to the current move.
  const sibling = (step) => () => {
    const list = game.current.parent?.children;
    if (list) go(list[(list.indexOf(game.current) + step + list.length) % list.length]);
  };
  Object.assign(actions, { ArrowUp: sibling(-1), ArrowDown: sibling(1) });
  if (actions[e.key]) { e.preventDefault(); actions[e.key](); }
});

// ----------------------------------------------------------------- settings
function remember(id, apply) {
  const saved = localStorage.getItem(`chessCoach.${id}`);
  if (saved !== null) $(id).value = saved;
  $(id).onchange = () => { localStorage.setItem(`chessCoach.${id}`, $(id).value); apply?.(); };
  apply?.();
}

function setTheme(theme) {
  document.body.dataset.theme = theme;
  localStorage.setItem("chessCoach.theme", theme);
}
$("btnTheme").onclick = () => setTheme(document.body.dataset.theme === "light" ? "dark" : "light");

async function init() {
  setTheme(localStorage.getItem("chessCoach.theme") || "dark");
  remember("boardTheme", () => { document.body.dataset.board = $("boardTheme").value; });
  remember("level");
  remember("reviewSide");

  try {
    game = tree.deserialize(localStorage.getItem(STORAGE));
  } catch {
    game = tree.newGame();
  }

  const meta = await get("/api/meta");
  $("model").replaceChildren(...meta.models.map((name) => new Option(name, name)));
  $("model").value = meta.default_model || "";
  remember("model");
  if (!$("model").value) $("model").value = meta.default_model || "";

  const problems = [];
  if (!meta.engines.length) problems.push("No chess engine found. Run: python scripts/get_stockfish.py");
  if (!meta.ollama) problems.push("No model server is running (is ollama started?), so the coach can only show engine facts.");
  else if (!meta.models.length) problems.push("Ollama has no models. Run: ollama pull qwen3.5:4b");
  $("banner").hidden = !problems.length;
  $("banner").textContent = problems.join(" ");

  connect();
  await refresh().catch(async () => { game = tree.newGame(); await refresh(); });
  await loadStats();
}

init().catch((err) => status(err.message, true));
