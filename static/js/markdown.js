/** Just enough Markdown for coach answers. Builds DOM nodes, never parses HTML. */

const SAN = /(?<![A-Za-z0-9-])(O-O-O|O-O|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8](?:=[QRBN])?|[a-h][1-8](?:=[QRBN])?)([+#]?)(?![A-Za-z0-9])/g;

function inline(parent, text, moves, onMove) {
  text.split(/\*\*(.+?)\*\*/g).forEach((chunk, i) => {
    const target = i % 2 ? parent.appendChild(document.createElement("strong")) : parent;
    let last = 0;
    for (const match of chunk.matchAll(SAN)) {
      const info = moves[match[1]];
      if (!info) continue;
      target.append(chunk.slice(last, match.index));
      const button = document.createElement("button");
      button.type = "button";
      button.className = "san";
      button.textContent = match[0];
      button.title = "Show on the board";
      button.onclick = () => onMove(info, match[0]);
      target.append(button);
      last = match.index + match[0].length;
    }
    target.append(chunk.slice(last));
  });
}

export function render(container, text, moves = {}, onMove = () => {}) {
  container.replaceChildren();
  let list = null;
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) { list = null; continue; }
    const bullet = line.match(/^(?:[-*•]|\d+\.)\s+(.*)/);
    if (bullet) {
      list ||= container.appendChild(document.createElement("ul"));
      inline(list.appendChild(document.createElement("li")), bullet[1], moves, onMove);
      continue;
    }
    list = null;
    const heading = line.match(/^#{1,6}\s+(.*)/);
    const el = container.appendChild(document.createElement(heading ? "h4" : "p"));
    inline(el, heading ? heading[1].replace(/\*\*/g, "") : line, moves, onMove);
  }
}
