// LOG: everything the app and yt-dlp report, live.

import { api } from '../api.js';
import { copy } from '../actions.js';
import { el, parts, setAttr, setText, show } from '../dom.js';
import { exact, timeOfDay } from '../format.js';
import { icon } from '../icons.js';
import { act } from '../messages.js';
import { store } from '../store.js';

const MAX_LINES = 1000;
const VIEWS = {
  all: ['Everything', () => true],
  main: ['Without details', (l) => l.level !== 'debug'],
  list: ['Selected list', (l) => l.download_id === store.shown?.id],
  engine: ['Engine', (l) => l.channel === 'engine'],
  trouble: ['Problems', (l) => l.level === 'warning' || l.level === 'error'],
};

/** One line of a log view. */
function logLine(line, named = false) {
  const node = el('<li><time></time><span></span></li>');
  const [time, text] = node.children;
  node.dataset.level = line.level;
  node.dataset.channel = line.channel;
  time.textContent = timeOfDay(line.timestamp);
  time.title = exact(line.timestamp);
  text.textContent = line.message;
  node.classList.toggle('rule', /\*{20}$/.test(line.message));
  if (named && line.download_id && store.lists.length > 1) {
    const list = store.list(line.download_id);
    if (list) text.dataset.list = store.lists.indexOf(list) + 1;
  }
  return node;
}

/** A scrolling log that sticks to its end until the user scrolls up. */
export class LogView {
  constructor(filter, named = false) {
    this.filter = filter;
    this.named = named;
    this.node = el(`<div class="log-view"><ol class="log" tabindex="0" aria-label="Log lines"></ol><button class="btn log-more" type="button" hidden>${icon('down')}Newest</button></div>`);
    [this.list, this.more] = this.node.children;
    this.lines = new Map();     // line -> its element, for lines that keep changing
    this.waiting = [];
    this.stuck = true;
    this.list.addEventListener('scroll', () => {
      this.stuck = this.list.scrollHeight - this.list.scrollTop - this.list.clientHeight < 24;
      if (this.stuck) show(this.more, false);
    }, { passive: true });
    this.more.addEventListener('click', () => this.toEnd());
    store.on('logs', () => this.reset());
    store.on('log', (change) => this.take(change));
    this.reset();
  }

  reset() {
    this.waiting = [];
    this.lines.clear();
    const chosen = store.logs.filter(this.filter).slice(-MAX_LINES);
    this.list.replaceChildren(...chosen.map((line) => this.#make(line)));
    show(this.more, false);
    this.toEnd();
  }

  #make(line) {
    const node = logLine(line, this.named);
    if (line.key) this.lines.set(line, node);
    return node;
  }

  take({ line, replaced }) {
    if (!this.filter(line)) return;
    if (replaced && this.lines.has(line)) {
      const node = this.lines.get(line);
      setText(node.lastElementChild, line.message);
      setText(node.firstElementChild, timeOfDay(line.timestamp));
      return;
    }
    if (!this.waiting.length) requestAnimationFrame(() => this.#flush());
    this.waiting.push(line);
  }

  #flush() {
    const nodes = this.waiting.splice(0).map((line) => {
      const node = this.#make(line);
      node.classList.add('fresh');
      return node;
    });
    this.list.append(...nodes);
    while (this.list.childElementCount > MAX_LINES) this.list.firstElementChild.remove();
    if (this.stuck) this.toEnd();
    else show(this.more, true);
  }

  toEnd() {
    this.list.scrollTop = this.list.scrollHeight;
    this.stuck = true;
  }

  get text() {
    return store.logs.filter(this.filter).map((l) => `${exact(l.timestamp)}  ${l.message}`).join('\n');
  }
}

export class LogPage {
  constructor() {
    this.node = el(`<section class="page log-page">
      <div class="page-bar"><label class="sr" for="log-view">Show</label>
        <select class="field" id="log-view" data-part="view" data-hint="Which lines to show">${Object.entries(VIEWS).map(([key, [name]]) => `<option value="${key}">${name}</option>`).join('')}</select>
        <span class="grow"></span>
        <button class="btn square" type="button" data-part="copy" aria-label="Copy the log" data-hint="Copy these lines">${icon('copy')}</button>
        <button class="btn square" type="button" data-part="clear" aria-label="Clear the log" data-hint="Empty this log">${icon('trash')}</button></div>
    </section>`);
    this.p = parts(this.node);
    if (!VIEWS[store.prefs.logs]) store.prefs.logs = 'all';
    this.p.view.value = store.prefs.logs;
    this.view = new LogView((line) => VIEWS[store.prefs.logs][1](line), true);
    this.node.append(this.view.node);
    this.p.view.addEventListener('change', () => { store.setPref('logs', this.p.view.value); this.view.reset(); });
    this.p.copy.addEventListener('click', () => copy(this.view.text, 'Log copied'));
    this.p.clear.addEventListener('click', () => act(async () => { await api.remove('/logs'); store.clearLogs(); }, { button: this.p.clear, done: 'Log emptied' }));
    let list = store.shown?.id;
    const follow = () => {
      if (store.shown?.id === list) return;
      list = store.shown?.id;
      if (store.prefs.logs === 'list') this.view.reset();
    };
    store.on('state', follow);
    store.on('pick', follow);
    setAttr(this.node, 'aria-label', 'Log');
  }

  enter() {
    requestAnimationFrame(() => this.view.toEnd());
  }
}
