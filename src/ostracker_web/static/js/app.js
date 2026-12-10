// SPDX-License-Identifier: GPL-3.0-or-later
// OS Tracker web: the page's own behavior (no inline scripts: the Content-Security-Policy allows
// only files served from here). Everything works without it; it only keeps pages up to date.
(function () {
  "use strict";

  function fill(id, html) {
    var el = document.getElementById(id);
    if (!el) return;
    el.innerHTML = html;
    if (window.htmx) window.htmx.process(el);
  }

  // The Catalogue's middle part, drawn again (a download finished: new versions on disk).
  // At most once every two seconds.
  var redrawing = null;
  function redrawCatalogue() {
    if (!document.getElementById("catalogue") || !window.htmx || redrawing) return;
    redrawing = setTimeout(function () {
      redrawing = null;
      window.htmx.ajax("GET", location.pathname + location.search,
                       { target: "#catalogue", swap: "outerHTML" });
    }, 2000);
  }

  // Server-Sent Events: the server sends the queue, the activity log and the Catalogue's
  // bottom line again when they change. The browser reconnects by itself when the
  // connection ends (the server ends it every few minutes).
  document.addEventListener("DOMContentLoaded", function () {
    if (!document.body.hasAttribute("data-live") || !window.EventSource) return;
    var source = new EventSource("/events");
    source.addEventListener("jobs", function (e) {
      var data = JSON.parse(e.data);
      fill("jobs", data.html);
      fill("footer", data.footer);
      document.querySelectorAll("[data-jobs-count]").forEach(function (el) {
        el.textContent = data.count ? String(data.count) : "";
      });
      var summary = document.getElementById("jobs-summary");
      if (summary) summary.textContent = data.summary || "Nothing is downloading.";
      var buttons = document.getElementById("jobs-buttons");
      if (buttons) buttons.hidden = !data.going;
    });
    source.addEventListener("activity", function (e) {
      fill("activity", JSON.parse(e.data).html);
    });
    source.addEventListener("catalogue", redrawCatalogue);
  });
})();
