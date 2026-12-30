// The Assistant page: the list (conversations or updates) and the open conversation. Two panes
// on a wide screen, one at a time on a phone.
import { button, clear, h } from './dom.js';
import { PAGE } from './context.js';
import { Chat } from './chat.js';
import { ConversationList } from './list.js';
import { newSheet } from './sheets.js';
import { Updates } from './updates.js';

const TAB_KEY = 'orberad.assistant-chat.tab';

function storedTab() {
  try {
    return localStorage.getItem(TAB_KEY) === 'updates' ? 'updates' : 'conversations';
  } catch {
    return 'conversations';
  }
}

/** The agents linked to conversations, as one text: when it changes the list is asked again. */
const linked = (state) =>
  Object.values(state.fleet?.cards || {})
    .filter((c) => c.refs?.['assistant-chat'])
    .map((c) => `${c.ref} ${c.refs['assistant-chat']} ${c.word}`)
    .sort()
    .join('\n');

class Page {
  constructor(ctx, el, route) {
    this.ctx = ctx;
    this.chat = null;
    this.tab = storedTab();
    this.build(el);
    const { state } = ctx.sdk;
    this.offs = [
      state.subscribe(linked, () => this.list.load()),
      state.subscribe(
        (s) => s.x?.['assistant-chat']?.unseen,
        () => this.drawTabs(),
      ),
      state.subscribe(
        (s) => s.conn?.sse,
        (now, before) => now === 'open' && before === 'down' && this.refresh(),
      ),
    ];
    this.show(route);
    this.setTab(this.tab);
  }

  build(el) {
    this.tabs = h('div', { class: 'ac-tabs', role: 'tablist' });
    const listBody = h('div', { class: 'ac-scroll', 'data-testid': 'ac-list' });
    const feedBody = h('div', { class: 'ac-scroll', 'data-testid': 'ac-updates' });
    this.panes = { conversations: listBody, updates: feedBody };
    this.list = new ConversationList(this.ctx, listBody);
    this.updates = new Updates(this.ctx, feedBody);
    this.main = h('div', { class: 'ac-main' });
    this.el = h(
      'div',
      { class: 'ac', 'data-testid': 'ac-page' },
      h(
        'div',
        { class: 'ac-side' },
        h('div', { class: 'ac-top' }, h('h1', { text: 'Assistant' })),
        this.tabs,
        listBody,
        feedBody,
      ),
      this.main,
    );
    el.append(this.el);
  }

  drawTabs() {
    const unseen = this.ctx.unseen;
    const tab = (id, text) =>
      button(text, () => this.setTab(id), {
        class: 'ac-tab',
        role: 'tab',
        'aria-selected': String(this.tab === id),
        'data-testid': `ac-tab-${id}`,
      });
    clear(
      this.tabs,
      tab('conversations', 'Conversations'),
      tab('updates', unseen ? `Updates (${unseen})` : 'Updates'),
    );
  }

  setTab(tab) {
    this.tab = tab;
    try {
      localStorage.setItem(TAB_KEY, tab);
    } catch {
      // the choice lasts as long as the page
    }
    for (const [id, pane] of Object.entries(this.panes)) pane.hidden = id !== tab;
    this.drawTabs();
    return this.view().load();
  }

  view() {
    return this.tab === 'updates' ? this.updates : this.list;
  }

  show(route) {
    const id = route?.rest || '';
    this.el.dataset.view = id ? 'chat' : 'list';
    if (this.chat?.id === id) return;
    this.chat?.destroy();
    this.chat = null;
    this.list.select(id);
    if (id) this.chat = new Chat(this.ctx, this.main, id, () => this.listChanged());
    else
      clear(
        this.main,
        h('p', { class: 'ac-empty muted', text: 'Choose a conversation, or start a new one.' }),
      );
  }

  listChanged() {
    this.list.load();
  }

  /** The feed may have changed, for instance because a reply came in: what is shown is read
   *  again, the list included (its count and snippet change with a reply). */
  onFeed() {
    if (this.tab === 'updates') this.updates.load();
    else this.list.load();
  }

  refresh() {
    this.view().load();
    this.chat?.load(true);
  }

  /** The keys of the page. */
  run(key) {
    if (key === 'r') return this.refresh();
    if (key === 'j' || key === 'k') return this.view().move(key === 'j' ? 1 : -1);
    if (key === 'Enter') return this.view().enter();
    if (key === 'u') return this.setTab('updates');
    if (key === 'c') return this.setTab('conversations');
    if (key === 'i') return this.chat?.focus();
    if (key === 'n' && this.ctx.status?.can_ask) return newSheet(this.ctx);
    return undefined;
  }

  destroy() {
    this.chat?.destroy();
    this.offs.forEach((off) => off());
    this.el.remove();
    if (this.ctx.page === this) this.ctx.page = null;
  }
}

export function createPage(ctx) {
  return (el, { route }) => {
    const page = new Page(ctx, el, route);
    ctx.page = page;
    return {
      update: (state) => {
        if (!state.route) return;
        const back = state.route.path === PAGE && page.el.dataset.view === 'chat';
        page.show(state.route);
        if (back) page.view().load();
      },
      focus: () =>
        page.tabs.querySelector('[aria-selected="true"]')?.focus({ preventScroll: true }),
      destroy: () => page.destroy(),
    };
  };
}
