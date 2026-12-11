/* card-runtime.js: shared runtime for single-file card widgets (plan 6.2, 6.3, 6.8).
   Inlined into every widget at publish (python -m claims_core.widget_build), so a published widget has no
   external files. It speaks the MCP Apps bridge over postMessage JSON-RPC, which both the workbench card
   host and Teams implement, and builds the standard card UX: loading, empty, success, error and stale
   states, the in-widget confirm step, disabled-with-reason actions, the overflow menu, focus restore and
   one polite role="status" announcer.
   The runtime makes no network calls and keeps no storage; data and actions go through the host. */
var CardRuntime = (function () {
  "use strict";

  // ---- bridge -----------------------------------------------------------------------------------
  var nextId = 1, pending = {}, viewHandlers = [], contextHandlers = [];
  var host = { context: {}, capabilities: {}, connected: false };

  function post(msg) { window.parent.postMessage(Object.assign({ jsonrpc: "2.0" }, msg), "*"); }
  function request(method, params, timeoutMs) {
    var id = nextId++;
    return new Promise(function (resolve, reject) {
      var timer = setTimeout(function () { delete pending[id]; reject(new Error("timeout")); }, timeoutMs || 15000);
      pending[id] = function (msg) {
        clearTimeout(timer);
        if (msg.error) reject(new Error(msg.error.message || "error")); else resolve(msg.result);
      };
      post({ id: id, method: method, params: params || {} });
    });
  }
  function notify(method, params) { post({ method: method, params: params || {} }); }
  function emitView(view) { if (view && typeof view === "object") viewHandlers.forEach(function (fn) { fn(view); }); }
  function setContext(ctx) {
    host.context = Object.assign({}, host.context, ctx || {});
    contextHandlers.forEach(function (fn) { fn(host.context); });
  }

  window.addEventListener("message", function (event) {
    if (event.source !== window.parent) return;
    var msg = event.data;
    if (!msg || msg.jsonrpc !== "2.0") return;
    if (msg.id != null && !msg.method) {
      var done = pending[msg.id];
      if (done) { delete pending[msg.id]; done(msg); }
      return;
    }
    var p = msg.params || {};
    if (msg.method === "ui/notifications/tool-result") emitView(p.structuredContent || p.toolOutput);
    else if (msg.method === "x-claims/notifications/view-patched") emitView(p.view);
    else if (msg.method === "ui/notifications/host-context-changed") setContext(p);
    else if (msg.id != null) post({ id: msg.id, error: { code: -32601, message: "method not found" } });
  });

  var lastHeight = 0;
  function observeSize() {
    var root = document.getElementById("root");
    if (!root || typeof ResizeObserver === "undefined") return;
    new ResizeObserver(function () {
      var h = Math.ceil(root.getBoundingClientRect().height);
      if (h !== lastHeight) { lastHeight = h; notify("ui/notifications/size-changed", { height: h }); }
    }).observe(root);
  }

  var bridge = {
    host: host,
    start: function (appInfo) {
      observeSize();
      return request("ui/initialize", { protocolVersion: "2025-06-18", appInfo: appInfo || { name: "claims-card", version: "1" },
                                        appCapabilities: { availableDisplayModes: ["inline", "fullscreen"] } })
        .then(function (result) {
          host.capabilities = (result && result.hostCapabilities) || {};
          host.connected = true;
          setContext((result && result.hostContext) || {});
          notify("ui/notifications/initialized");
          return result;
        });
    },
    callTool: function (name, args) { return request("tools/call", { name: name, arguments: args || {} }, 20000); },
    onView: function (fn) { viewHandlers.push(fn); },
    onContext: function (fn) { contextHandlers.push(fn); },
    requestDisplayMode: function (mode) { return request("ui/request-display-mode", { mode: mode }); },
    openLink: function (url) { return request("ui/open-link", { url: url }); },
    livePush: function () { return !!(host.capabilities || {})["x-claims/view-patched"]; }
  };

  // ---- helpers ----------------------------------------------------------------------------------
  // Fluent System Icons (20 regular), inline so resourceDomains stays empty.
  var ICONS = {
    info: "M10 2a8 8 0 1 1 0 16 8 8 0 0 1 0-16Zm0 1a7 7 0 1 0 0 14 7 7 0 0 0 0-14Zm0 5.5a.5.5 0 0 1 .5.5v4.5a.5.5 0 0 1-1 0V9a.5.5 0 0 1 .5-.5Zm0-2.25a.75.75 0 1 1 0 1.5.75.75 0 0 1 0-1.5Z",
    warning: "M8.68 2.79a1.5 1.5 0 0 1 2.64 0l6.5 11.99A1.5 1.5 0 0 1 16.5 17h-13a1.5 1.5 0 0 1-1.32-2.22l6.5-12ZM10 7a.5.5 0 0 0-.5.5v4a.5.5 0 0 0 1 0v-4A.5.5 0 0 0 10 7Zm0 6.25a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Z",
    attention: "M10 2a8 8 0 1 1 0 16 8 8 0 0 1 0-16Zm0 4a.5.5 0 0 0-.5.5v4.5a.5.5 0 0 0 1 0V6.5A.5.5 0 0 0 10 6Zm0 6.75a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Z",
    good: "M10 2a8 8 0 1 1 0 16 8 8 0 0 1 0-16Zm3.36 5.65a.5.5 0 0 0-.71 0L9 11.3 7.35 9.65a.5.5 0 1 0-.7.7l2 2a.5.5 0 0 0 .7 0l4-4a.5.5 0 0 0 0-.7Z",
    clock: "M10 2a8 8 0 1 1 0 16 8 8 0 0 1 0-16Zm0 1a7 7 0 1 0 0 14 7 7 0 0 0 0-14Zm-.5 2a.5.5 0 0 1 .5.5V10h2.5a.5.5 0 0 1 0 1h-3a.5.5 0 0 1-.5-.5v-5a.5.5 0 0 1 .5-.5Z",
    document: "M6 2a2 2 0 0 0-2 2v12c0 1.1.9 2 2 2h8a2 2 0 0 0 2-2V7.41a1.5 1.5 0 0 0-.44-1.06l-3.91-3.91A1.5 1.5 0 0 0 10.59 2H6ZM5 4a1 1 0 0 1 1-1h4v3.5c0 .83.67 1.5 1.5 1.5H15v8a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4Zm9.8 3h-3.3a.5.5 0 0 1-.5-.5V3.2L14.8 7Z",
    more: "M6.25 10a1.25 1.25 0 1 1-2.5 0 1.25 1.25 0 0 1 2.5 0Zm5 0a1.25 1.25 0 1 1-2.5 0 1.25 1.25 0 0 1 2.5 0ZM15 11.25a1.25 1.25 0 1 0 0-2.5 1.25 1.25 0 0 0 0 2.5Z",
    expand: "M11.5 3a.5.5 0 0 0 0 1h3.8l-4.15 4.15a.5.5 0 0 0 .7.7L16 4.71V8.5a.5.5 0 0 0 1 0v-5a.5.5 0 0 0-.5-.5h-5ZM4 15.3V11.5a.5.5 0 0 0-1 0v5c0 .28.22.5.5.5h5a.5.5 0 0 0 0-1H4.7l4.15-4.15a.5.5 0 0 0-.7-.7L4 15.29Z"
  };
  var TONE_ICON = { warning: "warning", attention: "attention", good: "good", "default": "info", emphasis: "info" };
  var TONE_LABEL = { warning: "Warning", attention: "Needs attention", good: "Done", "default": "Status", emphasis: "Note" };

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function icon(name) {
    return '<svg class="cw-icon" viewBox="0 0 20 20" aria-hidden="true" focusable="false"><path d="' +
      (ICONS[name] || ICONS.info) + '"/></svg>';
  }
  // A status container: never color alone, always an icon and a (screen-reader) text label.
  function box(tone, inner, extraClass) {
    tone = tone || "default";
    return '<div class="cw-box tone-' + esc(tone) + (extraClass ? " " + esc(extraClass) : "") + '">' + icon(TONE_ICON[tone]) +
      '<div><span class="cw-sr-only">' + esc(TONE_LABEL[tone] || "") + ": </span>" + inner + "</div></div>";
  }
  function badge(tone, text) {
    return '<span class="cw-badge tone-' + esc(tone) + '">' + icon(TONE_ICON[tone] || "info") + esc(text) + "</span>";
  }
  function words(key) { return String(key == null ? "" : key).replace(/^flag:/, "").replace(/_/g, " "); }
  function fmtDate(iso) {
    if (!iso) return "";
    var d = new Date(String(iso).slice(0, 10) + "T00:00:00");
    return isNaN(d) ? String(iso) : d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  }
  function fmtTime(iso) {
    var d = iso ? new Date(iso) : new Date();
    return isNaN(d) ? "" : d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  }
  function actionId() {
    var bytes = new Uint8Array(12);
    (window.crypto || window.msCrypto).getRandomValues(bytes);
    return "act-" + Array.prototype.map.call(bytes, function (b) { return ("0" + b.toString(16)).slice(-2); }).join("");
  }
  function slug(key) { return String(key).replace(/[^\w-]/g, "-"); }

  // ---- card UX ------------------------------------------------------------------------------------
  // opts: { appInfo, title(view), body(view, ui) -> html, bodyKeys: [actions rendered in the body, kept out
  //         of the action bar], onLocal(key, el, ui) -> true if handled, argsFor(key, el, args, ui),
  //         onResult(key, args, result, ui) -> true if handled, afterRender(ui) }
  function createCard(opts) {
    opts = opts || {};
    var state = { view: null, mode: "inline", menuOpen: false, confirming: null, busy: null, error: null, focus: null };
    var ui;

    function announce(text) {
      var el = document.getElementById("announcer");
      if (!el || !text) return;
      el.textContent = "";
      setTimeout(function () { el.textContent = text; }, 30);
    }
    function actionsByKey(view) {
      var map = {};
      ((view || {}).actions || []).forEach(function (a) { map[a.key] = a; });
      return map;
    }
    function focusKey(el) {
      if (!el || !el.getAttribute) return null;
      var key = el.getAttribute("data-action") || (el.id ? "#" + el.id : null);
      return key ? key + "|" + (el.getAttribute("data-id") || "") : null;
    }
    function findFocus(key) {
      if (!key) return null;
      var parts = key.split("|"), root = document.getElementById("root");
      if (parts[0].charAt(0) === "#") return document.getElementById(parts[0].slice(1));
      var sel = '[data-action="' + parts[0].replace(/"/g, "") + '"]' + (parts[1] ? '[data-id="' + parts[1].replace(/"/g, "") + '"]' : "");
      return root.querySelector(sel);
    }

    function button(action, cls, attrs) {
      var busy = state.busy === action.key;
      var disabled = !action.enabled || !!state.busy;
      var reasonId = action.reason && !action.enabled ? "reason-" + slug(action.key) : "";
      return '<button type="button" class="cw-button ' + (cls || "") + '" data-action="' + esc(action.key) + '"' +
        (attrs || "") + (disabled ? " disabled" : "") + (busy ? ' aria-busy="true"' : "") +
        (reasonId ? ' aria-describedby="' + reasonId + '"' : "") + ">" + esc(action.label) + "</button>";
    }

    function renderStatus(view) {
      var s = view.status || {};
      if (state.error) {
        var recover = state.error.code === "claim_version_changed" || state.error.code === "review_not_current"
          ? '<button type="button" class="cw-button" data-action="card.get_view">Review latest version</button>'
          : '<button type="button" class="cw-button" data-action="local.retry">Try again</button>';
        return box("attention", "<strong>" + esc(state.error.message) + '</strong><div class="cw-actions">' + recover + "</div>");
      }
      if (s.state === "loading") {
        return '<div aria-hidden="true"><div class="cw-skeleton"></div><div class="cw-skeleton"></div></div>' +
          '<span class="cw-sr-only">' + esc(s.message || "Loading") + "</span>";
      }
      if (s.state === "empty") return box(s.tone || "default", esc(s.message || "Nothing to review yet"));
      if (s.state === "stale") {
        return box("warning", esc(s.message || "Live updates paused") + '<div class="cw-actions">' +
          '<button type="button" class="cw-button" data-action="card.get_view">Refresh</button></div>');
      }
      if (s.state === "error") {
        var rec = s.recovery_action ? '<div class="cw-actions"><button type="button" class="cw-button" data-action="' +
          esc(s.recovery_action) + '">' + esc(s.recovery_action === "card.get_view" ? "Review latest version" : "Try again") +
          "</button></div>" : "";
        return box("attention", esc(s.message || "Something went wrong") + rec);
      }
      if (s.message) return box(s.tone || (s.state === "success" ? "good" : "default"), esc(s.message));
      return "";
    }

    function renderConfirm(view) {
      var a = actionsByKey(view)[state.confirming];
      if (!a) return "";
      return '<div class="cw-confirm" role="group" aria-labelledby="confirm-title">' +
        box("warning", '<strong id="confirm-title" tabindex="-1">' + esc(a.label) + "?</strong><div>" + esc(a.confirm_summary || "") +
        '</div><div class="cw-actions">' + button(a, "primary", ' data-confirmed="1"') +
        '<button type="button" class="cw-button" data-action="local.cancel-confirm">Keep reviewing</button></div>') + "</div>";
    }

    function primaryKeys(view) {
      var keys = actionsByKey(view);
      var canExpand = state.mode === "inline" && ((host.context.availableDisplayModes || []).indexOf("fullscreen") >= 0 ||
        !host.context.availableDisplayModes);
      return (((view.card || {}).primary_actions || {})[state.mode] || []).filter(function (k) {
        if (k === "card.expand") return canExpand && !!keys[k];
        return !!keys[k];
      }).slice(0, 2);
    }

    function renderActions(view) {
      if (state.confirming) return renderConfirm(view);
      var keys = actionsByKey(view);
      var primary = primaryKeys(view);
      var hidden = (opts.bodyKeys || []).concat(["card.expand", "card.open_in_workbench"]);
      var rest = (view.actions || []).filter(function (a) {
        return primary.indexOf(a.key) < 0 && hidden.indexOf(a.key) < 0 && !(a.key === "card.get_view" && bridge.livePush() && state.mode === "fullscreen");
      });
      if (view.open_link && keys["card.open_in_workbench"] && primary.indexOf("card.open_in_workbench") < 0) rest.push(keys["card.open_in_workbench"]);
      var html = primary.map(function (k, i) { return button(keys[k], i === 0 ? "primary" : ""); }).join("");
      if (rest.length) {
        html += '<div class="cw-overflow"><button type="button" class="cw-button subtle" data-action="local.menu" aria-haspopup="menu"' +
          ' aria-expanded="' + state.menuOpen + '" aria-controls="cw-menu" aria-label="More actions"' + (state.busy ? " disabled" : "") +
          ">" + icon("more") + "</button>" +
          (state.menuOpen ? '<div class="cw-menu" id="cw-menu" role="menu" aria-label="More actions">' + rest.map(function (a) {
            var label = esc(a.label) + (!a.enabled && a.reason ? '<span class="cw-caption">' + esc(a.reason) + "</span>" : "");
            return '<button type="button" role="menuitem" tabindex="-1" class="cw-menuitem" data-action="' + esc(a.key) + '"' +
              (a.enabled ? "" : ' aria-disabled="true"') + ">" + label + "</button>";
          }).join("") + "</div>" : "") + "</div>";
      }
      var reasons = primary.map(function (k) { return keys[k]; }).filter(function (a) { return !a.enabled && a.reason; })
        .map(function (a) {
          return '<div class="cw-caption cw-reason" id="reason-' + slug(a.key) + '">' + esc(a.label) + ": " + esc(a.reason) + "</div>";
        }).join("");
      return html ? '<div class="cw-actions cw-actionbar">' + html + reasons + "</div>" : "";
    }

    function render() {
      var root = document.getElementById("root");
      var view = state.view;
      if (!view) return;
      var active = document.activeElement;
      var key = state.focus || (root.contains(active) ? focusKey(active) : null);
      var sel = !state.focus && active && active.tagName === "TEXTAREA" ? [active.selectionStart, active.selectionEnd] : null;
      state.focus = null;
      var ctx = host.context || {};
      var title = (opts.title && opts.title(view)) || (view.card && (view.card.title || (view.card.params || {}).title)) || "Review";
      var claim = view.claim && ctx.hostClaimHeader !== true
        ? '<div class="cw-caption">' + esc(view.claim.label || view.claim.claim_id) + "</div>" : "";
      root.setAttribute("aria-busy", view.status && view.status.state === "loading" ? "true" : "false");
      root.innerHTML = '<header class="cw-header"><h1 id="card-title" tabindex="-1">' + esc(title) + "</h1>" + claim + "</header>" +
        renderStatus(view) + (opts.body ? opts.body(view, ui) : "") + renderActions(view);
      var target = findFocus(key);
      if (target && !target.disabled) {
        target.focus();
        if (sel && target.setSelectionRange) target.setSelectionRange(sel[0], sel[1]);
      } else if (key) document.getElementById("card-title").focus();
      if (opts.afterRender) opts.afterRender(ui);
    }

    function setView(view) {
      if (!view || view.view_version == null) return;
      if (state.view && view.view_version < state.view.view_version) return;
      var prev = state.view;
      state.view = view;
      if (state.confirming && !(actionsByKey(view)[state.confirming] || {}).enabled) state.confirming = null;
      render();
      var po = (prev && prev.obligation) || {}, no = view.obligation || {};
      var ps = (prev && prev.status) || {}, ns = view.status || {};
      if (prev && po.due !== no.due && no.due) announce("Due date changed to " + fmtDate(no.due));
      else if (prev && String(po.blockers || []) !== String(no.blockers || [])) announce((no.blockers || []).length ? "Open items changed" : "Open items cleared");
      else if ((!prev || ps.state !== ns.state || ps.message !== ns.message) && ns.message) announce(ns.message);
    }

    function run(key, args, retryOf) {
      var callArgs = Object.assign({}, args || {});
      if (!callArgs.action_id && key.indexOf("card.") !== 0) callArgs.action_id = actionId();
      state.busy = key;
      state.menuOpen = false;
      state.error = null;
      render();
      return bridge.callTool(key, callArgs).then(function (result) {
        state.busy = null;
        result = result || {};
        var text = ((result.content || [])[0] || {}).text || "";
        var sc = result.structuredContent || {};
        if (result.isError) {
          state.error = { message: text || "That didn't work", code: sc.error, retry: [key, callArgs] };
          if (sc.view && sc.view.view_version != null) setView(sc.view); else render();
          announce(state.error.message);
          return;
        }
        if (opts.onResult && opts.onResult(key, callArgs, result, ui)) { render(); return; }
        var view = sc.view || (sc.view_version != null ? sc : null);
        if (view) setView(view); else render();
        if (text) announce(text);
      }).catch(function (err) {
        state.busy = null;
        var msg = err && err.message === "timeout" ? "No response from the workbench" : "The workbench couldn't complete that";
        state.error = { message: msg, retry: [key, callArgs] };
        render();
        announce(msg);
      });
    }

    function closeMenu(refocus) {
      state.menuOpen = false;
      if (refocus) state.focus = "local.menu|";
      render();
    }

    document.addEventListener("click", function (event) {
      var el = event.target.closest ? event.target.closest("[data-action]") : null;
      if (state.menuOpen && (!el || !el.closest(".cw-overflow"))) closeMenu(false);
      if (!el || el.disabled || el.getAttribute("aria-disabled") === "true") return;
      var key = el.getAttribute("data-action");
      var view = state.view || {};
      if (key === "local.menu") {
        state.menuOpen = !state.menuOpen;
        render();
        if (state.menuOpen) { var first = document.querySelector('.cw-menu [role="menuitem"]'); if (first) first.focus(); }
        return;
      }
      if (key === "local.cancel-confirm") { var back = state.confirming; state.confirming = null; state.focus = back + "|"; render(); return; }
      if (key === "local.retry") {
        var r = state.error && state.error.retry;
        state.error = null;
        if (r) run(r[0], r[1]); else render();
        return;
      }
      if (opts.onLocal && key.indexOf("local.") === 0) { opts.onLocal(key, el, ui); return; }
      if (key === "card.expand") { bridge.requestDisplayMode("fullscreen").catch(function () {}); return; }
      if (key === "card.open_in_workbench") { if (view.open_link) bridge.openLink(view.open_link).catch(function () {}); return; }
      var action = actionsByKey(view)[key] || { key: key };
      var args = Object.assign({}, action.args || {});
      if (opts.argsFor && opts.argsFor(key, el, args, ui) === false) return;
      var needsConfirm = ((view.card || {}).confirm || []).indexOf(key) >= 0;
      if (needsConfirm && !el.hasAttribute("data-confirmed")) {
        state.confirming = key;
        state.menuOpen = false;
        render();
        var t = document.getElementById("confirm-title");
        if (t) t.focus();
        return;
      }
      if (needsConfirm) state.confirming = null;
      run(key, args);
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && state.confirming) {
        var back = state.confirming; state.confirming = null; state.focus = back + "|"; render(); return;
      }
      if (!state.menuOpen) return;
      var items = Array.prototype.slice.call(document.querySelectorAll('.cw-menu [role="menuitem"]'));
      var i = items.indexOf(document.activeElement);
      if (event.key === "Escape" || event.key === "Tab") { if (event.key === "Escape") event.preventDefault(); closeMenu(event.key === "Escape"); }
      else if (event.key === "ArrowDown" && items.length) { event.preventDefault(); items[(i + 1) % items.length].focus(); }
      else if (event.key === "ArrowUp" && items.length) { event.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
      else if (event.key === "Home" && items.length) { event.preventDefault(); items[0].focus(); }
      else if (event.key === "End" && items.length) { event.preventDefault(); items[items.length - 1].focus(); }
    });

    bridge.onContext(function (ctx) {
      document.documentElement.setAttribute("data-theme", ctx.theme === "dark" ? "dark" : "light");
      state.mode = ctx.displayMode === "fullscreen" ? "fullscreen" : "inline";
      document.documentElement.setAttribute("data-mode", state.mode);
      render();
    });
    bridge.onView(setView);

    ui = {
      state: state, render: render, run: run, announce: announce, setView: setView, actionsByKey: actionsByKey,
      button: button, mode: function () { return state.mode; }, focusLater: function (key) { state.focus = key; }
    };

    function start() {
      return bridge.start(opts.appInfo).catch(function () {
        if (!state.view) {
          state.view = { view_version: 0, audience: "workbench", card: { card_id: "", card_sha: "" },
                         status: { state: "error", message: "This card couldn't connect to the host" } };
        }
        render();
      });
    }
    ui.start = start;
    return ui;
  }

  return {
    bridge: bridge, createCard: createCard, esc: esc, icon: icon, box: box, badge: badge, words: words,
    fmtDate: fmtDate, fmtTime: fmtTime, actionId: actionId, slug: slug
  };
})();
