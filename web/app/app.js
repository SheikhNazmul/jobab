/* Jobab dashboard — a small single-page app over the JSON API.
 * No build step: plain modules-free JavaScript, served as one file. */
"use strict";

// ---- tiny helpers ----------------------------------------------------------
function h(tag, attrs) {
  var el = document.createElement(tag);
  attrs = attrs || {};
  for (var k in attrs) {
    if (k === "class") el.className = attrs[k];
    else if (k === "html") el.innerHTML = attrs[k];
    else if (k === "text") el.textContent = attrs[k];
    else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2).toLowerCase(), attrs[k]);
    else if (attrs[k] != null && attrs[k] !== false) el.setAttribute(k, attrs[k]);
  }
  for (var i = 2; i < arguments.length; i++) {
    var c = arguments[i];
    if (c == null || c === false) continue;
    if (Array.isArray(c)) c.forEach(function (x) { if (x != null) el.appendChild(txt(x)); });
    else el.appendChild(txt(c));
  }
  return el;
}
function txt(c) { return typeof c === "string" || typeof c === "number"
  ? document.createTextNode(String(c)) : c; }
function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
function money(n) { return "৳" + Number(n || 0).toLocaleString("en-IN"); }
function when(s) { var d = new Date(s); return d.toLocaleString("en-GB",
  { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }); }

function api(method, path, body) {
  var opts = { method: method, headers: { "X-CSRF": "1" }, credentials: "same-origin" };
  if (body !== undefined) { opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body); }
  return fetch("/api" + path, opts).then(function (r) {
    if (r.status === 204) return {};
    return r.json().then(function (j) {
      if (!r.ok) throw (j && j.error) || { code: "error", message: "Request failed" };
      return j;
    });
  });
}
function toast(msg, bad) {
  var t = h("div", { class: "toast" + (bad ? " bad" : ""), text: msg });
  document.body.appendChild(t);
  setTimeout(function () { t.remove(); }, 2600);
}
function fail(e) { toast((e && e.message) || "Something went wrong", true); }
var ICONS = {
  overview: '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
  inbox: '<path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5c-1.5 0-3-.4-4.2-1.1L3 20l1.1-5.3A8.5 8.5 0 1 1 21 11.5z"/>',
  orders: '<path d="M6 7h15l-1.5 9h-12z"/><path d="M6 7L5 3H2"/><circle cx="9" cy="20" r="1.6"/><circle cx="18" cy="20" r="1.6"/>',
  products: '<path d="M21 8l-9-5-9 5v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>',
  leads: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.2 3.4-5 6.5-5s5.7 1.8 6.5 5"/><path d="M16 5.5a3.5 3.5 0 0 1 0 6.4M18.5 15.4c1.6.7 2.7 2.2 3 4.6"/>',
  complaints: '<path d="M12 3L2 20h20z"/><path d="M12 10v4M12 17.5v.5"/>',
  channels: '<path d="M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
  settings: '<circle cx="12" cy="12" r="3.2"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M18.7 5.3l-2.1 2.1M7.4 16.6l-2.1 2.1"/>',
  team: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.2 3.4-5 6.5-5s5.7 1.8 6.5 5"/><path d="M16 5.5a3.5 3.5 0 0 1 0 6.4M18.5 15.4c1.6.7 2.7 2.2 3 4.6"/>',
  admin: '<path d="M12 3l7 3v5c0 4.5-3 8.4-7 10-4-1.6-7-5.5-7-10V6z"/><path d="M9 12l2 2 4-4"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  chev: '<path d="M5 8l7 7 7-7"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="M16 17l5-5-5-5M21 12H9"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c.9-3.8 4.1-6 8-6s7.1 2.2 8 6"/>',
  shop: '<path d="M4 7l1.2-3h13.6L20 7M4 7v13h16V7M4 7h16M9 20v-6h6v6"/>',
  money: '<rect x="2.5" y="6" width="19" height="12" rx="2"/><circle cx="12" cy="12" r="3"/>',
  msg: '<path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5c-1.5 0-3-.4-4.2-1.1L3 20l1.1-5.3A8.5 8.5 0 1 1 21 11.5z"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/>',
  bolt: '<path d="M13 2L4 14h6l-1 8 9-12h-6z"/>'
};
function svgEl(name, cls) {
  var wrap = h("span", { html: '<svg class="' + (cls || "") + '" viewBox="0 0 24 24" ' +
    'aria-hidden="true">' + (ICONS[name] || "") + "</svg>" });
  return wrap.firstChild;
}
/* Nice dropdown: button + animated menu, closes on outside click / Escape. */
function dropdown(btnChildren, menuChildren, opts) {
  opts = opts || {};
  var wrap = h("div", { class: "dd" });
  var btn = h("button", { class: "dd-btn", type: "button", "aria-haspopup": "true" },
    btnChildren, svgEl("chev", "chev"));
  var menu = h("div", { class: "dd-menu" + (opts.left ? " left" : "") }, menuChildren);
  btn.addEventListener("click", function (e) {
    e.stopPropagation();
    var wasOpen = wrap.classList.contains("open");
    closeDropdowns();
    if (!wasOpen) wrap.classList.add("open");
  });
  menu.addEventListener("click", function () { wrap.classList.remove("open"); });
  wrap.appendChild(btn); wrap.appendChild(menu);
  return wrap;
}
function closeDropdowns() {
  document.querySelectorAll(".dd.open").forEach(function (d) { d.classList.remove("open"); });
}
document.addEventListener("click", closeDropdowns);
document.addEventListener("keydown", function (e) {
  if (e.key === "Escape") { closeDropdowns(); toggleNav(false); }
});
function toggleNav(force) {
  var shell = document.querySelector(".shell");
  if (!shell) return;
  if (window.innerWidth <= 860) {
    shell.classList.toggle("nav-open", force != null ? force : undefined);
  } else if (force == null) {
    var collapsed = shell.classList.toggle("collapsed");
    try { localStorage.setItem("jobab-nav", collapsed ? "collapsed" : "open"); } catch (e) {}
  }
}

var app = document.getElementById("app");
var state = { me: null, view: "overview", stream: null, counts: {} };

// ---- boot ------------------------------------------------------------------
var bootParams = new URLSearchParams(location.search);
if (bootParams.get("reset_token")) renderReset(bootParams.get("reset_token"));
else if (bootParams.get("two_factor")) renderTwoFactor();
else api("GET", "/auth/me").then(enterApp)
  .catch(function () { renderLogin(); });

// ---- owner approval --------------------------------------------------------
function renderApproval(me) {
  var rejected = me.approval_status === "rejected";
  var card = h("div", { class: "auth-card" },
    h("div", { class: "brandmark" }, h("img", { class: "logo", src: "/assets/logo.svg", alt: "Jobab" }), "Jobab"),
    h("h1", {}, rejected ? "Account not approved" : "Waiting for approval"),
    h("p", { class: "sub" }, rejected
      ? "Your account was not approved by the Jobab owner. Please contact the Jobab team."
      : "Your shop is created. The Jobab owner needs to approve your account "
        + "before the dashboard and AI turn on. We will let you in as soon as it is approved."),
    h("p", { class: "sub" }, me.user.email),
    rejected ? null : h("button", { class: "btn block", onclick: function () {
      api("GET", "/auth/me").then(function (m) {
        if (m.approval_status === "approved") { state.me = m; renderShell(); }
        else renderApproval(m);
      }).catch(function () { renderLogin(); });
    } }, "Check again"),
    h("button", { class: "btn ghost block", style: "margin-top:10px", onclick: function () {
      api("POST", "/auth/logout").then(function () { renderLogin(); })
        .catch(function () { renderLogin(); });
    } }, "Sign out"));
  clear(app).appendChild(h("div", { class: "auth" }, card));
}
function enterApp(me) {
  state.me = me;
  if (me.approval_status && me.approval_status !== "approved") renderApproval(me);
  else renderShell();
}

// ---- login -----------------------------------------------------------------
function renderLogin(signup) {
  var errEl = h("p", { class: "err" });
  function submit(e) {
    e.preventDefault();
    var f = e.target;
    var payload = signup
      ? { name: f.name.value, shop_name: f.shop.value, email: f.email.value, password: f.pw.value }
      : { email: f.email.value, password: f.pw.value };
    errEl.textContent = "";
    api("POST", signup ? "/auth/signup" : "/auth/login", payload)
      .then(function (r) {
        if (r && r.two_factor_required) { renderTwoFactor(); return null; }
        return api("GET", "/auth/me");
      })
      .then(function (me) { if (me) enterApp(me); })
      .catch(function (err) { errEl.textContent = err.message || "Could not sign in."; });
  }
  var form = h("form", { onsubmit: submit },
    h("div", { class: "brandmark" }, h("img", { class: "logo", src: "/assets/logo.svg", alt: "Jobab" }), "Jobab"),
    h("h1", {}, signup ? "Create your shop" : "Welcome back"),
    h("p", { class: "sub" }, signup ? "Start your free trial." : "Sign in to your dashboard."),
    signup && field("Your name", h("input", { name: "name", required: true })),
    signup && field("Shop name", h("input", { name: "shop", required: true })),
    field("Email", h("input", { name: "email", type: "email", required: true })),
    field("Password", h("input", { name: "pw", type: "password", required: true,
      minlength: signup ? 10 : 1 })),
    h("button", { class: "btn block", type: "submit" }, signup ? "Create shop" : "Sign in"),
    errEl,
    h("div", { id: "google-slot" }),
    !signup && h("p", { style: "text-align:center;margin:10px 0 0" },
      h("button", { class: "link", type: "button",
        onclick: renderForgot }, "Forgot password?")),
    h("p", { style: "text-align:center;margin:14px 0 0" },
      h("button", { class: "link", type: "button",
        onclick: function () { renderLogin(!signup); } },
        signup ? "Already have an account? Sign in" : "New here? Create a shop")));
  clear(app).appendChild(h("div", { class: "auth" }, h("div", { class: "auth-card" }, form)));
  // "Continue with Google" only when the server has it configured.
  api("GET", "/auth/google/config").then(function (r) {
    var slot = document.getElementById("google-slot");
    if (r.enabled && slot) slot.appendChild(
      h("a", { class: "btn ghost block", style: "margin-top:10px;text-align:center;display:block",
        href: "/api/auth/google/start" }, "Continue with Google"));
  }).catch(function () {});
  var gerr = new URLSearchParams(location.search).get("google_error");
  if (gerr === "rejected") errEl.textContent =
    "Your account was not approved. Contact the Jobab team.";
  else if (gerr) errEl.textContent = "Google sign-in did not work. Try again or use email.";
}
function renderForgot() {
  var errEl = h("p", { class: "err" });
  var form = h("form", { onsubmit: function (e) {
      e.preventDefault(); errEl.textContent = "";
      api("POST", "/auth/forgot-password", { email: e.target.email.value })
        .then(function (r) { errEl.style.color = "#34d399"; errEl.textContent = r.message; })
        .catch(function (err) { errEl.textContent = err.message || "Could not send the link."; });
    } },
    h("div", { class: "brandmark" }, h("img", { class: "logo", src: "/assets/logo.svg", alt: "Jobab" }), "Jobab"),
    h("h1", {}, "Forgot password"),
    h("p", { class: "sub" }, "We will email you a reset link (valid 1 hour)."),
    field("Email", h("input", { name: "email", type: "email", required: true })),
    h("button", { class: "btn block", type: "submit" }, "Send reset link"),
    errEl,
    h("p", { style: "text-align:center;margin:14px 0 0" },
      h("button", { class: "link", type: "button",
        onclick: function () { renderLogin(false); } }, "Back to sign in")));
  clear(app).appendChild(h("div", { class: "auth" }, h("div", { class: "auth-card" }, form)));
}
function renderReset(token) {
  var errEl = h("p", { class: "err" });
  var form = h("form", { onsubmit: function (e) {
      e.preventDefault(); errEl.textContent = "";
      if (e.target.pw.value !== e.target.pw2.value) {
        errEl.textContent = "Passwords do not match."; return;
      }
      api("POST", "/auth/reset-password",
          { token: token, new_password: e.target.pw.value })
        .then(function () {
          history.replaceState(null, "", "/app");
          toast("Password changed. Sign in with the new password.");
          renderLogin(false);
        })
        .catch(function (err) { errEl.textContent = err.message || "Reset failed."; });
    } },
    h("div", { class: "brandmark" }, h("img", { class: "logo", src: "/assets/logo.svg", alt: "Jobab" }), "Jobab"),
    h("h1", {}, "Choose a new password"),
    h("p", { class: "sub" }, "At least 10 characters."),
    field("New password", h("input", { name: "pw", type: "password", required: true, minlength: 10 })),
    field("Repeat new password", h("input", { name: "pw2", type: "password", required: true, minlength: 10 })),
    h("button", { class: "btn block", type: "submit" }, "Set new password"),
    errEl);
  clear(app).appendChild(h("div", { class: "auth" }, h("div", { class: "auth-card" }, form)));
}
function changePasswordCard() {
  var cur = h("input", { type: "password", required: true, autocomplete: "current-password" });
  var nxt = h("input", { type: "password", required: true, minlength: 10, autocomplete: "new-password" });
  var form = h("form", { onsubmit: function (e) {
      e.preventDefault();
      api("POST", "/auth/password",
          { current_password: cur.value, new_password: nxt.value })
        .then(function () { cur.value = ""; nxt.value = "";
          toast("Password changed. Other browsers were signed out."); })
        .catch(fail);
    } },
    field("Current password", cur),
    field("New password (at least 10 characters)", nxt),
    h("button", { class: "btn ghost", type: "submit" }, "Change password"));
  return h("div", { class: "card" }, h("h3", {}, "Password"),
    h("div", { class: "body" }, form));
}
function renderTwoFactor() {
  var errEl = h("p", { class: "err" });
  var form = h("form", { onsubmit: function (e) {
      e.preventDefault(); errEl.textContent = "";
      api("POST", "/auth/2fa/verify", { code: e.target.code.value })
        .then(function () { return api("GET", "/auth/me"); })
        .then(function (me) { history.replaceState(null, "", "/app"); enterApp(me); })
        .catch(function (err) { errEl.textContent = err.message || "That code is incorrect."; });
    } },
    h("div", { class: "brandmark" }, h("img", { class: "logo", src: "/assets/logo.svg", alt: "Jobab" }), "Jobab"),
    h("h1", {}, "Two-factor code"),
    h("p", { class: "sub" }, "Enter the 6-digit code from your authenticator app, or a recovery code."),
    field("Code", h("input", { name: "code", required: true, autocomplete: "one-time-code",
      inputmode: "numeric", autofocus: true })),
    h("button", { class: "btn block", type: "submit" }, "Verify"),
    errEl,
    h("p", { style: "text-align:center;margin:14px 0 0" },
      h("button", { class: "link", type: "button",
        onclick: function () { renderLogin(false); } }, "Back to sign in")));
  clear(app).appendChild(h("div", { class: "auth" }, h("div", { class: "auth-card" }, form)));
}
function twoFactorCard() {
  var body = h("div", { class: "body" });
  var card = h("div", { class: "card" }, h("h3", {}, "Two-factor authentication"), body);
  function show() {
    clear(body);
    if (state.me.two_factor_enabled) {
      var pw = h("input", { type: "password", required: true, autocomplete: "current-password" });
      var code = h("input", { required: true, autocomplete: "one-time-code" });
      body.appendChild(h("form", { onsubmit: function (e) {
          e.preventDefault();
          api("POST", "/auth/2fa/disable",
              { current_password: pw.value, code: code.value })
            .then(function () { state.me.two_factor_enabled = false;
              toast("Two-factor turned off."); show(); }).catch(fail);
        } },
        h("p", { class: "sub" }, "Two-factor is ON. Sign-in needs your authenticator code."),
        field("Current password", pw), field("Code or recovery code", code),
        h("button", { class: "btn ghost", type: "submit" }, "Turn off two-factor")));
    } else {
      var pw2 = h("input", { type: "password", required: true, autocomplete: "current-password" });
      body.appendChild(h("form", { onsubmit: function (e) {
          e.preventDefault();
          api("POST", "/auth/2fa/setup", { current_password: pw2.value })
            .then(showConfirm).catch(fail);
        } },
        h("p", { class: "sub" },
          "Protect this account with an authenticator app (Google Authenticator, Authy)."),
        field("Current password", pw2),
        h("button", { class: "btn ghost", type: "submit" }, "Set up two-factor")));
    }
  }
  function showConfirm(r) {
    clear(body);
    var code = h("input", { required: true, autocomplete: "one-time-code", inputmode: "numeric" });
    body.appendChild(h("div", {},
      h("p", { class: "sub" },
        "In your authenticator app choose \u201cEnter a setup key\u201d and type this secret, " +
        "or open the setup link on the phone with the app:"),
      h("p", {}, h("code", { text: r.secret })),
      h("p", {}, h("a", { href: r.otpauth_url }, "Open in authenticator app"))));
    body.appendChild(h("form", { onsubmit: function (e) {
        e.preventDefault();
        api("POST", "/auth/2fa/confirm", { code: code.value })
          .then(function (res) { state.me.two_factor_enabled = true;
            clear(body);
            body.appendChild(h("div", {},
              h("p", { class: "sub" },
                "Two-factor is ON. Save these recovery codes somewhere safe \u2014 " +
                "each works once and they are shown only now:"),
              h("pre", { text: res.recovery_codes.join("\n") }),
              h("button", { class: "btn ghost", type: "button", onclick: show }, "Done")));
          }).catch(fail);
      } },
      field("6-digit code from the app", code),
      h("button", { class: "btn ghost", type: "submit" }, "Confirm and turn on")));
  }
  show();
  return card;
}
function field(label, input) {
  return h("div", { class: "field" }, h("label", {}, label), input);
}

// ---- shell -----------------------------------------------------------------
var NAV = [
  ["overview", "Overview"], ["inbox", "Inbox"], ["orders", "Orders"], ["products", "Products"],
  ["leads", "Leads"], ["complaints", "Complaints"], ["channels", "Channels"],
  ["settings", "Settings"], ["team", "Team"],
];
function renderShell() {
  var nav = h("nav");
  var role = state.me.role;
  var allowed = role === "ads_specialist" ? ["overview", "orders", "leads"]
    : role === "owner" ? null
    : ["overview", "inbox", "orders", "products", "leads", "complaints"];
  var items = NAV.filter(function (n) { return !allowed || allowed.indexOf(n[0]) >= 0; });
  if (state.me.is_admin) items.push(["admin", "Platform Admin"]);
  items.forEach(function (it) {
    var btn = h("button", { "data-view": it[0], title: it[1],
      onclick: function () { go(it[0]); toggleNav(false); } },
      svgEl(it[0]), h("span", { class: "nav-label" }, it[1]));
    if (it[0] === "inbox") btn.appendChild(h("span", { class: "count hidden", id: "nav-human" }));
    nav.appendChild(btn);
  });
  var shop = state.me.shop;
  var initial = (state.me.user.name || state.me.user.email || "?").trim().charAt(0).toUpperCase();
  var shopDd = dropdown(
    [h("span", { class: "dd-avatar" }, (shop.name || "J").trim().charAt(0).toUpperCase()),
     h("span", { class: "dd-name" }, shop.name)],
    [h("div", { class: "dd-head" }, h("b", {}, shop.name),
       h("span", {}, "Plan: " + shop.plan + " · Credits " + shop.credits_left +
         " / " + shop.credits_total)),
     role === "owner" ? h("button", { class: "dd-item",
       onclick: function () { go("channels"); } }, svgEl("channels"), "Channels") : null,
     role !== "ads_specialist" ? h("button", { class: "dd-item",
       onclick: function () { go("products"); } }, svgEl("products"), "Products") : null,
     role === "owner" ? h("button", { class: "dd-item",
       onclick: function () { go("settings"); } }, svgEl("settings"), "Shop settings")
       : h("div", { class: "dd-note" }, roleLabel() + " access")],
    { left: true });
  var userDd = dropdown(
    [h("span", { class: "dd-avatar" }, initial),
     h("span", { class: "dd-name" }, state.me.user.name || state.me.user.email)],
    [h("div", { class: "dd-head" }, h("b", {}, state.me.user.name || shop.name),
       h("span", {}, state.me.user.email + " · " + roleLabel())),
     role === "owner" ? h("button", { class: "dd-item",
       onclick: function () { go("settings"); } }, svgEl("settings"), "Settings") : null,
     role === "owner" ? h("button", { class: "dd-item",
       onclick: function () { go("team"); } }, svgEl("team"), "Team") : null,
     state.me.is_admin ? h("button", { class: "dd-item",
       onclick: function () { go("admin"); } }, svgEl("admin"), "Platform Admin") : null,
     h("div", { class: "dd-sep" }),
     h("button", { class: "dd-item danger", onclick: logout },
       svgEl("logout"), "Sign out")]);
  var shell = h("div", { class: "shell" },
    h("aside", { class: "side" },
      h("div", { class: "brandmark" }, h("img", { class: "logo", src: "/assets/logo.svg", alt: "Jobab" }),
        h("span", { class: "brand-name" }, "Jobab")),
      nav,
      h("div", { class: "who" },
        h("span", { class: "who-text" }, h("b", {}, shop.name), state.me.user.email))),
    h("div", { class: "scrim", onclick: function () { toggleNav(false); } }),
    h("div", { class: "main" },
      h("div", { class: "topbar" },
        h("button", { class: "icon-btn", title: "Open / close menu",
          "aria-label": "Toggle sidebar",
          onclick: function () { toggleNav(); } }, svgEl("menu")),
        h("h2", { id: "view-title" }, "Overview"),
        h("span", { class: "spacer" }),
        h("span", { class: "credits", id: "credits" }),
        shopDd, userDd),
      h("div", { class: "view", id: "view" })));
  try {
    if (localStorage.getItem("jobab-nav") === "collapsed" && window.innerWidth > 860)
      shell.classList.add("collapsed");
  } catch (e) {}
  clear(app).appendChild(shell);
  updateCredits();
  connectStream();
  // Returning from Facebook Login lands on Channels with the Page picker.
  var fb = new URLSearchParams(location.search);
  go(fb.has("fb_pending") || fb.has("fb_error") ? "channels" : "overview");
}
function roleLabel() {
  if (state.me.is_admin) return "Platform Owner";
  return { owner: "Shop Owner", moderator: "Moderator",
    ads_specialist: "Ads Specialist" }[state.me.role] || state.me.role;
}
function updateCredits() {
  var s = state.me.shop;
  var el = document.getElementById("credits");
  if (el) el.innerHTML = "Credits left <b>" + (s.credits_left) + "</b> / " + s.credits_total +
    " &middot; " + s.plan;
}
function logout() { api("POST", "/auth/logout").then(function () { location.reload(); }); }

function go(view) {
  if (view === "admin" && !(state.me && state.me.is_admin)) view = "overview";
  var role2 = state.me && state.me.role;
  var okViews = role2 === "ads_specialist" ? ["overview", "orders", "leads", "admin"]
    : role2 === "owner" ? null
    : ["overview", "inbox", "orders", "products", "leads", "complaints", "admin"];
  if (okViews && okViews.indexOf(view) < 0) view = "overview";
  state.view = view;
  document.querySelectorAll(".side nav button").forEach(function (b) {
    b.classList.toggle("active", b.getAttribute("data-view") === view);
  });
  var title = (NAV.concat([["admin", "Platform Admin"]]).find(function (n) { return n[0] === view; }) || [])[1];
  document.getElementById("view-title").textContent = title || "";
  var host = document.getElementById("view");
  host.className = "view" + (view === "inbox" ? " view-inbox" : "");
  host.style.padding = "";
  clear(host);
  (VIEWS[view] || VIEWS.overview)(host);
}

// ---- live stream -----------------------------------------------------------
function connectStream() {
  if (state.stream) state.stream.close();
  try {
    var es = new EventSource("/api/stream");
    state.stream = es;
    ["message", "order", "handoff", "lead", "complaint", "comment", "conversation_update",
      "message_status"].forEach(function (name) {
      es.addEventListener(name, function (ev) { onEvent(name, safeJSON(ev.data)); });
    });
  } catch (e) { /* no live updates */ }
}
function safeJSON(s) { try { return JSON.parse(s); } catch (e) { return {}; } }
function onEvent(name, data) {
  if (name === "handoff" || name === "message") refreshHumanBadge();
  if (state.view === "inbox" && window.__inbox) window.__inbox.onEvent(name, data);
  if (name === "order" && state.view === "orders" && window.__reload) window.__reload();
  if (name === "order") toast("New order " + (data.number || ""));
  if (name === "handoff") toast("A chat needs a person");
}
function refreshHumanBadge() {
  api("GET", "/conversations?filter=needs_human&limit=1").then(function () {})
    .catch(function () {});
  api("GET", "/analytics/overview").then(function (o) {
    var el = document.getElementById("nav-human");
    if (!el) return;
    var n = o.totals.needs_human;
    el.textContent = n; el.classList.toggle("hidden", !n);
  }).catch(function () {});
}

// ---- views -----------------------------------------------------------------
var VIEWS = {};

VIEWS.overview = function (host) {
  var tiles = h("div", { class: "tiles" });
  host.appendChild(tiles);
  var chart = h("div", { class: "card" }, h("h3", {}, "Last 14 days"),
    h("div", { class: "body", id: "chart" }, h("p", { class: "muted" }, "Loading…")));
  host.appendChild(chart);
  api("GET", "/analytics/overview").then(function (o) {
    var t = o.totals;
    var defs = [
      ["Orders today", t.orders_today, "orders"], ["Revenue today", money(t.revenue_today), "money"],
      ["Messages today", t.messages_today, "msg"], ["AI replies today", t.ai_replies_today, "spark"],
      ["Needs a person", t.needs_human, "user"], ["New leads today", t.new_leads_today, "leads"],
      ["To review", t.orders_to_review, "eye"], ["Credits left", t.credits_left, "bolt"],
    ];
    defs.forEach(function (d) {
      tiles.appendChild(h("div", { class: "tile" },
        h("div", { class: "k" }, svgEl(d[2]), d[0]),
        h("div", { class: "v" }, String(d[1]))));
    });
    refreshHumanBadge();
    drawChart(document.getElementById("chart"), o.days);
  }).catch(fail);
};

function drawChart(host, days) {
  clear(host);
  if (!days || !days.length) {
    host.appendChild(h("p", { class: "muted" }, "No activity yet."));
    return;
  }
  var max = Math.max(1, Math.max.apply(null, days.map(function (d) {
    return Math.max(d.customer_messages, d.orders); })));
  var row = h("div", { class: "chart-row" });
  days.forEach(function (d, i) {
    var dayLabel = new Date(d.date).toLocaleDateString("en-GB",
      { day: "numeric", month: "short" });
    var col = h("div", { class: "chart-col",
      title: d.date + ": " + d.customer_messages + " messages, " + d.orders + " orders" },
      h("div", { class: "chart-bars" },
        h("div", { class: "chart-bar msgs", style: "height:" +
          Math.max(2, d.customer_messages / max * 128) + "px" }),
        h("div", { class: "chart-bar orders", style: "height:" +
          Math.max(2, d.orders / max * 128) + "px" })),
      h("div", { class: "chart-day" }, i % 2 === 0 || i === days.length - 1 ? dayLabel : ""));
    row.appendChild(col);
  });
  host.appendChild(row);
  host.appendChild(h("p", { class: "chart-legend" },
    h("span", {}, h("i", { class: "lg-msgs" }), "Customer messages"),
    h("span", {}, h("i", { class: "lg-orders" }), "Orders")));
}

// ---- inbox (LazyChat-style dark workspace) ---------------------------------
VIEWS.inbox = function (host) {
  var TABS = [["all", "All Contacts"], ["orders", "Order Requests"],
    ["unreplied", "Unreplied"], ["tickets", "Tickets"],
    ["resolved", "Resolved"], ["archived", "Archived"]];
  var CHANS = [["", "All channels"], ["messenger", "Facebook"],
    ["instagram", "Instagram"], ["whatsapp", "WhatsApp"],
    ["whatsapp-demo", "WhatsApp Demo"], ["webchat", "Web"]];
  var CHAN_LABEL = { messenger: "Facebook", instagram: "Instagram",
    whatsapp: "WhatsApp", "whatsapp-demo": "WhatsApp Demo", webchat: "Website" };
  var inbox = { active: null, filter: "all", channel: "", q: "", convos: [],
    counts: {}, team: [], convo: null, panel: null };
  window.__inbox = inbox;

  function emptyState(title, sub) {
    return h("div", { class: "empty-state" },
      h("div", { class: "empty-icon", html: '<svg viewBox="0 0 24 24" aria-hidden="true">' +
        '<path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5c-1.5 0-3-.4-4.2-1.1L3 20l1.1-5.3' +
        'A8.5 8.5 0 1 1 21 11.5z"/><path d="M8.5 10.5h7M8.5 13.5h4.5"/></svg>' }),
      h("div", { class: "empty-title" }, title),
      sub ? h("div", { class: "empty-sub" }, sub) : null);
  }
  function avatar(name, chanType, sm, pic) {
    var initial = (name || "?").trim().charAt(0).toUpperCase() || "?";
    var face = pic
      ? h("img", { class: "avatar" + (sm ? " sm" : ""), src: pic, alt: "",
          loading: "lazy", referrerpolicy: "no-referrer" })
      : h("span", { class: "avatar" + (sm ? " sm" : ""), "aria-hidden": "true" }, initial);
    var wrap = h("span", { class: "avatar-wrap" }, face);
    if (chanType) wrap.appendChild(h("span",
      { class: "chan-dot chan-" + chanType, title: CHAN_LABEL[chanType] || chanType },
      (CHAN_LABEL[chanType] || "?").charAt(0)));
    return wrap;
  }
  function relTime(s) {
    if (!s) return "";
    var mins = Math.max(0, Math.round((Date.now() - new Date(s)) / 60000));
    if (mins < 1) return "now";
    if (mins < 60) return mins + "m ago";
    if (mins < 1440) return Math.round(mins / 60) + "h ago";
    if (mins < 10080) return Math.round(mins / 1440) + "d ago";
    return when(s);
  }
  function labelChip(text, i, onRemove) {
    var cls = "lbl lbl-" + (Math.abs(hash(text)) % 5);
    if (text === "needs me") cls = "lbl lbl-need";
    if (text === "AI") cls = "lbl lbl-ai";
    var chip = h("span", { class: cls }, text);
    if (onRemove) chip.appendChild(h("button", { type: "button", title: "Remove tag",
      onclick: function (e) { e.stopPropagation(); onRemove(); } }, "×"));
    return chip;
  }
  function hash(s) { var n = 0; for (var i = 0; i < s.length; i++)
    n = (n * 31 + s.charCodeAt(i)) | 0; return n; }
  function teamName(userId) {
    var m = inbox.team.find(function (t) { return t.user_id === userId; });
    return m ? (m.name || m.email) : null;
  }

  // Top bar: shop, tabs with counts, channel filter, availability.
  var tabsEl = h("div", { class: "inbox-tabs" });
  TABS.forEach(function (t) {
    tabsEl.appendChild(h("button", { class: "inbox-tab", "data-f": t[0],
      onclick: function () { inbox.filter = t[0]; loadConvos(); } },
      t[1], h("span", { class: "tab-count hidden", "data-count": t[0] })));
  });
  var chanEl = h("div", { class: "chan-filter" });
  CHANS.forEach(function (c) {
    chanEl.appendChild(h("button", { "data-ch": c[0],
      onclick: function () { inbox.channel = c[0]; loadConvos(); } }, c[1]));
  });
  var availEl = h("span", { class: "avail-pill" },
    h("span", { class: "avail-dot" }), "AI Available");
  var topbar = h("div", { class: "inbox-topbar" },
    h("button", { class: "dark-btn", title: "Open / close menu",
      "aria-label": "Toggle sidebar", onclick: function () { toggleNav(); } }, "☰"),
    h("span", { class: "inbox-shop" }, (state.me.shop.name || "Inbox") + " ▾"),
    tabsEl, chanEl, availEl);

  var searchInput = h("input", { type: "search", placeholder: "Search name, phone, message…",
    oninput: debounce(function () { inbox.q = searchInput.value.trim(); loadConvos(); }, 300) });
  var needsBtn = h("button", { class: "dark-btn", title: "Only chats needing a person",
    onclick: function () {
      inbox.filter = inbox.filter === "needs_human" ? "all" : "needs_human";
      loadConvos();
    } }, "Filters");
  var listEl = h("div", { class: "convos" });
  var leftCol = h("div", { class: "inbox-left" },
    h("div", { class: "inbox-search" }, searchInput, needsBtn), listEl);
  var threadEl = h("div", { class: "thread" },
    emptyState("Pick a conversation", "Choose a customer from the list to read and reply here."));
  var panelEl = h("aside", { class: "inbox-panel" },
    h("div", { class: "panel-card" },
      h("div", { class: "panel-empty" }, "Pick a conversation to see order actions, " +
        "contact details, tags, notes and activity.")));
  var grid = h("div", { class: "inbox" }, leftCol, threadEl, panelEl);
  host.appendChild(h("div", { class: "inbox-wrap" }, topbar, grid));

  api("GET", "/shop/team").then(function (r) { inbox.team = r || []; }).catch(function () {});

  function loadConvos() {
    tabsEl.querySelectorAll(".inbox-tab").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-f") === inbox.filter); });
    chanEl.querySelectorAll("button").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-ch") === inbox.channel); });
    needsBtn.classList.toggle("on", inbox.filter === "needs_human");
    var path = "/conversations?filter=" + inbox.filter + "&limit=60" +
      (inbox.channel ? "&channel=" + inbox.channel : "") +
      (inbox.q ? "&q=" + encodeURIComponent(inbox.q) : "");
    api("GET", path).then(function (r) {
      inbox.convos = r.items;
      inbox.counts = r.counts || {};
      tabsEl.querySelectorAll("[data-count]").forEach(function (el) {
        var n = inbox.counts[el.getAttribute("data-count")];
        el.textContent = n || "";
        el.classList.toggle("hidden", !n);
      });
      var need = inbox.counts.needs_human || 0;
      availEl.lastChild.textContent = need ? need + " need a person" : "AI Available";
      renderList();
    }).catch(fail);
  }
  function renderList() {
    clear(listEl);
    if (!inbox.convos.length) {
      listEl.appendChild(emptyState("No conversations here",
        "New customer messages will appear here."));
      return;
    }
    inbox.convos.forEach(function (c) {
      var labels = (c.labels || []).filter(function (l) { return l !== "archived"; });
      var tags = labels.map(function (l, i) { return labelChip(l, i); });
      if (c.needs_human) tags.unshift(labelChip("needs me"));
      else if (c.ai_enabled) tags.push(labelChip("AI"));
      else tags.push(labelChip("manual"));
      var assigned = teamName(c.assigned_user_id);
      var sub = [CHAN_LABEL[c.channel.type] || c.channel.type,
        c.contact.phone || null,
        assigned ? "@" + assigned : "No agent assigned"].filter(Boolean).join(" · ");
      var el = h("div", { class: "convo" + (inbox.active === c.id ? " active" : ""),
        onclick: function () { openThread(c.id); } },
        avatar(c.contact.name, c.channel.type, false, c.contact.profile_pic),
        h("div", { class: "convo-main" },
          h("div", { class: "row1" },
            h("span", { class: "name" }, c.contact.name),
            labels.indexOf("Priority") >= 0 || labels.indexOf("priority") >= 0
              ? h("span", { class: "star", title: "Priority" }, "★") : null,
            h("span", { class: "time" }, relTime(c.last_message_at))),
          h("div", { class: "sub" }, sub),
          h("div", { class: "prev" }, c.last_preview || ""),
          h("div", { class: "tags" }, tags,
            c.unread ? h("span", { class: "unread" }, String(c.unread)) : null)));
      listEl.appendChild(el);
    });
  }
  function openThread(id) {
    inbox.active = id; renderList();
    grid.classList.remove("show-panel");
    grid.classList.add("mobile-chat");
    clear(threadEl).appendChild(emptyState("Loading…"));
    Promise.all([api("GET", "/conversations/" + id),
      api("GET", "/conversations/" + id + "/messages"),
      api("GET", "/conversations/" + id + "/panel").catch(function () { return null; })])
      .then(function (res) {
        inbox.convo = res[0]; inbox.panel = res[2];
        renderThread(res[0], res[1].messages);
        renderPanel(res[0], res[2]);
      }).catch(fail);
  }
  function renderThread(convo, messages) {
    var log = h("div", { class: "thread-log" });
    messages.filter(function (m) { return m.direction !== "internal"; })
      .forEach(function (m) { appendBubble(log, m); });
    var assignSel = h("select", { title: "Assign agent",
      onchange: function () {
        api("POST", "/conversations/" + convo.id + "/assign",
          { user_id: assignSel.value || null })
          .then(function () { toast("Agent assigned"); loadConvos(); }).catch(fail);
      } },
      h("option", { value: "" }, "Assign Agent"),
      inbox.team.map(function (t) {
        return h("option", { value: t.user_id,
          selected: t.user_id === convo.assigned_user_id }, t.name || t.email);
      }));
    var aiBtn = h("button", { class: "dark-btn", onclick: function () {
      api("POST", "/conversations/" + convo.id + "/ai", { enabled: !convo.ai_enabled })
        .then(function () { openThread(convo.id); loadConvos(); }).catch(fail);
    } }, convo.ai_enabled ? "Take over" : "Give back to AI");
    var resolveBtn = convo.needs_human ? h("button", { class: "dark-btn primary",
      onclick: function () { api("POST", "/conversations/" + convo.id + "/resolve")
        .then(function () { loadConvos(); openThread(convo.id); }).catch(fail); } },
      "Resolve") : null;
    var archived = (convo.labels || []).indexOf("archived") >= 0;
    var archiveBtn = h("button", { class: "dark-btn", title: archived ? "Unarchive" : "Archive",
      onclick: function () {
        api("POST", "/conversations/" + convo.id + "/archive?archived=" + (!archived))
          .then(function () { toast(archived ? "Unarchived" : "Archived");
            loadConvos(); openThread(convo.id); }).catch(fail);
      } }, archived ? "Unarchive" : "Archive");
    var backBtn = h("button", { class: "dark-btn back-btn", title: "Back to list",
      onclick: function () { grid.classList.remove("mobile-chat", "show-panel"); } }, "←");
    var panelBtn = h("button", { class: "dark-btn", title: "Customer panel",
      onclick: function () { grid.classList.toggle("show-panel"); } }, "Panel");
    var input = h("input", { placeholder: "Write a reply…", maxlength: 4000 });
    function send(e) {
      e.preventDefault();
      var text = input.value.trim(); if (!text) return;
      input.value = "";
      api("POST", "/conversations/" + convo.id + "/reply", { text: text }).then(function (r) {
        appendBubble(log, r.message); log.scrollTop = log.scrollHeight; loadConvos();
      }).catch(fail);
    }
    clear(threadEl);
    threadEl.appendChild(h("div", { class: "thread-head" }, backBtn,
      avatar(convo.contact.name, convo.channel.type, true, convo.contact.profile_pic),
      h("div", { class: "who" },
        h("div", { class: "name" }, convo.contact.name),
        h("div", { class: "assign-row" }, "👤", assignSel,
          convo.ai_enabled ? labelChip("AI on") : labelChip("manual"))),
      resolveBtn, aiBtn, archiveBtn, panelBtn));
    threadEl.appendChild(log);
    threadEl.appendChild(h("form", { class: "thread-form", onsubmit: send },
      input, h("button", { class: "dark-btn primary", type: "submit" }, "Send")));
    log.scrollTop = log.scrollHeight;
    inbox.activeLog = log; inbox.activeId = convo.id;
  }
  function appendBubble(log, m) {
    log.appendChild(bubble(m));
    var meta = h("div", { class: "msg-meta " + (m.direction === "in" ? "in" : "out") },
      when(m.created_at),
      m.sender === "ai" ? h("span", { class: "ai-mark" }, "  ✓ Replied by Jobab AI") : null,
      m.sender === "agent" ? "  ✓ Replied by you" : null);
    log.appendChild(meta);
  }
  function bubble(m) {
    var cls = m.direction === "in" ? "in" : (m.sender === "ai" ? "ai" : "out");
    var who = m.sender === "ai" ? "Jobab AI" : (m.sender === "agent" ? "You" : null);
    return h("div", { class: "bubble " + cls },
      who ? h("div", { class: "who" }, who) : null, m.text || "");
  }

  // ---- right panel ---------------------------------------------------------
  function renderPanel(convo, panel) {
    panel = panel || { orders: [], complaints: [], notes: [], activity: [] };
    clear(panelEl);
    panelEl.appendChild(h("button", { class: "dark-btn panel-close",
      onclick: function () { grid.classList.remove("show-panel"); } }, "← Back to chat"));
    panelEl.appendChild(h("div", { class: "panel-card" },
      h("h4", {}, "Order Actions"),
      h("div", { class: "panel-actions" },
        h("button", { class: "dark-btn", onclick: function () { go("orders"); } },
          "Manage Orders"),
        h("button", { class: "dark-btn", onclick: function () { createOrder(convo); } },
          "Create Order")),
      panel.orders.length ? h("div", { style: "margin-top:8px" },
        panel.orders.map(function (o) {
          return h("div", { class: "panel-order" },
            h("span", {}, h("b", {}, o.number), " · " + o.status),
            h("span", {}, money(o.total)));
        })) : h("p", { class: "panel-empty", style: "margin:10px 0 0" },
          "No orders from this customer yet.")));
    panelEl.appendChild(h("div", { class: "panel-card" },
      h("h4", {}, "Contact Details"),
      kv("Name", convo.contact.name),
      kv("Phone", convo.contact.phone || "—"),
      kv("Address", convo.contact.address || "—"),
      kv("Channel", (CHAN_LABEL[convo.channel.type] || convo.channel.type) +
        (convo.channel.name ? " · " + convo.channel.name : "")),
      kv("Status", convo.status + (convo.needs_human ? " · needs a person" : "")),
      kv("Agent", teamName(convo.assigned_user_id) || "Not assigned"),
      kv("Last message", relTime(convo.last_message_at))));
    panelEl.appendChild(tagsCard(convo));
    panelEl.appendChild(notesCard(convo, panel));
    panelEl.appendChild(summaryCard(convo));
    panelEl.appendChild(h("div", { class: "panel-card" },
      h("h4", {}, "Activity List"),
      panel.activity.length ? panel.activity.map(function (a) {
        return h("div", { class: "activity-item" },
          h("span", { class: "activity-dot" }, "✓"),
          h("div", {},
            h("div", { class: "a-label" }, a.label),
            a.detail ? h("div", { class: "a-detail" }, a.detail) : null,
            h("div", { class: "a-when" }, when(a.at))));
      }) : h("div", { class: "panel-empty" }, "No activity yet.")));
  }
  function kv(k, v) {
    return h("div", { class: "kv" }, h("span", { class: "k" }, k),
      h("span", { class: "v" }, v));
  }
  function saveLabels(convo, labels) {
    api("POST", "/conversations/" + convo.id + "/labels", { labels: labels })
      .then(function (r) { convo.labels = r.labels; renderPanel(convo, inbox.panel);
        loadConvos(); }).catch(fail);
  }
  function tagsCard(convo) {
    var labels = (convo.labels || []).filter(function (l) { return l !== "archived"; });
    var input = h("input", { placeholder: "Add tag… e.g. Priority", maxlength: 40 });
    function add() {
      var v = input.value.trim(); if (!v) return;
      var all = (convo.labels || []).slice();
      if (all.indexOf(v) < 0) all.push(v);
      saveLabels(convo, all);
    }
    return h("div", { class: "panel-card" },
      h("h4", {}, "Tags"),
      h("div", { class: "tag-edit" },
        labels.length ? labels.map(function (l, i) {
          return labelChip(l, i, function () {
            saveLabels(convo, (convo.labels || []).filter(function (x) { return x !== l; }));
          });
        }) : h("span", { class: "panel-empty" }, "No tags yet.")),
      h("div", { class: "tag-add" }, input,
        h("button", { class: "dark-btn", onclick: add }, "Add")));
  }
  function notesCard(convo, panel) {
    var area = h("textarea", { placeholder: "Note for the team (customer never sees this)…",
      maxlength: 2000 });
    return h("div", { class: "panel-card" },
      h("h4", {}, "Notes for the customer",
        panel.notes.length ? h("span", { class: "tab-count" }, String(panel.notes.length)) : null),
      panel.notes.length ? panel.notes.map(function (n) {
        return h("div", { class: "note-item" }, n.text,
          h("div", { class: "when" }, when(n.created_at)));
      }) : h("p", { class: "panel-empty" }, "No notes yet."),
      h("div", { class: "note-add" }, area),
      h("button", { class: "dark-btn", style: "margin-top:8px", onclick: function () {
        var text = area.value.trim(); if (!text) return;
        api("POST", "/conversations/" + convo.id + "/notes", { text: text })
          .then(function () { toast("Note saved"); openThread(convo.id); }).catch(fail);
      } }, "Save note"));
  }
  function summaryCard(convo) {
    var body = h("div", { class: "summary-text" },
      "Tap Summarise and Jobab AI will read this chat and tell you what the customer wants.");
    var btn = h("button", { class: "dark-btn", onclick: function () {
      btn.disabled = true; body.textContent = "Reading the chat…";
      api("POST", "/conversations/" + convo.id + "/summary")
        .then(function (r) { body.textContent = r.summary; })
        .catch(function (e) { body.textContent = "Could not summarise."; fail(e); })
        .then(function () { btn.disabled = false; });
    } }, "Summarise");
    return h("div", { class: "panel-card" },
      h("h4", {}, "Conversation Summary", h("span", { class: "spacer" }), btn), body);
  }
  function createOrder(convo) {
    api("GET", "/products?status=active&per_page=100").then(function (r) {
      if (!r.items.length) { toast("Add products first, then create an order.", true); return; }
      var sel = h("select", {}, r.items.map(function (p) {
        return h("option", { value: p.id }, p.name + " — " + money(p.price)); }));
      var qty = h("input", { type: "number", value: 1, min: 1, max: 1000 });
      var phone = h("input", { value: convo.contact.phone || "" });
      var address = h("input", { value: convo.contact.address || "" });
      modal("Create order for " + convo.contact.name, h("div", { class: "body" },
        field("Product", sel), field("Quantity", qty),
        field("Phone", phone), field("Address", address)),
        function (close) {
          api("POST", "/orders", {
            items: [{ product_id: sel.value, quantity: Number(qty.value) || 1 }],
            customer_name: convo.contact.name, phone: phone.value,
            address: address.value,
          }).then(function (o) {
            close(); toast("Order " + o.number + " created"); openThread(convo.id);
          }).catch(fail);
        });
    }).catch(fail);
  }
  inbox.onEvent = function (name, data) {
    if (name === "message") {
      if (data.conversation_id === inbox.activeId && inbox.activeLog &&
          data.message.direction !== "internal") {
        appendBubble(inbox.activeLog, data.message);
        inbox.activeLog.scrollTop = inbox.activeLog.scrollHeight;
      }
      loadConvos();
    } else if (name === "handoff" || name === "conversation_update" ||
               name === "order" || name === "complaint") { loadConvos(); }
  };
  loadConvos();
};

// ---- products --------------------------------------------------------------
VIEWS.products = function (host) {
  var q = h("input", { type: "search", placeholder: "Search products…",
    oninput: debounce(load, 300) });
  var toolbar = h("div", { class: "toolbar" }, q, h("span", { class: "spacer" }),
    h("button", { class: "btn ghost sm", onclick: importCsv }, "Import CSV"),
    h("button", { class: "btn ghost sm", onclick: wooSync }, "Sync WooCommerce"),
    h("button", { class: "btn sm", onclick: function () { editProduct(null); } }, "+ Add product"));
  var card = h("div", { class: "card" }, h("div", { class: "body", id: "ptable" }));
  host.appendChild(toolbar); host.appendChild(card);
  window.__reload = load;
  function load() {
    api("GET", "/products?q=" + encodeURIComponent(q.value) + "&per_page=100").then(function (r) {
      var host2 = clear(document.getElementById("ptable"));
      if (!r.items.length) { host2.appendChild(h("div", { class: "empty" }, "No products yet.")); return; }
      var t = h("table", {}, h("thead", {}, h("tr", {},
        h("th", {}, "Product"), h("th", {}, "Price"), h("th", {}, "Stock"),
        h("th", {}, "Status"), h("th", {}, ""))));
      var tb = h("tbody");
      r.items.forEach(function (p) {
        tb.appendChild(h("tr", {},
          h("td", {}, h("b", {}, p.name), p.category ? h("div", { class: "muted" }, p.category) : null),
          h("td", {}, money(p.price)),
          h("td", {}, p.track_stock ? String(p.stock) : "—"),
          h("td", {}, p.is_active ? h("span", { class: "tag ok" }, "active")
            : h("span", { class: "tag" }, "hidden")),
          h("td", {}, h("button", { class: "btn ghost sm",
            onclick: function () { editProduct(p); } }, "Edit"))));
      });
      t.appendChild(tb); host2.appendChild(t);
    }).catch(fail);
  }
  function editProduct(p) {
    var f = {};
    var body = h("div", { class: "body" },
      field("Name", f.name = h("input", { value: p ? p.name : "", required: true })),
      h("div", { class: "grid2" },
        field("Price (৳)", f.price = h("input", { type: "number", min: 0, step: "0.01",
          value: p ? p.price : "" })),
        field("Stock", f.stock = h("input", { type: "number", min: 0, value: p ? p.stock : 0 }))),
      h("div", { class: "grid2" },
        field("Category", f.category = h("input", { value: p ? p.category : "" })),
        field("Brand", f.brand = h("input", { value: p ? p.brand : "" }))),
      field("Tags (for search, comma separated)", f.tags = h("input", { value: p ? p.tags : "" })),
      field("Description", f.description = h("textarea", { rows: 3 }, p ? p.description : "")),
      field("", f.active = checkbox("Active (shown to customers and the AI)",
        p ? p.is_active : true)));
    modal(p ? "Edit product" : "Add product", body, function (close) {
      var payload = { name: f.name.value, price: f.price.value || 0,
        stock: parseInt(f.stock.value || 0, 10), category: f.category.value,
        brand: f.brand.value, tags: f.tags.value, description: f.description.value,
        track_stock: true, is_active: f.active.checked };
      var req = p ? api("PATCH", "/products/" + p.id, payload)
        : api("POST", "/products", payload);
      req.then(function () { close(); toast("Saved"); load(); }).catch(fail);
    }, p ? [h("button", { class: "btn danger", onclick: function (e) {
      if (!confirm("Delete this product?")) return;
      api("DELETE", "/products/" + p.id).then(function () {
        e.target.closest(".modal-bg").remove(); toast("Deleted"); load(); }).catch(fail);
    } }, "Delete")] : []);
  }
  function importCsv() {
    var ta = h("textarea", { rows: 8, placeholder: "name,price,stock,category\nCotton Shirt,850,10,Men",
      style: "width:100%;font-family:monospace" });
    modal("Import products from CSV", h("div", { class: "body" },
      h("p", { class: "muted" }, "First row must be the column names. Needs name and price."),
      ta), function (close) {
      api("POST", "/products/import", { csv: ta.value }).then(function (r) {
        close(); toast("Added " + r.created + ", updated " + r.updated); load();
      }).catch(fail);
    });
  }
  function wooSync() {
    var f = {};
    modal("Sync from WooCommerce", h("div", { class: "body" },
      h("p", { class: "muted" }, "Create a read-only REST API key in WooCommerce, then paste it here."),
      field("Store URL", f.url = h("input", { placeholder: "https://yourstore.com" })),
      field("Consumer key", f.key = h("input", { placeholder: "ck_…" })),
      field("Consumer secret", f.secret = h("input", { placeholder: "cs_…" }))),
      function (close) {
        api("POST", "/products/sync/woocommerce", { url: f.url.value,
          consumer_key: f.key.value, consumer_secret: f.secret.value }).then(function (r) {
          close(); toast("Synced: " + r.created + " new, " + r.updated + " updated"); load();
        }).catch(fail);
      });
  }
  load();
};

// ---- orders ----------------------------------------------------------------
VIEWS.orders = function (host) {
  var sel = h("select", { onchange: load },
    h("option", { value: "" }, "All statuses"),
    ["pending", "confirmed", "packed", "shipped", "delivered", "cancelled", "returned"]
      .map(function (s) { return h("option", { value: s }, s); }));
  var q = h("input", { type: "search", placeholder: "Number, name or phone…",
    oninput: debounce(load, 300) });
  host.appendChild(h("div", { class: "toolbar" }, q, sel));
  var card = h("div", { class: "card" }, h("div", { class: "body", id: "otable" }));
  host.appendChild(card);
  window.__reload = load;
  function load() {
    api("GET", "/orders?status=" + sel.value + "&q=" + encodeURIComponent(q.value) + "&limit=100")
      .then(function (r) {
        var host2 = clear(document.getElementById("otable"));
        if (!r.items.length) { host2.appendChild(h("div", { class: "empty" }, "No orders yet.")); return; }
        var t = h("table", {}, h("thead", {}, h("tr", {},
          h("th", {}, "Order"), h("th", {}, "Customer"), h("th", {}, "Items"),
          h("th", {}, "Total"), h("th", {}, "Status"), h("th", {}, "By"))));
        var tb = h("tbody");
        r.items.forEach(function (o) {
          var statusSel = h("select", { onchange: function () {
            api("PATCH", "/orders/" + o.id, { status: statusSel.value })
              .then(function () { toast("Updated"); }).catch(fail);
          } }, ["pending", "confirmed", "packed", "shipped", "delivered", "cancelled", "returned"]
            .map(function (s) { return h("option", { value: s, selected: s === o.status }, s); }));
          tb.appendChild(h("tr", { class: o.needs_review ? "review-row" : "",
            onclick: function (e) { if (e.target.tagName !== "SELECT") orderDetail(o); } },
            h("td", {}, h("b", {}, o.number),
              o.needs_review ? h("div", {}, h("span", { class: "tag warn" }, "review")) : null),
            h("td", {}, o.customer_name || "—", h("div", { class: "muted" }, o.phone)),
            h("td", {}, String((o.items || []).reduce(function (a, i) { return a + i.quantity; }, 0))),
            h("td", {}, money(o.total)),
            h("td", {}, statusSel),
            h("td", {}, o.created_by === "ai" ? h("span", { class: "tag ai" }, "AI")
              : h("span", { class: "tag" }, "manual"))));
        });
        t.appendChild(tb); host2.appendChild(t);
      }).catch(fail);
  }
  function orderDetail(o) {
    var lines = (o.items || []).map(function (i) {
      return h("tr", {}, h("td", {}, i.quantity + "× " + i.name + (i.variant ? " (" + i.variant + ")" : "")),
        h("td", { style: "text-align:right" }, money(i.total))); });
    var f = {};
    modal("Order " + o.number, h("div", { class: "body" },
      h("table", {}, h("tbody", {}, lines,
        h("tr", {}, h("td", {}, "Delivery"), h("td", { style: "text-align:right" }, money(o.delivery_charge))),
        h("tr", {}, h("td", {}, h("b", {}, "Total")), h("td", { style: "text-align:right" }, h("b", {}, money(o.total)))))),
      h("p", { class: "muted", style: "margin-top:12px" }, o.address || ""),
      h("div", { class: "grid2" },
        field("Courier", f.courier = h("input", { value: o.courier || "" })),
        field("Tracking code", f.tracking = h("input", { value: o.tracking_code || "" })))),
      function (close) {
        api("PATCH", "/orders/" + o.id, { courier: f.courier.value, tracking_code: f.tracking.value })
          .then(function () { close(); toast("Saved"); load(); }).catch(fail);
      });
  }
  load();
};

// ---- leads & complaints ----------------------------------------------------
VIEWS.leads = function (host) {
  simpleList(host, "/leads", ["Name", "Phone", "Interest", "Status", ""], function (l) {
    var sel = statusSelect(["new", "contacted", "won", "lost"], l.status, function (v) {
      api("PATCH", "/leads/" + l.id + "?status=" + v).then(function () { toast("Updated"); }).catch(fail);
    });
    return [l.name || "—", l.phone || "—", l.interest || "", sel, ""];
  });
};
VIEWS.complaints = function (host) {
  simpleList(host, "/complaints", ["Complaint", "Status", "When", ""], function (c) {
    var btn = c.status === "open" ? h("button", { class: "btn sm ghost", onclick: function () {
      api("POST", "/complaints/" + c.id + "/resolve").then(function () {
        toast("Resolved"); go("complaints"); }).catch(fail);
    } }, "Resolve") : h("span", { class: "tag ok" }, "resolved");
    return [c.summary, h("span", { class: "tag " + (c.status === "open" ? "bad" : "ok") }, c.status),
      when(c.created_at), btn];
  });
};
function simpleList(host, path, cols, rowFn) {
  var card = h("div", { class: "card" }, h("div", { class: "body", id: "list" }));
  host.appendChild(card);
  api("GET", path).then(function (r) {
    var host2 = clear(document.getElementById("list"));
    if (!r.items.length) { host2.appendChild(h("div", { class: "empty" }, "Nothing here yet.")); return; }
    var t = h("table", {}, h("thead", {}, h("tr", {}, cols.map(function (c) { return h("th", {}, c); }))));
    var tb = h("tbody");
    r.items.forEach(function (item) {
      tb.appendChild(h("tr", {}, rowFn(item).map(function (c) { return h("td", {}, c); })));
    });
    t.appendChild(tb); host2.appendChild(t);
  }).catch(fail);
}
function statusSelect(opts, current, onchange) {
  return h("select", { onchange: function (e) { onchange(e.target.value); } },
    opts.map(function (o) { return h("option", { value: o, selected: o === current }, o); }));
}

// ---- channels --------------------------------------------------------------
VIEWS.channels = function (host) {
  var fbCard = h("div", { class: "card" }, h("h3", {}, "Facebook Page"),
    h("div", { class: "body" },
      h("p", { class: "muted" }, "Connect your Page in one click — log in with " +
        "Facebook, pick your Page, and Jobab starts answering its Messenger " +
        "and the Instagram account linked to it."),
      h("button", { class: "btn", style: "font-size:16px;padding:12px 22px",
        onclick: function (e) {
          e.target.disabled = true; e.target.textContent = "Opening Facebook…";
          api("GET", "/channels/facebook/start").then(function (r) {
            location.href = r.url;
          }).catch(function (err) {
            e.target.disabled = false; e.target.textContent = "Connect Facebook Page";
            fail(err);
          });
        } }, "Connect Facebook Page")));
  host.appendChild(fbCard);
  var card = h("div", { class: "card" }, h("h3", {}, "Your channels"),
    h("div", { class: "body", id: "chlist" }));
  host.appendChild(card);
  var embed = h("div", { class: "card" }, h("h3", {}, "Website chat"),
    h("div", { class: "body", id: "embed" }));
  host.appendChild(embed);
  var connect = h("div", { class: "card" }, h("h3", {}, "Connect Messenger, Instagram or WhatsApp"),
    h("div", { class: "body" },
      h("p", { class: "muted" }, "Paste the Page or WhatsApp access token from your Meta app. " +
        "See the setup guide for how to get it."),
      metaForm()));
  host.appendChild(connect);
  var wahaBody = h("div", { class: "body" },
    h("p", { class: "muted" },
      "Demo only: WAHA (WhatsApp Web bridge) দিয়ে spare number link করে " +
      "WhatsApp chat এই inbox-এ আনুন। Main/business number ব্যবহার করবেন না — " +
      "WhatsApp number restrict করতে পারে।"),
    h("ol", { class: "muted", style: "margin:8px 0 8px 18px;line-height:1.7" },
      h("li", {}, "Server-এ WAHA Docker চালান, env-এ WAHA_BASE_URL / WAHA_API_KEY / WAHA_SESSION বসান"),
      h("li", {}, "নিচে Start session চেপে spare number-এর WhatsApp দিয়ে এই QR scan করুন (WhatsApp → Linked devices → Link a device)"),
      h("li", {}, "WAHA webhook URL হিসেবে নিচের ঠিকানা দিন, event: message, header X-Api-Key = WAHA_API_KEY"),
      h("li", {}, "তারপর এখানে Connect চাপুন — customer message এলে AI reply যাবে")),
    h("p", { class: "muted", id: "waha-status" }, "WAHA status দেখা হচ্ছে…"),
    h("div", { id: "waha-qr-box", style: "margin:10px 0" },
      h("img", { id: "waha-qr", alt: "WhatsApp QR code",
        style: "width:220px;height:220px;background:#fff;border-radius:12px;padding:8px;display:none" }),
      h("p", { class: "muted", id: "waha-qr-note" },
        "QR এখানেই আসবে — spare number দিয়ে scan করুন।")),
    h("div", { style: "display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px" },
      h("button", { class: "btn ghost", onclick: function (e) {
        e.target.disabled = true;
        api("POST", "/channels/waha/start", {}).then(function () {
          toast("WAHA session start হচ্ছে — QR refresh করুন"); wahaRefresh();
        }).catch(fail).finally(function () { e.target.disabled = false; });
      } }, "Start session"),
      h("button", { class: "btn ghost", onclick: function () { wahaRefresh(); } },
        "Refresh QR / status")),
    h("button", { class: "btn", onclick: function (e) {
      e.target.disabled = true;
      api("POST", "/channels/whatsapp-demo", {}).then(function () {
        toast("WhatsApp (WAHA demo) connected ✓"); load();
      }).catch(fail).finally(function () { e.target.disabled = false; });
    } }, "Connect WhatsApp (WAHA demo)"));
  host.appendChild(h("div", { class: "card" },
    h("h3", {}, "WhatsApp (WAHA demo)"), wahaBody));
  function wahaRefresh() {
    api("GET", "/channels/waha/status").then(function (r) {
      var el = document.getElementById("waha-status");
      var img = document.getElementById("waha-qr");
      var note = document.getElementById("waha-qr-note");
      if (el) el.textContent = "Webhook URL: " + r.webhook_url +
        " · Session: " + r.session + " · Status: " + r.status +
        (r.me ? " · Number: " + r.me : "");
      var working = String(r.status).toUpperCase() === "WORKING";
      if (img) {
        if (working) { img.style.display = "none"; }
        else {
          img.style.display = "block";
          img.src = "/api/channels/waha/qr?t=" + Date.now();
          img.onerror = function () { img.style.display = "none";
            if (note) note.textContent =
              "QR এখনো তৈরি হয়নি — Start session চেপে কয়েক সেকেন্ড পর Refresh করুন।"; };
          img.onload = function () { if (note) note.textContent =
            "Spare number-এর WhatsApp → Linked devices দিয়ে এই QR scan করুন।"; };
        }
      }
      if (working && note) note.textContent =
        "✅ WhatsApp connected — এখন Connect চাপলেই AI reply চালু।";
    }).catch(function () {});
  }
  wahaRefresh();
  function load() {
    api("GET", "/channels").then(function (r) {
      var host2 = clear(document.getElementById("chlist"));
      var t = h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Channel"),
        h("th", {}, "Type"), h("th", {}, "Status"), h("th", {}, ""))));
      var tb = h("tbody");
      r.channels.forEach(function (c) {
        tb.appendChild(h("tr", {},
          h("td", {}, c.name || c.type), h("td", {}, c.type),
          h("td", {}, c.is_active ? h("span", { class: "tag ok" }, "on")
            : h("span", { class: "tag" }, "off")),
          h("td", {}, c.type === "webchat" ? h("span", { class: "muted" }, "always on")
            : h("span", {},
              c.type === "messenger" ? h("button", { class: "btn sm", style: "margin-right:6px",
                onclick: function (e) {
                  e.target.disabled = true; e.target.textContent = "Fixing…";
                  api("POST", "/channels/" + c.id + "/meta-subscribe").then(function (r) {
                    e.target.disabled = false; e.target.textContent = "Fix Messenger connection";
                    toast(r.ok ? "Messenger connected — Page subscribed ✓"
                      : "Meta said: " + JSON.stringify(r.subscribe || r.error || r).slice(0, 180));
                  }).catch(function (err) {
                    e.target.disabled = false; e.target.textContent = "Fix Messenger connection";
                    fail(err);
                  });
                } }, "Fix Messenger connection") : null,
              h("button", { class: "btn ghost sm", onclick: function () {
                if (!confirm("Disconnect " + c.name + "?")) return;
                api("DELETE", "/channels/" + c.id).then(function () { toast("Removed"); load(); }).catch(fail);
              } }, "Remove")))));
      });
      t.appendChild(tb); host2.appendChild(t);
    }).catch(fail);
    api("GET", "/channels/widget-code").then(function (r) {
      var secretBox = h("textarea", { rows: 2, readonly: true,
        style: "width:100%;font-family:monospace", placeholder:
        "WordPress plugin secret appears here once — copy it into the plugin" });
      clear(document.getElementById("embed")).appendChild(
        h("div", {}, h("p", { class: "muted" }, "Paste this before </body> on your website:"),
          h("textarea", { rows: 2, readonly: true, style: "width:100%;font-family:monospace" },
            r.snippet),
          h("p", { class: "muted" }, "WordPress/WooCommerce plugin: widget key " + r.key),
          secretBox,
          h("button", { class: "btn ghost sm", onclick: function (e) {
            e.target.disabled = true;
            api("POST", "/plugin/secret", {}).then(function (s) {
              secretBox.value = s.plugin_secret;
              toast("Plugin secret তৈরি — এখনই copy করুন, আর দেখা যাবে না");
            }).catch(fail).finally(function () { e.target.disabled = false; });
          } }, "Generate plugin secret")));
    }).catch(function () {});
  }
  function metaForm() {
    var f = {};
    return h("form", { onsubmit: function (e) {
      e.preventDefault();
      api("POST", "/channels/meta", { type: f.type.value, external_id: f.ext.value,
        name: f.name.value, token: f.token.value }).then(function () {
        toast("Connected"); f.token.value = ""; load();
      }).catch(fail);
    } },
      h("div", { class: "grid2" },
        field("Channel", f.type = h("select", {},
          h("option", { value: "messenger" }, "Facebook Messenger"),
          h("option", { value: "instagram" }, "Instagram"),
          h("option", { value: "whatsapp" }, "WhatsApp"))),
        field("Name", f.name = h("input", { placeholder: "My Page" }))),
      field("Page ID / IG account ID / WhatsApp phone-number ID",
        f.ext = h("input", { required: true })),
      field("Access token", f.token = h("input", { required: true })),
      h("button", { class: "btn", type: "submit" }, "Connect"));
  }
  function facebookReturn() {
    var q = new URLSearchParams(location.search);
    if (!q.has("fb_pending") && !q.has("fb_error")) return;
    history.replaceState(null, "", location.pathname);
    if (q.has("fb_error")) { toast(q.get("fb_error"), true); return; }
    var pendingId = q.get("fb_pending");
    api("GET", "/channels/facebook/pending?pending_id=" +
        encodeURIComponent(pendingId)).then(function (r) {
      var body = h("div", { class: "body" },
        h("p", { class: "muted" }, "Which Page should Jobab answer for?"));
      r.pages.forEach(function (p) {
        body.appendChild(h("button", { class: "btn block", style: "margin:6px 0",
          onclick: function (e) {
            e.target.disabled = true; e.target.textContent = "Connecting…";
            api("POST", "/channels/facebook/confirm",
              { pending_id: pendingId, page_id: p.id }).then(function (r) {
              document.querySelector(".modal-bg").remove();
              toast(r.instagram
                ? "Facebook Page + Instagram (" + r.instagram.name + ") connected ✓"
                : "Facebook Page connected ✓"); load();
            }).catch(function (err) {
              e.target.disabled = false; e.target.textContent = p.name; fail(err);
            });
          } }, p.name));
      });
      modal("Choose your Facebook Page", body, null);
    }).catch(fail);
  }
  load();
  facebookReturn();
};

// ---- settings --------------------------------------------------------------
VIEWS.settings = function (host) {
  api("GET", "/shop/settings").then(function (r) {
    var s = r.settings; var f = {};
    function section(title, inner) {
      return h("div", { class: "card" }, h("h3", {}, title), h("div", { class: "body" }, inner));
    }
    var zonesBox = h("div", {});
    (s.delivery.zones || []).forEach(function (z) { zonesBox.appendChild(zoneRow(z)); });
    function zoneRow(z) {
      var row = h("div", { class: "grid2", style: "margin-bottom:8px;grid-template-columns:2fr 1fr auto" },
        h("input", { class: "z-name", value: z ? z.name : "", placeholder: "Inside Dhaka" }),
        h("input", { class: "z-charge", type: "number", value: z ? z.charge : "", placeholder: "70" }),
        h("button", { class: "btn ghost sm", type: "button",
          onclick: function () { row.remove(); } }, "✕"));
      row.dataset.id = z ? z.id : "";
      return row;
    }
    var form = h("form", { onsubmit: save },
      section("Business", h("div", {},
        field("Shop name", f.name = h("input", { value: r.name })),
        field("About your shop (the AI uses this)",
          f.desc = h("textarea", { rows: 2 }, s.business.description)),
        h("div", { class: "grid2" },
          field("Phone", f.phone = h("input", { value: s.business.phone })),
          field("Opening hours", f.hours = h("input", { value: s.business.hours }))))),
      section("AI assistant", h("div", {},
        field("", f.aiOn = checkbox("Let the AI answer customers", s.ai.enabled)),
        field("Tone", f.tone = h("input", { value: s.ai.tone })),
        field("Extra instructions for the AI",
          f.inst = h("textarea", { rows: 3 }, s.ai.instructions)),
        h("div", { class: "grid2" },
          field("Hold AI orders above (৳, blank = never)",
            f.review = h("input", { type: "number", value: s.ai.review_orders_over || "" })),
          field("Pause AI after a human replies (minutes)",
            f.pause = h("input", { type: "number", value: s.ai.pause_minutes }))),
        field("", f.disclose = checkbox("Tell customers it is an AI if they ask", s.ai.disclose_ai)))),
      section("Delivery", h("div", {},
        h("p", { class: "muted" }, "Name each area and its charge. The AI uses these for totals."),
        zonesBox,
        h("button", { class: "btn ghost sm", type: "button",
          onclick: function () { zonesBox.appendChild(zoneRow(null)); } }, "+ Add zone"),
        field("Free delivery over (৳, blank = never)",
          f.freeOver = h("input", { type: "number", value: s.delivery.free_over || "",
            style: "margin-top:12px" })))),
      section("Payment & policies", h("div", {},
        field("Payment methods", f.pay = h("input", { value: s.payment.methods,
          placeholder: "Cash on delivery, bKash" })),
        field("Return policy", f.returns = h("textarea", { rows: 2 }, s.policies.returns)))),
      section("Comment auto-reply (Facebook & Instagram)", h("div", {},
        field("", f.cAuto = checkbox("Publicly reply to comments on posts", s.comments.auto_reply)),
        field("", f.cAi = checkbox("AI writes the comment reply from your catalogue",
          s.comments.ai_reply)),
        field("", f.cPriv = checkbox("Also send a private message to the commenter",
          s.comments.private_reply)),
        field("Public reply text", f.cPub = h("input", { value: s.comments.public_text })),
        field("Private message text", f.cMsg = h("input", { value: s.comments.private_text })))),
      section("Follow-up (asked but did not order)", h("div", {},
        field("", f.fuOn = checkbox("Send one follow-up message", s.followup.enabled)),
        field("After how many hours (within 24h window)", f.fuHours = h("input",
          { type: "number", min: 1, max: 23, value: s.followup.hours })),
        field("Follow-up text", f.fuText = h("input", { value: s.followup.text })))),
      h("button", { class: "btn", type: "submit", style: "margin-top:4px" }, "Save settings"));
    host.appendChild(form);
    host.appendChild(changePasswordCard());
    host.appendChild(twoFactorCard());

    function save(e) {
      e.preventDefault();
      var zones = Array.prototype.map.call(zonesBox.children, function (row) {
        var name = row.querySelector(".z-name").value.trim();
        if (!name) return null;
        return { id: row.dataset.id || slug(name), name: name,
          charge: parseFloat(row.querySelector(".z-charge").value || 0) };
      }).filter(Boolean);
      var payload = {
        business: Object.assign({}, s.business, { description: f.desc.value,
          phone: f.phone.value, hours: f.hours.value }),
        ai: Object.assign({}, s.ai, { enabled: f.aiOn.checked, tone: f.tone.value,
          instructions: f.inst.value, disclose_ai: f.disclose.checked,
          pause_minutes: parseInt(f.pause.value || 0, 10),
          review_orders_over: f.review.value ? parseFloat(f.review.value) : null }),
        delivery: Object.assign({}, s.delivery, { zones: zones,
          free_over: f.freeOver.value ? parseFloat(f.freeOver.value) : null }),
        payment: Object.assign({}, s.payment, { methods: f.pay.value }),
        policies: Object.assign({}, s.policies, { returns: f.returns.value }),
        comments: { auto_reply: f.cAuto.checked, ai_reply: f.cAi.checked,
          private_reply: f.cPriv.checked,
          public_text: f.cPub.value, private_text: f.cMsg.value },
        followup: { enabled: f.fuOn.checked,
          hours: Math.min(23, Math.max(1, parseInt(f.fuHours.value || 20, 10))),
          text: f.fuText.value },
        orders: s.orders,
      };
      Promise.all([
        api("PUT", "/shop/settings", payload),
        r.name !== f.name.value ? api("PATCH", "/shop/profile", { name: f.name.value }) : null,
      ]).then(function () { toast("Settings saved"); }).catch(fail);
    }
  }).catch(fail);
};

// ---- team ------------------------------------------------------------------
VIEWS.team = function (host) {
  var card = h("div", { class: "card" }, h("h3", {}, "Team"), h("div", { class: "body", id: "team" }));
  host.appendChild(card);
  host.appendChild(h("button", { class: "btn sm", style: "margin-top:14px",
    onclick: addMember }, "+ Add member"));
  function load() {
    api("GET", "/shop/team").then(function (rows) {
      var host2 = clear(document.getElementById("team"));
      var t = h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Name"), h("th", {}, "Email"),
        h("th", {}, "Role"), h("th", {}, ""))));
      var tb = h("tbody");
      rows.forEach(function (m) {
        var roleSel = h("select", { onchange: function () {
          api("PATCH", "/shop/team/" + m.id, { role: roleSel.value })
            .then(function () { toast("Updated"); }).catch(fail);
        } }, ["owner", "moderator", "ads_specialist"].map(function (ro) {
          return h("option", { value: ro, selected: ro === m.role }, ro); }));
        tb.appendChild(h("tr", {}, h("td", {}, m.name), h("td", {}, m.email),
          h("td", {}, roleSel),
          h("td", {}, m.user_id === state.me.user.id ? h("span", { class: "muted" }, "you")
            : h("button", { class: "btn ghost sm", onclick: function () {
              if (!confirm("Remove " + m.email + "?")) return;
              api("DELETE", "/shop/team/" + m.id).then(function () { toast("Removed"); load(); }).catch(fail);
            } }, "Remove"))));
      });
      t.appendChild(tb); host2.appendChild(t);
    }).catch(fail);
  }
  function addMember() {
    var f = {};
    modal("Add team member", h("div", { class: "body" },
      field("Name", f.name = h("input", { required: true })),
      field("Email", f.email = h("input", { type: "email", required: true })),
      field("Temporary password", f.pw = h("input", { value: randomPw() })),
      field("Role", f.role = h("select", {}, ["moderator", "ads_specialist", "owner"].map(function (r) {
        return h("option", { value: r }, r); })))), function (close) {
      api("POST", "/shop/team", { name: f.name.value, email: f.email.value,
        password: f.pw.value, role: f.role.value }).then(function () {
        close(); toast("Added"); load();
      }).catch(fail);
    });
  }
  load();
};

// ---- admin -----------------------------------------------------------------
VIEWS.admin = function (host) {
  var pendingCard = h("div", { class: "card" },
    h("h3", {}, "Pending approvals — new users waiting for you"),
    h("div", { class: "body", id: "pending-users" }, "Loading…"));
  host.appendChild(pendingCard);
  api("GET", "/admin/pending-users").then(function (r) {
    var host2 = clear(document.getElementById("pending-users"));
    if (!r.users.length) { host2.appendChild(h("p", { class: "sub" },
      "No one is waiting. New signups will appear here.")); return; }
    var t = h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "User"),
      h("th", {}, "Shop"), h("th", {}, "Signed up"), h("th", {}, ""))));
    var tb = h("tbody");
    r.users.forEach(function (u) {
      function decide(action, label) {
        return h("button", { class: "btn ghost sm", style: "margin-left:6px",
          onclick: function () {
            api("POST", "/admin/users/" + u.id + "/" + action)
              .then(function () { toast(label); go("admin"); }).catch(fail);
          } }, label);
      }
      tb.appendChild(h("tr", {},
        h("td", {}, (u.name || "") + " (" + u.email + ")"),
        h("td", {}, u.shop_name || "—"),
        h("td", {}, when(u.created_at)),
        h("td", {}, decide("approve", "Approve"), decide("reject", "Reject"))));
    });
    t.appendChild(tb); host2.appendChild(t);
  }).catch(fail);
  api("GET", "/admin/overview").then(function (o) {
    var tiles = h("div", { class: "tiles" });
    [["Shops", o.shops, "shop"], ["Active", o.active_shops, "bolt"],
      ["Orders 30d", o.orders_30d, "orders"],
      ["AI replies 30d", o.ai_replies_30d, "spark"]].forEach(function (d) {
      tiles.appendChild(h("div", { class: "tile" },
        h("div", { class: "k" }, svgEl(d[2]), d[0]),
        h("div", { class: "v" }, String(d[1]))));
    });
    host.appendChild(tiles);
  }).catch(fail);
  var card = h("div", { class: "card" }, h("h3", {}, "Platform Admin — all client shops"), h("div", { class: "body", id: "shops" }));
  host.appendChild(card);
  api("GET", "/admin/shops").then(function (r) {
    var host2 = clear(document.getElementById("shops"));
    var t = h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Shop"), h("th", {}, "Owner"),
      h("th", {}, "Plan"), h("th", {}, "Credits"), h("th", {}, "Status"),
      h("th", {}, ""))));
    var tb = h("tbody");
    r.shops.forEach(function (s) {
      tb.appendChild(h("tr", {}, h("td", {}, s.name), h("td", {}, s.owner_email),
        h("td", {}, s.plan),
        h("td", {}, s.credits_left + " / " + s.credits_total),
        h("td", {}, s.is_active ? h("span", { class: "tag ok" }, "active")
          : h("span", { class: "tag bad" }, "inactive")),
        h("td", {}, h("button", { class: "btn ghost sm", style: "margin-right:6px",
          onclick: function () {
            api("POST", "/admin/shops/" + s.id + "/active",
              { is_active: !s.is_active })
              .then(function () { toast(s.is_active ? "Shop deactivated" : "Shop activated");
                go("admin"); }).catch(fail);
          } }, s.is_active ? "Deactivate" : "Activate"),
          h("button", { class: "btn ghost sm", style: "margin-right:6px", onclick: function () {
            showShopChannels(s, r.shops);
          } }, "Channels"),
          h("button", { class: "btn ghost sm", onclick: function () {
          var amt = prompt("Add how many credits?", "1000");
          if (!amt) return;
          api("POST", "/admin/shops/" + s.id + "/credits", { amount: parseInt(amt, 10) })
            .then(function () { toast("Added"); go("admin"); }).catch(fail);
        } }, "Add credits"))));
    });
    t.appendChild(tb); host2.appendChild(t);
  }).catch(fail);
};


function showShopChannels(shop, allShops) {
  api("GET", "/admin/shops/" + shop.id + "/channels").then(function (r) {
    var body = h("div");
    if (!r.channels.length) body.appendChild(h("p", { class: "sub" }, "No channels connected."));
    r.channels.forEach(function (ch) {
      var row = h("div", { style: "display:flex;gap:8px;align-items:center;margin:8px 0;flex-wrap:wrap" },
        h("span", {}, ch.type + " — " + (ch.name || ch.external_id) + (ch.is_active ? "" : " (inactive)")));
      var sel = h("select", { class: "input", style: "max-width:220px" });
      allShops.filter(function (x) { return x.id !== shop.id; }).forEach(function (x) {
        sel.appendChild(h("option", { value: x.id }, "Move to " + x.name));
      });
      // In-page two-step confirm (native confirm() is auto-cancelled by
      // some automated browsers, which silently blocked Move).
      function armable(label, cls, message, action) {
        var note = h("span", { class: "sub", style: "display:none;width:100%" });
        var btn = h("button", { class: cls, onclick: function () {
          if (btn.dataset.armed) { action(); return; }
          btn.dataset.armed = "1";
          btn.textContent = "Confirm " + label.toLowerCase() + "?";
          note.textContent = message();
          note.style.display = "block";
          setTimeout(function () {
            delete btn.dataset.armed;
            btn.textContent = label;
            note.style.display = "none";
          }, 8000);
        } }, label);
        return [btn, note];
      }
      if (sel.children.length) {
        row.appendChild(sel);
        armable("Move", "btn sm", function () {
          var target = allShops.find(function (x) { return x.id === sel.value; });
          return "Move " + (ch.name || ch.type) + " (with linked Instagram) from " +
            shop.name + " to " + target.name + "? Chats move with it. Click Confirm move to proceed.";
        }, function () {
          api("POST", "/admin/channels/" + ch.id + "/move", { target_shop_id: sel.value })
            .then(function () { toast("Channel moved"); go("admin"); }).catch(fail);
        }).forEach(function (n) { row.appendChild(n); });
      }
      armable("Disconnect", "btn ghost sm", function () {
        return "Disconnect " + (ch.name || ch.type) +
          "? History stays, Page can reconnect elsewhere. Click Confirm disconnect to proceed.";
      }, function () {
        api("POST", "/admin/channels/" + ch.id + "/disconnect")
          .then(function () { toast("Disconnected"); go("admin"); }).catch(fail);
      }).forEach(function (n) { row.appendChild(n); });
      body.appendChild(row);
    });
    modal("Channels — " + shop.name, body, null);
  }).catch(fail);
}

// ---- shared UI -------------------------------------------------------------
function modal(title, bodyNode, onSave, extraFoot) {
  var bg = h("div", { class: "modal-bg", onclick: function (e) {
    if (e.target === bg) bg.remove(); } });
  function close() { bg.remove(); }
  var foot = h("div", { class: "foot" },
    (extraFoot || []), h("span", { class: "spacer" }),
    h("button", { class: "btn ghost", onclick: close }, "Cancel"),
    onSave ? h("button", { class: "btn", onclick: function () { onSave(close); } }, "Save") : null);
  bg.appendChild(h("div", { class: "modal" }, h("h3", {}, title), bodyNode, foot));
  document.body.appendChild(bg);
}
function checkbox(label, checked) {
  var input = h("input", { type: "checkbox" });
  input.checked = !!checked;
  var wrap = h("label", { style: "display:flex;gap:8px;align-items:center;cursor:pointer" },
    input, h("span", {}, label));
  Object.defineProperty(wrap, "checked", { get: function () { return input.checked; } });
  return wrap;
}
function debounce(fn, ms) {
  var t; return function () { clearTimeout(t); t = setTimeout(fn, ms); };
}
function slug(s) { return s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "zone"; }
function randomPw() { return "Jb-" + Math.random().toString(36).slice(2, 10); }
