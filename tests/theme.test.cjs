const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../web/theme.js'), 'utf8');

function element() {
  return {
    children: [], attrs: {}, handlers: {}, className: '', ownText: '',
    get textContent() { return this.ownText + this.children.map(c => c.textContent ?? c).join(''); },
    set textContent(value) { this.ownText = value; },
    append(...nodes) { this.children.push(...nodes); },
    setAttribute(k, v) { this.attrs[k] = v; },
    getAttribute(k) { return this.attrs[k]; },
    addEventListener(name, fn) { this.handlers[name] = fn; },
  };
}

function load({prefersLight = false, saved = null, storageThrows = false, existingBar = true} = {}) {
  const root = element();
  const store = saved ? {'floodlens.theme': saved} : {};
  const listeners = {};
  const body = {prepended: [], prepend(node) { this.prepended.push(node); }};
  const bar = existingBar ? element() : null;
  const media = {matches: prefersLight, handlers: [], addEventListener(n, fn) { this.handlers.push(fn); }};
  const blocked = () => { throw new Error('blocked'); };
  const context = {
    localStorage: storageThrows ? {getItem: blocked, setItem: blocked, removeItem: blocked} : {
      getItem: key => store[key] ?? null,
      setItem(key, value) { store[key] = value; },
      removeItem(key) { delete store[key]; },
    },
    document: {
      documentElement: root, body,
      querySelector: selector => (selector === '.site-bar' ? bar : null),
      addEventListener(name, fn) { listeners[name] = fn; },
      createElement: element,
      createElementNS: (ns, name) => Object.assign(element(), {ns, name}),
    },
    window: {matchMedia: () => media},
  };
  vm.runInNewContext(source, context);
  const early = root.attrs['data-theme']; // set before the page body exists
  listeners.DOMContentLoaded();
  const placed = bar || body.prepended[0];
  const group = placed.children[0].children[1];
  const byChoice = Object.fromEntries(group.children.map(b => [b.choice, b]));
  return {root, store, media, early, group, byChoice, placed, body,
          theme: () => root.attrs['data-theme'], choice: () => root.attrs['data-theme-choice'],
          checked: () => group.children.filter(b => b.attrs['aria-checked'] === 'true').map(b => b.choice)};
}

test('theme is set before the body exists and follows the device by default', () => {
  assert.equal(load({prefersLight: true}).early, 'light');
  assert.equal(load({prefersLight: false}).early, 'dark');
  const page = load({prefersLight: true});
  assert.equal(page.choice(), 'auto');
  assert.deepEqual(page.checked(), ['auto']);
});

test('shows a labelled radio group with light, dark and follow-device options', () => {
  const page = load();
  assert.equal(page.group.attrs.role, 'radiogroup');
  assert.deepEqual(page.group.children.map(b => b.choice), ['light', 'dark', 'auto']);
  assert.deepEqual(page.group.children.map(b => b.attrs.role), ['radio', 'radio', 'radio']);
  assert.deepEqual(page.group.children.map(b => b.textContent), ['สว่าง', 'มืด', 'ตามเครื่อง']);
  assert.equal(page.group.children[0].children[1].className, 'theme-text');
  for (const button of page.group.children) {
    const icon = button.children[0];
    assert.equal(icon.name, 'svg');
    assert.equal(icon.ns, 'http://www.w3.org/2000/svg');
    assert.equal(icon.attrs['aria-hidden'], 'true');
  }
});

test('a saved choice overrides the device setting and is marked selected', () => {
  const dark = load({prefersLight: true, saved: 'dark'});
  assert.equal(dark.theme(), 'dark');
  assert.deepEqual(dark.checked(), ['dark']);
  assert.equal(load({prefersLight: false, saved: 'light'}).theme(), 'light');
  assert.equal(load({prefersLight: true, saved: 'nonsense'}).choice(), 'auto');
});

test('choosing an option applies and saves it; choosing auto clears the saved value', () => {
  const page = load({prefersLight: false});
  page.byChoice.light.handlers.click();
  assert.equal(page.theme(), 'light');
  assert.equal(page.store['floodlens.theme'], 'light');
  assert.deepEqual(page.checked(), ['light']);
  page.byChoice.auto.handlers.click();
  assert.equal(page.theme(), 'dark');
  assert.equal('floodlens.theme' in page.store, false);
  assert.deepEqual(page.checked(), ['auto']);
});

test('works when storage is blocked and keeps the choice for the visit', () => {
  const page = load({prefersLight: true, storageThrows: true});
  assert.equal(page.theme(), 'light');
  page.byChoice.dark.handlers.click();
  assert.equal(page.theme(), 'dark');
  page.media.matches = false;
  page.media.handlers[0]();
  assert.equal(page.theme(), 'dark');
  page.byChoice.auto.handlers.click();
  assert.equal(page.theme(), 'dark'); // device is dark
  page.media.matches = true;
  page.media.handlers[0]();
  assert.equal(page.theme(), 'light');
});

test('follows device changes only while the choice is auto', () => {
  const page = load({prefersLight: false});
  page.media.matches = true;
  page.media.handlers[0]();
  assert.equal(page.theme(), 'light');
  page.byChoice.dark.handlers.click();
  page.media.matches = true;
  page.media.handlers[0]();
  assert.equal(page.theme(), 'dark');
});

test('adds the switch to the navigation bar the page already has', () => {
  const page = load({existingBar: true});
  assert.equal(page.body.prepended.length, 0);
  assert.equal(page.placed.children[0].className, 'theme-control');
});

test('creates its own bar at the top when a page has none', () => {
  const page = load({existingBar: false});
  assert.equal(page.body.prepended.length, 1);
  assert.equal(page.placed.className, 'site-bar');
  assert.equal(page.placed.children[0].className, 'theme-control');
});
