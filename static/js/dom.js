// Small helpers to build parts of the page and to change only what differs, so
// inputs keep their focus and text while the state updates around them.

/** Turn trusted, static markup into an element. Never pass outside text in here. */
export function el(markup) {
  const template = document.createElement('template');
  template.innerHTML = markup.trim();
  return template.content.firstElementChild;
}

/** Elements marked data-part="name", by name. */
export function parts(root) {
  const found = {};
  for (const node of [root, ...root.querySelectorAll('[data-part]')]) {
    if (node.dataset.part) found[node.dataset.part] = node;
  }
  return found;
}

export function setText(node, value) {
  const text = value === null || value === undefined ? '' : String(value);
  if (node.textContent !== text) node.textContent = text;
}

/** Set an attribute; null removes it. (aria-* attributes want "true" and "false" spelled out.) */
export function setAttr(node, name, value) {
  if (value === null || value === undefined) {
    if (node.hasAttribute(name)) node.removeAttribute(name);
  } else if (node.getAttribute(name) !== String(value)) {
    node.setAttribute(name, value);
  }
}

export function setVar(node, name, value) {
  const text = String(value);
  if (node.style.getPropertyValue(name) !== text) node.style.setProperty(name, text);
}

export function setClass(node, name, on) {
  if (node.classList.contains(name) !== Boolean(on)) node.classList.toggle(name, Boolean(on));
}

/** Show or hide with the hidden attribute. */
export function show(node, on) {
  if (node.hidden === Boolean(on)) node.hidden = !on;
}

/** Play a one-off CSS animation by class name. */
export function flash(node, name, duration = 1200) {
  node.classList.remove(name);
  void node.offsetWidth; // restart it if it is already running
  node.classList.add(name);
  setTimeout(() => node.classList.remove(name), duration);
}

/** Grow a textarea with its contents. */
export function fit(area) {
  area.style.height = 'auto';
  if (area.scrollHeight) area.style.height = `${area.scrollHeight + 2}px`;
}

const still = matchMedia('(prefers-reduced-motion: reduce)');
export const reducedMotion = () => still.matches || document.documentElement.dataset.motion === 'off';

/** Size of 1rem in pixels. */
export const rem = () => parseFloat(getComputedStyle(document.documentElement).fontSize);
