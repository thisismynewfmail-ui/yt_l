// Windows that open over the interface, styled after the game's HELP box.

import { el, parts, reducedMotion } from '../dom.js';
import { icon } from '../icons.js';
import { showHintsIn } from '../messages.js';
import { sound } from '../sound.js';

const FRAME = `
<dialog class="dialog">
  <div class="dlg" data-part="box">
    <div class="dlg-tab"><h2 class="engraved" data-part="title"></h2></div>
    <div class="dlg-win panel"><div class="dlg-body" data-part="body"></div><p class="dlg-hint" data-part="hint" aria-hidden="true"></p></div>
    <button class="tab-btn dlg-close" type="button" data-part="close" aria-label="Close" data-hint="Close this window (Esc)">${icon('close')}</button>
  </div>
</dialog>`;

/** Open a window around ``body``. Resolves ``closed`` with what ``close(result)`` was given. */
export function openDialog({ title, body, size = '', light = false }) {
  const node = el(FRAME);
  const p = parts(node);
  const opener = document.activeElement;
  p.title.textContent = title;
  p.title.id = `dlg-${Math.random().toString(36).slice(2)}`;
  node.setAttribute('aria-labelledby', p.title.id);
  if (size) node.classList.add(size);
  p.body.append(body);
  if (!body.querySelector('[data-hint]')) p.hint.remove();
  document.body.append(node);

  let finish;
  const closed = new Promise((resolve) => { finish = resolve; });
  let open = true;
  const close = (result = null) => {
    if (!open) return;
    open = false;
    sound.close();
    node.classList.add('closing');
    setTimeout(() => {
      hintsBack();
      node.close();
      node.remove();
      if (opener?.isConnected) opener.focus({ preventScroll: true });
    }, reducedMotion() ? 0 : 170);
    finish(result);
  };
  node.addEventListener('cancel', (e) => { e.preventDefault(); close(); });
  p.close.addEventListener('click', () => close());
  // Windows without a form also close with a click beside them.
  if (light) node.addEventListener('pointerdown', (e) => { if (e.target === node) close(); });
  node.showModal();
  const hintsBack = showHintsIn(node, p.hint.isConnected ? p.hint : null);
  sound.open();
  return { node, body: p.body, close, closed };
}

export const dialogOpen = () => document.querySelector('dialog[open]') !== null;

export async function confirmDialog({ title, text, note = '', yes = 'OK', no = 'Cancel', danger = false }) {
  const body = el(`<div class="confirm"><p data-part="text"></p><p class="hint" data-part="note"></p>
    <div class="row end"><button class="btn" type="button" data-part="no"></button><button class="key" type="button" data-part="yes"></button></div></div>`);
  const p = parts(body);
  p.text.textContent = text;
  p.note.textContent = note;
  p.yes.textContent = yes;
  p.no.textContent = no;
  if (danger) p.yes.classList.add('red');
  const dialog = openDialog({ title, body, size: 'narrow', light: true });
  p.yes.addEventListener('click', () => dialog.close(true));
  p.no.addEventListener('click', () => dialog.close(false));
  p.yes.focus();
  return (await dialog.closed) === true;
}
