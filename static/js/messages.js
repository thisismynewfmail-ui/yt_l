// The message bar in the top dock and the short-lived lines under it.

import { el, reducedMotion, setText } from './dom.js';
import { sound } from './sound.js';

const bar = document.getElementById('message');
const barText = document.getElementById('message-text');
const feed = document.getElementById('feed');

let resting = 'Ready';        // shown when nothing is pointed at
let restingLevel = 'info';
let hinted = null;
let typing = 0;
let asideText = null;         // where hints go while a window is open

/** Windows cover the message bar, so they show hints and messages themselves.
 *  Returns a function that puts everything back. */
export function showHintsIn(dialog, line) {
  const [feedBefore, asideBefore] = [feed.parentElement, asideText];
  dialog.append(feed);
  asideText = line;
  hinted = null;
  return () => {
    feedBefore.append(feed);
    asideText = asideBefore;
    if (hinted && dialog.contains(hinted)) hinted = null;
    if (!hinted && !asideText) type(resting, restingLevel);
  };
}

/** Type text into the bar, a few letters at a time. */
function type(text, level = 'info') {
  cancelAnimationFrame(typing);
  bar.dataset.level = level;
  if (reducedMotion() || !text) {
    setText(barText, text);
    return;
  }
  const started = performance.now();
  const step = (now) => {
    const shown = Math.ceil((now - started) / 9);
    barText.textContent = text.slice(0, shown);
    if (shown < text.length) typing = requestAnimationFrame(step);
  };
  typing = requestAnimationFrame(step);
}

/** What the bar says while the pointer rests: the current activity. */
export function rest(text, level = 'info') {
  if (text === resting && level === restingLevel) return;
  const wording = (s) => s.replace(/[\d.:%]+/g, '');
  const onlyNumbers = wording(text) === wording(resting) && level === restingLevel;
  resting = text;
  restingLevel = level;
  if (hinted) return;
  if (onlyNumbers) {
    cancelAnimationFrame(typing);
    setText(barText, text);
  } else {
    type(text, level);
  }
}

/** Tell the user something happened. */
export function say(text, level = 'info') {
  const line = el('<p></p>');
  line.textContent = `\u203a ${text}`;
  line.dataset.level = level;
  feed.append(line);
  while (feed.childElementCount > 4) feed.firstElementChild.remove();
  if (level === 'error') sound.bad();
  else if (level === 'success') sound.ok();
  const stay = level === 'error' ? 9000 : level === 'warning' ? 7000 : 4200;
  setTimeout(() => {
    line.classList.add('leaving');
    setTimeout(() => line.remove(), 420);
  }, stay);
}

/** Point at anything with data-hint and the bar explains it. */
export function installHints() {
  const find = (target) => (target instanceof Element ? target.closest('[data-hint]') : null);
  const update = (node) => {
    if (node === hinted) return;
    hinted = node;
    if (asideText) setText(asideText, node?.dataset.hint);
    else if (node) type(node.dataset.hint);
    else type(resting, restingLevel);
  };
  document.addEventListener('pointerover', (e) => update(find(e.target)));
  document.addEventListener('focusin', (e) => { if (e.target.matches(':focus-visible')) update(find(e.target)); });
  document.addEventListener('focusout', () => update(null));
  document.documentElement.addEventListener('pointerleave', () => update(null));
  // Hints of things that change while pointed at.
  new MutationObserver((changes) => {
    if (hinted && !hinted.isConnected) update(null);
    else if (changes.some((c) => c.target === hinted)) setText(asideText || barText, hinted.dataset.hint);
  }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['data-hint'] });
}

/** Run something that talks to the app: marks the button busy and reports the outcome.
 *  Resolves to the result, or undefined if it failed (after telling the user). */
export async function act(work, { button = null, done = '', quiet = false } = {}) {
  button?.setAttribute('aria-busy', 'true');
  if (button) button.disabled = true;
  try {
    const result = await work();
    if (done) say(typeof done === 'function' ? done(result) : done, 'success');
    return result ?? null;
  } catch (error) {
    if (!quiet) say(error.message, 'error');
    if (!error.status && !(error instanceof Error && 'field' in error)) console.error(error);
    return undefined;
  } finally {
    button?.removeAttribute('aria-busy');
    if (button) button.disabled = false;
  }
}
