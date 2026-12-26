import { get, send } from "./api.js";
import * as board from "./board.js";
import { render } from "./markdown.js";

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

const STAGE_LABEL = { learn: "Learn", test: "Test", memorize: "Memorize" };
const ALT_LABEL = { niche: "Rare line", ok: "Playable", bad: "Mistake" };

let active = false;
let course = null;            // summary of the open course
let side = "white";
const chapters = new Map();   // id -> full chapter, loaded when first opened
const open = new Set();       // chapters expanded in the list
const positions = new Map();  // "uci uci ..." -> position from the server
let session = null;

function status(text, isError = false) {
  $("status").textContent = text || "";
  $("status").className = "status" + (isError ? " error" : "");
}

// ------------------------------------------------------------------- views
const layout = () => document.querySelector(".layout");

function panels(visible) {
  for (const id of ["courseSide", "courseChat"]) $(id).hidden = !visible;
  $("courseNav").hidden = !visible;
}

export async function enter() {
  active = true;
  panels(true);
  if (course) return showCourse();
  await showHome();
}

export function leave() {
  active = false;
  stop(false);
  panels(false);
  layout().hidden = false;
  $("courseHome").hidden = true;
}

async function showHome() {
  stop(false);
  course = null;
  layout().hidden = true;
  $("courseHome").hidden = false;
  status("");
  const home = $("courseHome");
  home.replaceChildren(el("p", "note", "Loading courses…"));
  try {
    const { courses } = await get("/api/courses");
    const cards = courses.map((c) => {
      const card = el("button", "course-card");
      card.append(
        el("span", `side-badge ${c.side}`, `Play ${c.side === "white" ? "White" : "Black"}`),
        el("h3", "", c.title),
        el("p", "", c.description),
        bar(c.percent),
        el("span", "note", `${c.percent}% complete · ${c.lines} variations · ${c.chapters.length} chapters`),
      );
      card.onclick = () => openCourse(c.id);
      return card;
    });
    home.replaceChildren(
      el("h2", "", "Opening courses"),
      el("p", "note", "Learn a repertoire move by move, test yourself, then prove you remember it after a break."),
      el("div", "cards"),
    );
    home.lastChild.append(...cards);
    if (!courses.length) home.lastChild.append(el("p", "note", "No courses installed."));
  } catch (err) {
    home.replaceChildren(el("p", "error", err.message));
  }
}

async function openCourse(id) {
  course = await get(`/api/courses/${id}`);
  chapters.clear();
  showCourse();
}

function showCourse() {
  $("courseHome").hidden = true;
  layout().hidden = false;
  side = course.side;
  board.orient(side);
  stop(false);
  $("courseTitle").textContent = course.title;
  renderCourse();
  idleBoard();
  $("courseMessages").replaceChildren();
  say("note", "", `Welcome to **${course.title}**. Pick a chapter on the left, or press the green button to continue where you left off. ` +
    `You always play ${side === "white" ? "White" : "Black"}.`);
}

function idleBoard() {
  setChip([]);
  controls();
  $("stageLabel").textContent = "";
  getPos([]).then((pos) => { if (!session && active) board.show(pos, null); });
}

// ------------------------------------------------------------ progress UI
function bar(percent) {
  const outer = el("div", "bar");
  const fill = el("div");
  fill.style.width = `${percent}%`;
  outer.append(fill);
  return outer;
}

function renderCourse() {
  $("courseFill").style.width = `${course.percent}%`;
  $("coursePercent").textContent =
    `${course.percent}% of the course complete (${course.lines} variations × learn, test, memorize)`;
  const next = nextUp();
  $("courseNext").textContent = next.label;
  $("courseNext").disabled = !next.action;
  $("courseNext").onclick = next.action;
  $("courseHint").textContent = next.note || "";

  const list = $("chapterList");
  list.replaceChildren();
  let group = null;
  for (const chapter of course.chapters) {
    if (chapter.group !== group) {
      group = chapter.group;
      if (group) list.append(el("h3", "group", group));
    }
    list.append(chapterRow(chapter));
  }
}

function nextUp() {
  const ready = course.chapters.find((c) => c.ready > 0);
  if (ready) {
    return { label: `Memorize: ${ready.title} (${ready.ready} ready)`,
      action: () => startRun("memorize", ready.id),
      note: "These variations passed their test a while ago. Prove you remember them." };
  }
  const todo = course.chapters.find((c) => c.test < c.lines);
  if (todo) {
    const learning = todo.learn < todo.lines;
    return { label: `${learning ? "Learn" : "Test"}: ${todo.title}`,
      action: () => (learning ? startLearn(todo.id) : startRun("test", todo.id)),
      note: `Memorizing unlocks ${course.memorize_hours} hours after a variation's test, so you cannot finish in one sitting.` };
  }
  if (course.percent >= 100) return { label: "Course complete", action: null, note: "Every variation memorized." };
  return { label: "Come back later to memorize", action: null,
    note: `Memorizing unlocks ${course.memorize_hours} hours after you pass a variation's test.` };
}

function chapterRow(summary) {
  const box = el("div", "chapter" + (open.has(summary.id) ? " open" : ""));
  const head = el("button", "chapter-head");
  head.append(el("span", "ctitle", summary.title), bar(summary.percent),
    el("span", "note", `${summary.memorize}/${summary.lines}`));
  head.title = `Learned ${summary.learn}, tested ${summary.test}, memorized ${summary.memorize} of ${summary.lines}`;
  head.onclick = async () => {
    if (open.has(summary.id)) open.delete(summary.id);
    else { open.clear(); open.add(summary.id); await loadChapter(summary.id); }
    renderCourse();
    $("chapterList").querySelector(".chapter.open")?.scrollIntoView({ block: "start", behavior: "smooth" });
  };
  box.append(head);
  const data = chapters.get(summary.id);
  if (open.has(summary.id) && data) box.append(chapterBody(summary, data));
  return box;
}

async function loadChapter(id, force = false) {
  if (force || !chapters.has(id)) chapters.set(id, await get(`/api/courses/${course.id}/${id}`));
  return chapters.get(id);
}

function eligible(mode, line) {
  const { learn, test, memorize } = line.done;
  if (mode === "learn") return !learn;
  if (mode === "test") return learn && !test;
  return test && !memorize && line.memorize_in === 0;
}

function chapterBody(summary, data) {
  const body = el("div", "chapter-body");
  if (data.intro) body.append(el("p", "note", data.intro));
  const actions = el("div", "row");
  const count = (mode) => data.lines.filter((l) => eligible(mode, l)).length;
  const mk = (label, enabled, title, run, accent = false) => {
    const b = el("button", accent ? "accent" : "", label);
    b.disabled = !enabled;
    b.title = title;
    b.onclick = run;
    return b;
  };
  const learned = data.lines.filter((l) => l.done.learn).length;
  const fresh = count("learn");
  actions.append(
    mk(fresh ? `▶ Learn next (${fresh} new)` : "▶ Review", true,
      "Watch the next variation play out, then step through it and try your own moves",
      () => startLearn(data.id), true),
    mk("Explore", true, "Walk through the chapter's opening tree and try any move yourself",
      () => startLearn(data.id, null, { explore: true })),
    mk(count("test") ? `Test (${count("test")})` : "Practice", learned > 0,
      "Play it yourself against realistic replies. Hints allowed.", () => startRun("test", data.id)),
    mk(`Memorize (${count("memorize")})`, count("memorize") > 0,
      count("memorize") ? "No hints, no mistakes" : "Needs a passed test and a break since then",
      () => startRun("memorize", data.id)),
  );
  body.append(actions);
  body.append(el("p", "note", "Pick a variation to watch it. Every line has its own moves listed under its name."));
  const list = el("ul", "variations");
  for (const line of data.lines) {
    const li = el("li");
    const top = el("div", "vtop");
    const pips = el("span", "pips");
    for (const stage of ["learn", "test", "memorize"]) {
      const pip = el("i", line.done[stage] ? "on" : "", stage[0].toUpperCase());
      pip.title = STAGE_LABEL[stage] + (line.done[stage] ? ": done" : ": not yet");
      pips.append(pip);
    }
    const name = el("span", "vname", line.name);
    if (line.trap) name.prepend(el("b", "trap", "Trap "));
    top.append(pips, name);
    if (line.done.test && !line.done.memorize && line.memorize_in > 0) {
      top.append(el("span", "wait", `⏳ ${waitText(line.memorize_in)}`));
    }
    top.append(el("span", "play", "▶"));
    li.append(top, el("div", "vmoves", `${line.moves}`));
    li.title = `${line.moves}\n\nClick to watch this variation`;
    li.onclick = () => startLearn(data.id, line.key);
    list.append(li);
  }
  body.append(list);
  return body;
}

const waitText = (seconds) => seconds >= 3600 ? `${Math.ceil(seconds / 3600)}h` : `${Math.max(1, Math.ceil(seconds / 60))}m`;

// -------------------------------------------------------------------- chat
const chat = () => $("courseMessages");

function say(kind, where, text) {
  const box = el("div", `msg ${kind}`);
  if (where) box.append(el("span", "where", where));
  const body = el("div");
  render(body, text);
  box.append(body);
  chat().append(box);
  chat().scrollTop = chat().scrollHeight;
  return box;
}

const label = (ply, san) => `${Math.ceil(ply / 2)}${ply % 2 ? "." : "..."}${san}${san ? ` · ${ply % 2 ? "White" : "Black"}` : ""}`;

function setChip(names) {
  const chip = $("variationChip");
  chip.hidden = !names.length && !session;
  chip.replaceChildren();
  if (!names.length) {
    if (session) chip.append(el("span", "muted", session.chapter.title));
    return;
  }
  names.forEach((name, i) => {
    if (i) chip.append(el("span", "sep", "›"));
    chip.append(el("span", i === names.length - 1 ? "last" : "", name));
  });
}

// --------------------------------------------------------------- positions
async function getPos(moves) {
  const key = moves.join(" ");
  if (!positions.has(key)) positions.set(key, await send("/api/position", { moves }));
  return positions.get(key);
}

const isPlayerTurn = (moves) => (moves.length % 2 === 0) === (side === "white");

function studyChildren(node, moves) {
  const kids = node.ch || [];
  return isPlayerTurn(moves) ? kids.slice(0, 1) : kids;
}

function pathTo(nodes, key, trail = []) {
  for (const node of nodes) {
    const next = [...trail, node];
    if (node.l === key) return next;
    const found = pathTo(node.ch || [], key, next);
    if (found) return found;
  }
  return null;
}

// ------------------------------------------------------------- sessions
function stop(redraw = true) {
  session = null;
  $("explorePanel").hidden = true;
  document.body.classList.remove("in-session");
  if (redraw && active && course) { idleBoard(); status(""); }
}

function begin(mode, chapter) {
  session = { mode, chapter, moves: [], node: { ch: chapter.tree }, trail: [], msgs: [], hints: 0,
    mistakes: 0, auto: false, off: null, offMsgs: [], hintLevel: 0, busy: false, over: false, credited: false };
  document.body.classList.add("in-session");
  board.orient(side);
  $("stageLabel").textContent = `${STAGE_LABEL[mode]} · ${chapter.title}`;
  if (mode !== "learn") {
    say("note", "", `**${STAGE_LABEL[mode]}: ${chapter.title}.** ` + {
      test: "Play your moves. The opponent now chooses its replies, so expect different lines. Hints are allowed.",
      memorize: "No hints. One wrong move ends the run. The opponent chooses its replies.",
    }[mode]);
  }
  return session;
}

async function startLearn(chapterId, key, { explore = false } = {}) {
  const chapter = await loadChapter(chapterId, true);
  $("courseMessages").replaceChildren();
  const target = key || (explore ? chapter.lines[0] : chapter.lines.find((l) => !l.done.learn) || chapter.lines[0]).key;
  const s = begin("learn", chapter);
  s.line = target;
  s.path = pathTo(chapter.tree, target);
  s.off = null;
  s.offMsgs = [];
  s.auto = !explore;
  const line = chapter.lines.find((l) => l.key === target);
  say("note", "", explore
    ? "**Explore.** Move any piece for either side, or pick a move from the list. I will tell you if it is another variation, a rare line or a mistake."
    : `**${line.name}**${line.trap ? " (a trap for the opponent)" : ""}. Watching it play through. Press pause, or move any piece yourself, to try your own idea.`);
  await showAt(s);
  if (s.auto) autoplay(s);
}

async function startRun(mode, chapterId) {
  const chapter = await loadChapter(chapterId, true);
  $("courseMessages").replaceChildren();
  const s = begin(mode, chapter);
  s.wanted = new Set(chapter.lines.filter((l) => eligible(mode, l)).map((l) => l.key));
  s.memo = new Map();
  await advance(s);
}

function restart() {
  if (!session) return;
  const { mode, chapter, line } = session;
  $("courseMessages").replaceChildren();
  if (mode === "learn") startLearn(chapter.id, line);
  else startRun(mode, chapter.id);
}

// ------------------------------------------------------------------ learn
// While learning, the student can move any piece for either side. A move that
// is in the course switches to that variation; any other move leaves the course
// ("off") and is only judged by the engine until the student goes back.
const fullMoves = (s) => [...s.moves, ...(s.off ? s.off.moves : [])];
const currentNode = (s) => (s.moves.length ? s.path[s.moves.length - 1] : { ch: s.chapter.tree });

async function showAt(s) {
  const moves = fullMoves(s);
  const pos = await getPos(moves);
  if (session !== s) return;
  s.pos = pos;
  board.show(pos, (uci) => exploreMove(s, uci), { lastMove: moves.at(-1) });
  setChip(s.off ? [] : s.path.slice(0, s.moves.length).map((n) => n.n).filter(Boolean));
  status(s.off ? "Off the course: your own moves are judged by the engine"
    : `${pos.turn === "white" ? "White" : "Black"} to move`);
  renderExplore(s);
  controls();
}

function renderExplore(s) {
  const panel = $("explorePanel");
  panel.hidden = !s || s.mode !== "learn";
  if (panel.hidden) return;
  const box = $("exploreBody");
  box.replaceChildren();
  $("exploreBack").hidden = !s.off;
  if (s.off) {
    box.append(el("p", "note", "You left the course. Keep playing to see what happens, or go back."));
    return;
  }
  const node = currentNode(s);
  const kids = node.ch || [];
  const mine = isPlayerTurn(s.moves);
  $("exploreTitle").textContent = mine ? "Your move: the course plays" : "Opponent's options";
  if (!kids.length) return box.append(el("p", "note", "End of this line."));
  kids.forEach((kid, i) => {
    const study = !mine || i === 0;
    const tag = study ? (kid.k === "trap" ? "Trap" : mine ? "Course move" : kid.n || "Reply") : ALT_LABEL[kid.k];
    const b = el("button", "choice" + (kid === s.path[s.moves.length] ? " current" : "") + (study ? "" : " alt"));
    b.append(el("b", "", kid.s), el("span", "", tag));
    b.title = kid.c || "";
    b.onclick = () => exploreMove(s, kid.u);
    box.append(b);
  });
  box.append(el("p", "note", mine
    ? "The first move is the one the course teaches. Try the others to see why they are not."
    : "Each reply leads to a different variation. Pick one to follow it."));
}

function descend(node) {
  const trail = [];
  for (let n = node; n.ch?.length; ) { n = n.ch[0]; trail.push(n); }
  return trail;
}

async function exploreMove(s, uci) {
  if (session !== s || s.mode !== "learn" || s.busy) return;
  s.busy = true;
  s.auto = false;
  try {
    if (s.off) return await offMove(s, uci);
    const i = s.moves.length;
    const node = currentNode(s);
    const mine = isPlayerTurn(s.moves);
    const kid = (node.ch || []).find((k) => k.u === uci);
    if (s.path[i] && uci === s.path[i].u) { s.busy = false; return await learnStep(1); }
    if (kid && (!mine || kid === node.ch[0])) {
      s.path = [...s.path.slice(0, i), kid, ...descend(kid)];
      s.line = s.path.at(-1).l;
      const name = s.chapter.lines.find((l) => l.key === s.line)?.name;
      say("note", "", `That is a different variation: **${name}**. Following it.`);
      s.busy = false;
      return await learnStep(1);
    }
    await leaveCourse(s, uci, kid);
  } finally {
    s.busy = false;
    if (session === s) controls();
  }
}

async function leaveCourse(s, uci, alt) {
  const before = fullMoves(s);
  const mine = isPlayerTurn(s.moves);
  const courseMove = mine ? currentNode(s).ch?.[0]?.s : null;
  s.off = { moves: [uci] };
  await explain(s, before, uci, { alt, courseMove, first: true });
}

async function offMove(s, uci) {
  const before = fullMoves(s);
  s.off.moves.push(uci);
  await explain(s, before, uci, {});
}

/** Show the move, ask the engine about it and say what it means. */
async function explain(s, before, uci, { alt, courseMove, first }) {
  const ply = before.length + 1;
  const white = ply % 2 === 1;
  const mine = (white) === (side === "white");
  const pos = await getPos([...before, uci]);
  if (session !== s) return;
  s.pos = pos;
  board.show(pos, (m) => exploreMove(s, m), { lastMove: uci });
  setChip([]);
  status("Off the course: your own moves are judged by the engine");
  const note = say("pending", label(ply, "…"), "Thinking…");
  s.offMsgs.push(note);
  controls();
  let g = null;
  try { g = await send("/api/courses/grade", { moves: before, uci }); } catch { /* engine missing */ }
  if (session !== s) return;
  const san = g?.san || alt?.s || uci;
  const who = white ? "White" : "Black";
  let kind = "note";
  let text;
  const eng = g?.eval ? ` Engine: ${g.eval}.` : "";
  if (alt?.c) {
    kind = alt.k === "bad" ? "bad" : "warn";
    text = `**${ALT_LABEL[alt.k]}.** ${alt.c}${eng}`;
  } else if (!g || !g.grade) {
    text = `${san} is not in this course.`;
  } else if (mine) {
    const course_ = courseMove ? ` The course plays **${courseMove}** here.` : "";
    if (["best", "excellent", "good"].includes(g.grade)) {
      kind = "warn";
      text = `${san} is a fine move, but it is not what this course teaches.${course_}${eng}`;
    } else {
      kind = "bad";
      const word = g.grade === "inaccuracy" ? "a little inaccurate" : `a ${g.grade}`;
      text = `${san} is ${word}; the engine prefers **${g.best}**.${course_}${eng}`;
    }
  } else if (["best", "excellent", "good"].includes(g.grade)) {
    kind = "warn";
    text = `${who} can play ${san} too. It is not in this course, so it counts as a different variation we do not study.${eng}` +
      (g.reply ? ` A natural reply is **${g.reply}**.` : "");
  } else {
    kind = "good";
    const word = g.grade === "inaccuracy" ? "a small inaccuracy" : `a ${g.grade}`;
    text = `${san} is ${word} by ${who}.${eng}` + (g.reply ? ` Punish it with **${g.reply}**.` : "");
  }
  note.remove();
  s.offMsgs.splice(s.offMsgs.indexOf(note), 1, say(kind, label(ply, san), text));
  if (!mine && g?.reply_uci && g.grade && !["best", "excellent", "good"].includes(g.grade)) {
    board.setArrows([{ uci: g.reply_uci, color: "green" }]);
  }
  renderExplore(s);
}

function backToCourse(s) {
  if (!s?.off) return;
  s.off = null;
  s.offMsgs.splice(0).forEach((m) => m.remove());
  say("note", "", "Back on the course.");
  showAt(s);
}

async function learnStep(delta) {
  const s = session;
  if (!s || s.mode !== "learn" || s.busy) return;
  if (s.off) {
    if (delta < 0) {
      s.off.moves.pop();
      s.offMsgs.pop()?.remove();
      if (!s.off.moves.length) { s.off = null; }
      return showAt(s);
    }
    return;
  }
  if (delta > 0 && s.moves.length === s.path.length) return nextVariation(s);
  if (delta < 0 && !s.moves.length) return;
  if (delta > 0) {
    const node = s.path[s.moves.length];
    s.moves.push(node.u);
    s.msgs.push(node.c ? say(isPlayerTurn(s.moves.slice(0, -1)) ? "mine" : "bot", label(s.moves.length, node.s), node.c) : null);
    await showAt(s);
    if (s.moves.length === s.path.length) await finishLearn(s);
  } else {
    s.moves.pop();
    s.msgs.pop()?.remove();
    await showAt(s);
  }
}

async function autoplay(s) {
  if (s.autoRunning) return;
  s.autoRunning = true;
  controls();
  while (session === s && s.auto && !s.off && s.moves.length < s.path.length) {
    await sleep(s.moves.length ? 1700 : 900);
    if (session !== s || !s.auto || s.off || s.busy) break;
    await learnStep(1);
  }
  s.autoRunning = false;
  if (session === s) { s.auto = false; controls(); }
}

function toggleAuto() {
  const s = session;
  if (!s || s.mode !== "learn") return;
  if (s.off) return;
  if (s.auto) { s.auto = false; return controls(); }
  if (s.moves.length === s.path.length) {
    s.moves = [];
    s.msgs.splice(0).forEach((m) => m?.remove());
    s.auto = true;
    showAt(s).then(() => autoplay(s));
    return;
  }
  s.auto = true;
  autoplay(s);
}

async function finishLearn(s) {
  const result = await send(`/api/courses/${course.id}/progress`, { line: s.line, stage: "learn" });
  say("good", "", "End of the variation. You have **learned** it. Move any piece to explore, or head to the test.");
  await applyProgress(s, result, s.line);
  controls();
}

async function nextVariation(s) {
  const lines = s.chapter.lines;
  const i = lines.findIndex((l) => l.key === s.line);
  const pick = lines.slice(i + 1).find((l) => !l.done.learn) || lines.slice(i + 1)[0];
  if (!pick) return say("note", "", "That was the last variation in this chapter.");
  $("courseMessages").replaceChildren();
  startLearn(s.chapter.id, pick.key);
}

// Test and memorize: the opponent picks its replies the way a real one would.
function hasWanted(s, node, moves) {
  if (s.memo.has(node)) return s.memo.get(node);
  const kids = studyChildren(node, moves);
  const result = node.l ? s.wanted.has(node.l)
    : kids.some((kid) => hasWanted(s, kid, [...moves, kid.u]));
  s.memo.set(node, result);
  return result;
}

function pickReply(s) {
  const kids = studyChildren(s.node, s.moves);
  const weights = kids.map((kid, i) => {
    const base = kid.k === "trap" ? 1 : i === 0 ? 5 : 3;
    return base * (hasWanted(s, kid, [...s.moves, kid.u]) ? 8 : 1);
  });
  let roll = Math.random() * weights.reduce((a, b) => a + b, 0);
  for (let i = 0; i < kids.length; i++) if ((roll -= weights[i]) < 0) return kids[i];
  return kids.at(-1);
}

async function step(s, node) {
  s.moves.push(node.u);
  s.node = node;
  s.trail.push(node);
  const pos = await getPos(s.moves);
  if (session !== s) return null;
  setChip(s.trail.map((n) => n.n).filter(Boolean));
  return pos;
}

async function advance(s) {
  while (session === s) {
    const kids = studyChildren(s.node, s.moves);
    if (!kids.length) return finishRun(s);
    if (isPlayerTurn(s.moves)) {
      const pos = await getPos(s.moves);
      if (session !== s) return;
      s.pos = pos;
      s.busy = false;
      board.show(pos, (uci) => onUserMove(s, uci), { lastMove: s.moves.at(-1) });
      status("Your move");
      return controls();
    }
    s.busy = true;
    controls();
    await sleep(s.moves.length ? 650 : 350);
    if (session !== s) return;
    const reply = pickReply(s);
    const pos = await step(s, reply);
    if (!pos) return;
    board.show(pos, null, { lastMove: reply.u });
    if (reply.c) say(reply.k === "trap" ? "warn" : "bot", label(s.moves.length, reply.s), reply.c);
  }
}

function correctMove(s) {
  return s.node.ch?.[0];
}

async function onUserMove(s, uci) {
  if (session !== s || s.busy || s.over) return;
  s.busy = true;
  s.hintLevel = 0;
  const right = correctMove(s);
  const where = label(s.moves.length + 1, "");
  if (right && uci === right.u) {
    const pos = await step(s, right);
    if (!pos) return;
    board.show(pos, null, { lastMove: uci });
    if (right.c && s.mode !== "memorize") say("mine", label(s.moves.length, right.s), right.c);
    return advance(s);
  }
  s.mistakes++;
  const before = s.pos;
  const alt = (s.node.ch || []).slice(1).find((k) => k.u === uci);
  let grade = null;
  if (!alt) grade = await send("/api/courses/grade", { moves: s.moves, uci }).catch(() => null);
  if (session !== s) return;
  const played = alt?.s || grade?.san || uci;
  const course_move = right?.s;
  if (alt) {
    say(alt.k === "bad" ? "bad" : "warn", `${where}${played} · ${ALT_LABEL[alt.k]}`, alt.c);
  } else if (grade && ["blunder", "mistake", "inaccuracy"].includes(grade.grade)) {
    say("bad", `${where}${played} · ${grade.grade}`,
      `${played} loses ground here; the engine prefers **${grade.best}**. This course plays **${course_move}**.`);
  } else {
    say("warn", `${where}${played} · off course`,
      `${played} is a reasonable move, but it is not in this course. The course plays **${course_move}**.`);
  }
  if (s.mode === "memorize") {
    s.over = true;
    board.show(before, null, { arrows: [{ uci: right.u, color: "green" }] });
    say("bad", "", "That ends this run. Each move must come from memory, so try again.");
    status("Run failed");
    return controls();
  }
  await sleep(900);
  if (session !== s) return;
  s.busy = false;
  board.show(before, (move) => onUserMove(s, move), { lastMove: s.moves.at(-1) });
  controls();
}

function hint() {
  const s = session;
  const right = s && s.mode === "test" && !s.busy && !s.over && correctMove(s);
  if (!right) return;
  s.hints++;
  s.hintLevel++;
  const from = right.u.slice(0, 2);
  const arrow = s.hintLevel === 1 ? from + from : right.u;
  board.setArrows([{ uci: arrow, color: "green" }]);
  status(s.hintLevel === 1 ? "Hint: move this piece" : "Hint: this move");
}

async function finishRun(s) {
  s.over = true;
  s.busy = false;
  const leaf = s.node.l;
  const line = s.chapter.lines.find((l) => l.key === leaf);
  const name = line ? line.name : "this variation";
  status("Variation complete");
  if (!line || !eligible(s.mode, line)) {
    say("note", "", `You reached **${name}**. It does not count toward ${STAGE_LABEL[s.mode].toLowerCase()} yet ` +
      (s.mode === "memorize" ? "(it has not unlocked)." : "(learn it first)."));
    return controls();
  }
  if (s.mode === "memorize" && (s.hints || s.mistakes)) {
    say("warn", "", "Finished, but not clean enough to count.");
    return controls();
  }
  const result = await send(`/api/courses/${course.id}/progress`, {
    line: leaf, stage: s.mode, hints: s.hints, mistakes: s.mistakes });
  if (result.accepted) {
    say("good", "", `**${name}** complete: ${STAGE_LABEL[s.mode].toLowerCase()} passed` +
      (s.mistakes ? ` after ${s.mistakes} mistake${s.mistakes > 1 ? "s" : ""}.` : " with no mistakes."));
    if (s.mode === "test") say("note", "", `Memorizing this one unlocks in ${course.memorize_hours} hours. Come back then.`);
  } else say("warn", "", result.reason);
  await applyProgress(s, result, leaf);
  controls();
}

async function applyProgress(s, result, key) {
  course = result.course;
  const line = s.chapter.lines.find((l) => l.key === key);
  line.done = result.line.done;
  line.memorize_in = result.line.memorize_in;
  renderCourse();
}

// ---------------------------------------------------------------- controls
function controls() {
  const s = session;
  $("courseNav").hidden = !active;
  const learn = s?.mode === "learn";
  $("cBack").hidden = !learn;
  $("cAuto").hidden = !learn;
  $("cOff").hidden = !(learn && s.off);
  $("cHint").hidden = !s || learn;
  $("cHint").disabled = !s || s.mode !== "test" || s.busy || s.over;
  $("cHint").title = s?.mode === "memorize" ? "No hints while memorizing" : "Show a hint (h)";
  $("cRestart").disabled = !s;
  $("cStop").disabled = !s;
  $("cBack").disabled = !s || s.busy || (learn && !s.moves.length && !s.off) || (!learn && true);
  $("cAuto").textContent = learn && s.auto ? "⏸ Pause" : "▶ Play";
  $("cAuto").disabled = !learn || !!s.off;
  const next = $("cNext");
  next.hidden = !s || (!learn && !s.over);
  if (learn) {
    const atEnd = !s.off && s.moves.length === s.path.length;
    next.textContent = atEnd ? "Next variation ▶" : "Next ▶";
    next.disabled = s.busy || !!s.off;
  } else if (s) {
    next.textContent = "Next run ▶";
  }
  if (!s) $("explorePanel").hidden = true;
}

$("cNext").onclick = () => {
  const s = session;
  if (!s) return;
  s.auto = false;
  if (s.mode === "learn") learnStep(1);
  else restart();
};
$("cBack").onclick = () => learnStep(-1);
$("cAuto").onclick = toggleAuto;
$("cOff").onclick = () => backToCourse(session);
$("exploreBack").onclick = () => backToCourse(session);
$("cHint").onclick = hint;
$("cRestart").onclick = restart;
$("cStop").onclick = () => { stop(); say("note", "", "Session ended."); };
$("cFlip").onclick = () => board.flip();
$("courseBack").onclick = () => showHome();

export function key(event) {
  if (!active || !session) return false;
  const actions = { ArrowRight: () => { if (session.mode === "learn") session.auto = false; if (!$("cNext").hidden && !$("cNext").disabled) $("cNext").click(); },
    ArrowLeft: () => { if (session.mode === "learn") session.auto = false; if (!$("cBack").hidden && !$("cBack").disabled) $("cBack").click(); },
    " ": () => { if (session.mode === "learn") toggleAuto(); }, h: hint };
  if (!actions[event.key]) return false;
  actions[event.key]();
  return true;
}
