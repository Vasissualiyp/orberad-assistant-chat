// One conversation. A new Chat is made for every conversation, so that nothing of another one
// ever stands under its title. Replies are asked for while it is open and the tab is seen.
import { button, clear, h } from './dom.js';
import { errText, PAGE } from './context.js';
import {
  canSend,
  mergeTurns,
  pendingTurn,
  pollDelay,
  reconcile,
  sequencer,
  staleText,
  TAIL,
  timeText,
} from './logic.js';
import { chips } from './list.js';
import { NOT_SHOWN } from './sheets.js';
import { turnEl } from './turns.js';

const DRAFT = 'orberad.assistant-chat.draft.';

const readDraft = (id) => {
  try {
    return localStorage.getItem(DRAFT + id) || '';
  } catch {
    return '';
  }
};
const keepDraft = (id, text) => {
  try {
    if (text) localStorage.setItem(DRAFT + id, text);
    else localStorage.removeItem(DRAFT + id);
  } catch {
    // the draft lasts as long as the page
  }
};

export class Chat {
  constructor(ctx, el, id, onChange) {
    this.ctx = ctx;
    this.id = id;
    this.onChange = onChange; // the list of conversations is out of date
    this.data = null; // the last good answer
    this.turns = ctx.pending.get(id) || [];
    this.next = null;
    this.olderLoaded = false;
    this.error = null;
    this.failures = 0;
    this.sending = false;
    this.timer = 0;
    this.answers = sequencer(); // never an older answer over a newer one
    this.gone = false;
    this.drawn = '';
    this.marked = '';
    this.build(el);
    this.onVisible = () => !document.hidden && this.poll(0);
    document.addEventListener('visibilitychange', this.onVisible);
    this.load(true);
  }

  build(el) {
    this.head = h('header', { class: 'ac-head' });
    this.note = h('div', { class: 'ac-note', role: 'status' });
    this.list = h('div', { class: 'ac-turns', 'aria-live': 'polite' });
    this.input = h('textarea', {
      class: 'ac-input',
      rows: 2,
      'aria-label': 'Message to your assistant',
      placeholder: 'Message your assistant',
      value: readDraft(this.id),
      'data-testid': 'ac-input',
      oninput: () => {
        keepDraft(this.id, this.input.value);
        this.drawComposer();
      },
      onkeydown: (e) => this.key(e),
    });
    this.sendButton = button('Send', () => this.submit('click'), {
      class: 'primary',
      'data-testid': 'ac-send',
    });
    this.composer = h('div', { class: 'ac-composer', hidden: true }, this.input, this.sendButton);
    this.closed = h('p', { class: 'ac-closed muted', 'data-testid': 'ac-closed', hidden: true });
    this.root = h(
      'div',
      { class: 'ac-conv', 'data-testid': 'ac-conv', 'data-id': this.id },
      this.head,
      this.note,
      this.list,
      this.composer,
      this.closed,
    );
    clear(el, this.root);
    this.draw();
  }

  key(e) {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      this.submit('key');
    } else if (e.key === 'Escape') this.input.blur();
  }

  get canShow() {
    return this.ctx.status?.can_show !== false;
  }

  async load(first = false) {
    const seq = this.answers.ask();
    let answer = null;
    let failed = null;
    try {
      await this.ctx.loadStatus();
      if (this.canShow) answer = await this.ctx.show(this.id, { limit: TAIL, fresh: 1 });
    } catch (error) {
      failed = error;
    }
    // gone, or a later load has answered meanwhile: that one has drawn and asks again itself
    if (this.gone || !this.answers.take(seq)) return;
    if (answer && answer.source !== null) this.take(answer);
    else if (answer) failed = new Error(answer.why);
    this.failures = failed ? this.failures + 1 : 0;
    // a conversation just started may not be there yet
    this.error = failed?.code === 'not_found' && this.waiting() ? null : failed;
    this.draw(first);
    if (this.canShow) this.poll(pollDelay(this.failures));
  }

  waiting() {
    return this.turns.some((t) => t.pending);
  }

  take(answer) {
    const before = this.data?.conversation.updated;
    this.data = answer;
    this.turns = reconcile(mergeTurns(this.turns, answer.turns));
    if (!this.olderLoaded) this.next = answer.next; // else "Older..." goes on from further back
    this.keepPending();
    const updated = answer.conversation.updated;
    if (before !== undefined && before !== updated) this.onChange();
    this.markSeen(updated);
  }

  /** The messages sent here that the assistant has not listed yet, for a chat opened again. */
  keepPending() {
    this.ctx.pending.set(
      this.id,
      this.turns.filter((t) => t.pending),
    );
  }

  /** What is on the screen is not news in the Updates tab. */
  markSeen(updated) {
    if (!updated || updated === this.marked || document.hidden) return;
    this.marked = updated;
    this.ctx.seen({ ids: [`assistant:${this.id}:${updated}`] }).catch(() => {
      this.marked = '';
    });
  }

  poll(delay) {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      if (this.gone || !this.root.isConnected) return;
      // nothing is asked while the tab is hidden or the page is not shown
      if (document.hidden || !this.root.checkVisibility()) this.poll(delay);
      else this.load();
    }, delay);
  }

  async older() {
    try {
      const answer = await this.ctx.show(this.id, { limit: TAIL, before: this.next });
      if (this.gone) return;
      const height = this.list.scrollHeight;
      this.turns = mergeTurns(answer.turns, this.turns);
      this.next = answer.next;
      this.olderLoaded = true;
      this.draw();
      this.list.scrollTop += this.list.scrollHeight - height;
    } catch (error) {
      this.ctx.sdk.ui.toast(`Could not load older messages. ${errText(error)}`, { tone: 'error' });
    }
  }

  async submit(via) {
    const text = this.input.value.trim();
    const meta = this.data?.conversation || (this.canShow ? null : {});
    const check = canSend(meta, this.ctx.status, text);
    if (this.sending) return;
    if (!check.ok) {
      if (check.why !== 'empty') this.ctx.sdk.ui.toast(check.why);
      return;
    }
    this.sending = true;
    this.input.value = '';
    keepDraft(this.id, '');
    const turn = pendingTurn(text, Date.now(), this.turns);
    this.turns = mergeTurns(this.turns, [turn]);
    this.keepPending(); // a chat opened again meanwhile shows it too
    this.draw(true);
    try {
      const answer = await this.ctx.send(this.id, text, via);
      turn.turn = answer?.turn ?? null;
      this.turns = reconcile(this.turns);
      this.onChange();
    } catch (error) {
      this.turns = this.turns.filter((t) => t.id !== turn.id);
      // the text comes back, before whatever was typed meanwhile
      this.input.value = [text, this.input.value].filter(Boolean).join('\n');
      keepDraft(this.id, this.input.value);
      this.ctx.sdk.ui.toast(`Not sent. ${errText(error)}`, { tone: 'error' });
    }
    this.sending = false;
    this.keepPending();
    if (this.gone) return;
    this.draw(true);
    if (this.canShow) this.poll(300);
  }

  drawHead() {
    const c = this.data?.conversation;
    const stale = staleText(this.data?.stale) || (this.error && this.data ? 'out of date' : '');
    const asOf = this.data?.as_of ? `as of ${timeText(this.data.as_of)}` : '';
    const title = c ? c.title || 'Untitled' : this.canShow ? 'Loading…' : 'New conversation';
    clear(
      this.head,
      button('Back', () => this.ctx.sdk.nav.go(PAGE), {
        class: 'ac-back',
        'data-testid': 'ac-back',
      }),
      h(
        'div',
        { class: 'ac-heading' },
        h('h2', { text: !c && this.error ? 'Conversation' : title }),
        h('div', {
          class: 'muted',
          'data-testid': 'ac-asof',
          text: [c?.channel, asOf, stale].filter(Boolean).join(' · '),
        }),
      ),
      chips(this.ctx, this.data?.agents),
    );
  }

  drawNote() {
    clear(
      this.note,
      this.error &&
        h(
          'div',
          { class: 'ac-problem', 'data-testid': 'ac-chat-error' },
          h('span', { class: 'ac-warn', text: errText(this.error) }),
          this.error.code !== 'not_found' && button('Retry', () => this.load(true)),
        ),
      !this.canShow &&
        h('p', { class: 'muted ac-pad', 'data-testid': 'ac-notshown', text: NOT_SHOWN }),
    );
  }

  drawComposer() {
    const status = this.ctx.status;
    const c = this.data?.conversation;
    let why = '';
    if (c?.readonly) why = 'This conversation is read-only here.';
    else if (status && !status.can_ask) why = 'Your assistant does not take messages from here.';
    this.closed.textContent = why;
    this.closed.hidden = !why;
    this.composer.hidden = !!why || (!c && this.canShow);
    this.sendButton.disabled = this.sending || !this.input.value.trim();
  }

  drawTurns(toEnd) {
    const key = JSON.stringify([this.turns, this.next, !!this.data]);
    if (key === this.drawn && !toEnd) return;
    this.drawn = key;
    const list = this.list;
    const stick = toEnd || list.scrollHeight - list.scrollTop - list.clientHeight < 80;
    clear(
      list,
      this.next && button('Older...', () => this.older(), { 'data-testid': 'ac-older' }),
      this.turns.map(turnEl),
      this.data &&
        !this.turns.length &&
        h('p', { class: 'ac-empty muted', text: 'No messages yet.' }),
    );
    if (stick) list.scrollTop = list.scrollHeight;
  }

  draw(toEnd = false) {
    this.drawHead();
    this.drawNote();
    this.drawTurns(toEnd);
    this.drawComposer();
  }

  focus() {
    if (!this.composer.hidden) this.input.focus();
  }

  destroy() {
    this.gone = true;
    clearTimeout(this.timer);
    document.removeEventListener('visibilitychange', this.onVisible);
    this.root.remove();
  }
}
