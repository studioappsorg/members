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
