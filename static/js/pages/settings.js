// SETTINGS: what every list uses unless it has its own, plus this browser's preferences.

import { api } from '../api.js';
import { pickFolder } from '../dialogs/folders.js';
import { el, fit, flash, parts, setAttr, setClass, setText, show } from '../dom.js';
import { clock, plural } from '../format.js';
import { icon } from '../icons.js';
import { say } from '../messages.js';
import { sound } from '../sound.js';
import { store } from '../store.js';

const lever = (name, label, hint, tone = '') => `<div class="setting"><div><span id="set-${name}">${label}</span><p class="hint">${hint}</p></div>
  <button class="lever ${tone}" type="button" role="switch" aria-labelledby="set-${name}" data-switch="${name}"><span class="lever-track"><i class="lever-knob"></i></span></button></div>`;
const number = (name, label, hint, min, max) => `<div class="setting"><div><label for="set-${name}">${label}</label><p class="hint">${hint}</p></div>
  <input class="field short" id="set-${name}" type="number" min="${min}" max="${max}" step="1" data-number="${name}"></div>`;

const PAGE = `
<section class="page scroll settings" aria-label="Settings">
  <fieldset class="group"><legend>Default download settings</legend>
    <p class="hint">Every list uses these yt-dlp arguments, unless you give it its own.</p>
    <textarea class="field" data-part="default_args" rows="2" spellcheck="false" autocapitalize="off" autocomplete="off" aria-label="Default download settings"></textarea>
    <span class="field-error" data-part="default_argsError" role="alert"></span>
    <div class="row"><button class="key" type="button" data-part="applyArgs">Apply</button><button class="btn" type="button" data-part="factory" data-hint="Put the original download settings back into the field">${icon('reset')}Restore original</button><span class="chip" data-part="argsChip"></span></div>
  </fieldset>

  <fieldset class="group cookies" data-part="cookiesGroup"><legend>Cookies</legend>
    <div class="card">${icon('i:card')}<div><strong data-part="cookiesTitle"></strong><p class="hint" data-part="cookiesText"></p></div></div>
    <label class="label" for="cookies-file">Location of your cookies.txt file</label>
    <input class="field" id="cookies-file" data-part="cookies_file" spellcheck="false" autocomplete="off" placeholder="2026-cook-wwwyoutubecom_cookies.txt">
    <span class="field-error" data-part="cookies_fileError" role="alert"></span>
    <div class="row"><button class="key" type="button" data-part="applyCookies" data-hint="Check the file and pass it to yt-dlp as --cookies from now on">Apply</button>
      <button class="btn" type="button" data-part="clearCookies" data-hint="Stop using cookies">Clear</button></div>
  </fieldset>

  <fieldset class="group"><legend>Timeout wait</legend>
    <p class="hint">When a site says "too many requests" or stops answering, the download pauses for this long and then goes on with the same video. If the site still refuses, it pauses again, as often as it takes. No video is skipped.</p>
    <label class="label" for="timeout-wait">Seconds to wait</label>
    <div class="row"><input class="field short" id="timeout-wait" type="number" inputmode="numeric" min="1" max="86400" step="1" data-part="timeout_wait">
      <button class="key" type="button" data-part="applyWait" data-hint="Use this waiting time from now on, also for a pause that has already begun">Apply</button><span class="hint" data-part="waitText"></span></div>
    <span class="field-error" data-part="timeout_waitError" role="alert"></span>
  </fieldset>

  <fieldset class="group"><legend>Files</legend>
    <label class="label" for="output-dir">Default download folder</label>
    <span class="with-btn"><input class="field" id="output-dir" data-part="output_dir" spellcheck="false" autocomplete="off"><button class="btn" type="button" data-part="browse">${icon('folder')}Browse</button></span>
    <span class="field-error" data-part="output_dirError" role="alert"></span>
    <label class="label" for="file-name">File name</label>
    <input class="field" id="file-name" data-part="filename_template" spellcheck="false" autocomplete="off">
    <span class="field-error" data-part="filename_templateError" role="alert"></span>
    <div class="row"><button class="key" type="button" data-part="applyFiles">Apply</button></div>
    ${lever('archive_enabled', 'Keep an archive', 'Remembers what was downloaded, so files you move or delete are not downloaded again')}
  </fieldset>

  <fieldset class="group"><legend>Queue</legend>
    ${number('max_concurrent', 'Lists at the same time', 'More than one makes blocks by the site more likely', 1, 10)}
    ${lever('auto_recheck', 'Check for new videos', 'Go over all lists again when everything is finished')}
    ${number('restart_delay', 'Minutes until the next check', 'Counted from the moment the queue is finished', 1, 10080)}
    ${lever('scheduled_restart_enabled', 'Daily check', 'Also check the finished lists at a fixed time')}
    <div class="setting" data-part="dailyRow"><div><label for="daily-time">Time of the daily check</label></div><input class="field short" id="daily-time" type="time" data-part="daily"></div>
  </fieldset>

  <fieldset class="group"><legend>Engine</legend>
    ${lever('engine_auto_install', 'Install missing programs', 'yt-dlp, deno and ffmpeg are downloaded when the app starts without them')}
    ${lever('engine_update_on_start', 'Update when the app starts', 'Keeps up with changes on the sites')}
  </fieldset>

  <fieldset class="group"><legend>This screen</legend>
    <div class="setting"><div><label for="scene-mode">Background</label><p class="hint">STILL and OFF use less power</p></div>
      <select class="field short" id="scene-mode" data-pref="scene"><option value="live">Live</option><option value="still">Still</option><option value="off">Off</option></select></div>
    <div class="setting"><div><label for="ui-scale">Size of everything</label></div>
      <select class="field short" id="ui-scale" data-pref="scale"><option value="85">85%</option><option value="100">100%</option><option value="115">115%</option><option value="130">130%</option><option value="150">150%</option></select></div>
    ${lever('motion', 'Animations', 'Your system\'s reduced-motion setting is respected too').replace('data-switch', 'data-flag')}
    ${lever('sound', 'Sounds', 'Short tones for buttons, finished downloads and errors').replace('data-switch', 'data-flag')}
    ${lever('boot', 'Start-up screen', 'Shown once per visit').replace('data-switch', 'data-flag')}
  </fieldset>
  <p class="hint version" data-part="version"></p>
</section>`;

const TEXTS = ['default_args', 'timeout_wait', 'output_dir', 'filename_template'];
const MINUTES = { restart_delay: 60 };   // stored in seconds, shown in minutes

export class SettingsPage {
  constructor() {
    this.node = el(PAGE);
    const p = this.p = parts(this.node);
    this.base = {};
    this.switches = [...this.node.querySelectorAll('[data-switch]')];
    this.numbers = [...this.node.querySelectorAll('[data-number]')];

    // on/off settings and numbers are saved at once; texts wait for APPLY
    this.switches.forEach((node) => node.addEventListener('click', () => {
      sound.press();
      this.save({ [node.dataset.switch]: node.getAttribute('aria-checked') !== 'true' });
    }));
    this.numbers.forEach((node) => node.addEventListener('change', () => {
      const name = node.dataset.number;
      this.save({ [name]: Math.round(Number(node.value) * (MINUTES[name] || 1)) }, 'Saved');
    }));
    p.daily.addEventListener('change', () => {
      const [hour, minute] = p.daily.value.split(':').map(Number);
      if (Number.isInteger(hour) && Number.isInteger(minute)) this.save({ scheduled_restart_hour: hour, scheduled_restart_minute: minute }, `Daily check at ${p.daily.value}`);
    });

    p.applyArgs.addEventListener('click', () => this.save({ default_args: p.default_args.value }, 'Default download settings applied', p.applyArgs));
    p.factory.addEventListener('click', () => { p.default_args.value = store.state.defaults.default_args; fit(p.default_args); this.mark(); });
    p.default_args.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); p.applyArgs.click(); } });
    p.default_args.addEventListener('input', () => { fit(p.default_args); this.mark(); });
    p.applyWait.addEventListener('click', async () => {
      if (await this.save({ timeout_wait: p.timeout_wait.value }, '', p.applyWait)) say(`After a timeout, downloads now pause for ${plural(Number(store.state.config.timeout_wait), 'second')}`, 'success');
    });
    p.timeout_wait.addEventListener('input', () => this.mark());
    p.timeout_wait.addEventListener('keydown', (e) => { if (e.key === 'Enter') p.applyWait.click(); });
    p.applyFiles.addEventListener('click', () => this.save({ output_dir: p.output_dir.value, filename_template: p.filename_template.value }, 'File settings applied', p.applyFiles));
    p.output_dir.addEventListener('input', () => this.mark());
    p.filename_template.addEventListener('input', () => this.mark());
    [p.output_dir, p.filename_template].forEach((field) => field.addEventListener('keydown', (e) => { if (e.key === 'Enter') p.applyFiles.click(); }));
    p.browse.addEventListener('click', async () => {
      const path = await pickFolder(p.output_dir.value);
      if (path) { p.output_dir.value = path; this.mark(); }
    });
    p.applyCookies.addEventListener('click', () => this.applyCookies(p.cookies_file.value));
    p.clearCookies.addEventListener('click', () => this.applyCookies(''));
    p.cookies_file.addEventListener('keydown', (e) => { if (e.key === 'Enter') p.applyCookies.click(); });
    p.cookies_file.addEventListener('input', () => this.mark());

    this.node.querySelectorAll('[data-pref]').forEach((node) => {
      node.value = String(store.prefs[node.dataset.pref]);
      node.addEventListener('change', () => store.setPref(node.dataset.pref, node.dataset.pref === 'scale' ? Number(node.value) : node.value));
    });
    this.node.querySelectorAll('[data-flag]').forEach((node) => {
      setAttr(node, 'aria-checked', store.prefs[node.dataset.flag]);
      node.addEventListener('click', () => {
        store.setPref(node.dataset.flag, !store.prefs[node.dataset.flag]);
        setAttr(node, 'aria-checked', store.prefs[node.dataset.flag]);
        sound.press();
      });
    });
    store.on('state', () => this.render());
    this.render();
  }

  enter() {
    requestAnimationFrame(() => fit(this.p.default_args));
  }

  showCookies() {
    this.p.cookiesGroup.scrollIntoView({ block: 'start' });
    flash(this.p.cookiesGroup, 'pointed', 1600);
    this.p.cookies_file.focus({ preventScroll: true });
  }

  async save(values, done = '', button = null) {
    const names = Object.keys(values);
    names.forEach((name) => this.#error(name, ''));
    if (button) button.disabled = true;
    try {
      const saved = await api.put('/config', values);
      names.forEach((name) => { delete this.base[name]; }); // show what was stored
      store.setConfig(saved);
      if (done) say(done, 'success');
      return true;
    } catch (error) {
      if (!this.#error(error.field, error.message)) say(error.message, 'error');
      else sound.bad();
      this.render();
      return false;
    } finally {
      this.mark();
    }
  }

  #error(name, message) {
    const at = this.p[`${name}Error`];
    if (!at) return false;
    setText(at, message);
    setAttr(this.p[name], 'aria-invalid', message ? 'true' : null);
    if (message) flash(this.p[name], 'shake', 400);
    return true;
  }

  async applyCookies(path) {
    const { p } = this;
    const saved = await this.save({ cookies_file: path }, '', path ? p.applyCookies : p.clearCookies);
    if (!saved) return;
    const { cookies } = store.state;
    say(cookies.state === 'loaded' ? `Cookies applied: ${plural(cookies.count, 'cookie')} from now on passed to yt-dlp` : 'Cookies are no longer used', 'success');
    if (cookies.state === 'loaded') flash(p.cookiesGroup, 'granted', 1300);
  }

  /** Enable APPLY only where something was typed. */
  mark() {
    const { p } = this;
    if (!store.state) return;
    const { config, defaults, cookies } = store.state;
    const changed = (name) => p[name].value.trim() !== String(config[name]).trim();
    p.applyArgs.disabled = !changed('default_args');
    p.factory.disabled = p.default_args.value.trim() === defaults.default_args.trim();
    const own = config.default_args.trim() !== defaults.default_args.trim();
    setText(p.argsChip, changed('default_args') ? 'Not applied yet' : own ? 'Changed' : 'Original');
    setAttr(p.argsChip, 'class', `chip ${changed('default_args') ? 'dirty' : own ? 'custom' : ''}`);
    p.applyWait.disabled = !changed('timeout_wait');
    const wait = Number(p.timeout_wait.value);
    setText(p.waitText, wait >= 60 ? `= ${clock(wait)} ${wait >= 3600 ? 'hours' : 'minutes'}` : '');
    p.applyFiles.disabled = !changed('output_dir') && !changed('filename_template');
    p.applyCookies.disabled = !p.cookies_file.value.trim() || (!changed('cookies_file') && cookies.state === 'loaded');
    p.clearCookies.disabled = cookies.state === 'off';
  }

  render() {
    if (!store.state) return;
    const { p } = this;
    const { config, cookies, engine } = store.state;
    for (const name of [...TEXTS, 'cookies_file']) {
      if (this.base[name] === undefined || p[name].value === this.base[name]) {
        this.base[name] = config[name];
        if (p[name].value !== config[name]) {
          p[name].value = config[name];
          if (name === 'default_args') fit(p[name]);
        }
      }
    }
    this.switches.forEach((node) => setAttr(node, 'aria-checked', config[node.dataset.switch] === 'true'));
    this.numbers.forEach((node) => {
      const name = node.dataset.number;
      if (document.activeElement !== node) node.value = Math.round(config[name] / (MINUTES[name] || 1));
    });
    if (document.activeElement !== p.daily) p.daily.value = [config.scheduled_restart_hour, config.scheduled_restart_minute].map((n) => String(n).padStart(2, '0')).join(':');
    show(p.dailyRow, config.scheduled_restart_enabled === 'true');

    setAttr(p.cookiesGroup, 'data-state', cookies.state);
    setText(p.cookiesTitle, { off: 'No cookies', loaded: 'Cookies in use', error: 'Cookies file has a problem' }[cookies.state]);
    setText(p.cookiesText, {
      off: 'Needed for videos that ask you to sign in. Export them from your browser as cookies.txt.',
      loaded: `${plural(cookies.count || 0, 'cookie')}, ${cookies.youtube || 0} for YouTube. Every download runs with --cookies ${cookies.path}`,
      error: cookies.error,
    }[cookies.state]);
    setClass(p.cookiesText, 'bad-text', cookies.state === 'error');
    setText(p.version, `Media Downloader ${engine.app_version}`);
    this.mark();
  }
}
