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

  // ---- The Follow page: tabs, the filter, changed rows and the save bar ----
  function changed(el) {
    if (el.type === "checkbox" || el.type === "radio") {
      return el.checked !== el.defaultChecked && (el.type === "checkbox" || el.checked);
    }
    if (el.tagName === "SELECT") {
      for (var i = 0; i < el.options.length; i++) {
        if (el.options[i].selected !== el.options[i].defaultSelected) return true;
      }
    }
    return false;
  }

  function setUpFollow(form) {
    var note = form.querySelector("[data-save-note]");
    var what = form.querySelector("[data-save-what]");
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

    // each row that changed is marked, and named in the save bar
    function update() {
      var names = [];
      form.querySelectorAll("tr.sys").forEach(function (tr) {
        var any = false;
        tr.querySelectorAll("input, select").forEach(function (el) { if (changed(el)) any = true; });
        var follow = tr.querySelector("input.follow");
        var text = "";
        if (follow.checked !== follow.defaultChecked) text = follow.checked ? "new follow" : "unfollowed";
        else if (any) text = "changed";
        tr.classList.toggle("changed", any);
        tr.querySelector("[data-row-note]").textContent = text;
        if (any) names.push(tr.querySelector("th.name").firstChild.textContent.trim() + (text === "changed" ? "" : " (" + text + ")"));
      });
      var defaults = false;
      form.querySelectorAll("[data-defaults] input, [data-defaults] select").forEach(function (el) {
        if (changed(el)) defaults = true;
      });
      if (defaults) names.unshift("the defaults");
      var n = names.length;
      note.textContent = n ? n + (n === 1 ? " change" : " changes") + " not saved" : first;
      what.textContent = n ? names.join(", ") : "";
    }
    // ticking anything in a row (a release, channel or edition) follows that system
    form.addEventListener("change", function (e) {
      var box = e.target;
      if (box.type !== "checkbox" || !box.checked || box.matches("input.follow")) return;
      var tr = box.closest("tr.sys");
      var follow = tr && tr.querySelector("input.follow");
      if (follow && !follow.checked) {
        follow.checked = true;
        follow.dispatchEvent(new Event("change", { bubbles: true }));
      }
    });
    // Newest on a row that follows every release: its release boxes are unticked, once (ticking
    // them back afterwards is left alone; Undo puts the row back, and the once with it)
    form.addEventListener("change", function (e) {
      var box = e.target;
      if (!box.checked || !box.matches("[data-newest-box] input")) return;
      var set = box.closest("[data-newest-clears]");
      if (!set || set.hasAttribute("data-newest-done")) return;
      set.setAttribute("data-newest-done", "");
      set.querySelectorAll("input[type=checkbox]").forEach(function (b) {
        if (b !== box) b.checked = false;
      });
    });
    form.addEventListener("change", update);
    form.addEventListener("reset", function () {
      form.querySelectorAll("[data-newest-done]").forEach(function (s) { s.removeAttribute("data-newest-done"); });
      setTimeout(update, 0);
    });

    // a system not checked yet: its releases are looked up (a release check) when you press
    // Show releases, or tick Follow, so you can tick the ones you want before saving
    var save = form.querySelector("button[type=submit]");
    var looking = 0;                 // Save waits: a new follow saved before its releases are
    function busy(n) {               // known would follow every supported one
      looking += n;
      save.disabled = looking > 0;
      save.textContent = looking > 0 ? "Looking up releases…" : "Save";
    }
    function lookUp(button) {
      if (button.disabled) return;
      var cell = button.closest("td");
      button.disabled = true;
      button.textContent = "Looking them up…";
      busy(1);
      fetch(button.getAttribute("data-lines-look"), { credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
        .then(function (html) { cell.outerHTML = html.trim(); busy(-1); update(); })
        .catch(function () {
          busy(-1);
          button.disabled = false;
          button.textContent = "Couldn't look them up: try again";
        });
    }
    form.addEventListener("click", function (e) {
      var button = e.target.closest("[data-lines-look]");
      if (button) { e.preventDefault(); lookUp(button); }
    });
    form.addEventListener("change", function (e) {
      if (!e.target.matches("input.follow") || !e.target.checked) return;
      var button = e.target.closest("tr").querySelector("[data-lines-look]");
      if (button) lookUp(button);
    });

    // the filter and Show (followed / not followed), over every tab
    var filter = form.querySelector("[data-filter]");
    var show = form.querySelector("[data-show]");
    function narrow() {
      var q = filter.querySelector("input").value.trim().toLowerCase();
      var which = show.querySelector("select").value;
      form.querySelectorAll("[data-follow-panel] tbody").forEach(function (body) {
        var group = null, any = false, shown = 0;
        body.querySelectorAll("tr.group, tr.sys").forEach(function (tr) {
          if (tr.classList.contains("group")) {
            if (group) group.hidden = !any;
            group = tr; any = false;
            return;
          }
          var on = tr.querySelector("input.follow").checked;
          tr.hidden = (q !== "" && tr.getAttribute("data-name").indexOf(q) === -1) ||
                      (which === "followed" && !on) || (which === "not" && on);
          if (!tr.hidden) { any = true; shown++; }
        });
        if (group) group.hidden = !any;
        body.querySelector("tr.nomatch").hidden = shown > 0;
      });
    }
    filter.hidden = show.hidden = false;
    filter.querySelector("input").addEventListener("input", narrow);
    show.querySelector("select").addEventListener("change", narrow);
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
  // Pop-ups (Mirrors, Official download): a link with data-dialog opens its page's part in the
  // <dialog>; forms inside it post and redraw it. Without JavaScript the link is a page.
  var pop = document.querySelector("[data-pop]");
  var popPoll = null;
  function withPart(url) { return url + (url.indexOf("?") === -1 ? "?" : "&") + "part=1"; }
  function showPop(html, url) {
    var body = pop.querySelector("[data-pop-body]");
    body.innerHTML = html;
    pop.setAttribute("data-url", url);
    if (!pop.open) pop.showModal();
    clearTimeout(popPoll);
    if (body.querySelector("[data-measuring]")) {          // speeds being measured: look again
      popPoll = setTimeout(function () { if (pop.open) openPop(url); }, 2000);
    }
  }
  function openPop(url) {
    fetch(withPart(url), { credentials: "same-origin" })
      .then(function (r) { return r.text(); })
      .then(function (html) { showPop(html, url); })
      .catch(function () { location.href = url; });
  }
  if (pop) {
    document.addEventListener("click", function (e) {
      var link = e.target.closest("a[data-dialog]");
      if (link) { e.preventDefault(); openPop(link.getAttribute("href")); return; }
      if (e.target.closest("[data-pop-close]")) pop.close();
    });
    pop.addEventListener("close", function () {
      clearTimeout(popPoll);
      if (document.getElementById("catalogue")) redrawCatalogue();     // the mirror in use may have changed
    });
    pop.addEventListener("submit", function (e) {
      var form = e.target.closest("[data-pop-form]");
      if (!form) return;
      e.preventDefault();
      var data = new FormData(form);
      data.append("part", "1");
      fetch(form.getAttribute("action"), { method: "POST", body: data, credentials: "same-origin" })
        .then(function (r) { return r.text(); })
        .then(function (html) { showPop(html, pop.getAttribute("data-url")); });
    });
  }

  // Following a NOT VERIFIED system (SteamOS) asks first; the answer goes with the form
  document.addEventListener("change", function (e) {
    var box = e.target;
    if (!box.matches("input.follow[data-unverified]")) return;
    var form = box.form, eid = box.value;
    var ok = form.querySelector('input[name="unverified_ok"][value="' + eid + '"]');
    if (!box.checked) { if (ok) ok.remove(); return; }
    if (window.confirm(box.getAttribute("data-unverified"))) {
      if (!ok) {
        ok = document.createElement("input");
        ok.type = "hidden"; ok.name = "unverified_ok"; ok.value = eid;
        form.appendChild(ok);
      }
    } else {
      box.checked = false;
      box.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });
})();
