// The Conversations tab: newest first, with the agents linked to each.
import { button, clear, h } from './dom.js';
import { convRoute, errText } from './context.js';
import { ageText, staleText } from './logic.js';
import { newSheet } from './sheets.js';

export const chips = (ctx, agents) =>
  agents?.length
    ? h(
        'div',
        { class: 'ac-chips' },
        agents.map((a) =>
          button(a.name, () => ctx.openAgent(a.ref), {
            class: 'ac-chip',
            title: `${a.name} (${a.state})`,
            'data-state': a.state,
            'data-testid': 'ac-agent',
          }),
        ),
      )
    : null;

const note = (text, testid) => h('p', { class: 'ac-empty muted', 'data-testid': testid, text });

export class ConversationList {
  constructor(ctx, el) {
    this.ctx = ctx;
    this.el = el;
    this.data = null;
    this.failed = null;
    this.archived = false;
    this.current = ''; // the open conversation
    this.selected = null;
    this.seq = 0;
  }

  async load() {
    const seq = ++this.seq;
    if (!this.data) this.draw();
    let data = null;
    let failed = null;
    try {
      await this.ctx.loadStatus();
      data = await this.ctx.conversations(this.archived);
    } catch (error) {
      failed = error;
    }
    if (seq !== this.seq) return; // a newer load is under way
    this.failed = failed;
    if (data) this.data = data;
    this.draw();
  }

  setArchived(on) {
    this.archived = on;
    this.data = null; // never the old rows under the other choice
    this.load();
  }

  select(id) {
    this.current = id;
    for (const row of this.el.querySelectorAll('.ac-row'))
      row.toggleAttribute('data-current', row.dataset.id === id);
  }

  head() {
    const status = this.ctx.status;
    return h(
      'div',
      { class: 'ac-tools' },
      status?.can_ask &&
        button('New conversation', () => newSheet(this.ctx), {
          class: 'primary',
          'data-testid': 'ac-new',
        }),
      this.data?.can_list &&
        button(
          this.archived ? 'Hide archived' : 'Show archived',
          () => this.setArchived(!this.archived),
          { 'aria-pressed': String(this.archived), 'data-testid': 'ac-archived' },
        ),
    );
  }

  row(c) {
    const meta = [c.channel, ageText(c.updated), `${c.turns} turns`].filter(Boolean).join(' · ');
    return h(
      'li',
      {
        class: 'ac-row',
        'data-id': c.id,
        'data-testid': 'ac-row',
        'data-current': c.id === this.current ? '' : undefined,
        'data-selected': c.id === this.selected ? '' : undefined,
      },
      h(
        'button',
        { type: 'button', class: 'ac-open', onclick: () => this.open(c.id) },
        h('b', { class: 'ac-title', text: c.title || 'Untitled' }),
        h('span', { class: 'ac-meta muted', text: meta }),
        c.snippet && h('span', { class: 'ac-snippet muted', text: c.snippet }),
      ),
      chips(this.ctx, c.agents),
    );
  }

  open(id) {
    this.selected = id;
    this.ctx.sdk.nav.go(convRoute(id));
  }

  body() {
    const { data, failed } = this;
    if (!data) {
      if (!failed) return note('Loading…', 'ac-loading');
      return h(
        'div',
        { class: 'ac-empty', 'data-testid': 'ac-list-error' },
        h('p', { class: 'ac-warn', text: errText(failed) }),
        button('Retry', () => this.load()),
      );
    }
    if (data.source === null) return note('Connect an assistant to chat with it.', 'ac-nosource');
    if (!data.can_list) return note('Your assistant does not list its conversations.', 'ac-nolist');
    const stale = staleText(data.stale);
    return [
      failed && h('p', { class: 'ac-warn ac-pad', text: `Could not reload. ${errText(failed)}` }),
      stale && h('p', { class: 'ac-warn ac-pad', 'data-testid': 'ac-stale', text: stale }),
      data.conversations.length
        ? h(
            'ul',
            { class: 'ac-rows' },
            data.conversations.map((c) => this.row(c)),
          )
        : note('No conversations yet.', 'ac-none'),
    ];
  }

  draw() {
    const top = this.el.scrollTop;
    clear(this.el, this.head(), this.body());
    this.el.scrollTop = top;
  }

  rows() {
    return (this.data?.conversations || []).map((c) => c.id);
  }

  move(step) {
    const ids = this.rows();
    if (!ids.length) return;
    let at = ids.indexOf(this.selected ?? this.current);
    at = at < 0 ? 0 : Math.min(ids.length - 1, Math.max(0, at + step));
    this.selected = ids[at];
    for (const row of this.el.querySelectorAll('.ac-row')) {
      row.toggleAttribute('data-selected', row.dataset.id === this.selected);
      if (row.dataset.id === this.selected) row.scrollIntoView({ block: 'nearest' });
    }
  }

  enter() {
    if (this.selected) this.open(this.selected);
  }
}
