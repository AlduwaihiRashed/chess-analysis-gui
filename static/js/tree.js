/** A game as a tree of moves, so variations are kept. */

export const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

export function newGame(startFen = START_FEN, headers = {}) {
  const root = { fen: startFen, children: [], parent: null };
  return { headers, root, current: root };
}

export function addChild(parent, data) {
  let node = parent.children.find((c) => c.uci === data.uci);
  if (!node) {
    node = { uci: data.uci, san: data.san, fen: data.fen, parent, children: [] };
    parent.children.push(node);
  }
  return node;
}

export function path(node) {
  const nodes = [];
  for (; node.parent; node = node.parent) nodes.unshift(node);
  return nodes;
}

export const uciPath = (node) => path(node).map((n) => n.uci);

export function lastOf(node) {
  while (node.children.length) node = node.children[0];
  return node;
}

export const mainline = (game) => path(lastOf(game.root));

/** "12." or "12..." for the move leading to `node`. */
export function moveNumber(node) {
  const fields = node.parent.fen.split(" ");
  return { number: Number(fields[5]), white: fields[1] === "w" };
}

export function label(node) {
  if (!node.parent) return "the starting position";
  const { number, white } = moveNumber(node);
  return `after ${number}${white ? "." : "..."} ${node.san}`;
}

export function fill(parent, children) {
  for (const data of children) fill(addChild(parent, data), data.children);
}

export function toPgn(game) {
  const text = [];
  const write = (parent, forceNumber) => {
    const [main, ...others] = parent.children;
    if (!main) return;
    const token = (node, force) => {
      const { number, white } = moveNumber(node);
      if (white) text.push(`${number}.`);
      else if (force) text.push(`${number}...`);
      text.push(node.san);
    };
    token(main, forceNumber);
    for (const other of others) {
      text.push("(");
      token(other, true);
      write(other, false);
      text.push(")");
    }
    write(main, others.length > 0);
  };
  write(game.root, true);
  const headers = { ...game.headers };
  if (game.root.fen !== START_FEN) Object.assign(headers, { SetUp: "1", FEN: game.root.fen });
  const result = headers.Result || "*";
  const head = Object.entries(headers).map(([k, v]) => `[${k} "${String(v).replace(/["\\]/g, "\\$&")}"]`);
  return `${head.join("\n")}${head.length ? "\n\n" : ""}${text.join(" ")} ${result}\n`;
}

const strip = (node) => ({ uci: node.uci, san: node.san, fen: node.fen, children: node.children.map(strip) });

export const serialize = (game) => JSON.stringify({
  headers: game.headers, fen: game.root.fen,
  children: game.root.children.map(strip), current: uciPath(game.current),
});

export function deserialize(text) {
  const data = JSON.parse(text);
  const game = newGame(data.fen, data.headers);
  fill(game.root, data.children);
  for (const uci of data.current) {
    game.current = game.current.children.find((c) => c.uci === uci) || game.current;
  }
  return game;
}
