// The member's time zone, found by their browser: sent as they sign in, and again when it changes.
(function () {
  var tz = '';
  try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { return; }
  document.querySelectorAll('[data-tz]').forEach(function (field) { field.value = tz; });
  var d = document.body.dataset;
  if (tz && d.csrf && d.zone !== tz) {
    fetch(d.base + '/tz', { method: 'POST', body: new URLSearchParams({ tz: tz, csrf: d.csrf }) })
      .then(function (r) { if (r.ok && document.querySelector('[data-reload-on-zone]')) location.reload(); });
  }
})();

// A lesson's contents: a list beside it where there's room, a button where there isn't.
if (matchMedia('(min-width: 900px)').matches) document.querySelectorAll('details.contents').forEach(function (d) { d.open = true; });

// The member area as an app: kept for quick starts, and installable where the browser offers it.
(function () {
  if (!('serviceWorker' in navigator) || document.body.dataset.base === undefined) return;
  var base = document.body.dataset.base;
  navigator.serviceWorker.register(base + '/sw.js', { scope: base + '/' }).then(function (reg) {
    // Signed out: forget the pages kept for whoever was signed in.
    if (document.body.classList.contains('is-out') && reg.active) reg.active.postMessage('forget');
  }).catch(function () {});
  var offer = null;
  var box = document.querySelector('[data-install]');
  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    offer = e;
    if (box) box.classList.add('is-ready');
  });
  if (box) box.querySelector('button').addEventListener('click', function () {
    if (!offer) return;
    offer.prompt();
    offer.userChoice.finally(function () { box.classList.remove('is-ready'); offer = null; });
  });
})();
