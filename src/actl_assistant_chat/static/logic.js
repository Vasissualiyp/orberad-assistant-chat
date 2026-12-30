// The pure part of the page: merging turns, what may be sent, labels. No DOM, no network.
export const MAX_SEND = 20_000;
export const TAIL = 40;
export const POLL_MS = 2000;
export const POLL_MAX_MS = 16_000;

/** Turns of `have` and `incoming` as one list: deduped by id (the newer copy wins), oldest first,
 *  local pending turns kept last. */
export function mergeTurns(have, incoming) {
  const byId = new Map();
  for (const t of [...(have || []), ...(incoming || [])])
    if (t && t.id != null) byId.set(String(t.id), t);
  const all = [...byId.values()];
  const real = all.filter((t) => !t.pending);
  real.sort((a, b) => (Date.parse(a.ts) || 0) - (Date.parse(b.ts) || 0));
  return [...real, ...all.filter((t) => t.pending)];
}

// What the server removes before it sends (model.plain): control characters but newline and tab,
// lone surrogates and the marks that reorder text.
// eslint-disable-next-line no-control-regex
const CONTROL = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g;

/** A text as the server sends it on: line ends made one, control characters gone, trimmed. */
export const cleanText = (text) =>
  String(text ?? '')
    .replace(/\r\n?/g, '\n')
    .replace(CONTROL, '')
    .replace(/[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/g, '')
    .trim();

/** An optimistic turn for the text just sent. `before` are the turns shown at that moment: an old
 *  message with the same words is not this one. */
export const pendingTurn = (text, now = Date.now(), before = []) => ({
  id: 'local-' + now,
  ts: new Date(now).toISOString(),
  role: 'user',
  text: cleanText(text),
  pending: true,
  actions: [],
  turn: null, // the id of the real turn, once the assistant has named it
  // turns already shown when it was sent: none of them is this message
  known: before.filter((t) => !t.pending).map((t) => String(t.id)),
});

/** Drop a pending turn once its real turn has come: the one the assistant named, else a new turn
 *  of yours with the same text. */
export function reconcile(turns) {
  const taken = new Set();
  return turns.filter((t) => {
    if (!t.pending) return true;
    const known = new Set(t.known || []);
    const mine = (o) =>
      !o.pending && o.role === 'user' && !taken.has(String(o.id)) && !known.has(String(o.id));
    const real =
      (t.turn != null && turns.find((o) => mine(o) && String(o.id) === String(t.turn))) ||
      turns.find((o) => mine(o) && cleanText(o.text) === cleanText(t.text));
    if (real) taken.add(String(real.id));
    return !real;
  });
}

/** Answers taken in the order they were asked for: `take(seq)` is false for an answer asked
 *  for before one already taken. */
export function sequencer() {
  let asked = 0;
  let taken = 0;
  return {
    ask: () => ++asked,
    take(seq) {
      if (seq < taken) return false;
      taken = seq;
      return true;
    },
  };
}

/** May this text be sent? The server enforces the same rules. */
export function canSend(conversation, status, text) {
  if (!conversation) return { ok: false, why: 'loading' };
  if (conversation.readonly) return { ok: false, why: 'This conversation is read-only here.' };
  if (status && !status.can_ask)
    return { ok: false, why: 'Your assistant does not take messages from here.' };
  const t = String(text || '').trim();
  if (!t) return { ok: false, why: 'empty' };
  if (t.length > MAX_SEND)
    return { ok: false, why: `A message is limited to ${MAX_SEND} characters.` };
  return { ok: true, why: '' };
}

/** 2 s while it answers, doubling to 16 s after failures. */
export const pollDelay = (failures) =>
  Math.min(POLL_MAX_MS, POLL_MS * 2 ** Math.max(0, Math.min(failures || 0, 3)));

/** The actions of a turn in one line: `calendar.lookup ok, calendar.move ok · 4 actions`. */
export function actionsLine(turn) {
  const a = turn?.actions || [];
  if (!a.length) return '';
  const shown = a.slice(0, 3).map((x) => `${x.name} ${x.status}`);
  return shown.join(', ') + (a.length > 3 ? ` · ${a.length} actions` : '');
}

export const filterItems = (items, src) =>
  src && src !== 'all' ? items.filter((i) => i.src === src) : items;

/** The chips over the feed: "All", then each source that has items. */
export function sourceChips(feed) {
  const have = new Set((feed?.items || []).map((i) => i.src));
  const found = (feed?.sources || []).filter((s) => have.has(s.id));
  return [{ id: 'all', label: 'All' }, ...found];
}

export function badgeLetter(src, sources = []) {
  const label = sources.find((s) => s.id === src)?.label || src || '?';
  return label.charAt(0).toUpperCase();
}

/** Where an item leads: `{agent: ref}`, `{route}` of the app, or null. */
export function routeOf(item) {
  if (item.ref) return { agent: item.ref };
  return item.route ? { route: '/app/' + item.route } : null;
}

const clock = (ts) =>
  new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });

/** "14:02" today, else "3 Jun 14:02". */
export function timeText(iso, now = Date.now()) {
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  if (new Date(ts).toDateString() === new Date(now).toDateString()) return clock(ts);
  return `${new Date(ts).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })} ${clock(ts)}`;
}

export function ageText(iso, now = Date.now()) {
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const s = Math.max(0, (now - ts) / 1000);
  if (s < 60) return 'now';
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  return s < 86400 ? `${Math.floor(s / 3600)} h` : `${Math.floor(s / 86400)} d`;
}

/** "out of date since 14:02" for a `stale` object, else ''. */
export function staleText(stale, now = Date.now()) {
  if (!stale) return '';
  const since = timeText(stale.since, now);
  return since ? `out of date since ${since}` : 'out of date';
}

/** The newest time of the items, for "Mark all seen"; '' when there are none. */
export const newestTs = (items) =>
  items.reduce((best, i) => (Date.parse(i.ts) > (Date.parse(best) || 0) ? i.ts : best), '');
