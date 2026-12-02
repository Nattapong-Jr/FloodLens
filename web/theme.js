// Follows the device colour scheme until the visitor picks one with the toggle.
(function () {
  var KEY = 'floodlens.theme';
  var root = document.documentElement;
  var query = window.matchMedia ? window.matchMedia('(prefers-color-scheme: light)') : null;
  var button = null;

  function stored() {
    try {
      var value = localStorage.getItem(KEY);
      return value === 'light' || value === 'dark' ? value : null;
    } catch (error) {
      return null;
    }
  }

  function apply() {
    var theme = stored() || (query && query.matches ? 'light' : 'dark');
    root.setAttribute('data-theme', theme);
    return theme;
  }

  function sync() {
    if (!button) return;
    var light = root.getAttribute('data-theme') === 'light';
    button.textContent = light ? 'โหมดมืด' : 'โหมดสว่าง';
    button.setAttribute('aria-label', light ? 'สลับเป็นโหมดมืด' : 'สลับเป็นโหมดสว่าง');
  }

  apply();
  if (query) {
    var onChange = function () { if (!stored()) { apply(); sync(); } };
    if (query.addEventListener) query.addEventListener('change', onChange);
    else if (query.addListener) query.addListener(onChange);
  }

  document.addEventListener('DOMContentLoaded', function () {
    button = document.createElement('button');
    button.type = 'button';
    button.className = 'theme-toggle';
    button.addEventListener('click', function () {
      var next = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
      try { localStorage.setItem(KEY, next); } catch (error) { /* keep for this visit only */ }
      root.setAttribute('data-theme', next);
      sync();
    });
    document.body.append(button);
    sync();
  });
})();
