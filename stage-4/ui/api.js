// The documented API, the signed-in session and the requests awaiting an outcome.
const TIMEOUT_MS = 10000;
const SESSION = "dossier.session";

export const session = {
  get() {
    try {
      const s = JSON.parse(localStorage.getItem(SESSION));
      return s && typeof s.token === "string" ? s : null;
    } catch { return null; }
  },
  set(token, name) { localStorage.setItem(SESSION, JSON.stringify({ token, name })); },
  clear() { localStorage.removeItem(SESSION); },
};

/** Resolves to {status, body}; status 0 means no readable answer arrived. */
export async function call(method, path, { body, key } = {}) {
  const headers = { Accept: "application/json" };
  const s = session.get();
  if (s) headers.Authorization = `Bearer ${s.token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (key) headers["Idempotency-Key"] = key;
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), TIMEOUT_MS);
  try {
    const response = await fetch(path, {
      method, headers, cache: "no-store", signal: abort.signal,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await response.json();
    if (!data || typeof data !== "object") return { status: 0, body: null };
    return { status: response.status, body: data };
  } catch {
    return { status: 0, body: null };
  } finally {
    clearTimeout(timer);
  }
}

export const errorText = (answer) => answer.body?.error?.message || "The request was refused.";

function newKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}

/**
 * A write that may lose its response. The same subject keeps the same key and body until an
 * outcome is confirmed. `outcome(subject)` is what the screen should still be showing.
 */
function retryableWrite(path, bodyOf) {
  const pending = new Map();   // subject -> {key, retry, running}
  const outcomes = new Map();  // subject -> {uncertain, error, signedOut}
  return {
    outcome: (subject) => outcomes.get(subject) || {},
    running: (subject) => pending.get(subject)?.running,
    send(subject) {
      let entry = pending.get(subject);
      if (!entry) pending.set(subject, entry = { key: newKey(), retry: false, running: null });
      if (entry.running) return entry.running;
      const before = outcomes.get(subject) || {};
      outcomes.set(subject, { uncertain: before.uncertain });
      entry.running = call("POST", path(subject), { key: entry.key, body: bodyOf(subject) }).then((answer) => {
        entry.running = null;
        const { status, body } = answer;
        const retry = entry.retry;
        entry.retry = true;
        let result;
        if ((status === 200 || status === 202) && typeof body.domain === "string") {
          result = { ok: true, body };
          outcomes.delete(subject);
          pending.delete(subject);
        } else if (status === 401 && retry) {
          result = { uncertain: true, signedOut: true };   // confirms nothing: keep the key
          outcomes.set(subject, result);
        } else if (status >= 400 && status < 500) {
          result = { error: errorText(answer), signedOut: status === 401 };
          outcomes.set(subject, result);
          pending.delete(subject);
        } else {
          result = { uncertain: true };
          outcomes.set(subject, result);
        }
        return result;
      });
      return entry.running;
    },
    forget() { pending.clear(); outcomes.clear(); },
  };
}

export const research = retryableWrite(() => "/dossiers", (domain) => ({ domain }));
export const refresh = retryableWrite((domain) => `/dossiers/${encodeURIComponent(domain)}/refresh`, () => undefined);

export const getDossier = (domain) => call("GET", `/dossiers/${encodeURIComponent(domain)}`);

/** Every page of the list. */
export async function listAll(q) {
  const all = [];
  for (let offset = 0; ; offset += 200) {
    const query = new URLSearchParams({ limit: "200", offset: String(offset) });
    if (q) query.set("q", q);
    const answer = await call("GET", `/dossiers?${query}`);
    if (answer.status !== 200 || !Array.isArray(answer.body.dossiers)) return { answer };
    all.push(...answer.body.dossiers);
    if (!answer.body.has_more) return { answer, dossiers: all };
  }
}
