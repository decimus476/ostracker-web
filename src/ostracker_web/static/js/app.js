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

  // The Files page's content, drawn again (Verify all's progress, a download finished), but
  // not while you're typing in its filter. At most once a second.
  var redrawingFiles = null;
  function redrawFiles() {
    var files = document.getElementById("files");
    if (!files || !window.htmx || redrawingFiles) return;
    redrawingFiles = setTimeout(function () {
      redrawingFiles = null;
      if (files.contains(document.activeElement) && document.activeElement.matches("input, select")) return;
      window.htmx.ajax("GET", location.pathname + location.search, { target: "#files", swap: "innerHTML" });
    }, 1000);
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
    source.addEventListener("files", redrawFiles);
  });

  // ---- The Follow page: kind tabs, the filter, the save bar's count of changes ----
  function setUpFollow(form) {
    var note = form.querySelector("[data-save-note]");
    var first = note.textContent;

    form.addEventListener("click", function (e) {
      var tab = e.target.closest("[data-follow-tab]");
      if (!tab) return;
      e.preventDefault();
      var kind = tab.getAttribute("data-follow-tab");
      form.querySelectorAll("[data-follow-tab]").forEach(function (t) {
        if (t === tab) t.setAttribute("aria-current", "true");
        else t.removeAttribute("aria-current");
      });
      form.querySelectorAll("[data-follow-panel]").forEach(function (p) {
        p.hidden = p.getAttribute("data-follow-panel") !== kind;
      });
      form.querySelector("[data-follow-kind]").value = kind;
      history.replaceState(null, "", "/follow?kind=" + encodeURIComponent(kind));
    });

    function changes() {
      var n = 0;
      form.querySelectorAll("input[type=checkbox], input[type=radio]").forEach(function (i) {
        if (i.checked !== i.defaultChecked && (i.type === "checkbox" || i.checked)) n++;
      });
      form.querySelectorAll("select").forEach(function (s) {
        for (var i = 0; i < s.options.length; i++) {
          if (s.options[i].selected !== s.options[i].defaultSelected) { n++; break; }
        }
      });
      return n;
    }
    form.addEventListener("change", function () {
      var n = changes();
      note.textContent = n ? n + (n === 1 ? " change" : " changes") + " not saved" : first;
    });
    form.addEventListener("reset", function () {
      setTimeout(function () { note.textContent = first; }, 0);
    });

    var filter = document.querySelector("[data-filter]");
    if (filter) {
      filter.hidden = false;
      filter.querySelector("input").addEventListener("input", function (e) {
        var q = e.target.value.trim().toLowerCase();
        form.querySelectorAll("[data-follow-panel] tbody").forEach(function (body) {
          var group = null, any = false;
          body.querySelectorAll("tr.group, tr.sys").forEach(function (tr) {
            if (tr.classList.contains("group")) {
              if (group) group.hidden = !any;
              group = tr; any = false;
              return;
            }
            tr.hidden = q !== "" && tr.getAttribute("data-name").indexOf(q) === -1;
            if (!tr.hidden) any = true;
          });
          if (group) group.hidden = !any;
        });
      });
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    var form = document.querySelector("[data-follow-form]");
    if (form) setUpFollow(form);
  });

  // The Settings page's save bar: how many of its fields (in the cards, joined to the form by
  // their form= attribute) changed
  function setUpSaveBar(form) {
    var note = form.querySelector("[data-save-note]");
    var first = note.textContent;
    function changes() {
      var n = 0;
      Array.prototype.forEach.call(form.elements, function (i) {
        if (i.type === "checkbox" || i.type === "radio") {
          if (i.checked !== i.defaultChecked && (i.type === "checkbox" || i.checked)) n++;
        } else if (i.tagName === "SELECT") {
          for (var k = 0; k < i.options.length; k++) {
            if (i.options[k].selected !== i.options[k].defaultSelected) { n++; break; }
          }
        } else if (i.tagName === "INPUT" && i.value !== i.defaultValue) n++;
      });
      return n;
    }
    function show() {
      var n = changes();
      note.textContent = n ? n + (n === 1 ? " change" : " changes") + " not saved" : first;
    }
    document.addEventListener("change", show);
    document.addEventListener("input", show);
    form.addEventListener("reset", function () { setTimeout(show, 0); });
  }
  document.addEventListener("DOMContentLoaded", function () {
    var form = document.querySelector("[data-save-form]");
    if (form) setUpSaveBar(form);
  });

  // The Files page: a new sort applies at once (the filter applies with Enter or the button)
  document.addEventListener("change", function (e) {
    var form = e.target.closest("[data-files-filter]");
    if (form && e.target.name === "sort") form.submit();
  });
})();
