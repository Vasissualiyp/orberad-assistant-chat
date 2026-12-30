// The Assistant chat plugin in the browser: the page, "Discuss with your assistant", the keys
// and the live count of unseen items.
import { makeCtx, PAGE } from './context.js';
import { discussSheet } from './sheets.js';

const RELOAD_MS = 300;

// What the keys do on the page: id, key, label.
export const COMMANDS = [
  ['down', 'j', 'Next in the list'],
  ['up', 'k', 'Previous in the list'],
  ['open', 'Enter', 'Open'],
  ['new', 'n', 'New conversation'],
  ['updates', 'u', 'Show updates'],
  ['conversations', 'c', 'Show conversations'],
  ['focus', 'i', 'Write a message'],
  ['refresh', 'r', 'Load again'],
];

function contribute(sdk, ctx) {
  sdk.points.contribute('core.pages', {
    id: 'assistant-chat',
    title: 'Assistant',
    icon: 'chat',
    key: 'g e',
    route: PAGE,
    section: 'plugins',
    ownHeader: true,
    gate: (session) => session.role === 'owner',
    count: (state) => state.x?.['assistant-chat']?.unseen || 0,
    load: () => import('./page.js').then((m) => m.createPage(ctx)),
  });
  sdk.points.contribute('core.agent_actions', {
    id: 'assistant-chat.discuss',
    label: 'Discuss with your assistant',
    group: 'plugin',
    surfaces: ['menu', 'chat'],
    applies: () => !!ctx.status?.can_ask,
    run: (card) => discussSheet(ctx, card),
  });
  for (const [id, key, label] of COMMANDS)
    sdk.points.contribute('core.commands', {
      id: `assistant-chat.${id}`,
      label,
      keys: [key],
      scope: 'page:assistant-chat',
      group: 'Assistant',
      when: () => !!ctx.page?.el.isConnected,
      run: () => ctx.page?.run(key),
    });
}

export function register(sdk) {
  const ctx = makeCtx(sdk);
  contribute(sdk, ctx);
  if (sdk.state.get().session?.role !== 'owner') return;
  let soon = 0;
  // The count in the event is what the writing process saw: a command line has no list of your
  // conversations at hand. So the server is asked.
  sdk.events.on('x.assistant-chat.feed', () => {
    clearTimeout(soon);
    soon = setTimeout(() => {
      ctx.feed().catch((error) => console.warn('assistant: no unseen count', error));
      ctx.page?.onFeed();
    }, RELOAD_MS);
  });
  ctx.refreshUnseen();
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) ctx.refreshUnseen();
  });
}
