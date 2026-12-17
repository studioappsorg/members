/*
 * The member's own look: light or dark, the page background and one colour. The same choices,
 * colours and sums as StudioHub's Appearance (studio_hub static/look.js), drawn onto the member
 * area's own colours (--bg, --surface, --accent and the rest in portal.css). Members and Groups
 * carry the same copy of this file, so a member who picks a look in one sees it in the other.
 *
 * The person picks one colour; the button, link and highlight colours are worked out from it for
 * the background they sit on, and every text colour meets WCAG AA (4.5:1).
 *
 * Loaded in <head>, before anything is drawn. The look is kept in the `member_look` cookie (for
 * this browser, and for the other app on the same address) and on the member's record (for their
 * other devices). Each copy carries when it was chosen, and the newer one wins.
 * Someone who has never chosen has no look, and the page keeps the business's colour.
 */
(function () {
  'use strict';
  if (window.MemberLook) return;

  var STANDARD = { mode: 'system', light: 'linen', dark: 'navy', accent: 'app' };
  var LIGHT = { bad: '#b02f27', good: '#1d6b41', held: '#7d5200' };
  var DARK = { bad: '#f4a69f', good: '#86d6a8', held: '#f0c36b' };
  var BACKGROUNDS = {
    light: {
      linen: { hover: '#f2ede3', bg: '#f1ece2', surface: '#faf7f1', border: '#e2d9c8', text: '#2f2a22', muted: '#6b6050' },
      white: { hover: '#f0f1f3', bg: '#f7f7f8', surface: '#ffffff', border: '#e2e4e8', text: '#22252b', muted: '#5f6672' },
      mist: { hover: '#eaf0f5', bg: '#e6ecf2', surface: '#f6f9fb', border: '#d2dce6', text: '#212b36', muted: '#54616e' },
    },
    dark: {
      navy: { hover: '#283a5a', bg: '#172338', surface: '#1f2e4a', border: '#31446a', text: '#e9eef8', muted: '#9dabc6' },
      charcoal: { hover: '#34373c', bg: '#1e1f22', surface: '#292b2f', border: '#404349', text: '#ededee', muted: '#a9abb0' },
      black: { hover: '#212327', bg: '#0b0c0e', surface: '#16181b', border: '#2c2f34', text: '#ececee', muted: '#9a9da3' },
    },
  };

  // ---- Colour sums (as in StudioHub) ---------------------------------------------------------

  function rgb(hex) { return [1, 3, 5].map(function (i) { return parseInt(hex.slice(i, i + 2), 16); }); }
  function mix(a, b, share) {
    var x = rgb(a), y = rgb(b);
    return '#' + x.map(function (v, i) { return ('0' + Math.round(v + (y[i] - v) * share).toString(16)).slice(-2); }).join('');
  }
  function brightness(hex) {
    var c = rgb(hex).map(function (v) { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  function contrast(a, b) {
    var x = brightness(a), y = brightness(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  }
  function until(colour, to, from, ratio) {
    for (var i = 0; i <= 50; i++) {
      var tried = mix(colour, to, i / 50);
      if (from.every(function (f) { return contrast(tried, f) >= ratio; })) return tried;
    }
    return to;
  }

  var INK = '#17130d';
  function accentTones(accent, p, mode) {
    var away = mode === 'dark' ? '#ffffff' : '#000000';
    var fill = until(accent, away, [p.surface], 2);
    var on = contrast('#ffffff', fill) >= 4.5 ? '#ffffff' : INK;
    if (contrast(on, fill) < 4.5) { on = '#ffffff'; fill = until(fill, '#000000', [on], 4.5); }
    var soft = mix(p.surface, accent, mode === 'dark' ? 0.22 : 0.13);
    var text = until(accent, away, [p.bg, p.surface, soft], 4.5);
    return { 'accent': fill, 'on-accent': on, 'accent-soft': soft, 'accent-text': text };
  }

  /** The member area's colours for a look, in light or dark. `business` is the business's colour. */
  function tokens(look, mode, business) {
    var p = BACKGROUNDS[mode][look[mode]], status = mode === 'dark' ? DARK : LIGHT;
    var t = { 'bg': p.bg, 'surface': p.surface, 'soft': p.hover, 'text': p.text, 'quiet': p.muted, 'line': p.border };
    Object.keys(status).forEach(function (k) { t[k] = status[k]; t[k + '-bg'] = mix(p.surface, status[k], mode === 'dark' ? 0.16 : 0.1); });
    return Object.assign(t, accentTones(look.accent === 'app' ? business : '#' + look.accent, p, mode));
  }

  function css(look, business) {
    function vars(mode) {
      var t = tokens(look, mode, business);
      return Object.keys(t).map(function (k) { return '--' + k + ':' + t[k]; }).join(';') + ';color-scheme:' + mode;
    }
    return ':root:root[data-theme="light"]{' + vars('light') + '}\n:root:root[data-theme="dark"]{' + vars('dark') + '}\n';
  }

  // ---- Keeping it ----------------------------------------------------------------------------

  var root = document.documentElement, dark = matchMedia('(prefers-color-scheme: dark)');
  var COOKIE = 'member_look';
  var current = null, sheet = null;

  function valid(look) {
    return !!look && /^(light|dark|system)$/.test(look.mode) && Object.hasOwn(BACKGROUNDS.light, look.light) &&
      Object.hasOwn(BACKGROUNDS.dark, look.dark) && /^(app|[0-9a-f]{6})$/.test(look.accent) && /^[0-9a-z]{1,10}$/.test(look.at);
  }
  function pack(look) { return [look.mode, look.light, look.dark, look.accent, look.at].join('.'); }
  function unpack(text) {
    var p = (text || '').split('.'), look = { mode: p[0], light: p[1], dark: p[2], accent: p[3], at: p[4] };
    return valid(look) ? look : null;
  }
  function when(look) { return look ? parseInt(look.at, 36) : -1; }
  function fromCookie() {
    var m = /(?:^|;\s*)member_look=([^;]*)/.exec(document.cookie);
    return m ? unpack(decodeURIComponent(m[1])) : null;
  }
  function remember(look) {
    document.cookie = COOKIE + '=' + pack(look) + '; Path=/; Max-Age=31536000; SameSite=Lax' +
      (location.protocol === 'https:' ? '; Secure' : '');
  }
  function business() {
    var hex = (root.dataset.accent || '').toLowerCase();
    return /^#[0-9a-f]{6}$/.test(hex) ? hex : '#4768da';
  }

  // ---- Showing it ----------------------------------------------------------------------------

  function theme(look) { return look.mode === 'system' ? (dark.matches ? 'dark' : 'light') : look.mode; }
  /** Colour the page with `look` (by default, the one in use). */
  function draw(look) {
    look = look || current;
    if (!look) return;
    if (!sheet) {
      sheet = new CSSStyleSheet();
      document.adoptedStyleSheets = document.adoptedStyleSheets.concat(sheet);
    }
    sheet.replaceSync(css(look, business()));
    root.dataset.theme = theme(look);
    var bar = document.querySelector('meta[name="theme-color"]');
    if (bar) bar.content = tokens(look, theme(look), business()).surface;
  }
  dark.addEventListener('change', function () { draw(); });

  /** Use this look here, and in every other open page of the member area. */
  function show(look) {
    current = look;
    draw();
    window.dispatchEvent(new CustomEvent('memberlook'));
  }

  var channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel(COOKIE) : null;
  if (channel) channel.addEventListener('message', function (e) { if (valid(e.data)) show(e.data); });

  /** A new choice: show it, keep it here, tell the other pages, and save it to the member's record. */
  function choose(patch) {
    var look = Object.assign({}, current || STANDARD, patch, { at: Math.floor(Date.now() / 1000).toString(36) });
    if (!valid(look)) return Promise.resolve(false);
    show(look);
    remember(look);
    if (channel) channel.postMessage(look);
    return send(look);
  }
  function send(look) {
    var b = document.body && document.body.dataset;
    if (!b || !b.csrf || !b.lookUrl) return Promise.resolve(false);
    return fetch(b.lookUrl, {
      method: 'POST', headers: { 'X-Requested-With': 'fetch' },
      body: new URLSearchParams({ look: pack(look), csrf: b.csrf }),
    }).then(function (r) { return r.ok; }, function () { return false; });
  }

  // Start with the newer of this browser's copy and the member's record (put on <html> by the page).
  var here = fromCookie(), saved = unpack(root.dataset.look);
  if (saved && when(saved) > when(here)) { remember(saved); here = saved; }
  if (here) { current = here; draw(); }
  // The record is behind this browser (chosen in the other app, or before signing in): catch it up.
  if (here && when(here) > when(saved) && root.dataset.look !== undefined) {
    document.addEventListener('DOMContentLoaded', function () { send(here); });
  }

  window.MemberLook = {
    STANDARD: STANDARD, BACKGROUNDS: BACKGROUNDS, tokens: tokens, contrast: contrast,
    current: function () { return current; }, choose: choose, business: business,
    /** Show a choice on this page only, without keeping it (while a colour is being picked). */
    preview: function (patch) {
      var look = Object.assign({ at: '0' }, current || STANDARD, patch);
      if (valid(look)) draw(look);
    },
  };
})();

// The "How it looks" control on the account page: each choice shows, and saves, straight away.
document.addEventListener('DOMContentLoaded', function () {
  var form = document.querySelector('[data-look-form]'), L = window.MemberLook;
  if (!form || !L) return;
  form.classList.add('is-live');
  form.querySelectorAll('.look__nojs').forEach(function (el) { el.remove(); });
  var status = form.querySelector('[data-look-status]');
  var custom = form.querySelector('input[type=color]');

  function value(name) { var on = form.querySelector('input[name="' + name + '"]:checked'); return on ? on.value : ''; }
  function mark() {
    var now = L.current() || L.STANDARD;
    ['mode', 'light', 'dark'].forEach(function (n) {
      var box = form.querySelector('input[name="' + n + '"][value="' + now[n] + '"]');
      if (box) box.checked = true;
    });
    var dot = form.querySelector('input[name="accent"][value="' + now.accent + '"]');
    form.querySelectorAll('input[name="accent"]').forEach(function (b) { b.checked = b === dot; });
    if (!dot && now.accent !== 'app') { custom.value = '#' + now.accent; custom.closest('label').classList.add('is-chosen'); }
    else custom.closest('label').classList.remove('is-chosen');
    var named = dot ? dot.getAttribute('aria-label') : '#' + now.accent;
    var hint = form.querySelector('[data-look-accent]');
    if (hint) hint.textContent = named;
  }
  function saved(promise) {
    if (status) status.textContent = '';
    promise.then(function (ok) { if (status) status.textContent = ok ? 'Saved' : 'Shown here, but not saved. Try again in a moment.'; });
  }
  form.addEventListener('change', function (e) {
    var t = e.target;
    if (t === custom) { saved(L.choose({ accent: custom.value.slice(1).toLowerCase() })); }
    else if (t.name === 'accent') saved(L.choose({ accent: t.value }));
    else if (t.name === 'mode' || t.name === 'light' || t.name === 'dark') { var p = {}; p[t.name] = value(t.name); saved(L.choose(p)); }
    mark();
  });
  // Show the colour while it's being picked; save it once it's picked (above).
  custom.addEventListener('input', function () { L.preview({ accent: custom.value.slice(1).toLowerCase() }); });
  form.querySelector('[data-look-reset]').addEventListener('click', function () { saved(L.choose(L.STANDARD)); mark(); });
  window.addEventListener('memberlook', mark);
  mark();
});
