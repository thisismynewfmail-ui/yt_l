// The HELP window: what the parts of the interface are for, and the keyboard.

import { el } from '../dom.js';
import { icon } from '../icons.js';
import { dialogOpen, openDialog } from './dialog.js';

const KEYS = [
  ['N', 'Add a list'], ['1 - 5', 'Log, Files, Engine, Proxy, Settings'], ['H', 'Hold or release the whole queue'],
  ['C', 'Check all finished lists for new videos'], ['U', 'Update the download engine'], ['M', 'Archive map'],
  ['/', 'Find a list'], ['[ ]', 'Previous or next inventory page'], ['?', 'This window'], ['Esc', 'Close a window, or undo typing in a field'],
];
const PARTS = [
  ['tape', 'Inventory', 'The videos of one list. Dark outlines are still to be downloaded; the glowing one is being downloaded now. Click a list\'s number to show it here.'],
  ['wrench', 'Equipment', 'The programs that do the work, your cookies file and the proxy. Click one for details.'],
  ['log', 'List cells', 'Each list has its own download settings, indicators and SKIP switch. Drag the number to change the order.'],
  ['card', 'Cookies', 'Enter the location of a cookies.txt file in SETTINGS and press APPLY to download videos that need you to be signed in.'],
  ['terminal', 'Engine', 'YouTube changes often. If downloads start failing, press UPDATE on the ENGINE page first.'],
];

export function openHelp() {
  if (dialogOpen()) return;
  const body = el(`<div class="help">
    <ul class="help-parts">${PARTS.map(([item, name, text]) => `<li>${icon(`i:${item}`)}<div><strong>${name}</strong><p>${text}</p></div></li>`).join('')}</ul>
    <dl class="help-keys">${KEYS.map(([key, text]) => `<div><dt>${key.split(' ').map((k) => (k === '-' ? '<span>to</span>' : `<kbd>${k}</kbd>`)).join('')}</dt><dd>${text}</dd></div>`).join('')}</dl>
  </div>`);
  openDialog({ title: 'Help', body, size: 'wide', light: true });
}
