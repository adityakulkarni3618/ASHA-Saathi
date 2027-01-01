import { api, ApiError, events, getSession, loadSession, saveSession, clearSession } from "./api.js";
import { LANGS, getLang, setLang, t, initI18n } from "./i18n.js";
import { kvGet, kvSet, queueAll, rawReadAll, wipe } from "./db.js";
import { initVault, hasPinEnabled, isVaultLocked, lockVault, unlockWithPin, enablePin, disablePin, resetVaultState } from "./crypto.js";
import { bus, state, startSync, refreshCounts, refreshFromServer, syncNow } from "./sync.js";
import { h, clear, confirmDialog, toast, initTabGlide, skeletonPage, withProgress, playBiometricSequence, uiIcon, ashaHeroVector } from "./ui.js?v=33";
import * as A from "./views-asha.js";
import * as O from "./views-officer.js";
import { statusPage } from "./views-public.js";
import { hasPlatformBiometric, enrollPasskey, verifyPasskey, listPasskeys, deletePasskey } from "./webauthn.js";

const root = document.getElementById("app");
const ctx = { user: null, lastResult: null, installPrompt: null, go: (p) => { location.hash = "#" + p; }, render: () => route() };

const OFFICER_TABS = [["/queue", "Review queue"], ["/referred", "Referred"], ["/fru", "FRU Desk"], ["/reviewed", "Reviewed"], ["/watch", "Watchlist"], ["/audit", "Audit"], ["/stats", "Stats"]];
const FRU_TABS = [["/fru", "FRU Desk"]];
const ASHA_TABS = [["/", "nav_home", "home"], ["/beat", "nav_beat", "map"], ["/women", "nav_women", "users"], ["/sync", "nav_sync", "sync"]];

function getTheme() {
  const saved = typeof localStorage !== "undefined" && localStorage.getItem("theme");
  if (saved === "dark" || saved === "light") return saved;
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
function applyTheme(mode) {
  const m = mode === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = m;
  try { localStorage.setItem("theme", m); } catch {}
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", m === "dark" ? "#0e2226" : "#0b5d51");
  return m;
}
applyTheme(getTheme());

function getLowData() {
  const saved = typeof localStorage !== "undefined" && localStorage.getItem("lowdata");
  if (saved === "1" || saved === "0") return saved === "1";
  const c = typeof navigator !== "undefined" && navigator.connection;
  return Boolean(c?.saveData || /2g/i.test(c?.effectiveType || ""));
}
function applyLowData(on) {
  document.documentElement.dataset.lowdata = on ? "1" : "0";
  try { localStorage.setItem("lowdata", on ? "1" : "0"); } catch {}
  return on;
}
applyLowData(getLowData());

// ------------------------------------------------------------------------------------- shell
function chip() {
  const pending = state.pending + state.failed;
  const label = (state.online ? t("online") : t("offline")) + (pending ? " · " + t("pending_n", { n: pending }) : "");
  return h("span", { class: "conn " + (state.online ? "on" : "off"), id: "conn", title: label, "aria-label": label },
    h("span", { class: "conn-dot", "aria-hidden": "true" }),
    pending ? h("span", { class: "conn-count" }, String(pending)) : null);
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
      h("button", { type: "button", class: "btn btn-quiet", onclick: () => { dlg.close(); dlg.remove(); } }, t("cancel")),
      h("button", { type: "button", class: "btn btn-primary", onclick: (e) => withProgress(e.currentTarget, async () => {
        err.textContent = "";
        if (nw.value.length < 8) { err.textContent = t("pw_new"); return; }
        try {
          const pwRes = await api("/api/auth/password", { method: "POST", body: { current_password: cur.value, new_password: nw.value } });
          if (pwRes?.token) {
            const curSess = await getSession();
            if (curSess) await saveSession({ ...curSess, token: pwRes.token });
            const bp = await kvGet("bio_pairing").catch(() => null);
            if (bp?.user?.id === ctx.user?.id) await kvSet("bio_pairing", { ...bp, token: pwRes.token });
          }
          dlg.close(); dlg.remove(); toast(t("pw_saved"), "ok");
        } catch (errRes) { err.textContent = errRes.message; }
      }) }, t("save"))));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}

async function openProfileDialog() {
  const u = ctx.user;
  if (!u) return;
  const bioPaired = await kvGet("bio_pairing").catch(() => null);
  const roleKey = u.role === "asha" ? "role_asha" : (u.role === "officer" ? "role_officer" : (u.role === "fru_staff" ? "role_fru_staff" : "role_admin"));
  const initial = (u.full_name || u.username || "?").trim().charAt(0).toUpperCase();
  const langSelect = h("select", {
    class: "input",
    "aria-label": t("lang_label"),
    onchange: async (e) => {
      const lang = e.target.value;
      setLang(lang);
      if (navigator.onLine) {
        try {
          ctx.user = await api("/api/auth/profile", { method: "PATCH", body: { language: lang } });
          const cur = await getSession();
          if (cur) await saveSession({ ...cur, user: ctx.user });
        } catch {}
      }
      toast(t("profile_saved"), "ok");
      dlg.close();
      dlg.remove();
      route();
    },
  }, LANGS.map(([k, l]) => h("option", { value: k, selected: (u.language || getLang()) === k }, l)));

  const enrollFaceFromProfile = async () => {
    dlg.close();
    dlg.remove();
    const res = await playBiometricSequence({
      realFace: true,
      onFaceCaptured: async (vectors) => {
        const cur = await getSession();
        const prev = await kvGet("bio_pairing").catch(() => null);
        const keepPasskey = prev?.user?.id === cur?.user?.id ? prev?.passkeyId : null;
        if (cur?.token && cur?.user) await kvSet("bio_pairing", { ...cur, faceVecs: vectors, ...(keepPasskey ? { passkeyId: keepPasskey } : {}) });
      },
    });
    if (res?.ok) {
      toast(t("bio_enrolled_ok"), "ok");
    } else if (res?.reason !== "cancelled") {
      const msgKey = res?.reason === "cam_denied" ? "bio_cam_denied" : (res?.reason === "cam_unavailable" ? "bio_cam_unavail" : "bio_no_face");
      toast(t(msgKey), "err");
    }
    openProfileDialog();
  };

  const enrollPasskeyFromProfile = async () => {
    const pk = await enrollPasskey(u);
    if (pk.ok) {
      const cur = await getSession();
      const prev = await kvGet("bio_pairing").catch(() => null);
      const keepVecs = prev?.user?.id === u.id ? prev?.faceVecs : null;
      if (cur?.token && cur?.user) {
        await kvSet("bio_pairing", { ...cur, passkeyId: pk.credentialId, ...(keepVecs ? { faceVecs: keepVecs } : {}) });
      }
      toast(t("bio_passkey_ok"), "ok");
      dlg.close(); dlg.remove(); openProfileDialog();
    } else if (pk.reason !== "cancelled") {
      toast(t("error_generic"), "err");
    }
  };

  const [platBioAvail, passkeys] = await Promise.all([
    hasPlatformBiometric(),
    navigator.onLine ? listPasskeys() : Promise.resolve([]),
  ]);
  const isPaired = bioPaired?.user?.id === u.id;
  const hasFaceVecs = isPaired && Array.isArray(bioPaired?.faceVecs) && bioPaired.faceVecs.length > 0;
  const hasPasskey = (isPaired && Boolean(bioPaired?.passkeyId)) || passkeys.length > 0;
  const lowDataOn = getLowData();
  const bioRow = h("div", { style: "display:flex;flex-direction:column;gap:.5rem;width:100%" },
    h("div", { class: "row", style: "justify-content:space-between;align-items:center" },
      h("span", { class: hasFaceVecs || hasPasskey ? "small ok" : "small muted" },
        hasFaceVecs ? "✓ " + t("bio_face_ready") : (hasPasskey ? "✓ " + t("bio_passkey_ready") : (isPaired ? "✓ " + t("bio_linked") : t("bio_not_linked")))),
      isPaired ? h("button", { type: "button", class: "btn btn-quiet", onclick: async () => {
        await kvSet("bio_pairing", null);
        toast(t("bio_unlinked_msg"), "ok");
        dlg.close(); dlg.remove(); openProfileDialog();
      } }, t("bio_unlink")) : null),
    passkeys.length ? h("div", { class: "stack", style: "gap:.35rem" }, passkeys.map((pk) =>
      h("div", { class: "row", style: "justify-content:space-between;align-items:center;margin:0" },
        h("span", { class: "small muted" }, `🔑 ${pk.device_label}`),
        h("button", { type: "button", class: "btn btn-quiet", onclick: async () => {
          try {
            await deletePasskey(pk.id);
            const bp = await kvGet("bio_pairing").catch(() => null);
            if (bp?.passkeyId === pk.credential_id) await kvSet("bio_pairing", { ...bp, passkeyId: null });
            toast(t("bio_removed_ok"), "ok");
            dlg.close(); dlg.remove(); openProfileDialog();
          } catch {}
        } }, t("bio_remove_btn"))))) : null,
    h("button", { type: "button", class: "btn btn-secondary", onclick: enrollFaceFromProfile }, "📷 " + t("bio_enroll_btn")),
    platBioAvail ? h("button", { type: "button", class: "btn btn-secondary", onclick: enrollPasskeyFromProfile }, "🔐 " + t("bio_passkey_btn")) : null);

  const dlg = h("dialog", { class: "dialog" },
    h("h2", null, t("profile_title")),
    h("div", { class: "profile-head" },
      h("div", { class: "profile-avatar" }, initial),
      h("div", null,
        h("h2", { style: "margin:0" }, u.full_name || u.username),
        h("div", { class: "muted small mono" }, "@" + u.username),
        h("span", { class: "profile-role-badge" }, t(roleKey)))),
    h("div", { class: "profile-grid" },
      h("div", { class: "profile-item" }, h("span", null, t("assigned_phc")), h("strong", null, u.phc?.name || "All PHCs")),
      h("div", { class: "profile-item" }, h("span", null, t("block_district")), h("strong", null, [u.phc?.block, u.phc?.district].filter(Boolean).join(", ") || "–")),
      h("div", { class: "profile-item" }, h("span", null, t("phone_label")), h("strong", { class: "mono" }, u.phone_masked || "–")),
      h("div", { class: "profile-item" }, h("span", null, t("lang_label")), langSelect)),
    h("label", { class: "choice", style: "margin-bottom:.65rem" },
      h("input", { type: "checkbox", checked: lowDataOn, onchange: (e) => {
        const next = applyLowData(e.target.checked);
        toast(next ? t("low_data_on") : t("low_data_off"), "ok");
      } }),
      h("span", null, `${t("low_data_label")} (${lowDataOn ? t("low_data_on") : t("low_data_off")})`)),
    h("div", { class: "card", style: "padding:.65rem .8rem;margin:0 0 .85rem;box-shadow:none" }, bioRow),
    h("div", { class: "profile-actions" },
      h("button", { type: "button", class: "btn btn-secondary", onclick: () => { dlg.close(); dlg.remove(); openPasswordDialog(); } }, "🔑 " + t("change_pw")),
      u.role === "asha" && !isVaultLocked() ? h("button", { type: "button", class: "btn btn-secondary", onclick: () => { dlg.close(); dlg.remove(); openPinDialog(); } }, "🔒 " + t("pin_btn")) : null,
      h("button", { type: "button", class: "btn btn-quiet", onclick: (e) => withProgress(e.currentTarget, async () => {
        try {
          const r = await api("/api/auth/logout-all", { method: "POST" });
          if (r?.token) {
            const curSess = await getSession();
            if (curSess) await saveSession({ ...curSess, token: r.token });
            const bp = await kvGet("bio_pairing").catch(() => null);
            if (bp?.user?.id === u.id) await kvSet("bio_pairing", { ...bp, token: r.token });
          }
          toast(t("sessions_revoked_ok"), "ok");
        } catch (ex) { toast(ex.network ? t("voice_offline") : ex.message, "err"); }
      }) }, "🛡️ " + t("logout_others_btn")),
      h("button", { type: "button", class: "btn btn-danger-quiet", onclick: () => { dlg.close(); dlg.remove(); signOut(false); } }, t("sign_out"))),
    h("div", { class: "row", style: "margin-top:.75rem" },
      h("button", { type: "button", class: "btn btn-quiet", onclick: () => { dlg.close(); dlg.remove(); } }, t("close"))));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}

let closeHeaderMenus = null;
function bindHeaderMenuDismiss() {
  if (closeHeaderMenus) return;
  closeHeaderMenus = () => document.querySelectorAll(".hdr-menu:not([hidden])").forEach((m) => (m.hidden = true));
  document.addEventListener("click", (e) => {
    if (!e.target?.closest?.(".hdr-pop-wrap")) closeHeaderMenus();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeHeaderMenus(); });
}

function header() {
  bindHeaderMenuDismiss();
  const user = ctx.user;
  const curLang = getLang();
  const curCode = curLang.toUpperCase();
  const dark = getTheme() === "dark";
  const shortName = user ? (user.full_name || user.username).split(/\s+/)[0] : "";
  const pending = state.pending + state.failed;

  const langMenu = h("div", { class: "hdr-menu", hidden: true },
    LANGS.map(([code, label]) =>
      h("button", {
        type: "button",
        class: "hdr-menu-item" + (curLang === code ? " on" : ""),
        onclick: () => { langMenu.hidden = true; setLang(code); route(); },
      }, h("span", { class: "mono small", style: "opacity:.72" }, code.toUpperCase()), label)));

  const navMenu = h("div", { class: "hdr-menu", hidden: true },
    user?.role === "asha" ? h("div", { class: "hdr-menu-status" },
      h("span", { class: "conn-dot" + (state.online ? " on" : " off") }),
      h("span", null, (state.online ? t("online") : t("offline")) + (pending ? " · " + t("pending_n", { n: pending }) : ""))) : null,
    user ? h("button", { type: "button", class: "hdr-menu-item btn-profile", onclick: () => { navMenu.hidden = true; openProfileDialog(); } }, uiIcon("user"), shortName + " · " + t("profile_title")) : null,
    user?.role === "asha" && !isVaultLocked() ? h("button", { type: "button", class: "hdr-menu-item", onclick: () => { navMenu.hidden = true; openPinDialog(); } }, uiIcon("lock"), t("pin_btn")) : null,
    ctx.installPrompt ? h("button", { type: "button", class: "hdr-menu-item", onclick: async () => {
      navMenu.hidden = true;
      const p = ctx.installPrompt; ctx.installPrompt = null;
      await p.prompt(); await p.userChoice.catch(() => {}); route();
    } }, t("install_app")) : null,
    !user ? h("button", { type: "button", class: "hdr-menu-item", onclick: () => { navMenu.hidden = true; ctx.go("/status"); } }, uiIcon("search"), t("status_short")) : null,
    user ? h("button", { type: "button", class: "hdr-menu-item danger", onclick: () => { navMenu.hidden = true; signOut(false); } }, uiIcon("logout"), t("sign_out")) : null);

  const toggleMenu = (target, other) => {
    const next = target.hidden;
    if (other) other.hidden = true;
    target.hidden = !next;
  };

  return h("header", { class: "top no-print" },
    h("a", { href: "#/", class: "brand" },
      h("img", { src: "/icons/icon-192.png", alt: "", width: 26, height: 26 }),
      h("span", null, user && user.role === "fru_staff" ? "ASHA Saathi · FRU" : (user && user.role !== "asha" ? "ASHA Saathi · PHC" : t("app_name"))),
      user?.role === "asha" ? chip() : null),
    h("div", { class: "hdr-actions" },
      h("button", {
        type: "button",
        class: "hdr-btn hdr-icon btn-theme",
        title: dark ? t("theme_light") : t("theme_dark"),
        "aria-pressed": dark ? "true" : "false",
        "aria-label": dark ? t("theme_light") : t("theme_dark"),
        onclick: () => { applyTheme(dark ? "light" : "dark"); route(); },
      }, uiIcon(dark ? "sun" : "moon")),
      user?.role === "asha" || !user ? h("div", { class: "hdr-pop-wrap" },
        h("button", {
          type: "button",
          class: "hdr-btn hdr-lang lang-cycle",
          title: t("lang_switch"),
          "aria-label": `${t("lang_switch")} (${curCode})`,
          onclick: (e) => { e.stopPropagation(); toggleMenu(langMenu, navMenu); },
        }, h("span", null, curCode), uiIcon("chevron")),
        langMenu) : null,
      user ? h("button", {
        type: "button",
        class: "hdr-btn hdr-icon btn-signout",
        title: t("sign_out"),
        "aria-label": t("sign_out"),
        onclick: () => signOut(false),
      }, uiIcon("logout")) : null,
      h("div", { class: "hdr-pop-wrap" },
        h("button", {
          type: "button",
          class: "hdr-btn hdr-icon btn-menu",
          title: "Menu",
          "aria-label": "Menu",
          onclick: (e) => { e.stopPropagation(); toggleMenu(navMenu, langMenu); },
        }, uiIcon("menu")),
        navMenu)));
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
    h("a", { class: "btn btn-danger btn-xl", href: "tel:108" }, t("call_108")),
    h("button", { type: "button", class: "btn btn-quiet btn-xl", onclick: () => signOut(true) }, t("sign_out_forgot")));
}
function nav() {
  if (!ctx.user || (ctx.user.role === "asha" && isVaultLocked())) return null;
  const path = (location.hash.slice(1) || "/").split("?")[0];
  if (ctx.user.role === "asha") {
    return h("nav", { class: "bottom no-print" }, ASHA_TABS.map(([p, k, ico]) =>
      h("a", { href: "#" + p, class: path === p ? "on" : "" },
        uiIcon(ico),
        h("span", { class: "nav-label" }, t(k) + (p === "/sync" && state.pending + state.failed ? ` (${state.pending + state.failed})` : "")))));
  }
  const tabs = ctx.user.role === "fru_staff" ? FRU_TABS : (ctx.user.role === "admin" ? [...OFFICER_TABS, ["/outbox", "SMS outbox"], ["/simulator", "Phone Sim"], ["/admin", "Admin"]] : OFFICER_TABS);
  return initTabGlide(h("nav", { class: "tabs no-print" }, tabs.map(([p, label]) => h("a", { href: "#" + p, class: path === p ? "on" : "" }, label))));
}
function paint(body, isSkel = false) {
  if (!isSkel && body?.classList && !body.classList.contains("page-enter")) body.classList.add("page-enter");
  const nodes = [header(), ctx.user ? nav() : null, h("main", { id: "main" }, body), ctx.user?.role === "asha" ? h("div", { class: "bottom-space no-print" }) : null].filter(Boolean);
  clear(root).append(...nodes);
  window.scrollTo(0, 0);
}

async function signOut(clearAll = false) {
  const q = isVaultLocked() ? [{ locked: true }] : await queueAll();
  if (q.length && !(await confirmDialog({ title: t("sign_out") + "?", body: (isVaultLocked() ? t("vault_locked_hint") : t("pending_n", { n: q.length }) + ". ") + t("session_expired"), confirmLabel: t("sign_out") }))) return;
  const bio = clearAll ? null : await kvGet("bio_pairing");
  await clearSession();
  if (!q.length || isVaultLocked() || clearAll) {
    await wipe();
    await resetVaultState();
    if (bio) await kvSet("bio_pairing", bio);
  } // leave no health data on a shared phone
  ctx.user = null;
  ctx.go("/login");
}

// ------------------------------------------------------------------------------------- login
function loginView() {
  const u = h("input", { autocomplete: "username", autocapitalize: "none", placeholder: t("username"), "aria-label": t("username") });
  const p = h("input", { type: "password", autocomplete: "current-password", placeholder: t("password"), "aria-label": t("password") });
  let showPw = false;
  const eyeBtn = h("button", {
    type: "button",
    class: "eye-btn",
    "aria-label": t("show_pw"),
    onclick: () => {
      showPw = !showPw;
      p.type = showPw ? "text" : "password";
      clear(eyeBtn).append(uiIcon(showPw ? "eyeOff" : "eye"));
    },
  }, uiIcon("eye"));

  let rememberBio = false;
  const bioCheck = h("input", { type: "checkbox", checked: false, onchange: (e) => { rememberBio = e.target.checked; } });
  const err = h("p", { class: "error", role: "alert" });
  const finishLogin = async (r) => {
    const owner = await kvGet("owner");
    if (owner && owner !== r.user.id && (await rawReadAll("queue")).length) { err.textContent = "Unsent records from another user are on this phone. Ask them to sign in and send first."; return false; }
    if (owner && owner !== r.user.id) { await wipe(); await resetVaultState(); }
    await kvSet("owner", r.user.id);
    await saveSession(r); ctx.user = r.user;
    if (r.user.role !== "asha") setLang("en");
    if (r.user.role === "asha") { await refreshFromServer(); startSync(); }
    const target = r.user.role === "asha" ? "/" : (r.user.role === "fru_staff" ? "/fru" : "/queue");
    const goTarget = () => { if (location.hash === "#" + target) route(); else ctx.go(target); };
    if (rememberBio) {
      const res = await playBiometricSequence({
        realFace: true,
        onFaceCaptured: async (vectors) => {
          await kvSet("bio_pairing", { ...r, faceVecs: vectors });
        },
        onDone: goTarget,
      });
      if (!res?.ok) {
        if (res?.reason && res.reason !== "cancelled") {
          const msgKey = res.reason === "cam_denied" ? "bio_cam_denied" : (res.reason === "cam_unavailable" ? "bio_cam_unavail" : "bio_no_face");
          toast(t(msgKey), "err");
        }
        goTarget();
      }
    } else {
      goTarget();
    }
    return true;
  };
  const go = async () => {
    err.textContent = "";
    try {
      const r = await api("/api/auth/login", { method: "POST", body: { username: u.value.trim(), password: p.value }, auth: false });
      await finishLogin(r);
    } catch (e) { err.textContent = e.network ? t("voice_offline") : e.status === 429 ? e.message : t("wrong_login"); }
  };
  const goBiometric = async () => {
    err.textContent = "";
    const paired = await kvGet("bio_pairing");
    if (!paired?.token || !paired?.user) {
      bioCheck.checked = true; rememberBio = true;
      err.textContent = t("bio_need_login");
      u.focus();
      return;
    }
    await saveSession(paired);
    let activeUser = paired.user;
    const expected = Array.isArray(paired.faceVecs) && paired.faceVecs.length ? paired.faceVecs : null;
    let res = await playBiometricSequence({
      realFace: true,
      expectedVectors: expected,
      onFaceCaptured: !expected ? async (vectors) => {
        await kvSet("bio_pairing", { ...paired, faceVecs: vectors });
      } : null,
      verifyFn: async () => {
        if (navigator.onLine) {
          activeUser = await api("/api/auth/me");
        }
      },
      onDone: async () => {
        ctx.user = activeUser;
        if (activeUser.role !== "asha") setLang("en");
        if (activeUser.role === "asha") { await refreshFromServer(); startSync(); }
        const target = activeUser.role === "asha" ? "/" : "/queue";
        if (location.hash === "#" + target) route(); else ctx.go(target);
      },
    });
    if (!res?.ok && (res?.reason === "cam_unavailable" || res?.reason === "cam_denied") && paired.passkeyId) {
      const pk = await verifyPasskey(paired.passkeyId, paired.user?.username);
      if (pk.ok) {
        if (pk.token && pk.user) {
          const fresh = { token: pk.token, user: pk.user };
          activeUser = pk.user;
          await saveSession(fresh);
          await kvSet("bio_pairing", { ...paired, ...fresh });
        }
        res = await playBiometricSequence({
          verifyFn: async () => {
            if (!pk.token && navigator.onLine) activeUser = await api("/api/auth/me");
          },
          onDone: async () => {
            ctx.user = activeUser;
            if (activeUser.role !== "asha") setLang("en");
            if (activeUser.role === "asha") { await refreshFromServer(); startSync(); }
            const target = activeUser.role === "asha" ? "/" : "/queue";
            if (location.hash === "#" + target) route(); else ctx.go(target);
          },
        });
      } else if (pk.reason === "cancelled") {
        await clearSession();
        return;
      }
    }
    if (!res?.ok) {
      await clearSession();
      if (res?.reason === "cancelled") return;
      if (res?.reason === "cam_denied") err.textContent = t("bio_cam_denied");
      else if (res?.reason === "cam_unavailable") err.textContent = t("bio_cam_unavail");
      else if (res?.reason === "not_matched") err.textContent = t("bio_not_matched");
      else if (res?.reason === "no_face") err.textContent = t("bio_no_face");
      else err.textContent = t("bio_need_login");
    }
  };
  const showForgotDialog = () => {
    const dlg = h("dialog", { class: "dialog" },
      h("h2", null, t("forgot_pw")),
      h("p", { class: "muted" }, t("forgot_pw_body")),
      h("div", { class: "row" },
        h("button", { type: "button", class: "btn btn-primary", onclick: () => { dlg.close(); dlg.remove(); } }, t("close"))));
    dlg.addEventListener("close", () => dlg.remove());
    document.body.append(dlg); dlg.showModal();
  };

  const openActivateDialog = () => {
    const codeIn = h("input", { class: "input mono", autocapitalize: "characters", placeholder: "PHC-XXXX-YYYY" });
    const fullIn = h("input", { class: "input", placeholder: t("full_name") });
    const userIn = h("input", { class: "input", autocapitalize: "none", placeholder: "e.g. asha_priya" });
    const phoneIn = h("input", { class: "input num", type: "tel", inputmode: "numeric", placeholder: "98XXXXXXXX" });
    const langIn = h("select", { class: "input" }, LANGS.map(([k, l]) => h("option", { value: k, selected: getLang() === k }, l)));
    const passIn = h("input", { class: "input", type: "password", autocomplete: "new-password", placeholder: t("pw_new") });
    const actErr = h("p", { class: "error", role: "alert" });
    const dlg = h("dialog", { class: "dialog" },
      h("h2", null, t("activate_title")),
      h("p", { class: "muted small" }, t("activate_hint")),
      h("label", { class: "field" }, h("span", { class: "field-label" }, t("invite_code")), codeIn),
      h("label", { class: "field" }, h("span", { class: "field-label" }, t("full_name")), fullIn),
      h("label", { class: "field" }, h("span", { class: "field-label" }, t("username")), userIn),
      h("label", { class: "field" }, h("span", { class: "field-label" }, t("phone")), phoneIn),
      h("label", { class: "field" }, h("span", { class: "field-label" }, t("lang_label")), langIn),
      h("label", { class: "field" }, h("span", { class: "field-label" }, t("pw_new")), passIn),
      actErr,
      h("div", { class: "row" },
        h("button", { type: "button", class: "btn btn-quiet", onclick: () => { dlg.close(); dlg.remove(); } }, t("cancel")),
        h("button", { type: "button", class: "btn btn-primary", onclick: (e) => withProgress(e.currentTarget, async () => {
          actErr.textContent = "";
          if (passIn.value.length < 8) { actErr.textContent = t("pw_new"); return; }
          try {
            const res = await api("/api/auth/activate", {
              method: "POST",
              auth: false,
              body: {
                invite_code: codeIn.value.trim(),
                full_name: fullIn.value.trim(),
                username: userIn.value.trim(),
                phone: phoneIn.value.trim() || null,
                language: langIn.value,
                password: passIn.value,
              },
            });
            dlg.close();
            dlg.remove();
            toast(t("activate_ok"), "ok");
            setLang(langIn.value);
            await finishLogin(res);
          } catch (ex) {
            actErr.textContent = ex.network ? t("voice_offline") : ex.message;
          }
        }) }, t("activate_btn"))));
    dlg.addEventListener("close", () => dlg.remove());
    document.body.append(dlg);
    dlg.showModal();
  };

  const signInBtn = h("button", { class: "btn btn-primary btn-xl btn-login-grad", onclick: () => withProgress(signInBtn, go) }, t("sign_in"));
  p.addEventListener("keydown", (e) => { if (e.key === "Enter") withProgress(signInBtn, go); });

  return h("section", { class: "page login" },
    h("div", { class: "login-card" },
      h("div", { class: "login-hero" },
        h("div", { class: "login-hero-text" },
          h("div", { class: "login-brand" }, "ASHA ", h("span", null, "Saathi.")),
          h("p", { class: "login-hero-sub" }, t("hero_tag")),
          h("span", { class: "login-pill" }, t("hero_pill"))),
        ashaHeroVector()),
      h("div", { class: "login-body" },
        h("h1", { class: "login-heading" }, t("welcome_back")),
        h("p", { class: "muted login-sub" }, t("tagline")),
        h("div", { class: "input-pill" }, h("span", { class: "in-ico" }, uiIcon("user")), u),
        h("div", { class: "input-pill" }, h("span", { class: "in-ico" }, uiIcon("lock")), p, eyeBtn),
        h("div", { class: "login-meta" },
          h("label", { class: "choice" }, bioCheck, h("span", null, t("bio_short"))),
          h("button", { type: "button", class: "btn-link-sm", onclick: showForgotDialog }, t("forgot_pw"))),
        err,
        signInBtn,
        h("div", { class: "login-sep" }, h("span", null, t("or_continue"))),
        h("div", { class: "login-alt-grid" },
          h("button", { type: "button", class: "btn btn-alt-pill", onclick: goBiometric }, uiIcon("face"), h("span", null, t("bio_short"))),
          h("button", { type: "button", class: "btn btn-alt-pill", onclick: () => ctx.go("/status") }, uiIcon("search"), h("span", null, t("status_short"))))),
      h("div", { class: "login-card-footer" },
        h("button", { type: "button", class: "btn-activate-pill", onclick: openActivateDialog }, t("activate_link")))));
}

// ------------------------------------------------------------------------------------- router
let routeSeq = 0;
async function route() {
  const seq = ++routeSeq;
  O.stopTimers();
  const hash = location.hash.slice(1) || "/";
  const [rawPath, qs] = hash.split("?");
  const [, seg, arg] = rawPath.split("/");
  const path = "/" + (seg || "");
  const params = new URLSearchParams(qs || "");
  try {
    if (path === "/status") return paint(statusPage(ctx));
    if (path === "/fru-pass") return paint(fruPassPage(ctx, arg));
    if (!ctx.user) { if (path !== "/login") return ctx.go("/login"); return paint(loginView()); }
    const asha = ctx.user.role === "asha";
    if (asha && isVaultLocked()) return paint(unlockView());
    let view;
    if (asha) {
      view = ({ "/": () => A.home(ctx), "/beat": () => A.beatView(ctx), "/women": () => A.womenList(ctx, params.get("filter")), "/woman": () => A.womanDetail(ctx, arg), "/register": () => A.register(ctx),
        "/visit": () => A.visitForm(ctx, arg), "/result": () => A.result(ctx), "/sync": () => A.syncPage(ctx) })[path];
    } else if (ctx.user.role === "fru_staff") {
      view = ({ "/": () => O.fruDesk(ctx), "/fru": () => O.fruDesk(ctx) })[path];
    } else {
      view = ({ "/": () => O.queue(ctx, "pending"), "/queue": () => O.queue(ctx, "pending"), "/referred": () => O.queue(ctx, "approved"), "/fru": () => O.fruDesk(ctx), "/reviewed": () => O.queue(ctx, "rejected"),
        "/watch": () => O.watchlist(ctx), "/audit": () => O.auditView(), "/stats": () => O.stats(ctx),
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
  const sync = document.querySelector("nav.bottom a[href='#/sync'] .nav-label");
  if (sync) sync.textContent = t("nav_sync") + (state.pending + state.failed ? ` (${state.pending + state.failed})` : "");
});
// fresh data arrived: redraw list-style screens only, never a form someone may be typing into
bus.addEventListener("data", () => { if (ctx.user && ["", "beat", "women", "sync", "woman", "result"].includes((location.hash.slice(1) || "/").split("/")[1] || "")) route(); });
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
  await initI18n();
  document.documentElement.lang = getLang();
  if ("serviceWorker" in navigator) {
    const showUpdateBanner = () => {
      if (document.getElementById("sw-update-banner")) return;
      document.body.append(h("div", { id: "sw-update-banner", class: "update-banner no-print", role: "status" },
        h("span", null, "🔄 " + t("sw_update_ready")),
        h("button", { type: "button", onclick: () => location.reload() }, t("refresh_now"))));
    };
    const hadController = !!navigator.serviceWorker.controller;
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (hadController) showUpdateBanner();
    });
    navigator.serviceWorker.addEventListener("message", (ev) => {
      if (ev.data?.type === "ASHA_SYNC_NOW") syncNow();
      if (ev.data?.type === "ASHA_OPEN_QUEUE" && ctx.user && ctx.user.role !== "asha") ctx.go("/queue");
    });
    navigator.serviceWorker.register("/sw.js").then((reg) => {
      if (reg.waiting && hadController) showUpdateBanner();
      reg.update().catch(() => {});
    }).catch(() => {});
  }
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
