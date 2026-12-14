import { stream } from "./api.js";
import { render } from "./markdown.js";

const $ = (id) => document.getElementById(id);
const chat = $("chat");
const history = [];   // {key, role, content}
let busy = false;

const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

function setBusy(value) {
  busy = value;
  for (const b of document.querySelectorAll(".quick button, #send")) b.disabled = value;
}

export const isBusy = () => busy;

export function clearChat() {
  history.length = 0;
  for (const node of chat.querySelectorAll(".msg")) node.remove();
}

function scroll() {
  chat.scrollTop = chat.scrollHeight;
}

/**
 * Send one question to the coach and draw the answer as it arrives.
 * `context` is {start_fen, moves, label}; `hooks` are {preview, arrows}.
 */
export async function ask({ url = "/api/coach", body, context, shown, hooks }) {
  if (busy) return;
  setBusy(true);
  const key = `${context.start_fen} ${context.moves.join(" ")}`;

  const user = el("div", "msg user", shown);
  user.prepend(el("span", "where", context.label));
  const bot = el("div", "msg bot");
  const answer = el("div");
  const status = el("div", "pending", "Working...");
  bot.append(answer, status);
  chat.append(user, bot);
  scroll();

  let text = "";
  let factsText = "";
  const onEvent = (event) => {
    const follow = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 60;
    if (event.type === "status") status.textContent = event.text;
    else if (event.type === "facts") {
      factsText = event.facts;
      status.textContent = "The coach is reading the analysis...";
      hooks.arrows?.(event.arrows, key);
    } else if (event.type === "reveal") bot.insertBefore(reveal(event), answer);
    else if (event.type === "thinking") status.textContent = "The model is thinking...";
    else if (event.type === "token") {
      status.hidden = true;
      text += event.text;
      render(answer, text);
    } else if (event.type === "done") {
      render(answer, text, event.shown, (info, san) => hooks.preview(info, san));
      bot.append(...warnings(event));
    } else if (event.type === "error") bot.append(el("div", "error", event.message));
    if (follow) scroll();
  };

  try {
    await stream(url, {
      ...body, start_fen: context.start_fen, moves: context.moves,
      level: $("level").value, model: $("model").value || null, think: $("deep").checked,
      history: history.filter((h) => h.key === key).map(({ role, content }) => ({ role, content })),
    }, onEvent);
    if (text) history.push({ key, role: "user", content: shown }, { key, role: "assistant", content: text });
  } catch (err) {
    bot.append(el("div", "error", err.message));
  } finally {
    status.remove();
    if (factsText) {
      const details = el("details");
      details.append(el("summary", "", "What the engine and the program found"), el("pre", "", factsText));
      bot.append(details);
    }
    setBusy(false);
  }
}

function warnings(result) {
  const notes = [];
  if (result.invalid.length) notes.push(`These are not legal moves here: ${result.invalid.join(", ")}.`);
  if (result.wrong_claims.length) notes.push(`No such piece: ${result.wrong_claims.join(", ")}.`);
  if (result.unchecked.length) notes.push(`Not checked by the engine: ${result.unchecked.join(", ")}.`);
  return notes.length ? [el("div", "warnings", `⚠ The model may be wrong. ${notes.join(" ")}`)] : [];
}

function reveal(event) {
  const list = el("ul");
  const row = (name, value) => list.append(el("li", "", `${name}: ${value}`));
  row("Their threats", event.threats.join("; ") || "none found");
  row("Your checks", event.checks.join(", ") || "none");
  row("Your captures", event.captures.join(", ") || "none");
  row("Your move", `${event.choice} (${event.grade})`);
  row("Engine's move", `${event.best}; ${event.eval}`);
  return list;
}
