const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync(require('node:path').join(__dirname, '../web/theme.js'), 'utf8');

function load({prefersLight = false, saved = null, storageThrows = false} = {}) {
  const attrs = {};
  const listeners = {};
  const store = saved ? {'floodlens.theme': saved} : {};
  let media;
  const body = {children: [], append(node) { this.children.push(node); }};
  const context = {
    localStorage: storageThrows ? {
      getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); },
    } : {getItem: key => store[key] ?? null, setItem(key, value) { store[key] = value; }},
    document: {
      documentElement: {setAttribute(k, v) { attrs[k] = v; }, getAttribute: k => attrs[k]},
      body,
      addEventListener(name, fn) { listeners[name] = fn; },
      createElement() {
        return {handlers: {}, attrs: {}, addEventListener(n, f) { this.handlers[n] = f; },
                setAttribute(k, v) { this.attrs[k] = v; }};
      },
    },
    window: {matchMedia() {
      media = {matches: prefersLight, handlers: [], addEventListener(n, f) { this.handlers.push(f); }};
      return media;
    }},
  };
  context.window.localStorage = context.localStorage;
  vm.runInNewContext(source, context);
  listeners.DOMContentLoaded();
  return {attrs, store, button: body.children[0], media};
}

test('follows the device colour scheme by default', () => {
  assert.equal(load({prefersLight: true}).attrs['data-theme'], 'light');
  assert.equal(load({prefersLight: false}).attrs['data-theme'], 'dark');
});

test('a saved choice overrides the device setting', () => {
  assert.equal(load({prefersLight: true, saved: 'dark'}).attrs['data-theme'], 'dark');
  assert.equal(load({prefersLight: false, saved: 'light'}).attrs['data-theme'], 'light');
  assert.equal(load({prefersLight: true, saved: 'nonsense'}).attrs['data-theme'], 'light');
});

test('the toggle switches theme, saves it and updates its label', () => {
  const page = load({prefersLight: false});
  assert.equal(page.button.textContent, 'โหมดสว่าง');
  page.button.handlers.click();
  assert.equal(page.attrs['data-theme'], 'light');
  assert.equal(page.store['floodlens.theme'], 'light');
  assert.equal(page.button.textContent, 'โหมดมืด');
  assert.match(page.button.attrs['aria-label'], /โหมดมืด/);
  page.button.handlers.click();
  assert.equal(page.attrs['data-theme'], 'dark');
});

test('works when storage is blocked', () => {
  const page = load({prefersLight: true, storageThrows: true});
  assert.equal(page.attrs['data-theme'], 'light');
  page.button.handlers.click();
  assert.equal(page.attrs['data-theme'], 'dark');
});

test('follows device changes only while no choice is saved', () => {
  const page = load({prefersLight: false});
  page.media.matches = true;
  page.media.handlers[0]();
  assert.equal(page.attrs['data-theme'], 'light');
  page.button.handlers.click(); // choose dark explicitly
  page.media.matches = true;
  page.media.handlers[0]();
  assert.equal(page.attrs['data-theme'], 'dark');
});
