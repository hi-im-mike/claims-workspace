/* Claims Workbench page: sign-in, queue (inline card previews), claim panel (fullscreen card), intake list
   and department scorecard. Plain HTML and JS in the same style as the demo and the card widgets: string
   templates with esc(), delegated data-action clicks, focus moved to the page heading on navigation.
   Every read goes to the authorized API with the session cookie; nothing is cached across users. */
(function () {
  "use strict";

  var PRODUCT_LINES = {
    workers_comp: "Workers' Compensation", property: "Property", builders_risk: "Builder's Risk",
    home_warranty: "Home Warranty", flood: "Flood", bail_bonds: "Bail Bonds", financial_services: "Financial Services"
  };
  var ROLE_LABELS = { adjuster: "Adjuster", supervisor: "Supervisor", department_head: "Department head",
                      compliance: "Compliance", platform: "Platform operations" };
  var NAV = [
    { route: "queue", label: "Queue", roles: ["adjuster", "supervisor", "compliance", "department_head"] },
    { route: "intake", label: "Intake", roles: ["adjuster", "supervisor", "compliance", "department_head", "platform"] },
    { route: "scorecard", label: "Scorecard", roles: ["supervisor", "department_head", "compliance", "platform"] }
  ];

  var state = { me: null, providers: null, route: { name: "", id: null }, filter: "all", queue: null,
                detail: null, intake: null, openIntake: {}, intakeBodies: {}, scorecard: null };
  var byId = function (id) { return document.getElementById(id); };
  var activityTimer = null;

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function words(v) { return String(v == null ? "" : v).replace(/_/g, " "); }
  function cap(v) { v = words(v); return v.charAt(0).toUpperCase() + v.slice(1); }
  function fmtDate(iso) {
    if (!iso) return "";
    var d = new Date(String(iso).slice(0, 10) + "T00:00:00");
    return isNaN(d) ? String(iso) : d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  }
  function fmtDateTime(iso) {
    var d = new Date(iso);
    return isNaN(d) ? "" : d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  }
  function pct(v) { return v == null ? "—" : Math.round(Number(v) * 1000) / 10 + "%"; }
  function icon(tone) {
    var paths = {
      warning: "M8.68 2.79a1.5 1.5 0 0 1 2.64 0l6.5 11.99A1.5 1.5 0 0 1 16.5 17h-13a1.5 1.5 0 0 1-1.32-2.22l6.5-12ZM10 7a.5.5 0 0 0-.5.5v4a.5.5 0 0 0 1 0v-4A.5.5 0 0 0 10 7Zm0 6.25a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Z",
      attention: "M10 2a8 8 0 1 1 0 16 8 8 0 0 1 0-16Zm0 4a.5.5 0 0 0-.5.5v4.5a.5.5 0 0 0 1 0V6.5A.5.5 0 0 0 10 6Zm0 6.75a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Z",
      good: "M10 2a8 8 0 1 1 0 16 8 8 0 0 1 0-16Zm3.36 5.65a.5.5 0 0 0-.71 0L9 11.3 7.35 9.65a.5.5 0 1 0-.7.7l2 2a.5.5 0 0 0 .7 0l4-4a.5.5 0 0 0 0-.7Z",
      info: "M10 2a8 8 0 1 1 0 16 8 8 0 0 1 0-16Zm0 1a7 7 0 1 0 0 14 7 7 0 0 0 0-14Zm0 5.5a.5.5 0 0 1 .5.5v4.5a.5.5 0 0 1-1 0V9a.5.5 0 0 1 .5-.5Zm0-2.25a.75.75 0 1 1 0 1.5.75.75 0 0 1 0-1.5Z"
    };
    return '<svg class="cw-icon" viewBox="0 0 20 20" aria-hidden="true" focusable="false"><path d="' + (paths[tone] || paths.info) + '"/></svg>';
  }
  function badge(tone, text) { return '<span class="cw-badge tone-' + tone + '">' + icon(tone === "default" ? "info" : tone) + esc(text) + "</span>"; }
  function box(tone, inner) {
    var label = { warning: "Warning", attention: "Needs attention", good: "Done", "default": "Note" }[tone] || "Note";
    return '<div class="cw-box tone-' + tone + '">' + icon(tone === "default" ? "info" : tone) + '<div><span class="cw-sr-only">' + label + ": </span>" + inner + "</div></div>";
  }

  function api(path, options) {
    options = options || {};
    return fetch(path, {
      method: options.method || "GET", credentials: "same-origin",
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

  // ---- theme --------------------------------------------------------------------------------------
  var darkQuery = window.matchMedia ? matchMedia("(prefers-color-scheme: dark)") : null;
  function themePref() { try { return localStorage.getItem("cw-theme") || "system"; } catch (e) { return "system"; } }
  function effectiveTheme() {
    var pref = themePref();
    return pref === "dark" || (pref === "system" && darkQuery && darkQuery.matches) ? "dark" : "light";
  }
  function applyTheme() {
    document.documentElement.setAttribute("data-theme", effectiveTheme());
    host.setTheme();
  }
  if (darkQuery && darkQuery.addEventListener) darkQuery.addEventListener("change", function () { if (themePref() === "system") applyTheme(); });

  var host = new window.CardHost({
    theme: effectiveTheme,
    onExpand: function (frame) { location.hash = "#/claims/" + encodeURIComponent(frame.claimId); },
    onView: function (runId, view) { onCardView(view); },
    onSessionEnded: function () { state.me = null; location.hash = "#/signin"; }
  });

  // ---- shell --------------------------------------------------------------------------------------
  function allowed(item) { return state.me && item.roles.indexOf(state.me.principal.role) >= 0; }
  function home() {
    if (!state.me) return "#/signin";
    var role = state.me.principal.role;
    return role === "department_head" ? "#/scorecard" : role === "platform" ? "#/intake" : "#/queue";
  }

  function renderShell() {
    var nav = byId("nav"), tools = byId("tools");
    if (!state.me) { nav.innerHTML = ""; }
    else {
      nav.innerHTML = NAV.filter(allowed).map(function (item) {
        var current = state.route.name === item.route || (item.route === "queue" && state.route.name === "claim");
        return '<a href="#/' + item.route + '"' + (current ? ' aria-current="page"' : "") + ">" + esc(item.label) + "</a>";
      }).join("");
    }
    var pref = themePref();
    var theme = '<label class="tool" for="theme-select">Theme <select id="theme-select">' +
      [["system", "System"], ["light", "Light"], ["dark", "Dark"]].map(function (o) {
        return '<option value="' + o[0] + '"' + (pref === o[0] ? " selected" : "") + ">" + o[1] + "</option>";
      }).join("") + "</select></label>";
    var user = "";
    if (state.me) {
      var p = state.me.principal;
      var dev = state.providers && state.providers.provider === "dev";
      user = dev ? '<label class="tool" for="persona-select">Signed in as <select id="persona-select">' +
        state.providers.personas.map(function (x) {
          return '<option value="' + esc(x.subject) + '"' + (x.subject === p.subject ? " selected" : "") + ">" +
            esc(x.name + " · " + (ROLE_LABELS[x.role] || x.role)) + "</option>";
        }).join("") + "</select></label>"
        : '<span class="tool">' + esc(p.name + " · " + (ROLE_LABELS[p.role] || p.role)) + "</span>";
      user += '<button type="button" class="nav-button" data-action="signout">Sign out</button>';
    }
    tools.innerHTML = theme + user;
  }

  function setPage(html, title) {
    host.destroyAll();
    byId("main").innerHTML = '<div class="page">' + html + "</div>";
    document.title = title + " · Claims Workbench";
    var h1 = byId("main").querySelector("h1");
    if (h1 && state.focusOnRender) { h1.setAttribute("tabindex", "-1"); h1.focus(); }
    state.focusOnRender = false;
    byId("route-status").textContent = title;
  }
  function loadingPage(title) {
    setPage('<div class="page-head"><h1>' + esc(title) + '</h1></div><div class="panel" aria-busy="true"><div class="cw-skeleton"></div><div class="cw-skeleton"></div></div>', title);
  }
  function errorPage(title, res) {
    var msg = res && res.status === 403 ? "Your role doesn't include this page."
      : res && res.status === 401 ? "Your session ended. Sign in again."
      : "The workbench couldn't load this page. Check that the API is running, then reload.";
    setPage('<div class="page-head"><h1>' + esc(title) + "</h1></div>" + box("attention", "<strong>" + esc(msg) + "</strong>"), title);
  }
  function mountCards() {
    var nodes = byId("main").querySelectorAll("[data-card-run]");
    Array.prototype.forEach.call(nodes, function (el) {
      host.mount(el, { runId: el.getAttribute("data-card-run"), claimId: el.getAttribute("data-claim"),
                       mode: el.getAttribute("data-mode"), label: el.getAttribute("data-label") });
    });
  }

  // ---- sign in --------------------------------------------------------------------------------------
  function renderSignin() {
    var prov = state.providers || {};
    var body;
    if (prov.provider === "dev") {
      body = '<p class="muted">Development sign-in. Pick a persona; each one sees only what its role and assignments allow.</p>' +
        '<ul class="personas">' + (prov.personas || []).map(function (p) {
          return '<li><button type="button" class="cw-button persona" data-action="login" data-subject="' + esc(p.subject) + '">' +
            esc(p.name) + " · " + esc(ROLE_LABELS[p.role] || p.role) + '<span class="cw-caption">' + esc(p.description || "") + "</span></button></li>";
        }).join("") + "</ul>";
    } else if (prov.provider === "entra") {
      body = '<p class="muted">Sign in with your work account.</p><p><a class="cw-button primary" href="/api/auth/entra/login">Sign in with Microsoft</a></p>';
    } else {
      body = box("attention", "<strong>The sign-in service isn't reachable. Check that the API is running, then reload.</strong>");
    }
    setPage('<section class="signin panel" aria-labelledby="signin-title"><h1 id="signin-title">Sign in to Claims Workbench</h1>' + body + "</section>", "Sign in");
  }

  // ---- queue ----------------------------------------------------------------------------------------
  function needsAction(c) { return c.run && c.run.status === "waiting_human"; }
  function dueBadge(c) {
    var ob = c.obligation || {};
    if (ob.first_payment_due) return badge(ob.provisional ? "warning" : "default", "Due " + fmtDate(ob.first_payment_due) + (ob.provisional ? " (provisional)" : ""));
    if ((ob.blockers || []).length) return badge("warning", "Open items");
    return "";
  }
  function stateBadge(c) {
    if (!c.run) return badge("default", "No review yet");
    var s = c.run.status;
    if (s === "waiting_human") return badge("warning", c.run.current_step === "fact_review" ? "Facts to confirm" : "Ready to approve");
    if (s === "completed") return badge("good", "Written to claim");
    if (s === "failed") return badge("attention", "Review stopped");
    if (c.run.current_step === "write_back" || c.run.current_step === "reconcile") return badge("good", "Approved");
    return badge("default", "In progress");
  }

  function renderQueue() {
    var p = state.me.principal;
    var all = state.queue || [];
    var list = state.filter === "action" ? all.filter(needsAction) : all;
    var title = p.role === "adjuster" ? "My queue" : p.role === "supervisor" ? "Team queue" : "Claims";
    var sub = esc(p.name) + " · " + esc(ROLE_LABELS[p.role] || p.role) + (p.team ? ", Team " + esc(p.team) : "") +
      " · " + all.length + " claim" + (all.length === 1 ? "" : "s");
    var filters = '<div class="filters" role="group" aria-label="Filter claims">' +
      '<button type="button" class="cw-button" data-action="filter" data-filter="all" aria-pressed="' + (state.filter === "all") + '">All (' + all.length + ")</button>" +
      '<button type="button" class="cw-button" data-action="filter" data-filter="action" aria-pressed="' + (state.filter === "action") + '">Needs action (' +
      all.filter(needsAction).length + ")</button></div>";
    var items = list.map(function (c) {
      var card = c.run
        ? '<div data-card-run="' + esc(c.run.run_id) + '" data-claim="' + esc(c.claim_id) + '" data-mode="inline" data-label="Review card for ' + esc(c.claimant) + '"></div>'
        : '<p class="muted">No review has started for this claim yet.</p>';
      return '<li class="tile" data-claim-tile="' + esc(c.claim_id) + '"><div class="tile-head"><div><h2><a href="#/claims/' + encodeURIComponent(c.claim_id) + '">' +
        esc(c.claimant) + '</a></h2><p class="meta">' + esc(c.claim_id) + " · " + esc(PRODUCT_LINES[c.product_line] || cap(c.product_line)) + " · " + esc(cap(c.status)) +
        "</p></div>" + (c.run ? "" : '<div class="row">' + stateBadge(c) + dueBadge(c) + "</div>") + "</div>" + card + "</li>";
    }).join("");
    var empty = !all.length ? box("default", "No claims are visible to you right now. Claims appear here when they're assigned to you or your team, or when you have an active access grant.")
      : !list.length ? box("default", "Nothing needs action. Choose All to see every claim.") : "";
    setPage('<div class="page-head"><h1>' + esc(title) + '</h1><p class="muted">' + sub + "</p></div>" + filters + empty +
      (items ? '<ul class="queue-grid" aria-label="Claims">' + items + "</ul>" : ""), title);
    mountCards();
  }

  function onCardView(view) {
    if (!view || !view.claim) return;
    if (state.route.name === "claim" && state.route.id === view.claim.claim_id) {
      clearTimeout(activityTimer);
      activityTimer = setTimeout(refreshActivity, 400);
    }
  }

  // ---- claim panel ------------------------------------------------------------------------------------
  function activityHtml(d) {
    var docs = (d.documents || []).map(function (x) {
      return "<li><span>" + esc(cap(x.doc_type)) + ' <span class="mono">' + esc(x.document_id) + "</span></span>" +
        badge(x.status === "indexed" ? "good" : x.status === "failed" ? "attention" : "default", cap(x.status)) + "</li>";
    }).join("") || '<li class="muted">No documents yet</li>';
    var steps = (d.steps || []).slice(-6).map(function (s) {
      return "<li><span>" + esc(cap(s.step_id)) + (s.model_tier ? ' <span class="cw-caption">' + esc(s.model_tier) + " tier</span>" : "") + "</span>" +
        '<span class="cw-caption">' + esc(cap(s.status)) + (s.cache_hit ? ", cached" : "") + (s.reused_from ? ", reused" : "") + "</span></li>";
    }).join("") || '<li class="muted">No steps yet</li>';
    var wb = d.writeback;
    var write = wb ? "<li><span>" + esc(cap(wb.status)) + "</span>" + (wb.legacy_receipt ? '<span class="mono">' + esc(wb.legacy_receipt) + "</span>" : "") + "</li>" +
      '<li><span class="cw-caption">Operation</span><span class="mono">' + esc(wb.operation_id) + "</span></li>"
      : '<li class="muted">Nothing written yet</li>';
    var run = d.run ? '<p class="cw-caption">Run ' + esc(cap(d.run.status)) + (d.run.current_step ? ", " + esc(words(d.run.current_step)) : "") +
      (d.run.rule_pack_version ? " · rules " + esc(d.run.rule_pack_version) : "") + "</p>" : "";
    return '<h2 id="activity-title">Claim activity</h2>' + run +
      '<section aria-label="Documents"><h3>Documents</h3><ul>' + docs + "</ul></section>" +
      '<section aria-label="Review steps"><h3>Review steps</h3><ul>' + steps + "</ul></section>" +
      '<section aria-label="Write-back"><h3>Write-back</h3><ul>' + write + "</ul></section>";
  }

  function renderClaim() {
    var d = state.detail, c = d.claim;
    var j = c.jurisdiction || {};
    var head = '<nav class="crumbs" aria-label="Breadcrumb"><ol><li><a href="#/queue">Queue</a></li><li aria-current="page">' + esc(c.claim_id) + "</li></ol></nav>" +
      '<header class="claim-head"><div><h1>' + esc(c.claimant) + "</h1><dl>" +
      "<div><dt>Claim</dt><dd>" + esc(c.claim_id) + "</dd></div>" +
      "<div><dt>Line</dt><dd>" + esc(PRODUCT_LINES[c.product_line] || cap(c.product_line)) + "</dd></div>" +
      (j.state ? "<div><dt>Jurisdiction</dt><dd>" + esc([j.city, j.county, j.state].filter(Boolean).join(", ")) + "</dd></div>" : "") +
      "<div><dt>Adjuster</dt><dd>" + esc(c.adjuster) + "</dd></div>" +
      "<div><dt>Claim version</dt><dd>" + esc(c.claim_version) + "</dd></div>" +
      "</dl></div>" + badge("default", cap(c.status)) + "</header>";
    var card = d.run
      ? '<div data-card-run="' + esc(d.run.run_id) + '" data-claim="' + esc(c.claim_id) + '" data-mode="fullscreen" data-label="Review card"></div>'
      : box("default", "No review has started for this claim yet. It starts when the claim gets a document or an update.");
    setPage(head + '<div class="claim-layout"><section aria-label="Review">' + card + '</section><aside class="panel activity" id="activity" aria-labelledby="activity-title">' +
      activityHtml(d) + "</aside></div>", c.claimant + " · " + c.claim_id);
    mountCards();
  }

  function refreshActivity() {
    if (state.route.name !== "claim") return;
    var id = state.route.id;
    api("/api/claims/" + encodeURIComponent(id)).then(function (res) {
      if (!res.ok || state.route.name !== "claim" || state.route.id !== id) return;
      state.detail = res.data;
      var aside = byId("activity");
      if (aside) aside.innerHTML = activityHtml(res.data);
    });
  }

  // ---- intake ----------------------------------------------------------------------------------------
  function renderIntake() {
    var rows = state.intake || [];
    var body = rows.map(function (r) {
      var open = !!state.openIntake[r.intake_id];
      var routed = r.matched_claim_id ? '<a href="#/claims/' + encodeURIComponent(r.matched_claim_id) + '">' + esc(r.matched_claim_id) + "</a>"
        : esc(r.product_line ? (PRODUCT_LINES[r.product_line] || cap(r.product_line)) : "Triage");
      var tone = r.status === "matched" ? "good" : r.status === "triage" ? "warning" : "default";
      var detail = open ? '<tr class="detail-row" id="intake-detail-' + esc(r.intake_id) + '"><td colspan="6">' +
        (state.intakeBodies[r.intake_id] == null ? '<div class="cw-skeleton" aria-hidden="true"></div><span class="cw-sr-only">Loading message</span>'
          : '<pre class="body-text">' + esc(state.intakeBodies[r.intake_id] || "No message text.") + "</pre>" +
            ((r.attachments || []).length ? '<p class="cw-caption">Attachments: ' + r.attachments.map(function (a) { return esc(a.filename); }).join(", ") + "</p>" : "")) +
        "</td></tr>" : "";
      return '<tr><td data-label="Received">' + esc(fmtDateTime(r.received_at)) + '</td><td data-label="Source">' + esc(cap(r.source)) +
        '</td><td data-label="From">' + esc(r.sender || "") + '</td><td data-label="Subject"><button type="button" class="cw-button link" data-action="intake-toggle" data-id="' +
        esc(r.intake_id) + '" aria-expanded="' + open + '" aria-controls="intake-detail-' + esc(r.intake_id) + '">' + esc(r.subject || "(no subject)") +
        '</button></td><td data-label="Status">' + badge(tone, cap(r.status)) + '</td><td data-label="Routed to">' + routed + "</td></tr>" + detail;
    }).join("");
    var table = rows.length ? '<div class="table-wrap"><table class="stack"><caption class="cw-sr-only">Intake items, newest first</caption><thead><tr>' +
      '<th scope="col">Received</th><th scope="col">Source</th><th scope="col">From</th><th scope="col">Subject</th><th scope="col">Status</th><th scope="col">Routed to</th>' +
      "</tr></thead><tbody>" + body + "</tbody></table></div>"
      : box("default", "No intake items are visible to you. Items matched to your claims appear here, and supervisors also see triage.");
    setPage('<div class="page-head"><h1>Intake</h1><p class="muted">Email and messages received for claims you can see, newest first.</p></div>' + table, "Intake");
  }

  // ---- scorecard -------------------------------------------------------------------------------------
  function renderScorecard(res) {
    if (res && res.status === 404) {
      setPage('<div class="page-head"><h1>Department scorecard</h1></div>' +
        box("default", "No warehouse load yet. The nightly load runs at 2 AM Eastern; run <code>make etl</code> to load now."), "Department scorecard");
      return;
    }
    var s = state.scorecard, snap = s.snapshot || {};
    var tiles = [["First payments due", snap.due], ["Paid on time", snap.on_time], ["On-time rate", pct(snap.on_time_rate)], ["Open claims", snap.claims_open]]
      .map(function (t) { return '<div class="panel kpi"><span class="cw-caption">' + esc(t[0]) + "</span><strong>" + esc(t[1] == null ? "—" : t[1]) + "</strong></div>"; }).join("");
    var teams = Object.keys(s.by_team || {}).sort();
    var table = teams.length ? '<div class="table-wrap"><table class="stack"><caption class="cw-sr-only">On-time first payments by team</caption><thead><tr><th scope="col">Team</th>' +
      '<th scope="col">Due</th><th scope="col">On time</th><th scope="col">On-time rate</th><th scope="col">Open claims</th></tr></thead><tbody>' +
      teams.map(function (t) {
        var k = s.by_team[t];
        return '<tr><th scope="row" data-label="Team">' + esc(t) + '</th><td data-label="Due">' + esc(k.first_payments_due == null ? "—" : k.first_payments_due) +
          '</td><td data-label="On time">' + esc(k.first_payments_on_time == null ? "—" : k.first_payments_on_time) + '</td><td data-label="On-time rate">' +
          esc(pct(k.first_payment_on_time_rate)) + '</td><td data-label="Open claims">' + esc(k.claims_open == null ? "—" : k.claims_open) + "</td></tr>";
      }).join("") + "</tbody></table></div>" : "";
    setPage('<div class="page-head"><h1>Department scorecard</h1><p class="muted">Aggregates only, scope: ' + esc(s.scope.team === "all" ? "all teams" : "Team " + s.scope.team) +
      ".</p></div>" + box("default", esc(cap(s.freshness)) + ".") + '<div class="kpis">' + tiles + "</div>" + table, "Department scorecard");
  }

  // ---- routing ---------------------------------------------------------------------------------------
  function parseRoute() {
    var parts = (location.hash || "").replace(/^#\/?/, "").split("/");
    if (parts[0] === "claims" && parts[1]) return { name: "claim", id: decodeURIComponent(parts[1]) };
    return { name: parts[0] || "", id: null };
  }

  function route() {
    var r = parseRoute();
    state.route = r;
    state.focusOnRender = true;
    if (!state.me) {
      if (r.name !== "signin") { location.replace("#/signin"); return; }
      renderShell();
      renderSignin();
      return;
    }
    if (!r.name || r.name === "signin") { location.replace(home()); return; }
    renderShell();
    if (r.name === "queue") {
      loadingPage("Queue");
      api("/api/claims").then(function (res) {
        if (parseRoute().name !== "queue") return;
        if (!res.ok) return errorPage("Queue", res);
        state.queue = res.data;
        renderQueue();
      }).catch(function () { errorPage("Queue"); });
    } else if (r.name === "claim") {
      loadingPage("Claim");
      api("/api/claims/" + encodeURIComponent(r.id)).then(function (res) {
        if (parseRoute().id !== r.id) return;
        if (!res.ok) return errorPage("Claim", res);
        state.detail = res.data;
        renderClaim();
      }).catch(function () { errorPage("Claim"); });
    } else if (r.name === "intake") {
      loadingPage("Intake");
      api("/api/intake?limit=100").then(function (res) {
        if (parseRoute().name !== "intake") return;
        if (!res.ok) return errorPage("Intake", res);
        state.intake = res.data;
        renderIntake();
      }).catch(function () { errorPage("Intake"); });
    } else if (r.name === "scorecard") {
      loadingPage("Department scorecard");
      api("/api/analytics/scorecard").then(function (res) {
        if (parseRoute().name !== "scorecard") return;
        if (res.status === 404) return renderScorecard(res);
        if (!res.ok) return errorPage("Department scorecard", res);
        state.scorecard = res.data;
        renderScorecard();
      }).catch(function () { errorPage("Department scorecard"); });
    } else {
      setPage('<div class="page-head"><h1>Page not found</h1></div><p><a href="' + home() + '">Go to your start page</a></p>', "Page not found");
    }
  }

  function loadSession() {
    return Promise.all([api("/api/auth/providers"), api("/api/auth/me")]).then(function (res) {
      state.providers = res[0].ok ? res[0].data : null;
      state.me = res[1].ok ? res[1].data : null;
    }).catch(function () { state.providers = null; state.me = null; });
  }

  function signIn(subject) {
    return api("/api/auth/dev/login", { method: "POST", body: { subject: subject } }).then(function (res) {
      if (!res.ok) { byId("route-status").textContent = "Sign-in failed"; return; }
      return loadSession().then(function () {
        if (parseRoute().name === "signin" || !parseRoute().name) location.hash = home(); else route();
      });
    });
  }

  // ---- events ----------------------------------------------------------------------------------------
  document.addEventListener("click", function (event) {
    var el = event.target.closest("[data-action]");
    if (!el) return;
    var action = el.getAttribute("data-action");
    if (action === "login") signIn(el.getAttribute("data-subject"));
    else if (action === "signout") {
      api("/api/auth/logout", { method: "POST" }).then(function () { state.me = null; host.destroyAll(); location.hash = "#/signin"; route(); });
    } else if (action === "filter") {
      state.filter = el.getAttribute("data-filter");
      renderQueue();
      var again = byId("main").querySelector('[data-action="filter"][data-filter="' + state.filter + '"]');
      if (again) again.focus();
    } else if (action === "intake-toggle") {
      var id = el.getAttribute("data-id");
      state.openIntake[id] = !state.openIntake[id];
      if (state.openIntake[id] && state.intakeBodies[id] == null) {
        api("/api/intake/" + encodeURIComponent(id)).then(function (res) {
          state.intakeBodies[id] = res.ok ? (res.data.body || "") : "This message couldn't be loaded.";
          if (state.route.name === "intake") { renderIntake(); focusIntake(id); }
        });
      }
      renderIntake();
      focusIntake(id);
    }
  });
  function focusIntake(id) {
    var btn = byId("main").querySelector('[data-action="intake-toggle"][data-id="' + id + '"]');
    if (btn) btn.focus();
  }
  document.addEventListener("change", function (event) {
    if (event.target.id === "theme-select") {
      try { localStorage.setItem("cw-theme", event.target.value); } catch (e) {}
      applyTheme();
    } else if (event.target.id === "persona-select") {
      host.destroyAll();
      signIn(event.target.value).then(function () { var s = byId("persona-select"); if (s) s.focus(); });
    }
  });
  window.addEventListener("hashchange", route);

  loadSession().then(function () {
    applyTheme();
    route();
  });
})();
