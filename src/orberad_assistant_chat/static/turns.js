// One message as an element. Yours is a text node; the assistant's `html` is the server's
// escape-first Markdown (core's renderer), set with the sdk's setHtml and nothing else.
import { setHtml } from '@orberad/sdk';
import { h } from './dom.js';
import { actionsLine, timeText } from './logic.js';

export function turnEl(turn) {
  const mine = turn.role === 'user';
  const body = h('div', { class: 'ac-body' });
  if (!mine && turn.html) setHtml(body, turn.html);
  else body.textContent = turn.text;
  const line = actionsLine(turn);
  const head = [mine ? 'You' : 'Assistant', timeText(turn.ts), turn.pending && 'sending...']
    .filter(Boolean)
    .join(' · ');
  return h(
    'article',
    {
      class: ['ac-turn', mine && 'ac-mine', turn.pending && 'ac-pending'].filter(Boolean).join(' '),
      'data-testid': 'ac-turn',
      'data-id': turn.id,
    },
    h('header', { class: 'muted', text: head }),
    body,
    line && h('footer', { class: 'muted', 'data-testid': 'ac-actions-line', text: '⚙ ' + line }),
  );
}
