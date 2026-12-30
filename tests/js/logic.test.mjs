import test from 'node:test';
import assert from 'node:assert/strict';
import {
  actionsLine,
  ageText,
  badgeLetter,
  canSend,
  cleanText,
  filterItems,
  mergeTurns,
  newestTs,
  pendingTurn,
  pollDelay,
  reconcile,
  routeOf,
  sequencer,
  sourceChips,
  staleText,
  MAX_SEND,
} from '../../src/orberad_assistant_chat/static/logic.js';

const T = (id, ts, role = 'assistant', text = id) => ({ id, ts, role, text });

test('mergeTurns dedupes by id (newer copy wins), sorts oldest first, keeps pending last', () => {
  const have = [
    T('b', '2030-07-19T16:20:00Z'),
    { ...T('p', '2030-07-19T15:10:00Z', 'user', 'hi'), pending: true },
  ];
  const got = mergeTurns(have, [
    T('a', '2030-07-19T16:12:00Z', 'user'),
    { ...T('b', '2030-07-19T16:20:00Z'), text: 'edited' },
  ]);
  assert.deepEqual(
    got.map((t) => t.id),
    ['a', 'b', 'p'],
  );
  assert.equal(got[1].text, 'edited');
  assert.deepEqual(mergeTurns(null, undefined), []);
});

test('a pending turn is dropped once a new turn of yours has the same text', () => {
  const p = pendingTurn('hello', 1000);
  assert.equal(p.pending, true);
  assert.equal(p.role, 'user');
  assert.equal(reconcile([p]).length, 1);
  const real = T('s1', '2030-07-19T16:20:00Z', 'user', 'hello');
  assert.deepEqual(
    reconcile([p, real]).map((t) => t.id),
    ['s1'],
  );
  const reply = T('s2', '2030-07-19T16:20:00Z', 'assistant', 'hello');
  assert.equal(reconcile([p, reply]).length, 2, 'a reply with the same words is not your message');
});

test('the same words said earlier are not the message just sent', () => {
  const old = T('s1', '2030-07-19T16:20:00Z', 'user', 'thanks');
  const p = pendingTurn('thanks', 1000, [old]);
  assert.equal(reconcile([old, p]).length, 2);
  const real = T('s3', '2030-07-19T16:25:00Z', 'user', 'thanks');
  assert.deepEqual(
    reconcile([old, p, real]).map((t) => t.id),
    ['s1', 's3'],
  );
  const twice = [pendingTurn('again', 1), pendingTurn('again', 2)];
  assert.equal(reconcile([...twice, T('a', '', 'user', 'again')]).length, 2, 'one for one');
});

test('a message the server cleaned still replaces its pending turn', () => {
  const p = pendingTurn('  hi\u0007 there\r\nsecond line\u202e ', 1000);
  assert.equal(p.text, 'hi there\nsecond line');
  assert.equal(cleanText('a\u0000b\ud800c'), 'abc');
  const real = T('s1', '2030-07-19T16:20:00Z', 'user', 'hi there\nsecond line');
  assert.deepEqual(
    reconcile([real, p]).map((t) => t.id),
    ['s1'],
  );
});

test('the turn the assistant named replaces the pending one, whatever its text', () => {
  const p = { ...pendingTurn('see you', 1000), turn: 't9' };
  const same = T('t8', '2030-07-19T16:20:00Z', 'user', 'see you');
  const named = T('t9', '2030-07-19T16:21:00Z', 'user', 'See you!');
  assert.deepEqual(
    reconcile([same, named, p]).map((t) => t.id),
    ['t8', 't9'],
  );
  assert.equal(reconcile([{ ...p, known: ['t8'] }, same]).length, 2, 'not yet there');
  const reused = { ...pendingTurn('again', 1000, [same]), turn: 't8' };
  assert.equal(reconcile([same, reused]).length, 2, 'a turn shown before is never the one sent');
});

test('an older answer that arrives after a newer one loses and doubles nothing', () => {
  const shown = [T('t1', '2030-07-19T16:20:00Z', 'user', 'hello'), T('t2', '2030-07-19T16:20:05Z')];
  const p = pendingTurn('next one', Date.parse('2030-07-19T16:21:00Z'), shown);
  const older = { turns: shown };
  const newer = {
    turns: [
      ...shown,
      T('t3', '2030-07-19T16:21:01Z', 'user', 'next one'),
      T('t4', '2030-07-19T16:21:02Z', 'assistant', 'echo: next one'),
    ],
  };
  let turns = mergeTurns(shown, [p]);
  for (const answer of [newer, older]) turns = reconcile(mergeTurns(turns, answer.turns));
  assert.deepEqual(
    turns.map((t) => t.id),
    ['t1', 't2', 't3', 't4'],
  );
  turns = mergeTurns(shown, [p]);
  for (const answer of [older, newer, older]) turns = reconcile(mergeTurns(turns, answer.turns));
  assert.deepEqual(
    turns.map((t) => t.id),
    ['t1', 't2', 't3', 't4'],
  );
});

test('an answer asked for before one already taken is not taken', () => {
  const answers = sequencer();
  const first = answers.ask();
  const second = answers.ask();
  assert.equal(answers.take(second), true);
  assert.equal(answers.take(first), false, 'the slow first answer comes last');
  const third = answers.ask();
  assert.equal(answers.take(third), true);
});

test('canSend: loading, read-only, no ask, empty, too long', () => {
  assert.equal(canSend(null, null, 'x').ok, false);
  assert.match(canSend({ readonly: true }, {}, 'x').why, /read-only/);
  assert.match(canSend({}, { can_ask: false }, 'x').why, /does not take/);
  assert.equal(canSend({}, { can_ask: true }, '  ').why, 'empty');
  assert.equal(canSend({}, null, 'x'.repeat(MAX_SEND + 1)).ok, false);
  assert.deepEqual(canSend({}, { can_ask: true }, 'ok'), { ok: true, why: '' });
});

test('pollDelay backs off 2 s .. 16 s', () => {
  assert.deepEqual([0, 1, 2, 3, 9].map(pollDelay), [2000, 4000, 8000, 16000, 16000]);
});

test('actionsLine', () => {
  assert.equal(
    actionsLine({ actions: [{ name: 'calendar.lookup', status: 'ok' }] }),
    'calendar.lookup ok',
  );
  const four = [1, 2, 3, 4].map(() => ({ name: 't', status: 'ok' }));
  assert.equal(actionsLine({ actions: four }), 't ok, t ok, t ok · 4 actions');
  assert.equal(actionsLine({}), '');
});

test('the feed: chips, filter, letters, targets, newest', () => {
  const feed = {
    items: [
      { src: 'notices', ts: '2030-07-19T16:20:00+00:00' },
      { src: 'assistant', ts: '2030-07-19T17:20:00+01:00' },
    ],
    sources: [
      { id: 'notices', label: 'Notices' },
      { id: 'schedules', label: 'Schedules' },
      { id: 'assistant', label: 'Assistant' },
    ],
  };
  assert.deepEqual(
    sourceChips(feed).map((c) => c.id),
    ['all', 'notices', 'assistant'],
  );
  assert.equal(filterItems(feed.items, 'notices').length, 1);
  assert.equal(filterItems(feed.items, 'all').length, 2);
  assert.equal(badgeLetter('schedules', feed.sources), 'S');
  assert.equal(badgeLetter('assistant', feed.sources), 'A');
  assert.equal(badgeLetter('other'), 'O');
  assert.deepEqual(routeOf({ ref: 'box1/x', route: 'x/a' }), { agent: 'box1/x' });
  assert.deepEqual(routeOf({ route: 'x/assistant/chat-1' }), { route: '/app/x/assistant/chat-1' });
  assert.equal(routeOf({}), null);
  assert.equal(newestTs(feed.items), '2030-07-19T16:20:00+00:00');
  assert.equal(newestTs([]), '');
});

test('ageText and staleText', () => {
  const now = Date.parse('2030-07-19T21:30:00Z');
  assert.equal(ageText('2030-07-19T21:29:30Z', now), 'now');
  assert.equal(ageText('2030-07-19T21:25:00Z', now), '5 min');
  assert.equal(ageText('2030-07-19T18:30:00Z', now), '3 h');
  assert.equal(ageText('2030-07-17T21:30:00Z', now), '2 d');
  assert.equal(ageText('', now), '');
  assert.equal(staleText(null, now), '');
  assert.match(staleText({ since: '2030-07-19T20:30:00Z' }, now), /^out of date since \d\d:\d\d$/);
  assert.equal(staleText({ since: '' }, now), 'out of date');
});
