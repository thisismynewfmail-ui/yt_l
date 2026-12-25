// The page's copy of the app's state, kept current by the event stream, plus
// the preferences that belong to this browser.

const PREFS_KEY = 'media-downloader.ui';
const DEFAULT_PREFS = {
  scene: 'live',      // live | still | off
  motion: true,
  sound: false,
  boot: true,
  scale: 100,
  page: 'log',        // page shown in the side panel
  panel: true,
  folded: [],         // ids of lists shown as a single line
  filter: 'all',
  logs: 'all',
};

const MAX_LOGS = 3000;

class Store {
  state = null;
  live = {};
  logs = [];
  connected = null;       // null until the first answer
  picked = null;          // list chosen by the user; null follows the running one
  prefs = loadPrefs();
  #skew = 0;              // server clock minus ours, in seconds
  #listeners = {};
  #keyed = new Map();
  #logged = 0;            // newest log line received
  #source = null;

  on(event, listener) {
    (this.#listeners[event] ||= []).push(listener);
    return listener;
  }

  off(event, listener) {
    this.#listeners[event] = (this.#listeners[event] || []).filter((l) => l !== listener);
  }

  emit(event, data) {
    for (const listener of this.#listeners[event] || []) {
      try {
        listener(data);
      } catch (error) {
        console.error(error);
      }
    }
  }

  // ---- stream ---------------------------------------------------------------
  connect() {
    this.#source?.close();
    const source = this.#source = new EventSource('/api/stream');
    const listen = (name, handler) => source.addEventListener(name, (e) => handler(JSON.parse(e.data)));
    listen('state', (state) => this.#take(state));
    listen('live', (live) => { this.live = live; this.emit('live'); });
    listen('logs', (lines) => {
      this.logs = [];
      this.#keyed.clear();
      lines.forEach((line) => this.#addLog(line));
      this.#logged = lines.reduce((newest, line) => Math.max(newest, line.id), 0);
      this.emit('logs');
    });
    listen('log', (line) => {
      if (line.id > this.#logged) this.emit('log', this.#addLog(line)); // else it came with the others
    });
    listen('resync', () => this.connect());
    listen('trouble', ({ error }) => this.emit('trouble', error));
    source.onopen = () => this.#link(true);
    source.onerror = () => {
      if (source !== this.#source) return;
      this.#link(false);
      if (source.readyState === EventSource.CLOSED) setTimeout(() => this.connect(), 2500);
    };
  }

  #link(up) {
    if (this.connected !== up) {
      this.connected = up;
      this.emit('link', up);
    }
  }

  #take(state) {
    const before = this.state;
    if (before && before.engine.app_version !== state.engine.app_version) {
      location.reload(); // the app was updated underneath this page
      return;
    }
    this.#skew = state.now - Date.now() / 1000;
    this.live = state.live;
    this.state = state;
    if (this.picked !== null && !this.list(this.picked)) this.picked = null;
    this.emit('state', before);
    this.emit('live');
  }

  #addLog(line) {
    const earlier = line.key && this.#keyed.get(line.key);
    if (earlier) {
      Object.assign(earlier, line);
      return { line: earlier, replaced: true };
    }
    this.logs.push(line);
    if (line.key) this.#keyed.set(line.key, line);
    if (this.logs.length > MAX_LOGS) {
      const dropped = this.logs.shift();
      if (dropped.key) this.#keyed.delete(dropped.key);
    }
    return { line, replaced: false };
  }

  clearLogs() {
    this.logs = [];
    this.#keyed.clear();
    this.emit('logs');
  }

  // ---- reading ------------------------------------------------------------------
  /** Now, on the server's clock, in epoch seconds. */
  now() {
    return Date.now() / 1000 + this.#skew;
  }

  get lists() {
    return this.state?.downloads || [];
  }

  list(id) {
    return this.lists.find((d) => d.id === id) || null;
  }

  liveOf(id) {
    return this.live[id] || null;
  }

  /** The list the inventory and FILES page show: the chosen one, else the running one. */
  get shown() {
    return this.list(this.picked) || this.lists.find((d) => this.live[d.id]) ||
      this.list(this.#lastShown) || this.lists[0] || null;
  }

  #lastShown = null;
  rememberShown(id) {
    this.#lastShown = id;
  }

  // ---- changing -------------------------------------------------------------------
  /** Show the server's answer to a command at once instead of waiting for the stream. */
  patchList(item) {
    if (!this.state) return;
    const at = this.lists.findIndex((d) => d.id === item.id);
    if (at >= 0) this.state.downloads[at] = { ...item, queue_rank: this.state.downloads[at].queue_rank };
    this.emit('state', this.state);
  }

  /** Take over settings the server has just accepted. */
  setConfig({ config, cookies }) {
    if (!this.state) return;
    Object.assign(this.state, { config, cookies });
    this.emit('state', this.state);
  }

  pick(id) {
    this.picked = this.picked === id ? null : id;
    this.emit('pick');
  }

  setPref(name, value) {
    this.prefs[name] = value;
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify(this.prefs));
    } catch { /* private window: keep it for this visit */ }
    this.emit('prefs', name);
  }
}

function loadPrefs() {
  try {
    return { ...DEFAULT_PREFS, ...JSON.parse(localStorage.getItem(PREFS_KEY) || '{}') };
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export const store = new Store();
