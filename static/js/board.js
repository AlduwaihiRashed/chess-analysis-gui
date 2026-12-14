import { Chessground } from "../vendor/chessground/chessground.min.js";

const promo = document.getElementById("promo");
let position = null;   // {fen, turn, dests, check}
let onMove = () => {};

const ground = Chessground(document.getElementById("board"), {
  movable: { free: false, showDests: true },
  animation: { duration: 180 },
  highlight: { lastMove: true, check: true },
});

function pieceAt(fen, square) {
  const row = fen.split(" ")[0].split("/")[8 - Number(square[1])];
  let file = 0;
  for (const ch of row) {
    if (/\d/.test(ch)) file += Number(ch);
    else if (file++ === square.charCodeAt(0) - 97) return ch;
  }
  return null;
}

function moved(from, to) {
  const piece = pieceAt(position.fen, from);
  if (piece?.toLowerCase() !== "p" || !/[18]$/.test(to)) return onMove(from + to);
  const color = piece === "P" ? "w" : "b";
  promo.replaceChildren(...["q", "r", "b", "n"].map((p) => {
    const button = document.createElement("button");
    const img = document.createElement("img");
    img.src = `pieces/${color}${p.toUpperCase()}.svg`;
    img.alt = p;
    button.append(img);
    button.onclick = () => { promo.hidden = true; onMove(from + to + p); };
    return button;
  }));
  promo.onclick = (e) => { if (e.target === promo) { promo.hidden = true; show(position, onMove); } };
  promo.hidden = false;
}

const arrow = ({ uci, color }) => ({ orig: uci.slice(0, 2), dest: uci.slice(2, 4), brush: color });

/** Show a position. `handler` receives the UCI move the user plays, or omit it to lock the board. */
export function show(pos, handler, { lastMove, arrows = [] } = {}) {
  position = pos;
  onMove = handler || (() => {});
  promo.hidden = true;
  ground.set({
    fen: pos.fen,
    turnColor: pos.turn,
    check: pos.check ? pos.turn : false,
    lastMove: lastMove ? [lastMove.slice(0, 2), lastMove.slice(2, 4)] : undefined,
    movable: {
      color: handler ? pos.turn : undefined,
      dests: new Map(Object.entries(handler ? pos.dests || {} : {})),
      events: { after: moved },
    },
  });
  setArrows(arrows);
}

export const setArrows = (arrows) => ground.setAutoShapes(arrows.map(arrow));

export function flip() {
  ground.toggleOrientation();
  return ground.state.orientation;
}

export function orient(color) {
  if (ground.state.orientation !== color) ground.toggleOrientation();
}

new ResizeObserver(() => ground.redrawAll()).observe(document.querySelector(".board-box"));
