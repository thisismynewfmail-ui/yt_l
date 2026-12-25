// The NEW LIST window: everything about a list, set before it starts.

import { api } from '../api.js';
import { el, fit, flash, parts, setAttr, setClass, setText, show } from '../dom.js';
import { plural, span } from '../format.js';
import { icon } from '../icons.js';
import { say } from '../messages.js';
import { sound } from '../sound.js';
import { store } from '../store.js';
import { dialogOpen, openDialog } from './dialog.js';
import { pickFolder } from './folders.js';

const lever = (part, label, hint, tone = '') => `<div class="control"><span class="label">${label}</span>
  <button class="lever ${tone}" type="button" role="switch" data-part="${part}" aria-label="${label}" data-hint="${hint}"><span class="lever-track"><i class="lever-knob"></i></span><span data-part="${part}Text"></span></button></div>`;

const FORM = `
<form class="form" novalidate>
  <div class="control wide"><label class="label" for="new-url">Address of the playlist, channel or video</label>
    <span class="with-btn"><input class="field" id="new-url" data-part="url" inputmode="url" spellcheck="false" autocomplete="off" placeholder="https://www.youtube.com/playlist?list=...">
    <button class="btn" type="button" data-part="scan" data-hint="Look at the address now: its title and how many videos it has">${icon('search')}Scan</button></span>
    <span class="field-error" data-part="urlError" role="alert"></span>
    <div class="scan-result" data-part="result" aria-live="polite" hidden></div></div>
  <div class="control two"><label class="label" for="new-name">Name</label>
    <input class="field" id="new-name" data-part="name" maxlength="200" autocomplete="off" placeholder="Uses the title of the playlist" data-hint="Your own name for this list. Leave it empty to use the title"></div>
  <div class="control"><label class="label" for="new-subfolder">Sub-folder</label>
    <select class="field" id="new-subfolder" data-part="subfolder" data-hint="Whether this list gets its own folder inside the download folder">
      <option value="auto">Automatic (one folder per playlist)</option><option value="always">Always</option><option value="never">Never</option></select></div>
  <div class="control wide"><label class="label" for="new-dir">Download folder</label>
    <span class="with-btn"><input class="field" id="new-dir" data-part="download_dir" spellcheck="false" autocomplete="off" data-hint="Where the files are saved. Missing folders are created">
    <button class="btn" type="button" data-part="browse" data-hint="Browse the folders on this computer">${icon('folder')}Browse</button></span>
    <span class="field-error" data-part="download_dirError" role="alert"></span><span class="hint" data-part="target"></span></div>
  <div class="control wide"><span class="label-row"><label class="label" for="new-args">Download settings (yt-dlp arguments)</label><span class="chip" data-part="chip">Default</span></span>
    <span class="with-btn tall"><textarea class="field" id="new-args" data-part="args" rows="2" spellcheck="false" autocapitalize="off" autocomplete="off" data-hint="Arguments for this list. The defaults from SETTINGS are filled in"></textarea>
    <button class="btn" type="button" data-part="defaults" data-hint="Put the default download settings back">${icon('reset')}Defaults</button></span>
    <span class="field-error" data-part="argsError" role="alert"></span></div>
  <div class="control"><label class="label" for="new-archive">Archive of downloaded IDs</label>
    <select class="field" id="new-archive" data-part="archive" data-hint="The archive remembers what was downloaded, even if you move or delete the files">
      <option value="default">Same as in SETTINGS</option><option value="on">Keep one</option><option value="off">Don't keep one</option></select></div>
  <div class="control"><label class="label" for="new-retries">Retries after an error</label>
    <input class="field" id="new-retries" data-part="max_retries" type="number" min="0" max="50" step="1" value="3"><span class="field-error" data-part="max_retriesError" role="alert"></span></div>
  <div class="control"><label class="label" for="new-place">Place in the queue</label>
    <select class="field" id="new-place" data-part="place"><option value="end">At the end</option><option value="front">At the front</option></select></div>
  ${lever('recheck', 'Automatic re-check', 'Keep checking this list for new videos after it is finished')}
  ${lever('skip', 'Skip for now', 'Add the list but pass over it until you switch SKIP off', 'amber')}
  <div class="row end wide form-end">
    <button class="btn" type="button" data-part="cancel">Cancel</button>
    <button class="btn" type="button" data-part="another" data-hint="Add this list and keep the window open for the next address">Add and next</button>
    <button class="key big" type="submit" data-part="add">${icon('plus')}Add list</button></div>
</form>`;

export function openAddList() {
  if (dialogOpen() || !store.state) return;
  const body = el(FORM);
  const p = parts(body);
  const config = store.state.config;
  const dialog = openDialog({ title: 'New list', body, size: 'wide' });
  let scanned = null;      // {url, title, kind}
  let scanning = 0;

  const setLever = (name, on, words) => {
    setAttr(p[name], 'aria-checked', on);
    setText(p[`${name}Text`], on ? words[0] : words[1]);
  };
  const levers = { recheck: ['On', 'Off'], skip: ['Skipped', 'Starts in turn'] };
  const isOn = (name) => p[name].getAttribute('aria-checked') === 'true';
  for (const [name, words] of Object.entries(levers)) {
    setLever(name, name === 'recheck', words);
    p[name].addEventListener('click', () => setLever(name, !isOn(name), words));
  }
  p.download_dir.value = config.output_dir;
  p.args.value = config.default_args;

  const clearError = (name) => {
    setText(p[`${name}Error`], '');
    setAttr(p[name], 'aria-invalid', null);
  };
  const setError = (error) => {
    const at = p[`${error.field}Error`];
    if (at) {
      setText(at, error.message);
      setAttr(p[error.field], 'aria-invalid', 'true');
      p[error.field].focus();
    } else {
      say(error.message, 'error');
    }
    flash(body, 'shake', 400);
    sound.bad();
  };

  const markArgs = () => {
    const own = p.args.value.trim() !== config.default_args.trim();
    setText(p.chip, own ? 'Own settings' : 'Default');
    setClass(p.chip, 'custom', own);
    p.defaults.disabled = !own;
  };
  /** Tell where files will end up, as far as that is known. */
  const describeTarget = () => {
    const folder = p.download_dir.value.trim() || config.output_dir;
    const mode = p.subfolder.value;
    const title = scanned?.title || 'title of the playlist';
    const own = mode === 'always' || (mode === 'auto' && scanned?.kind !== 'video');
    const slash = folder.includes('\\') ? '\\' : '/';
    setText(p.target, `Files go to ${folder.replace(/[\\/]+$/, '')}${slash}${own ? `[${title}]${slash}` : ''}`);
  };

  const forget = () => {
    scanned = null;
    scanning += 1;
    show(p.result, false);
    describeTarget();
  };
  const scan = async () => {
    clearError('url');
    const url = p.url.value.trim();
    if (!url) { p.url.focus(); return; }
    const turn = ++scanning;
    setText(p.result, 'Reading the list ...');
    setAttr(p.result, 'class', 'scan-result busy');
    show(p.result, true);
    p.scan.disabled = true;
    try {
      const found = await api.post('/probe', { url, args: p.args.value });
      if (turn !== scanning) return;
      scanned = { url, ...found };
      const what = { channel: 'Channel', playlist: 'Playlist', video: 'Single video' }[found.kind];
      const size = found.sublists ? `${plural(found.sublists, 'list')} inside` : plural(found.count, 'video');
      const card = el('<div><strong></strong><span></span><ol></ol></div>');
      card.children[0].textContent = found.title || url;
      card.children[1].textContent = [what, size, span(found.duration)].filter(Boolean).join(' \u00b7 ');
      card.children[2].append(...found.sample.map((name) => Object.assign(document.createElement('li'), { textContent: name })));
      if (found.count > found.sample.length) card.children[2].append(Object.assign(document.createElement('li'), { textContent: `and ${found.count - found.sample.length} more` }));
      p.result.replaceChildren(card);
      setAttr(p.result, 'class', 'scan-result found');
      p.name.placeholder = found.title || p.name.placeholder;
      describeTarget();
      sound.ok();
    } catch (error) {
      if (turn !== scanning) return;
      show(p.result, false);
      setError(error.field ? error : Object.assign(error, { field: 'url' }));
    } finally {
      if (turn === scanning) p.scan.disabled = false;
    }
  };

  const submit = async (keepOpen) => {
    ['url', 'download_dir', 'args', 'max_retries'].forEach(clearError);
    const buttons = [p.add, p.another];
    buttons.forEach((b) => { b.disabled = true; });
    try {
      const item = await api.post('/downloads', {
        url: p.url.value, name: p.name.value, download_dir: p.download_dir.value, args: p.args.value,
        subfolder: p.subfolder.value, archive: p.archive.value, max_retries: p.max_retries.value,
        recheck: isOn('recheck'), skip: isOn('skip'), top: p.place.value === 'front',
      });
      say(`Added "${p.name.value.trim() || scanned?.title || item.label}"${item.skip ? ' (skipped for now)' : ''}`, 'success');
      if (!keepOpen) { dialog.close(item); return; }
      p.url.value = p.name.value = '';
      p.name.placeholder = 'Uses the title of the playlist';
      forget();
      p.url.focus();
    } catch (error) {
      setError(error);
    } finally {
      buttons.forEach((b) => { b.disabled = false; });
    }
  };

  p.url.addEventListener('input', () => { clearError('url'); if (scanned || !p.result.hidden) forget(); p.scan.disabled = false; });
  p.url.addEventListener('paste', () => setTimeout(() => { if (/^https?:\/\/\S+$/i.test(p.url.value.trim())) scan(); }));
  p.scan.addEventListener('click', scan);
  p.browse.addEventListener('click', async () => {
    const path = await pickFolder(p.download_dir.value);
    if (path) { p.download_dir.value = path; clearError('download_dir'); describeTarget(); }
  });
  p.download_dir.addEventListener('input', () => { clearError('download_dir'); describeTarget(); });
  p.subfolder.addEventListener('change', describeTarget);
  p.args.addEventListener('input', () => { clearError('args'); markArgs(); fit(p.args); });
  p.args.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(false); } });
  p.defaults.addEventListener('click', () => { p.args.value = config.default_args; clearError('args'); markArgs(); fit(p.args); });
  p.cancel.addEventListener('click', () => dialog.close());
  p.another.addEventListener('click', () => submit(true));
  body.addEventListener('submit', (e) => { e.preventDefault(); submit(false); });

  markArgs();
  describeTarget();
  fit(p.args);
  document.fonts.ready.then(() => fit(p.args));
  p.url.focus();
}
