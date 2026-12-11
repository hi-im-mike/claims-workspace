/* card-host.js: the workbench side of the MCP Apps bridge (plan 6.3-6.5, 6.8).
   Each card widget runs in <iframe sandbox="allow-scripts"> loaded from the dedicated widget origin, so it
   has an opaque origin and no cookies. This host answers the handshake, sizes the frame, routes tools/call
   to the card API with the user's session, and forwards live view updates from one shared SSE stream per
   page. Messages are accepted only from the frame's own contentWindow.
   Teams provides frame-level loading and errors itself; in the workbench this file does: a placeholder
   while the frame loads, and an error with "Reload card" when the instance can't be opened or the
   handshake times out. */
(function (global) {
  "use strict";

  var HANDSHAKE_TIMEOUT_MS = 10000;
  var STALE_AFTER_MS = 5000;

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function timeLabel(d) { return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }); }

  function api(path, options) {
    options = options || {};
    return fetch(path, {
      method: options.method || "GET",
      credentials: "same-origin",
      headers: options.body ? { "content-type": "application/json" } : {},
      body: options.body ? JSON.stringify(options.body) : undefined
    }).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
        return { status: res.status, ok: res.ok, data: data };
      });
    });
  }

  // ---- shared stream ------------------------------------------------------------------------------
  function StreamHub(host) {
    this.host = host;
    this.frames = {};
    this.source = null;
    this.key = "";
    this.staleTimer = null;
    this.stale = false;
  }
  StreamHub.prototype.add = function (frame) {
    (this.frames[frame.runId] = this.frames[frame.runId] || []).push(frame);
    this.refresh();
  };
  StreamHub.prototype.remove = function (frame) {
    var list = this.frames[frame.runId] || [];
    this.frames[frame.runId] = list.filter(function (f) { return f !== frame; });
    if (!this.frames[frame.runId].length) delete this.frames[frame.runId];
    this.refresh();
  };
  StreamHub.prototype.refresh = function () {
    var self = this;
    var runs = Object.keys(this.frames).sort();
    var key = runs.join(",");
    if (key === this.key) return;
    this.key = key;
    if (this.source) { this.source.close(); this.source = null; }
    clearTimeout(this.staleTimer);
    if (!runs.length) return;
    var source = new EventSource("/api/cards/stream?" + runs.map(function (r) { return "run_id=" + encodeURIComponent(r); }).join("&"));
    this.source = source;
    source.addEventListener("open", function () {
      clearTimeout(self.staleTimer);
      if (self.stale) {
        self.stale = false;
        self.each(function (frame) { frame.resumeLive(); });
      }
    });
    source.addEventListener("view", function (event) {
      var data;
      try { data = JSON.parse(event.data); } catch (e) { return; }
      (self.frames[data.run_id] || []).forEach(function (frame) { frame.pushView(data.view); });
      if (self.host.options.onView) self.host.options.onView(data.run_id, data.view);
    });
    source.addEventListener("revoked", function (event) {
      var data;
      try { data = JSON.parse(event.data); } catch (e) { return; }
      (self.frames[data.run_id] || []).forEach(function (frame) {
        frame.fail(data.reason === "session_ended" ? "Your session ended. Sign in again to keep working."
          : "You no longer have access to this claim.", data.reason !== "session_ended");
      });
      if (data.reason === "session_ended" && self.host.options.onSessionEnded) self.host.options.onSessionEnded();
    });
    source.addEventListener("error", function () {
      clearTimeout(self.staleTimer);
      self.staleTimer = setTimeout(function () {
        if (self.source !== source || source.readyState === EventSource.OPEN) return;
        self.stale = true;
        self.each(function (frame) { frame.markStale(); });
      }, STALE_AFTER_MS);
    });
  };
  StreamHub.prototype.each = function (fn) {
    var frames = this.frames;
    Object.keys(frames).forEach(function (k) { frames[k].forEach(fn); });
  };
  StreamHub.prototype.close = function () {
    if (this.source) this.source.close();
    this.source = null;
    this.key = "";
    this.frames = {};
    clearTimeout(this.staleTimer);
  };

  // ---- one hosted card ----------------------------------------------------------------------------
  function CardFrame(host, el, opts) {
    this.host = host;
    this.el = el;
    this.runId = opts.runId;
    this.claimId = opts.claimId;
    this.mode = opts.mode === "fullscreen" ? "fullscreen" : "inline";
    this.label = opts.label || "Review card";
    this.instance = null;
    this.iframe = null;
    this.ready = false;
    this.lastView = null;
    this.timer = null;
    this.destroyed = false;
    this.streaming = false;
    this.open();
  }

  CardFrame.prototype.placeholder = function () {
    this.el.className = "card-frame card-frame-" + this.mode + " is-loading";
    this.el.setAttribute("aria-busy", "true");
    this.el.innerHTML = '<div class="card-frame-status" role="status"><span class="cw-sr-only">Loading ' + esc(this.label) + "</span>" +
      '<div class="card-frame-skeleton" aria-hidden="true"><div class="cw-skeleton"></div><div class="cw-skeleton"></div><div class="cw-skeleton"></div></div></div>';
  };

  CardFrame.prototype.open = function () {
    var self = this;
    this.ready = false;
    this.placeholder();
    api("/api/cards/" + encodeURIComponent(this.runId) + "/instances", { method: "POST", body: { audience: "workbench", display_mode: this.mode } })
      .then(function (res) {
        if (self.destroyed) return;
        if (!res.ok) {
          var msg = res.status === 401 ? "Your session ended. Sign in again to keep working."
            : res.status === 403 ? "You don't have access to this claim's review."
            : res.status === 404 ? "This review is no longer available." : "The workbench couldn't open this card.";
          if (res.status === 401 && self.host.options.onSessionEnded) self.host.options.onSessionEnded();
          self.fail(msg, res.status !== 401);
          return;
        }
        self.instance = res.data;
        self.label = (res.data.title || "Review") + " card";
        self.lastView = res.data.view;
        self.mountFrame();
      })
      .catch(function () { if (!self.destroyed) self.fail("The workbench couldn't open this card. Check your connection.", true); });
  };

  CardFrame.prototype.mountFrame = function () {
    var self = this;
    var iframe = document.createElement("iframe");
    iframe.setAttribute("sandbox", "allow-scripts");
    iframe.setAttribute("referrerpolicy", "no-referrer");
    iframe.setAttribute("allow", "");
    iframe.setAttribute("title", this.label);
    iframe.className = "card-frame-iframe";
    iframe.src = this.instance.widget_url;
    this.iframe = iframe;
    this.el.appendChild(iframe);
    this.host.register(this);
    this.timer = setTimeout(function () {
      if (!self.ready) self.fail("This card didn't finish loading.", true);
    }, HANDSHAKE_TIMEOUT_MS);
  };

  CardFrame.prototype.reply = function (id, result, error) {
    if (!this.iframe || !this.iframe.contentWindow) return;
    var msg = { jsonrpc: "2.0", id: id };
    if (error) msg.error = error; else msg.result = result || {};
    this.iframe.contentWindow.postMessage(msg, "*");
  };
  CardFrame.prototype.notify = function (method, params) {
    if (!this.iframe || !this.iframe.contentWindow || !this.ready) return;
    this.iframe.contentWindow.postMessage({ jsonrpc: "2.0", method: method, params: params || {} }, "*");
  };

  CardFrame.prototype.context = function () {
    return {
      theme: this.host.theme(), displayMode: this.mode,
      availableDisplayModes: this.mode === "inline" ? ["inline", "fullscreen"] : ["fullscreen"],
      hostClaimHeader: true, locale: navigator.language || "en-US", platform: "web",
      containerDimensions: this.mode === "inline" ? { maxHeight: Math.max(320, window.innerHeight - 32) } : {}
    };
  };

  CardFrame.prototype.handle = function (msg) {
    var self = this;
    var p = msg.params || {};
    switch (msg.method) {
      case "ui/initialize":
        this.reply(msg.id, {
          protocolVersion: p.protocolVersion || "2025-06-18",
          hostInfo: { name: "claims-workbench", version: "1" },
          hostCapabilities: { openLinks: {}, serverTools: {}, "x-claims/view-patched": {} },
          hostContext: this.context()
        });
        return;
      case "ui/notifications/initialized":
        if (this.ready) return;
        this.ready = true;
        clearTimeout(this.timer);
        this.el.classList.remove("is-loading");
        this.el.removeAttribute("aria-busy");
        var status = this.el.querySelector(".card-frame-status");
        if (status) status.remove();
        this.notify("ui/notifications/tool-result", { content: [], structuredContent: this.lastView });
        if (!this.streaming) { this.streaming = true; this.host.hub.add(this); }
        return;
      case "ui/notifications/size-changed":
        // Inline height is content-driven; fullscreen fills the host's height and scrolls inside.
        var h = Math.ceil(Number(p.height) || 0);
        if (h > 0 && this.mode === "inline") this.iframe.style.height = h + "px";
        return;
      case "tools/call":
        this.callTool(p.name, p.arguments || {}, true).then(function (result) { self.reply(msg.id, result); });
        return;
      case "ui/request-display-mode":
        var granted = this.mode;
        if (p.mode === "fullscreen" && this.mode === "inline" && this.host.options.onExpand) {
          this.host.options.onExpand(this);
          granted = "fullscreen";
        }
        this.reply(msg.id, { mode: granted });
        return;
      case "ui/open-link":
        var linkError = this.host.openLink(p.url);
        this.reply(msg.id, {}, linkError);
        return;
      case "ui/update-model-context":
      case "ui/message":
        if (msg.id != null) this.reply(msg.id, {});
        return;
      default:
        if (msg.id != null) this.reply(msg.id, null, { code: -32601, message: "method not supported by this host" });
    }
  };

  CardFrame.prototype.callTool = function (name, args, retry) {
    var self = this;
    if (!this.instance) return Promise.resolve(this.errorResult("This card isn't connected."));
    return api("/api/cards/" + encodeURIComponent(this.runId) + "/tools/call", {
      method: "POST", body: { correlation_id: this.instance.correlation_id, name: name, arguments: args }
    }).then(function (res) {
      if (res.status === 403 && retry) {
        // The correlation ID may have expired while the card was open; reissue once, then retry.
        return api("/api/cards/" + encodeURIComponent(self.runId) + "/instances", {
          method: "POST", body: { audience: "workbench", display_mode: self.mode }
        }).then(function (again) {
          if (!again.ok) return self.errorResult("You no longer have access to this claim.");
          self.instance.correlation_id = again.data.correlation_id;
          return self.callTool(name, args, false);
        });
      }
      if (res.status === 401) {
        if (self.host.options.onSessionEnded) self.host.options.onSessionEnded();
        return self.errorResult("Your session ended. Sign in again to keep working.");
      }
      if (!res.ok || !res.data) return self.errorResult("The workbench couldn't complete that. Try again.");
      var view = res.data.structuredContent && res.data.structuredContent.view;
      if (view) { self.lastView = view; if (self.host.options.onView) self.host.options.onView(self.runId, view); }
      return res.data;
    }).catch(function () { return self.errorResult("The workbench couldn't be reached. Check your connection and try again."); });
  };

  CardFrame.prototype.errorResult = function (text) {
    return { content: [{ type: "text", text: text }], structuredContent: {}, isError: true };
  };

  CardFrame.prototype.pushView = function (view) {
    if (!view) return;
    if (this.lastView && view.view_version < this.lastView.view_version) return;
    this.lastView = view;
    this.notify("x-claims/notifications/view-patched", { view_version: view.view_version, view: view });
  };

  CardFrame.prototype.markStale = function () {
    if (!this.lastView || !this.ready) return;
    var stale = JSON.parse(JSON.stringify(this.lastView));
    stale.status = { state: "stale", tone: "warning", recovery_action: "card.get_view",
                     message: "Live updates paused, last updated " + timeLabel(new Date(this.lastView.updated_at || Date.now())) };
    this.notify("x-claims/notifications/view-patched", { view_version: stale.view_version, view: stale });
  };
  CardFrame.prototype.resumeLive = function () {
    if (this.lastView) this.notify("x-claims/notifications/view-patched", { view_version: this.lastView.view_version, view: this.lastView });
  };

  CardFrame.prototype.fail = function (message, canReload) {
    var self = this;
    clearTimeout(this.timer);
    this.ready = false;
    if (this.streaming) { this.streaming = false; this.host.hub.remove(this); }
    this.host.unregister(this);
    this.iframe = null;
    this.el.className = "card-frame card-frame-" + this.mode + " is-error";
    this.el.removeAttribute("aria-busy");
    this.el.innerHTML = '<div class="cw-box tone-attention" role="alert">' +
      '<svg class="cw-icon" viewBox="0 0 20 20" aria-hidden="true" focusable="false"><path d="M10 2a8 8 0 1 1 0 16 8 8 0 0 1 0-16Zm0 4a.5.5 0 0 0-.5.5v4.5a.5.5 0 0 0 1 0V6.5A.5.5 0 0 0 10 6Zm0 6.75a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Z"/></svg>' +
      '<div><span class="cw-sr-only">Needs attention: </span><strong>' + esc(message) + "</strong>" +
      (canReload ? '<div class="cw-actions"><button type="button" class="cw-button" data-card-reload>Reload card</button></div>' : "") + "</div></div>";
    var btn = this.el.querySelector("[data-card-reload]");
    if (btn) btn.addEventListener("click", function () { self.open(); });
  };

  CardFrame.prototype.setTheme = function () {
    this.notify("ui/notifications/host-context-changed", this.context());
  };

  CardFrame.prototype.destroy = function () {
    this.destroyed = true;
    clearTimeout(this.timer);
    if (this.streaming) this.host.hub.remove(this);
    this.host.unregister(this);
    this.el.innerHTML = "";
  };

  // ---- host ---------------------------------------------------------------------------------------
  function CardHost(options) {
    var self = this;
    this.options = options || {};
    this.frames = [];
    this.hub = new StreamHub(this);
    window.addEventListener("message", function (event) {
      var msg = event.data;
      if (!msg || msg.jsonrpc !== "2.0") return;
      for (var i = 0; i < self.frames.length; i++) {
        var f = self.frames[i];
        if (f.iframe && event.source === f.iframe.contentWindow) { f.handle(msg); return; }
      }
    });
  }
  CardHost.prototype.theme = function () { return this.options.theme ? this.options.theme() : "light"; };
  CardHost.prototype.register = function (frame) { if (this.frames.indexOf(frame) < 0) this.frames.push(frame); };
  CardHost.prototype.unregister = function (frame) { this.frames = this.frames.filter(function (f) { return f !== frame; }); };
  CardHost.prototype.mount = function (el, opts) { return new CardFrame(this, el, opts); };
  CardHost.prototype.setTheme = function () { this.frames.forEach(function (f) { f.setTheme(); }); };
  // Returns a JSON-RPC error object, or null when the link was opened.
  CardHost.prototype.openLink = function (url) {
    var target;
    try { target = new URL(url, window.location.href); } catch (e) { target = null; }
    if (!target || (target.protocol !== "https:" && target.protocol !== "http:")) {
      return { code: -32602, message: "only http(s) links can be opened" };
    }
    if (target.origin === window.location.origin) window.location.assign(target.href);
    else window.open(target.href, "_blank", "noopener,noreferrer");
    return null;
  };
  CardHost.prototype.destroyAll = function () {
    this.frames.slice().forEach(function (f) { f.destroy(); });
    this.hub.close();
  };

  global.CardHost = CardHost;
})(window);
