// The two sheets with a message box: a new conversation and "Discuss with your assistant".
import { button, h } from './dom.js';
import { convRoute, errText } from './context.js';
import { MAX_SEND } from './logic.js';

export const NOT_SHOWN = 'Sent. Your assistant does not show conversations here.';

const viaOf = (event) => (event?.type === 'click' && event.detail ? 'click' : 'key');

/** After a message that started a conversation: open it, or say that it cannot be shown. */
function follow(ctx, answer, text) {
  if (answer.conversation && ctx.status?.can_show) {
    ctx.remember(answer.conversation, text, answer.turn);
    ctx.sdk.nav.go(convRoute(answer.conversation));
  } else ctx.sdk.ui.toast(NOT_SHOWN);
}

/** A sheet that sends what is typed with `send(text, via)` and keeps the text when it fails. */
function messageSheet(ctx, { title, note, label, placeholder, send }) {
  const input = h('textarea', {
    class: 'ac-input',
    rows: 4,
    maxlength: MAX_SEND,
    'aria-label': label,
    placeholder,
    'data-autofocus': '',
    'data-testid': 'ac-sheet-input',
  });
  const problem = h('p', { class: 'ac-warn', role: 'alert', hidden: true });
  const ok = button('Send', (e) => submit(viaOf(e)), {
    class: 'primary',
    'data-testid': 'ac-sheet-send',
    disabled: true,
  });
  let busy = false;
  let sheet = null;
  const ready = () => (ok.disabled = busy || !input.value.trim());
  async function submit(via) {
    const text = input.value.trim();
    if (busy || !text) return;
    busy = true;
    ready();
    problem.hidden = true;
    try {
      const answer = await send(text, via);
      sheet.close();
      follow(ctx, answer, text);
    } catch (error) {
      busy = false;
      ready();
      problem.textContent = errText(error);
      problem.hidden = false;
    }
  }
  input.addEventListener('input', ready);
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      submit('key');
    }
  });
  const body = h(
    'div',
    { class: 'ac-sheet' },
    note && h('p', { class: 'muted', text: note }),
    input,
    problem,
    h(
      'div',
      { class: 'ac-actions' },
      button('Cancel', () => sheet.close()),
      ok,
    ),
  );
  sheet = ctx.sdk.ui.sheet(title, body);
}

export function newSheet(ctx) {
  messageSheet(ctx, {
    title: 'New conversation',
    label: 'Your message',
    placeholder: 'What should your assistant do or answer?',
    send: (text, via) => ctx.newConversation(text, via),
  });
}

export function discussSheet(ctx, card) {
  messageSheet(ctx, {
    title: `Ask your assistant about ${card.name || card.title || card.sid}`,
    note: "The agent's brief (task, state, last prompt and output) goes with it, without secrets.",
    label: 'Your question',
    placeholder: 'Your question about this agent',
    send: (text, via) => ctx.discuss(card.ref, text, via),
  });
}
