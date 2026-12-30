// The Updates tab: the feed. A letter beside the colour: colour is never the only cue.
import { button, clear, h } from './dom.js';
import { errText } from './context.js';
import { ageText, badgeLetter, filterItems, newestTs, routeOf, sourceChips } from './logic.js';

export class Updates {
  constructor(ctx, el) {
    this.ctx = ctx;
    this.el = el;
    this.data = null;
    this.failed = null;
    this.src = 'all';
    this.selected = null;
    this.expanded = new Set();
    this.seq = 0;
  }

  async load() {
    const seq = ++this.seq;
    if (!this.data) this.draw();
    let data = null;
    let failed = null;
    try {
      // new replies are read from the list of conversations that the server holds
      const status = await this.ctx.loadStatus();
      if (status.source && status.can_list) await this.ctx.conversations().catch(() => {});
      data = await this.ctx.feed();
    } catch (error) {
      failed = error;
    }
    if (seq !== this.seq) return;
    this.failed = failed;
    if (data) this.data = data;
    this.draw();
  }

  async mark(body) {
    try {
      await this.ctx.seen(body);
    } catch (error) {
      this.ctx.sdk.ui.toast(errText(error), { tone: 'error' });
      return;
    }
    await this.load();
  }

  /** Everything shown counts as seen: by time up to now, and the unseen ones by id too (a time
   *  ahead of the server's clock is not taken as seen). */
  markAll() {
    const items = this.data?.items || [];
    const upto = newestTs(items);
    const ids = items.filter((i) => !i.seen).map((i) => i.id);
    if (upto) this.mark({ upto, ids: ids.slice(0, 500) });
  }

  tap(item) {
    this.selected = item.id;
    const to = routeOf(item);
    if (!to) {
      if (!this.expanded.delete(item.id)) this.expanded.add(item.id);
    }
    const marked = item.seen ? (this.draw(), null) : this.mark({ ids: [item.id] });
    if (to?.agent) this.ctx.openAgent(to.agent);
    else if (to) this.ctx.sdk.nav.go(to.route);
    return marked;
  }

  item(i) {
    const open = this.expanded.has(i.id);
    return h(
      'li',
      {
        class: ['ac-item', !i.seen && 'ac-unseen', open && 'ac-full'].filter(Boolean).join(' '),
        'data-id': i.id,
        'data-testid': 'ac-item',
        'data-src': i.src,
        'data-tone': i.tone,
        'data-selected': i.id === this.selected ? '' : undefined,
      },
      h(
        'button',
        { type: 'button', class: 'ac-open', onclick: () => this.tap(i) },
        h('span', {
          class: 'ac-badge',
          'aria-hidden': 'true',
          text: badgeLetter(i.src, this.data.sources),
        }),
        h(
          'span',
          { class: 'ac-what' },
          h(
            'span',
            { class: 'ac-line' },
            h('span', { class: 'ac-title', text: i.title }),
            h('time', { class: 'muted', text: ageText(i.ts) }),
          ),
          i.tone !== 'info' &&
            h('span', { class: 'ac-tone', text: i.tone === 'warn' ? 'Warning' : 'Error' }),
          i.text && h('span', { class: 'ac-text muted', text: i.text }),
          h('span', {
            class: 'ac-sr',
            text: `${this.sourceLabel(i.src)}${i.seen ? '' : ', unseen'}`,
          }),
        ),
      ),
    );
  }

  sourceLabel(src) {
    return this.data.sources.find((s) => s.id === src)?.label || src;
  }

  head(items) {
    const found = sourceChips(this.data);
    if (!found.some((c) => c.id === this.src)) this.src = 'all';
    return h(
      'div',
      { class: 'ac-tools' },
      found.length > 2 &&
        h(
          'div',
          { class: 'ac-filters', role: 'group', 'aria-label': 'Source' },
          found.map((c) =>
            button(
              c.label,
              () => {
                this.src = c.id;
                this.draw();
              },
              { 'aria-pressed': String(this.src === c.id), 'data-src': c.id },
            ),
          ),
        ),
      items.some((i) => !i.seen) &&
        button('Mark all seen', () => this.markAll(), { 'data-testid': 'ac-mark-all' }),
    );
  }

  draw() {
    const { data, failed } = this;
    const top = this.el.scrollTop;
    if (!data) {
      clear(
        this.el,
        failed
          ? h(
              'div',
              { class: 'ac-empty', 'data-testid': 'ac-feed-error' },
              h('p', { class: 'ac-warn', text: errText(failed) }),
              button('Retry', () => this.load()),
            )
          : h('p', { class: 'ac-empty muted', text: 'Loading…' }),
      );
      return;
    }
    const items = filterItems(data.items, this.src);
    const missing = data.partial.map((id) => this.sourceLabel(id)).join(', ');
    clear(
      this.el,
      this.head(data.items),
      failed && h('p', { class: 'ac-warn ac-pad', text: `Could not reload. ${errText(failed)}` }),
      missing &&
        h('p', {
          class: 'ac-warn ac-pad',
          'data-testid': 'ac-partial',
          text: `Not answering: ${missing}.`,
        }),
      items.length
        ? h(
            'ul',
            { class: 'ac-rows' },
            items.map((i) => this.item(i)),
          )
        : h('p', {
            class: 'ac-empty muted',
            'data-testid': 'ac-none',
            text: 'Nothing new in the last day.',
          }),
    );
    this.el.scrollTop = top;
  }

  move(step) {
    const ids = filterItems(this.data?.items || [], this.src).map((i) => i.id);
    if (!ids.length) return;
    let at = ids.indexOf(this.selected);
    at = at < 0 ? 0 : Math.min(ids.length - 1, Math.max(0, at + step));
    this.selected = ids[at];
    for (const row of this.el.querySelectorAll('.ac-item')) {
      row.toggleAttribute('data-selected', row.dataset.id === this.selected);
      if (row.dataset.id === this.selected) row.scrollIntoView({ block: 'nearest' });
    }
  }

  enter() {
    const item = this.data?.items.find((i) => i.id === this.selected);
    if (item) this.tap(item);
  }
}
