async function fail(resp) {
  const body = await resp.json().catch(() => ({}));
  throw new Error(body.error || `Server error ${resp.status}`);
}

export async function get(url) {
  const resp = await fetch(url);
  if (!resp.ok) await fail(resp);
  return resp.json();
}

const post = (url, body) =>
  fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export async function send(url, body) {
  const resp = await post(url, body);
  if (!resp.ok) await fail(resp);
  return resp.json();
}

/** POST and call `onEvent` for each line of a newline-delimited JSON reply. */
export async function stream(url, body, onEvent) {
  const resp = await post(url, body);
  if (!resp.ok) await fail(resp);
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) if (line) onEvent(JSON.parse(line));
  }
}
