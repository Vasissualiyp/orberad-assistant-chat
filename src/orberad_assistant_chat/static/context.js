// What the parts share: the routes, the status and unseen count in the store, the messages just
// sent, and error sentences.
import { MAX_SEND, pendingTurn } from './logic.js';

const BASE = '/api/x/assistant-chat/';
export const PAGE = '/app/x/assistant';
export const convRoute = (id) => `${PAGE}/${encodeURIComponent(id)}`;

export function makeCtx(sdk) {
  const slice = () => sdk.state.slice('x.assistant-chat');
  const ctx = {
    sdk,
    page: null, // the page that is shown, for the keys and the live updates
    pending: new Map(), // conversation id -> messages sent that its list of turns has not shown
    statusAsked: null,
    get status() {
      return slice().get()?.status || null;
    },
    get unseen() {
      return slice().get()?.unseen || 0;
    },
    setUnseen(unseen) {
      if (typeof unseen === 'number') slice().update({ unseen });
    },
    loadStatus() {
      ctx.statusAsked ??= sdk.api
        .get(BASE + 'status')
        .then((status) => {
          slice().update({ status });
          return status;
        })
        .catch((error) => {
          ctx.statusAsked = null; // asked again the next time
          throw error;
        });
      return ctx.statusAsked;
    },
    conversations: (archived) =>
      sdk.api.get(BASE + 'conversations', archived ? { archived: 1 } : undefined),
    show: (id, query) => sdk.api.get(`${BASE}conversations/${encodeURIComponent(id)}`, query),
    send: (id, text, via) =>
      sdk.api.post(`${BASE}conversations/${encodeURIComponent(id)}/send`, { text, via }, { via }),
    newConversation: (text, via) => sdk.api.post(BASE + 'new', { text, via }, { via }),
    discuss: (agent, text, via) => sdk.api.post(BASE + 'discuss', { agent, text, via }, { via }),
    async feed() {
      const answer = await sdk.api.get(BASE + 'feed', { since: '1d', limit: 100 });
      ctx.setUnseen(answer.unseen);
      return answer;
    },
    async seen(body) {
      const answer = await sdk.api.post(BASE + 'feed/seen', body);
      ctx.setUnseen(answer.unseen);
    },
    /** A message just sent: shown in its conversation until the assistant lists it. */
    remember(id, text, turn = null) {
      const sent = { ...pendingTurn(text), turn };
      ctx.pending.set(id, [...(ctx.pending.get(id) || []), sent]);
    },
    /** The count for the rail at the start and when the tab comes back. The list is asked first:
     *  new replies are read from the list the server holds. */
    async refreshUnseen() {
      try {
        const status = await ctx.loadStatus();
        if (status.source && status.can_list) await ctx.conversations().catch(() => {});
        await ctx.feed();
      } catch (error) {
        console.warn('assistant: no unseen count', error);
      }
    },
    openAgent: (ref) => sdk.nav.go(sdk.nav.agent(ref)),
  };
  return ctx;
}

export function errText(error) {
  if (error?.code === 'viewer') return 'Not available on this device.';
  if (error?.code === 'rate') return 'Too many messages at once. Wait a minute.';
  const text = error?.message || 'Something went wrong';
  const long = text.includes(String(MAX_SEND))
    ? `A message is limited to ${MAX_SEND} characters`
    : text;
  return long.charAt(0).toUpperCase() + long.slice(1) + (long.endsWith('.') ? '' : '.');
}
