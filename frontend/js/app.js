import { api, ApiError, events, getSession, loadSession, saveSession, clearSession } from "./api.js";
import { LANGS, getLang, setLang, t } from "./i18n.js";
import { kvGet, kvSet, queueAll, rawReadAll, wipe } from "./db.js";
import { initVault, hasPinEnabled, isVaultLocked, lockVault, unlockWithPin, enablePin, disablePin, resetVaultState } from "./crypto.js";
import { bus, state, startSync, refreshCounts, refreshFromServer, syncNow } from "./sync.js";
import { h, clear, confirmDialog, toast, initTabGlide, skeletonPage, withProgress } from "./ui.js";
import * as A from "./views-asha.js";
import * as O from "./views-officer.js";
import { statusPage } from "./views-public.js";

const root = document.getElementById("app");
const ctx = { user: null, lastResult: null, installPrompt: null, go: (p) => { location.hash = "#" + p; }, render: () => route() };

const OFFICER_TABS = [["/queue", "Review queue"], ["/referred", "Referred"], ["/reviewed", "Reviewed"], ["/watch", "Watchlist"], ["/audit", "Audit"], ["/stats", "Stats"]];
const ASHA_TABS = [["/", "nav_home"], ["/women", "nav_women"], ["/sync", "nav_sync"]];

// ------------------------------------------------------------------------------------- shell
function chip() {
  const pending = state.pending + state.failed;
  const c = h("span", { class: "conn " + (state.online ? "on" : "off"), id: "conn" }, state.online ? t("online") : t("offline"), pending ? " · " + t("pending_n", { n: pending }) : "");
  return c;
}
function openPasswordDialog() {
  const cur = h("input", { class: "input", type: "password", autocomplete: "current-password" });
  const nw = h("input", { class: "input", type: "password", autocomplete: "new-password", minlength: 8 });
  const err = h("p", { class: "error", role: "alert" });
  const dlg = h("dialog", { class: "dialog" },
    h("h2", null, t("change_pw")),
    h("label", { class: "field" }, h("span", { class: "field-label" }, t("pw_current")), cur),
    h("label", { class: "field" }, h("span", { class: "field-label" }, t("pw_new")), nw),
    err,
    h("div", { class: "row" },
      h("button", { class: "btn btn-quiet", onclick: () => dlg.close() }, t("cancel")),
      h("button", { class: "btn btn-primary", onclick: async () => {
        err.textContent = "";
        if (nw.value.length < 8) { err.textContent = t("pw_new"); return; }
        try {
          await api("/api/auth/password", { method: "POST", body: { current_password: cur.value, new_password: nw.value } });
          dlg.close(); toast(t("pw_saved"), "ok");
        } catch (e) { err.textContent = e.message; }
      } }, t("save"))));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}

function header() {
  const user = ctx.user;
  return h("header", { class: "top no-print" },
    h("a", { href: "#/", class: "brand" }, h("img", { src: "/icons/icon-192.png", alt: "", width: 28, height: 28 }), user && user.role !== "asha" ? "ASHA Saathi · PHC" : t("app_name")),
    user?.role === "asha" || !user ? h("div", { class: "langs", role: "group", "aria-label": "Language" }, LANGS.map(([l, n]) => h("button", { class: "lang" + (getLang() === l ? " on" : ""), onclick: () => { setLang(l); route(); } }, n))) : null,
    ctx.installPrompt ? h("button", { class: "btn btn-quiet signout", onclick: async () => {
      const p = ctx.installPrompt; ctx.installPrompt = null;
      await p.prompt(); await p.userChoice.catch(() => {}); route();
    } }, t("install_app")) : null,
    user ? h("button", { class: "btn btn-quiet signout", onclick: openPasswordDialog }, t("change_pw")) : null,
    user?.role === "asha" && !isVaultLocked() ? h("button", { class: "btn btn-quiet signout", onclick: openPinDialog }, (hasPinEnabled() ? "🔒 " : "") + t("pin_btn")) : null,
    user ? h("button", { class: "btn btn-quiet signout", onclick: signOut }, t("sign_out")) : null,
    user?.role === "asha" ? chip() : null);
}
function openPinDialog() {
  const pinIn = h("input", { class: "input num", type: "password", inputmode: "numeric", maxlength: 6, placeholder: "••••", "aria-label": t("pin_enter") });
  const err = h("p", { class: "error", role: "alert" });
  const active = hasPinEnabled();
  const dlg = h("dialog", { class: "dialog" },
    h("h2", null, t("pin_title")),
    h("p", { class: "muted small" }, t("pin_hint")),
    h("label", { class: "field" }, h("span", { class: "field-label" }, t("pin_enter")), pinIn),
    err,
    h("div", { class: "row" },
      h("button", { class: "btn btn-quiet", onclick: () => { dlg.close(); dlg.remove(); } }, t("cancel")),
      active ? h("button", { class: "btn btn-secondary", onclick: () => { dlg.close(); dlg.remove(); lockVault(); route(); } }, t("pin_lock_now")) : null,
      active ? h("button", { class: "btn btn-danger-quiet", style: "margin-top:0", onclick: async () => { await disablePin(); dlg.close(); dlg.remove(); toast(t("pin_removed"), "ok"); route(); } }, t("pin_remove")) : null,
      h("button", { class: "btn btn-primary", onclick: async () => {
        err.textContent = "";
        const val = pinIn.value.trim();
        if (!/^\d{4,6}$/.test(val)) { err.textContent = t("pin_bad"); return; }
        await enablePin(val);
        dlg.close();
        dlg.remove();
        toast(t("pin_saved"), "ok");
        route();
      } }, t("save"))));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}
function unlockView() {
  const pinIn = h("input", { class: "input num", type: "password", inputmode: "numeric", maxlength: 6, placeholder: "••••", "aria-label": t("pin_enter") });
  const err = h("p", { class: "error", role: "alert" });
  const submit = async () => {
    err.textContent = "";
    if (await unlockWithPin(pinIn.value.trim())) {
      await refreshCounts();
      syncNow();
      route();
    } else {
      err.textContent = t("wrong_pin");
    }
  };
  const submitBtn = h("button", { class: "btn btn-primary btn-xl", onclick: () => withProgress(submitBtn, submit) }, t("unlock"));
  pinIn.addEventListener("keydown", (e) => { if (e.key === "Enter") withProgress(submitBtn, submit); });
  return h("section", { class: "page login" },
    h("h1", null, "🔒 " + t("vault_locked_title")),
    h("p", { class: "muted" }, t("vault_locked_hint")),
    h("label", { class: "field" }, h("span", { class: "field-label" }, t("pin_enter")), pinIn),
    err,
    submitBtn,
    h("a", { class: "btn btn-danger btn-xl", href: "tel:108" }, t("call_108")));
}
function nav() {
  if (!ctx.user || (ctx.user.role === "asha" && isVaultLocked())) return null;
  const path = location.hash.slice(1) || "/";
  if (ctx.user.role === "asha") return h("nav", { class: "bottom no-print" }, ASHA_TABS.map(([p, k]) => h("a", { href: "#" + p, class: path === p ? "on" : "" }, t(k) + (p === "/sync" && state.pending + state.failed ? ` (${state.pending + state.failed})` : ""))));
  const tabs = ctx.user.role === "admin" ? [...OFFICER_TABS, ["/outbox", "SMS outbox"], ["/simulator", "Phone Sim"], ["/admin", "Admin"]] : OFFICER_TABS;
  return initTabGlide(h("nav", { class: "tabs no-print" }, tabs.map(([p, label]) => h("a", { href: "#" + p, class: path === p ? "on" : "" }, label))));
}
function paint(body, isSkel = false) {
  if (!isSkel && body?.classList && !body.classList.contains("page-enter")) body.classList.add("page-enter");
  const nodes = [header(), ctx.user ? nav() : null, h("main", { id: "main" }, body), ctx.user?.role === "asha" ? h("div", { class: "bottom-space no-print" }) : null].filter(Boolean);
  clear(root).append(...nodes);
  window.scrollTo(0, 0);
}

async function signOut() {
  const q = isVaultLocked() ? [{ locked: true }] : await queueAll();
  if (q.length && !(await confirmDialog({ title: t("sign_out") + "?", body: (isVaultLocked() ? t("vault_locked_hint") : t("pending_n", { n: q.length }) + ". ") + t("session_expired"), confirmLabel: t("sign_out") }))) return;
  await clearSession();
  if (!q.length || isVaultLocked()) { await wipe(); await resetVaultState(); } // leave no health data on a shared phone
  ctx.user = null;
  ctx.go("/login");
}

// ------------------------------------------------------------------------------------- login
function loginView() {
  const u = h("input", { class: "input", autocomplete: "username", autocapitalize: "none", "aria-label": t("username") });
  const p = h("input", { class: "input", type: "password", autocomplete: "current-password", "aria-label": t("password") });
  const err = h("p", { class: "error", role: "alert" });
  const go = async () => {
    err.textContent = "";
    try {
      const r = await api("/api/auth/login", { method: "POST", body: { username: u.value.trim(), password: p.value }, auth: false });
      const owner = await kvGet("owner");
      if (owner && owner !== r.user.id && (await rawReadAll("queue")).length) { err.textContent = "Unsent records from another user are on this phone. Ask them to sign in and send first."; return; }
      if (owner && owner !== r.user.id) { await wipe(); await resetVaultState(); }
      await kvSet("owner", r.user.id);
      await saveSession(r); ctx.user = r.user;
      if (r.user.role !== "asha") setLang("en");
      if (r.user.role === "asha") { await refreshFromServer(); startSync(); }
      const target = r.user.role === "asha" ? "/" : "/queue";
      if (location.hash === "#" + target) route(); else ctx.go(target);
    } catch (e) { err.textContent = e.network ? t("voice_offline") : e.status === 429 ? e.message : t("wrong_login"); }
  };
  const signInBtn = h("button", { class: "btn btn-primary btn-xl", onclick: () => withProgress(signInBtn, go) }, t("sign_in"));
  p.addEventListener("keydown", (e) => { if (e.key === "Enter") withProgress(signInBtn, go); });
  return h("section", { class: "page login" }, h("h1", null, t("app_name")), h("p", { class: "muted" }, t("tagline")),
    h("label", { class: "field" }, h("span", { class: "field-label" }, t("username")), u), h("label", { class: "field" }, h("span", { class: "field-label" }, t("password")), p), err,
    signInBtn,
    h("p", null, h("a", { href: "#/status", class: "link" }, t("check_status_link"))));
}

// ------------------------------------------------------------------------------------- router
let routeSeq = 0;
async function route() {
  const seq = ++routeSeq;
  O.stopTimers();
  const hash = location.hash.slice(1) || "/";
  const [, seg, arg] = hash.split("/");
  const path = "/" + (seg || "");
  try {
    if (path === "/status") return paint(statusPage(ctx));
    if (!ctx.user) { if (path !== "/login") return ctx.go("/login"); return paint(loginView()); }
    const asha = ctx.user.role === "asha";
    if (asha && isVaultLocked()) return paint(unlockView());
    let view;
    if (asha) {
      view = ({ "/": () => A.home(ctx), "/women": () => A.womenList(ctx), "/woman": () => A.womanDetail(ctx, arg), "/register": () => A.register(ctx),
        "/visit": () => A.visitForm(ctx, arg), "/result": () => A.result(ctx), "/sync": () => A.syncPage(ctx) })[path];
    } else {
      view = ({ "/": () => O.queue(ctx, "pending"), "/queue": () => O.queue(ctx, "pending"), "/referred": () => O.queue(ctx, "approved"), "/reviewed": () => O.queue(ctx, "rejected"),
        "/watch": () => O.watchlist(), "/audit": () => O.auditView(), "/stats": () => O.stats(),
        "/outbox": () => (ctx.user.role === "admin" ? O.outbox(ctx) : O.queue(ctx, "pending")),
        "/simulator": () => (ctx.user.role === "admin" ? O.simulatorView() : O.queue(ctx, "pending")),
        "/admin": () => (ctx.user.role === "admin" ? O.adminView(ctx) : O.queue(ctx, "pending")) })[path];
    }
    if (!view) return ctx.go("/");
    paint(skeletonPage(!asha), true);
    const body = await view();
    if (seq === routeSeq) paint(body);
    else O.stopTimers();
  } catch (e) {
    console.error(e);
    if (seq === routeSeq) paint(h("section", { class: "page" }, h("p", { class: "error" }, e instanceof ApiError && !e.network ? e.message : t("error_generic"))));
  }
}

// ------------------------------------------------------------------------------------- boot
events.addEventListener("unauthorized", async () => {
  if (!ctx.user) return;
  await clearSession(); ctx.user = null; toast(t("session_expired"), "err"); ctx.go("/login"); route();
});
bus.addEventListener("change", () => {
  const c = document.getElementById("conn");
  if (c && ctx.user?.role === "asha") c.replaceWith(chip());
  const sync = document.querySelector("nav.bottom a[href='#/sync']");
  if (sync) sync.textContent = t("nav_sync") + (state.pending + state.failed ? ` (${state.pending + state.failed})` : "");
});
// fresh data arrived: redraw list-style screens only, never a form someone may be typing into
bus.addEventListener("data", () => { if (ctx.user && ["", "women", "sync", "woman", "result"].includes((location.hash.slice(1) || "/").split("/")[1] || "")) route(); });
window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); ctx.installPrompt = e; if (ctx.user?.role === "asha" || !ctx.user) route(); });
window.addEventListener("hashchange", route);

let lastActivity = Date.now();
["pointerdown", "keydown"].forEach((ev) => window.addEventListener(ev, () => { lastActivity = Date.now(); }, { passive: true }));
setInterval(() => {
  const idleMs = Number(localStorage.getItem("idle_lock_ms")) || 300000;
  if (ctx.user?.role === "asha" && hasPinEnabled() && !isVaultLocked() && Date.now() - lastActivity >= idleMs) {
    if (lockVault()) route();
  }
}, 5000);

(async () => {
  document.documentElement.lang = getLang();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  await initVault();
  const s = await loadSession();
  if (s) {
    ctx.user = s.user;
    if (s.user.role !== "asha") setLang("en");
    else if (!isVaultLocked()) startSync();
    try { ctx.user = await api("/api/auth/me"); } catch (e) { if (e instanceof ApiError && !e.network && e.status === 401) { ctx.user = null; } }
  }
  await refreshCounts();
  route();
})();
