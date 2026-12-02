// Theme choice: light, dark, or follow the device (default). The choice is
// kept in localStorage and shown as a switch in the bar at the top of every page.
(function () {
  var KEY = 'floodlens.theme';
  var OPTIONS = [['light', 'สว่าง'], ['dark', 'มืด'], ['auto', 'ตามเครื่อง']];
  var SVG = 'http://www.w3.org/2000/svg';
  var ICONS = {
    light: ['circle:12,12,4', 'M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4'],
    dark: ['M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z'],
    auto: ['circle:12,12,9', 'fill:M12 3a9 9 0 0 1 0 18z']
  };
  var root = document.documentElement;
  var query = window.matchMedia ? window.matchMedia('(prefers-color-scheme: light)') : null;
  var buttons = [];

  var memory = null; // used when storage is blocked: the choice lasts for this visit

  function stored() {
    try {
      var value = localStorage.getItem(KEY);
      if (value === 'light' || value === 'dark') return value;
    } catch (error) { /* fall through to memory */ }
    return memory;
  }

  function apply() {
    var choice = stored() || 'auto';
    var theme = choice === 'auto' ? (query && query.matches ? 'light' : 'dark') : choice;
    root.setAttribute('data-theme', theme);
    root.setAttribute('data-theme-choice', choice);
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].setAttribute('aria-checked', String(buttons[i].choice === choice));
    }
  }

  function icon(kind) {
    var svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('width', '18');
    svg.setAttribute('height', '18');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    ICONS[kind].forEach(function (shape) {
      var node;
      if (shape.indexOf('circle:') === 0) {
        var c = shape.slice(7).split(',');
        node = document.createElementNS(SVG, 'circle');
        node.setAttribute('cx', c[0]);
        node.setAttribute('cy', c[1]);
        node.setAttribute('r', c[2]);
      } else {
        node = document.createElementNS(SVG, 'path');
        node.setAttribute('d', shape.replace('fill:', ''));
        if (shape.indexOf('fill:') === 0) node.setAttribute('fill', 'currentColor');
      }
      svg.append(node);
    });
    return svg;
  }

  function choose(choice) {
    memory = choice === 'auto' ? null : choice;
    try {
      if (choice === 'auto') localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, choice);
    } catch (error) { /* memory keeps it for this visit */ }
    apply();
  }

  apply();
  if (query) {
    var onChange = function () { if (!stored()) apply(); };
    if (query.addEventListener) query.addEventListener('change', onChange);
    else if (query.addListener) query.addListener(onChange);
  }

  document.addEventListener('DOMContentLoaded', function () {
    // Pages ship their own bar with the navigation; create one if a page has none.
    var bar = document.querySelector('.site-bar');
    var created = !bar;
    if (created) {
      bar = document.createElement('div');
      bar.className = 'site-bar';
    }
    var control = document.createElement('div');
    control.className = 'theme-control';
    var label = document.createElement('span');
    label.className = 'theme-label';
    label.textContent = 'ธีมสี';
    var group = document.createElement('div');
    group.className = 'theme-switch';
    group.setAttribute('role', 'radiogroup');
    group.setAttribute('aria-label', 'ธีมสี');
    OPTIONS.forEach(function (option) {
      var button = document.createElement('button');
      button.type = 'button';
      button.choice = option[0];
      button.setAttribute('role', 'radio');
      var text = document.createElement('span');
      text.className = 'theme-text';
      text.textContent = option[1];
      button.append(icon(option[0]), text);
      button.addEventListener('click', function () { choose(option[0]); });
      buttons.push(button);
      group.append(button);
    });
    control.append(label, group);
    bar.append(control);
    if (created) document.body.prepend(bar);
    apply();
  });
})();
