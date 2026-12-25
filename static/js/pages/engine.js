// ENGINE: the programs that do the downloading, and their updates.

import { cancelEngine, updateEngine } from '../actions.js';
import { el, parts, setAttr, setClass, setText, setVar, show } from '../dom.js';
import { ago, bytes, speed } from '../format.js';
import { icon } from '../icons.js';
import { store } from '../store.js';
import { LogView } from './log.js';

export const GEAR = { 'yt-dlp': 'wrench', ffmpeg: 'splicer', deno: 'implant', aria2c: 'coil', wget2: 'hypo' };
const SOURCES = { bin: 'Installed by this app', system: 'Found on this computer', source: 'Your own copy', module: 'Python package' };
const PHASES = { checking: 'Checking', downloading: 'Downloading', verifying: 'Verifying', extracting: 'Unpacking', installing: 'Installing' };

/** What to say about a component: [state for the lamp, words]. */
export function describeGear(c, engine) {
  if (engine.activity?.component === c.key) return ['busy', `${PHASES[engine.activity.phase] || 'Working'} ...`];
  if (c.state === 'checking') return ['checking', 'Looking for it'];
  if (c.error) return ['error', c.error];
  if (c.state === 'outdated') return ['outdated', `${c.newest} is available`];
  if (c.state === 'ok') return ['ok', c.newest ? 'Up to date' : SOURCES[c.source] || 'Installed'];
  if (c.key === 'deno' && engine.script_runtime === 'node') return ['off', 'Not needed: Node.js does its job here'];
  if (!c.installable) return ['off', c.required ? 'Install it with your package manager' : 'No build for this system'];
  return [c.required ? 'missing' : 'off', c.required ? 'Missing. Press UPDATE to install it' : 'Not installed. UPDATE installs it'];
}

export class EnginePage {
  constructor() {
    this.node = el(`<section class="page engine-page" aria-label="Engine">
      <div class="page-title display"><strong data-part="title"></strong><span data-part="sum"></span></div>
      <div class="page-bar"><button class="key big" type="button" data-part="update" data-hint="Check for new versions and install them">${icon('recheck')}<span data-part="updateText">Update</span></button>
        <button class="btn" type="button" data-part="cancel" data-hint="Stop the update. What is installed stays as it is">Cancel</button>
        <span class="hint grow" data-part="when"></span></div>
      <ul class="gears" data-part="gears"></ul>
    </section>`);
    this.p = parts(this.node);
    this.rows = {};
    this.console = new LogView((line) => line.channel === 'engine');
    this.console.node.classList.add('console');
    this.node.append(this.console.node);
    this.p.update.addEventListener('click', () => updateEngine());
    this.p.cancel.addEventListener('click', () => cancelEngine(this.p.cancel));
    store.on('state', () => this.render());
    this.render();
  }

  enter() {
    requestAnimationFrame(() => this.console.toEnd());
  }

  render() {
    const engine = store.state?.engine;
    if (!engine) return;
    const { p } = this;
    const { activity } = engine;
    setText(p.title, engine.version ? `yt-dlp ${engine.version}` : 'yt-dlp');
    const missing = engine.components.filter((c) => describeGear(c, engine)[0] === 'missing');
    setText(p.sum, engine.updating ? 'Updating ...' : missing.length ? `Missing: ${missing.map((c) => c.key).join(', ')}` : engine.ready ? 'Ready' : 'Looking for it ...');
    p.update.disabled = engine.updating;
    setText(p.updateText, engine.updating ? 'Updating' : missing.length ? 'Install' : 'Update');
    setClass(p.update, 'working', engine.updating);
    show(p.cancel, engine.updating);
    setText(p.when, engine.updating ? '' : engine.last_checked ? `Last checked ${ago(engine.last_checked)}` : 'Not checked since the app was started');
    for (const c of engine.components) {
      const row = this.rows[c.key] ||= this.#row(c);
      const [state, words] = describeGear(c, engine);
      const busy = activity?.component === c.key;
      row.node.dataset.state = state;
      setText(row.version, c.version || '-');
      const loading = busy && activity.phase === 'downloading';
      setText(row.words, loading ? `${bytes(activity.done)}${activity.total ? ` of ${bytes(activity.total)}` : ''} at ${speed(activity.speed)}` : words);
      setAttr(row.words, 'title', c.path || words);
      show(row.bar, busy);
      setVar(row.bar, '--p', loading ? ((activity.percent || 0) / 100).toFixed(3) : busy && activity.phase !== 'checking' ? 1 : 0);
      setAttr(row.bar, 'aria-valuenow', Math.round(loading ? activity.percent || 0 : 0));
    }
  }

  #row(c) {
    const node = el(`<li>${icon(`i:${GEAR[c.key]}`)}<div><p><strong></strong><span class="gear-version" data-part="version"></span></p><small></small>
      <small class="gear-words" data-part="words"></small><div class="bar live" data-part="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" hidden><i class="bar-fill"></i><i class="bar-line"></i><i class="bar-glint"></i></div></div><i class="led"></i></li>`);
    node.querySelector('strong').textContent = c.key;
    node.querySelector('small').textContent = c.role;
    this.p.gears.append(node);
    return { node, ...parts(node) };
  }
}
