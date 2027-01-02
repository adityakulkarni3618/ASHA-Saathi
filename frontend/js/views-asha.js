import { api, getSession } from "./api.js";
import { LANGS, getLang, t, tIn, symptomName, SPEECH_LANG } from "./i18n.js";
import { womenAll, womanGet, queueAll, kvGet } from "./db.js";
import { state, registerWoman, recordVisit, recordDelivery, updateBirthPlan, logMissedVisit, withdrawWoman, syncNow, retryFailed, dismissItem, importQueueBackup, prettyCode, refreshFromServer } from "./sync.js";
import { h, field, riskTile, riskDot, reasonList, toast, confirmDialog, fmtDate, fmtAgo, codeBarcode, speakBtn, scanQrDialog, canScanQr, clear, initTabGlide, carePulse, withProgress, vitalsSparkline, uiIcon } from "./ui.js?v=33";
import { ALL_SYMPTOMS } from "./risk.js";
import { parseOffline } from "./nlu.js";
import { openGuidedTour } from "./tour.js";

const CRITICAL_FIRST = ["convulsions", "unconscious", "vaginal_bleeding", "heavy_postpartum_bleeding", "newborn_danger", "severe_headache", "blurred_vision", "severe_abdominal_pain", "reduced_fetal_movement", "leaking_fluid", "breathlessness", "high_fever_chills", "foul_discharge", "labour_pain", "swelling", "fever", "severe_vomiting"];
const SYM_ICON = {
  convulsions: "alert", unconscious: "alert", vaginal_bleeding: "bleed", heavy_postpartum_bleeding: "bleed",
  newborn_danger: "baby", severe_headache: "alert", blurred_vision: "eye", severe_abdominal_pain: "alert",
  reduced_fetal_movement: "baby", leaking_fluid: "bleed", breathlessness: "heartPulse",
  high_fever_chills: "thermometer", foul_discharge: "alert", labour_pain: "heartPulse",
  swelling: "alert", fever: "thermometer", severe_vomiting: "alert",
};
const symChipContent = (s) => {
  const ico = uiIcon(SYM_ICON[s] || "alert");
  ico.setAttribute("class", "sym-ico");
  return [ico, symptomName(s)];
};
async function compressPhoto(file) {
  const dataUrl = await new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(r.result);
    r.onerror = () => rej(new Error("read failed"));
    r.readAsDataURL(file);
  });
  const img = await new Promise((res, rej) => {
    const i = new Image();
    i.onload = () => res(i);
    i.onerror = () => rej(new Error("bad image"));
    i.src = dataUrl;
  });
  const maxW = 640;
  const scale = img.width > maxW ? maxW / img.width : 1;
  const c = document.createElement("canvas");
  c.width = Math.max(1, Math.round(img.width * scale));
  c.height = Math.max(1, Math.round(img.height * scale));
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  let out = c.toDataURL("image/jpeg", 0.62);
  if (out.length > 200000) out = c.toDataURL("image/jpeg", 0.4);
  return out;
}
function openMissedDialog(w, onDone) {
  const rSel = h("select", { class: "input" },
    ["maika", "hospitalized", "refused", "unavailable"].map((k) => h("option", { value: k }, t("mr_" + k))));
  const dIn = h("input", { class: "input", type: "date", value: new Date(Date.now() + 3 * 86400000).toISOString().slice(0, 10), min: new Date().toISOString().slice(0, 10) });
  const dlg = h("dialog", { class: "dialog" },
    h("h2", null, t("missed_title")),
    h("p", { class: "muted small" }, `${w.display_name} (${prettyCode(w.code)})`),
    field(t("missed_reason"), rSel),
    field(t("next_due_date"), dIn),
    h("div", { class: "row" },
      h("button", { type: "button", class: "btn btn-quiet", onclick: () => dlg.close() }, t("cancel")),
      h("button", { type: "button", class: "btn btn-primary", onclick: async () => {
        await logMissedVisit(w.code, {
          missed_reason: rSel.value,
          next_visit_due: dIn.value ? new Date(dIn.value + "T08:00:00Z").toISOString() : null,
        });
        dlg.close();
        toast(t("missed_saved"), "ok");
        onDone();
      } }, t("save"))));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}
function localClaimsSummary(women) {
  const since = Date.now() - 30 * 86400000;
  let ancVisits = 0, pncVisits = 0, deliveries = 0, timelyArr = 0, anc4 = 0;
  for (const w of women) {
    const visits = w.visits || [];
    const ancTotal = visits.filter((v) => v.visit_type !== "pnc").length;
    if (ancTotal >= 4 && w.last_visit_at && new Date(w.last_visit_at).getTime() >= since) anc4++;
    if (w.delivery_date && new Date(w.delivery_date).getTime() >= since) deliveries++;
    for (const v of visits) {
      if (v.visit_date && new Date(v.visit_date).getTime() >= since) {
        if (v.visit_type === "pnc") pncVisits++;
        else ancVisits++;
        if (["arrived", "treated_phc", "referred_fru", "delivered"].includes(v.referral?.outcome)) timelyArr++;
      }
    }
  }
  return {
    anc_visits: ancVisits,
    anc4_completed_cohorts: anc4,
    hbnc_pnc_visits: pncVisits,
    deliveries_recorded: deliveries,
    referrals_arrived: timelyArr,
    estimated_incentive_inr: anc4 * 300 + pncVisits * 250 + deliveries * 600 + timelyArr * 150,
  };
}
function openPocketGuideDialog() {
  const cards = [
    ["pg_vitals_t", "pg_vitals_b"],
    ["pg_anc_t", "pg_anc_b"],
    ["pg_kmc_t", "pg_kmc_b"],
    ["pg_sup_t", "pg_sup_b"],
  ];
  const dlg = h("dialog", { class: "dialog" },
    h("h2", null, "📖 " + t("pocket_guide_title")),
    h("div", { class: "pocket-grid" }, cards.map(([tk, bk]) =>
      h("div", { class: "card", style: "flex-direction:column;align-items:stretch;gap:.25rem;margin:0" },
        h("strong", { style: "color:var(--brand)" }, t(tk)),
        h("p", { class: "small muted", style: "margin:0" }, t(bk))))),
    h("div", { class: "row", style: "margin-top:.75rem" },
      h("button", { type: "button", class: "btn btn-primary", onclick: () => dlg.close() }, t("close"))));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}
async function openClaimsRegisterDialog(women, localSummary) {
  let reg = null;
  if (state.online) {
    try { reg = await api("/api/field/claims/register"); } catch {}
  }
  const items = reg?.items || women.filter((w) => w.delivery_date).map((w) => ({
    woman_code: w.code, category: t("claims_del"), date: w.delivery_date, amount_inr: 600,
  }));
  const sum = reg?.summary || localSummary;
  const dlg = h("dialog", { class: "dialog print-slip" },
    h("h2", null, "📋 " + t("claims_register_title")),
    h("p", { class: "muted small" }, `${t("claims_est", { n: sum.estimated_incentive_inr })} · ${t("claims_note")}`),
    items.length ? h("table", { class: "table" },
      h("thead", null, h("tr", null, ["Code", "Activity", "Date", "INR"].map((x) => h("th", null, x)))),
      h("tbody", null, items.slice(0, 30).map((it) => h("tr", null,
        h("td", { class: "mono small" }, prettyCode(it.woman_code)),
        h("td", { class: "small" }, it.category),
        h("td", { class: "small" }, fmtDate(it.date)),
        h("td", { class: "num" }, "₹" + it.amount_inr))))) : h("p", { class: "empty" }, t("no_women")),
    h("div", { class: "row no-print", style: "margin-top:.75rem" },
      h("button", { type: "button", class: "btn btn-secondary", onclick: () => window.print() }, t("print_card")),
      h("button", { type: "button", class: "btn btn-quiet", onclick: () => dlg.close() }, t("close"))));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}
const rank = (w) => (w.last_level === "high" ? 0 : w.last_uncertain ? 1 : w.last_level === "watch" ? 2 : 3);
const statusLabel = (w) => (w.local && w.status === "Registered" ? t("st_local") : t("st_" + w.status));
const needsAttention = (w) => w.last_level === "high" || w.last_level === "watch" || w.last_uncertain;
const isDue = (w) => w.next_visit_due && new Date(w.next_visit_due).getTime() <= Date.now();
const isDueWithinDays = (w, days = 7) => w.next_visit_due && new Date(w.next_visit_due).getTime() <= Date.now() + days * 86400000;
const overdueDays = (w) => (isDue(w) ? Math.max(1, Math.floor((Date.now() - new Date(w.next_visit_due).getTime()) / 86400000)) : 0);
const daysUntilDue = (w) => (w.next_visit_due ? Math.ceil((new Date(w.next_visit_due).getTime() - Date.now()) / 86400000) : null);

function milestoneBadge(w) {
  if (w.delivery_date) {
    const pncDay = Math.max(0, Math.min(42, Math.floor((Date.now() - new Date(w.delivery_date).getTime()) / 86400000)));
    return t("milestone_pnc", { n: pncDay });
  }
  const wk = w.visits?.[0]?.weeks;
  return wk != null ? t("milestone_anc", { n: wk }) : null;
}

function facilityDirectoryCard(phc) {
  if (!phc || (!phc.phc_phone && !phc.fru_phone && !phc.working_hours)) return null;
  return h("div", { class: "card facility-card" },
    h("div", { class: "facility-head" },
      h("strong", null, t("facility_directory")),
      phc.blood_bank ? h("span", { class: "chip ok" }, t("blood_bank_yes")) : null),
    phc.duty_status === "away_fru" ? h("p", { class: "error small", style: "margin:.15rem 0 .3rem" }, phc.duty_note || t("duty_away_banner")) : null,
    phc.working_hours ? h("p", { class: "muted small", style: "margin:.15rem 0 .45rem" }, `${phc.name || "PHC"} · ${phc.working_hours}`) : null,
    h("div", { class: "row", style: "margin:0" },
      phc.phc_phone ? h("a", { class: "btn btn-secondary", href: `tel:${phc.phc_phone}` }, "📞 " + t("call_phc")) : null,
      phc.fru_phone ? h("a", { class: "btn btn-secondary", href: `tel:${phc.fru_phone}` }, "🏥 " + t("call_fru", { name: phc.fru_name || "FRU" })) : null,
      h("a", { class: "btn btn-danger", href: "tel:108" }, t("call_108"))));
}

function openReferralSlipDialog({ woman, visit, referral, phc }) {
  const rk = visit?.risk;
  const key = rk ? (rk.uncertain && rk.level === "low" ? "uncertain" : rk.level) : null;
  const summaryLines = [
    `${t("slip_title")} · ASHA Saathi`,
    `${woman.display_name} (${woman.age}y) · ${t("code")}: ${prettyCode(woman.code)}`,
    rk ? `${t("lvl_" + key)} · ${t("adv_" + rk.advice)}` : "",
    referral?.external_ref ? t("referral_pass", { ref: referral.external_ref }) : "",
    referral?.fru_token ? `FRU Pass: ${location.origin}/#/fru-pass/${referral.fru_token}` : "",
    referral?.decision_note ? `PHC Note: ${referral.decision_note}` : "",
    phc?.name ? `PHC: ${phc.name}${phc.phc_phone ? " (" + phc.phc_phone + ")" : ""}` : "",
    phc?.fru_name ? `FRU: ${phc.fru_name}${phc.fru_phone ? " (" + phc.fru_phone + ")" : ""}` : "",
  ].filter(Boolean).join("\n");

  const dlg = h("dialog", { class: "dialog print-slip" },
    h("h2", null, t("slip_title")),
    h("p", { style: "margin:.15rem 0;font-weight:700" }, `${woman.display_name} · ${t("yrs", { n: woman.age })}`),
    h("p", { class: "muted small", style: "margin:.1rem 0 .6rem" }, [woman.village, prettyCode(woman.code)].filter(Boolean).join(" · ")),
    h("div", { style: "display:flex;justify-content:center;margin:.4rem 0" }, codeBarcode(woman.code)),
    rk ? riskTile(rk) : null,
    rk ? h("p", { class: "advice", style: "margin:.4rem 0" }, t("adv_" + rk.advice)) : null,
    referral?.external_ref ? h("p", { class: "chip" }, t("referral_pass", { ref: referral.external_ref })) : null,
    referral?.decision_note ? h("p", { class: "note" }, referral.decision_note) : null,
    phc?.fru_name || phc?.phc_phone ? h("p", { class: "muted small" }, [phc.name ? `PHC ${phc.name} (${phc.phc_phone || "104"})` : null, phc.fru_name ? `FRU ${phc.fru_name} (${phc.fru_phone || "102"})` : null].filter(Boolean).join(" · ")) : null,
    h("div", { class: "row no-print", style: "margin-top:.75rem" },
      h("button", { type: "button", class: "btn btn-primary", onclick: async () => {
        if (navigator.share) {
          try { await navigator.share({ title: t("slip_title"), text: summaryLines }); return; } catch {}
        }
        try { await navigator.clipboard?.writeText(summaryLines); toast(t("slip_copied"), "ok"); } catch {}
      } }, "📤 " + t("slip_share")),
      referral?.fru_token ? h("button", { type: "button", class: "btn btn-secondary", onclick: async () => {
        const url = `${location.origin}/#/fru-pass/${referral.fru_token}`;
        try { await navigator.clipboard?.writeText(url); toast(t("slip_fru_copied"), "ok"); } catch { toast(url, "ok"); }
      } }, "🔗 " + t("slip_fru_pass")) : null,
      h("button", { type: "button", class: "btn btn-secondary", onclick: () => window.print() }, t("print_card")),
      h("button", { type: "button", class: "btn btn-quiet", onclick: () => dlg.close() }, t("close"))));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}

function womanCard(w, ctx) {
  const open = () => ctx.go("/woman/" + w.code);
  const od = overdueDays(w);
  return h("button", { class: "card woman-card", onclick: open },
    h("span", { class: "woman-main" },
      h("strong", null, w.display_name),
      h("span", { class: "muted" }, [t("yrs", { n: w.age }), w.village, prettyCode(w.code)].filter(Boolean).join(" • "))),
    h("span", { class: "woman-side" },
      w.last_level ? riskDot(w.last_level, w.last_uncertain) : null,
      od > 0 ? h("span", { class: "chip chip-due" }, t("overdue_d", { n: od })) : null,
      h("span", { class: "chip" }, statusLabel(w))));
}

// ------------------------------------------------------------------------------------------ home
export async function home(ctx) {
  const [womenRaw, cachedPhc] = await Promise.all([womenAll(), kvGet("phcInfo").catch(() => null)]);
  const women = womenRaw.sort((a, b) => rank(a) - rank(b) || a.display_name.localeCompare(b.display_name));
  const phcInfo = cachedPhc || ctx.user?.phc || null;
  const toEscort = women.filter((w) => {
    const ref = w.visits?.[0]?.referral;
    return ref && ref.status === "approved" && (!ref.outcome || ref.outcome === "awaiting_arrival");
  });
  const phcUpdates = women
    .filter((w) => w.visits?.[0]?.referral?.decided_at)
    .sort((a, b) => new Date(b.visits[0].referral.decided_at) - new Date(a.visits[0].referral.decided_at))
    .slice(0, 4);
  const attention = women.filter(needsAttention);
  const planner = women
    .filter((w) => isDueWithinDays(w, 7))
    .sort((a, b) => new Date(a.next_visit_due).getTime() - new Date(b.next_visit_due).getTime())
    .slice(0, 5);
  const due = women.filter((w) => isDue(w) && !needsAttention(w));
  const totalDue = women.filter(isDue).length;
  const claims = localClaimsSummary(women);
  const claimsCard = h("div", { class: "card claims-card" },
    h("div", { class: "facility-head" },
      h("strong", null, "📋 " + t("claims_title")),
      h("span", { class: "chip ok" }, t("claims_est", { n: claims.estimated_incentive_inr }))),
    h("div", { class: "chips" },
      h("span", { class: "chip" }, `${t("claims_anc")}: ${claims.anc_visits}`),
      h("span", { class: "chip" }, `${t("claims_anc4")}: ${claims.anc4_completed_cohorts}`),
      h("span", { class: "chip" }, `${t("claims_pnc")}: ${claims.hbnc_pnc_visits}`),
      h("span", { class: "chip" }, `${t("claims_del")}: ${claims.deliveries_recorded}`),
      h("span", { class: "chip" }, `${t("claims_ref")}: ${claims.referrals_arrived}`)),
    h("div", { class: "row", style: "margin:0;justify-content:space-between;align-items:center" },
      h("p", { class: "muted small", style: "margin:0;flex:1" }, t("claims_note")),
      h("button", { type: "button", class: "btn btn-quiet btn-claim-register", style: "min-height:36px", onclick: () => openClaimsRegisterDialog(women, claims) }, "🖨️ " + t("claims_register_btn"))));

  return h("section", { class: "page" },
    h("div", { class: "row", style: "justify-content:space-between;align-items:center" },
      h("h1", null, t("hello", { name: ctx.user.full_name })),
      h("div", { class: "row", style: "margin:0" },
        h("button", { type: "button", class: "btn btn-quiet btn-pocket-guide", onclick: () => openPocketGuideDialog() }, "📖 " + t("pocket_guide_btn")),
        h("button", { type: "button", class: "btn btn-quiet btn-tour", onclick: () => openGuidedTour() }, "🎓 " + t("tour_btn")),
        state.online ? h("button", { type: "button", class: "btn btn-quiet btn-refresh-pill", onclick: (e) => withProgress(e.currentTarget, async () => { await refreshFromServer(); ctx.render(); }) }, uiIcon("refresh"), t("refresh_status")) : null)),
    h("div", { class: "mini-stats" },
      h("button", { type: "button", class: "mini-stat mini-stat-btn", onclick: () => ctx.go("/women") }, h("strong", null, women.length), h("span", null, t("stat_total"))),
      h("button", { type: "button", class: "mini-stat mini-stat-btn", onclick: () => ctx.go("/women?filter=attention") }, h("strong", { class: attention.length ? "error" : "" }, attention.length), h("span", null, t("stat_attention"))),
      h("button", { type: "button", class: "mini-stat mini-stat-btn", onclick: () => ctx.go("/women?filter=due") }, h("strong", null, totalDue), h("span", null, t("stat_due")))),
    h("div", { class: "actions" },
      h("button", { class: "btn btn-primary btn-xl", onclick: () => ctx.go("/visit") }, t("new_visit")),
      h("button", { class: "btn btn-secondary btn-xl", onclick: () => ctx.go("/register") }, t("register_woman"))),
    planner.length ? [
      h("div", { class: "row", style: "justify-content:space-between;align-items:center;margin-top:1.1rem" },
        h("h2", { style: "margin:0" }, t("due_week_title")),
        h("button", { type: "button", class: "btn btn-quiet", onclick: () => ctx.go("/beat") }, "🗺️ " + t("nav_beat"))),
      h("div", { class: "stack" }, planner.map((w) => {
        const od = overdueDays(w);
        const du = daysUntilDue(w);
        const badge = od > 0 ? t("overdue_d", { n: od }) : du <= 0 ? t("due_today") : t("due_in_d", { n: du });
        const ms = milestoneBadge(w);
        return h("div", { class: "card planner-row" },
          h("div", { class: "woman-main" },
            h("strong", null, w.display_name),
            h("span", { class: "muted small" }, [ms, w.village, w.missed_reason ? t("missed_chip", { r: t("mr_" + w.missed_reason) }) : null].filter(Boolean).join(" · ") || prettyCode(w.code))),
          h("div", { class: "woman-side" },
            h("span", { class: "chip" + (od > 0 ? " chip-due" : "") }, badge),
            h("button", { type: "button", class: "btn btn-quiet", style: "min-height:40px;padding:.3rem .65rem", onclick: () => openMissedDialog(w, () => ctx.render()) }, t("reschedule_btn")),
            h("button", { type: "button", class: "btn btn-secondary", style: "min-height:40px;padding:.3rem .85rem", onclick: () => ctx.go("/visit/" + w.code) }, t("start_visit_short"))));
      })),
    ] : null,
    toEscort.length ? [h("h2", null, t("help_escort")), h("div", { class: "stack" }, toEscort.map((w) => womanCard(w, ctx)))] : null,
    h("h2", null, t("needs_attention")),
    attention.length ? h("div", { class: "stack" }, attention.map((w) => womanCard(w, ctx))) : h("p", { class: "empty" }, t("none_attention")),
    phcUpdates.length ? [h("h2", null, t("phc_updates")), h("div", { class: "stack" }, phcUpdates.map((w) => {
      const ref = w.visits[0].referral;
      return h("button", { class: "card woman-card", onclick: () => ctx.go("/woman/" + w.code) },
        h("span", { class: "woman-main" }, h("strong", null, w.display_name), h("span", { class: "muted small" }, ref.decision_note || fmtAgo(ref.decided_at))),
        h("span", { class: "chip" }, t(ref.status)));
    }))] : null,
    due.length ? [h("h2", null, t("due_revisits")), h("div", { class: "stack" }, due.map((w) => womanCard(w, ctx)))] : null,
    claimsCard,
    facilityDirectoryCard(phcInfo),
    h("p", { class: "muted small" }, t("women_count", { n: women.length })),
    h("button", { type: "button", class: "btn btn-secondary btn-xl", onclick: () => ctx.go("/status") }, t("check_status_link")));
}

export async function beatView(ctx) {
  const women = (await womenAll()).filter((w) => isDueWithinDays(w, 7))
    .sort((a, b) => rank(a) - rank(b) || new Date(a.next_visit_due).getTime() - new Date(b.next_visit_due).getTime());
  const byVillage = new Map();
  for (const w of women) {
    const key = w.village || "Other";
    if (!byVillage.has(key)) byVillage.set(key, []);
    byVillage.get(key).push(w);
  }
  return h("section", { class: "page" },
    h("button", { type: "button", class: "btn btn-quiet", onclick: () => ctx.go("/") }, "‹ " + t("back")),
    h("h1", null, "🗺️ " + t("beat_title")),
    h("p", { class: "muted" }, t("beat_hint")),
    !women.length ? h("p", { class: "empty" }, t("beat_empty")) : [...byVillage.entries()].map(([vil, rows]) =>
      h("div", { class: "beat-group" },
        h("div", { class: "beat-head" }, h("span", null, vil), h("span", { class: "chip" }, rows.length)),
        rows.map((w) => {
          const od = overdueDays(w);
          const ms = milestoneBadge(w);
          return h("div", { class: "card planner-row" },
            h("div", { class: "woman-main" },
              h("strong", null, w.display_name),
              h("span", { class: "muted small" }, [ms, w.missed_reason ? t("missed_chip", { r: t("mr_" + w.missed_reason) }) : null, prettyCode(w.code)].filter(Boolean).join(" · "))),
            h("div", { class: "woman-side" },
              h("span", { class: "chip" + (od > 0 ? " chip-due" : "") }, od > 0 ? t("overdue_d", { n: od }) : t("due_today")),
              h("button", { type: "button", class: "btn btn-quiet", style: "min-height:40px;padding:.3rem .65rem", onclick: () => openMissedDialog(w, () => ctx.render()) }, t("reschedule_btn")),
              h("button", { type: "button", class: "btn btn-secondary", style: "min-height:40px;padding:.3rem .85rem", onclick: () => ctx.go("/visit/" + w.code) }, t("start_visit_short"))));
        }))));
}

// ----------------------------------------------------------------------------------------- women
export async function womenList(ctx, initialFilter = "all") {
  const all = (await womenAll()).sort((a, b) => a.display_name.localeCompare(b.display_name));
  const villages = [...new Set(all.map((w) => w.village).filter(Boolean))].sort();
  const list = h("div", { class: "stack" });
  let filter = ["all", "attention", "due"].includes(initialFilter) ? initialFilter : "all";
  let query = "";
  let vilFilter = "";
  const draw = () => {
    clear(list);
    const m = all.filter((w) => {
      if (filter === "attention" && !needsAttention(w)) return false;
      if (filter === "due" && !isDue(w)) return false;
      if (vilFilter && w.village !== vilFilter) return false;
      if (query && !(w.display_name + " " + w.code).toLowerCase().includes(query.toLowerCase().replace(/-/g, ""))) return false;
      return true;
    });
    if (!m.length) list.append(h("p", { class: "empty" }, t("no_women")));
    m.forEach((w) => list.append(womanCard(w, ctx)));
  };
  const vilSel = villages.length ? h("select", { class: "input", style: "max-width:165px", "aria-label": t("village"), onchange: (e) => { vilFilter = e.target.value; draw(); } },
    h("option", { value: "" }, t("all_villages")),
    villages.map((v) => h("option", { value: v }, v))) : null;
  const seg = initTabGlide(h("div", { class: "seg", role: "group" }, [["all", "filter_all"], ["attention", "filter_attention"], ["due", "filter_due"]].map(([k, lbl]) => {
    const b = h("button", { class: "seg-btn" + (filter === k ? " on" : ""), onclick: () => {
      filter = k;
      seg.querySelectorAll(".seg-btn").forEach((x) => x.classList.remove("on"));
      b.classList.add("on");
      draw();
    } }, t(lbl));
    return b;
  })));
  draw();
  return h("section", { class: "page" }, h("h1", null, t("nav_women")),
    h("div", { class: "row" },
      h("input", { type: "search", class: "input search-expand", style: "flex:1", placeholder: t("search"), "aria-label": t("search"), oninput: (e) => { query = e.target.value; draw(); } }),
      vilSel,
      canScanQr() ? h("button", { class: "btn btn-secondary", onclick: () => scanQrDialog((code) => ctx.go("/woman/" + code)) }, t("scan_card")) : null),
    seg, list,
    h("button", { class: "btn btn-secondary", onclick: () => ctx.go("/register") }, t("register_woman")));
}

// ---------------------------------------------------------------------------------- woman detail
export async function womanDetail(ctx, code) {
  const w = await womanGet(code);
  if (!w) return h("section", { class: "page" }, h("p", { class: "empty" }, t("no_women")), h("button", { class: "btn", onclick: () => ctx.go("/women") }, t("back")));
  const last = w.visits[0];
  const ref = last?.referral;
  const canMarkArrived = ref && ref.status === "approved" && (!ref.outcome || ref.outcome === "awaiting_arrival");
  const eddIso = w.edd_date || (last?.weeks && last.visit_date ? new Date(new Date(last.visit_date).getTime() + (40 - last.weeks) * 7 * 86400000).toISOString() : null);
  const bp = w.birth_plan || {};
  const openBirthPlan = () => {
    const facIn = h("input", { class: "input", value: bp.facility || "", placeholder: "PHC / District Hospital" });
    const eddIn = h("input", { class: "input", type: "date", value: eddIso ? eddIso.slice(0, 10) : "" });
    let trReady = !!bp.transport_ready, bDonor = !!bp.blood_donor, mcpReady = !!bp.mcp_card_ready;
    const dlg = h("dialog", { class: "dialog" },
      h("h2", null, t("birth_plan_title")),
      field(t("edd_est", { d: "" }).replace(":", "").trim(), eddIn),
      field(t("bp_facility"), facIn),
      h("label", { class: "choice" }, h("input", { type: "checkbox", checked: trReady, onchange: (e) => (trReady = e.target.checked) }), t("bp_transport")),
      h("label", { class: "choice" }, h("input", { type: "checkbox", checked: bDonor, onchange: (e) => (bDonor = e.target.checked) }), t("bp_blood")),
      h("label", { class: "choice" }, h("input", { type: "checkbox", checked: mcpReady, onchange: (e) => (mcpReady = e.target.checked) }), t("bp_mcp")),
      h("div", { class: "row" },
        h("button", { type: "button", class: "btn btn-quiet", onclick: () => dlg.close() }, t("cancel")),
        h("button", { type: "button", class: "btn btn-primary", onclick: async () => {
          await updateBirthPlan(w.code, {
            edd_date: eddIn.value ? new Date(eddIn.value + "T08:00:00Z").toISOString() : null,
            birth_plan: { facility: facIn.value.trim(), transport_ready: trReady, blood_donor: bDonor, mcp_card_ready: mcpReady },
          });
          dlg.close();
          toast(t("birth_plan_saved"), "ok");
          ctx.render();
        } }, t("save"))));
    dlg.addEventListener("close", () => dlg.remove());
    document.body.append(dlg);
    dlg.showModal();
  };
  const showTransport = ref && ref.status !== "rejected" && (ref.status === "approved" || last?.risk?.critical);
  const hbncVisits = w.visits.filter((v) => v.visit_type === "pnc" && v.postpartum_days != null);
  const hbncMilestones = [1, 3, 7, 14, 21, 28, 42];
  const hbncCard = w.delivery_date || hbncVisits.length ? h("div", { class: "card", style: "flex-direction:column;align-items:stretch;gap:.4rem" },
    h("strong", null, "👶 " + t("hbnc_tracker_title")),
    h("div", { class: "hbnc-strip" }, hbncMilestones.map((d) => {
      const done = hbncVisits.some((v) => Math.abs((v.postpartum_days ?? -99) - d) <= 1);
      return h("span", { class: "chip hbnc-pill" + (done ? " ok" : "") }, (done ? "✓ " : "○ ") + t("hbnc_day_lbl", { n: d }));
    })),
    w.baby_weights?.length ? h("p", { class: "small muted", style: "margin:0" },
      `${t("baby_weights_title")}: ` + w.baby_weights.map((bw) => `${bw.day != null ? "D" + bw.day + " " : ""}${bw.kg} kg`).join(" → ")) : null,
    w.immunisations?.length ? h("div", { class: "chips" }, w.immunisations.map((im) => h("span", { class: "chip ok" }, "💉 " + t("imm_" + im)))) : null) : null;
  return h("section", { class: "page" },
    h("button", { class: "btn btn-quiet no-print", onclick: () => ctx.go("/women") }, "‹ " + t("back")),
    h("h1", null, w.display_name),
    h("p", { class: "muted" }, [t("yrs", { n: w.age }), w.village, w.gravida ? `G${w.gravida}` : null].filter(Boolean).join(" • ")),
    h("div", { class: "card code-card print-card" },
      h("span", { class: "muted" }, t("her_code")),
      h("strong", { class: "code" }, prettyCode(w.code)),
      codeBarcode(w.code),
      h("div", { class: "row" },
        h("span", { class: "chip" }, statusLabel(w)),
        eddIso ? h("span", { class: "chip" }, t("edd_est", { d: fmtDate(eddIso) })) : null,
        w.next_visit_due ? h("span", { class: "chip" }, t("next_visit_on", { d: fmtDate(w.next_visit_due) })) : null,
        w.missed_reason ? h("span", { class: "chip chip-due" }, t("missed_chip", { r: t("mr_" + w.missed_reason) })) : null,
        w.td_status && w.td_status !== "none" ? h("span", { class: "chip" }, t("td_chip", { v: t("td_" + w.td_status) })) : null,
        w.ifa_tablets ? h("span", { class: "chip" }, t("ifa_total", { n: w.ifa_tablets })) : null,
        w.birth_doses?.length ? h("span", { class: "chip" }, t("birth_chip", { v: w.birth_doses.map((d) => t("dose_" + d)).join(", ") })) : null,
        w.delivery_date ? h("span", { class: "chip" }, t("delivered_chip", { d: fmtDate(w.delivery_date) })) : null,
        w.birth_weight_kg != null ? h("span", { class: "chip" + (w.birth_weight_kg < 2.5 ? " chip-due" : "") }, t(w.birth_weight_kg < 2.5 ? "lbw_chip" : "wt_chip", { w: w.birth_weight_kg })) : null,
        w.blood_group ? h("span", { class: "chip" + (w.rh_negative ? " chip-due" : "") }, w.rh_negative ? t("rh_alert_chip", { bg: w.blood_group }) : w.blood_group) : null,
        ref?.external_ref ? h("span", { class: "chip" }, t("referral_pass", { ref: ref.external_ref })) : null,
        ref?.outcome ? h("span", { class: "chip" }, t("outcome_" + ref.outcome)) : null,
        ref?.transport_status && ref.transport_status !== "none" ? h("span", { class: "chip ok" }, t("tr_" + ref.transport_status)) : null)),
    !w.delivery_date ? h("div", { class: "card no-print", style: "flex-direction:column;align-items:stretch;gap:.4rem" },
      h("div", { class: "facility-head" },
        h("strong", null, "🏥 " + t("birth_plan_title")),
        h("button", { type: "button", class: "btn btn-quiet", style: "min-height:36px;padding:.2rem .7rem", onclick: openBirthPlan }, t("edit") || "Edit")),
      bp.facility ? h("p", { class: "muted small", style: "margin:0" }, `${t("bp_facility")}: ${bp.facility}`) : null,
      h("div", { class: "plan-grid small" },
        h("span", { class: "chip" + (bp.transport_ready ? " ok" : "") }, (bp.transport_ready ? "✓ " : "○ ") + t("bp_transport")),
        h("span", { class: "chip" + (bp.blood_donor ? " ok" : "") }, (bp.blood_donor ? "✓ " : "○ ") + t("bp_blood")),
        h("span", { class: "chip" + (bp.mcp_card_ready ? " ok" : "") }, (bp.mcp_card_ready ? "✓ " : "○ ") + t("bp_mcp")))) : null,
    ref?.decision_note ? h("p", { class: "note" }, ref.decision_note) : null,
    ref?.teleconsult_url ? h("a", { class: "btn btn-secondary no-print", href: ref.teleconsult_url, target: "_blank", rel: "noopener noreferrer" }, "🎥 " + t("teleconsult_btn")) : null,
    hbncCard,
    last ? [riskTile(last.risk, { big: true }), h("p", { class: "advice" }, t("adv_" + last.risk.advice)), reasonList(last.risk.reasons)] : h("p", { class: "empty" }, t("never_visited")),
    showTransport && state.online ? h("div", { class: "card no-print", style: "flex-direction:column;align-items:stretch;gap:.35rem" },
      h("strong", null, "🚑 " + t("transport_title")),
      h("div", { class: "transport-bar" }, ["requested", "assigned", "en_route", "arrived"].map((st) =>
        h("button", {
          type: "button",
          class: "chip-toggle",
          "aria-pressed": ref.transport_status === st ? "true" : "false",
          onclick: async () => {
            try {
              await api(`/api/referrals/${ref.id}/transport`, { method: "POST", body: { transport_status: st, ambulance_ref: ref.ambulance_ref || "" } });
              toast(t("tr_updated"), "ok");
              await refreshFromServer();
              ctx.render();
            } catch (err) { toast(err.message || t("error_generic"), "err"); }
          },
        }, t("tr_" + st))))) : null,
    canMarkArrived ? h("button", { class: "btn btn-secondary no-print", onclick: (e) => withProgress(e.currentTarget, async () => {
      try {
        await api(`/api/referrals/${ref.id}/outcome`, { method: "POST", body: { outcome: "arrived", note: "Marked by ASHA" } });
        toast(t("marked_arrived"), "ok");
        await refreshFromServer();
        ctx.render();
      } catch (err) {
        toast(err.message || t("error_generic"), "err");
      }
    }) }, t("mark_arrived")) : null,
    h("div", { class: "row no-print" },
      h("button", { class: "btn btn-primary btn-xl", onclick: () => ctx.go("/visit/" + w.code) }, t("new_visit")),
      h("button", { type: "button", class: "btn btn-quiet", onclick: () => openMissedDialog(w, () => ctx.render()) }, t("reschedule_btn")),
      last ? h("button", { type: "button", class: "btn btn-secondary btn-slip", onclick: async () => {
        const cachedPhc = (await kvGet("phcInfo").catch(() => null)) || ctx.user?.phc || null;
        openReferralSlipDialog({ woman: w, visit: last, referral: ref, phc: cachedPhc });
      } }, "📄 " + t("slip_btn")) : null,
      !w.delivery_date ? h("button", { class: "btn btn-secondary", onclick: () => {
        const dIn = h("input", { class: "input", type: "date", value: new Date().toISOString().slice(0, 10), max: new Date().toISOString().slice(0, 10), "aria-label": t("delivery_date") });
        const oSel = h("select", { class: "input", "aria-label": t("delivery_outcome") },
          [["live_birth", "del_live_birth"], ["stillbirth", "del_stillbirth"], ["miscarriage", "del_miscarriage"]].map(([k, lbl]) => h("option", { value: k }, t(lbl))));
        const wtIn = h("input", { class: "input num", type: "number", inputmode: "decimal", min: 0.4, max: 6.5, step: "0.1", placeholder: "2.8", "aria-label": t("birth_weight") });
        const err = h("p", { class: "error", role: "alert" });
        const dlg = h("dialog", { class: "dialog" },
          h("h2", null, t("rec_delivery")),
          field(t("delivery_date"), dIn),
          field(t("delivery_outcome"), oSel),
          field(t("birth_weight"), wtIn, t("birth_weight_hint")),
          err,
          h("div", { class: "row" },
            h("button", { class: "btn btn-quiet", onclick: () => { dlg.close(); dlg.remove(); } }, t("cancel")),
            h("button", { class: "btn btn-primary", onclick: async () => {
              err.textContent = "";
              const bw = wtIn.value === "" ? null : Number(wtIn.value);
              if (bw !== null && (bw < 0.4 || bw > 6.5)) { err.textContent = t("v_weight"); return; }
              await recordDelivery(w.code, {
                delivery_date: dIn.value ? new Date(dIn.value + "T08:00:00Z").toISOString() : new Date().toISOString(),
                delivery_outcome: oSel.value,
                birth_weight_kg: bw,
              });
              dlg.close(); dlg.remove();
              toast(t("delivery_saved"), "ok");
              ctx.render();
            } }, t("save"))));
        dlg.addEventListener("close", () => dlg.remove());
        document.body.append(dlg); dlg.showModal();
      } }, "👶 " + t("rec_delivery")) : null,
      h("button", { class: "btn btn-quiet", onclick: () => window.print() }, t("print_card"))),
    w.visits.length ? h("h2", null, t("history")) : null,
    vitalsSparkline(w.visits.slice().reverse().map((v) => ({ sys: v.bp_sys, hb: v.hb }))),
    h("div", { class: "stack" }, w.visits.map((v) => h("div", { class: "card visit-row" },
      riskDot(v.risk.level, v.risk.uncertain),
      h("span", null, fmtDate(v.visit_date) + (v.visit_type === "pnc" ? ` · ${t("pnc_days_short", { n: v.postpartum_days ?? "?" })}` : v.weeks ? ` · ${t("weeks_short", { n: v.weeks })}` : "")),
      h("span", { class: "muted" }, [
        v.bp_sys ? `BP ${v.bp_sys}/${v.bp_dia}` : null,
        v.hb ? `Hb ${v.hb}` : null,
        v.temp_c ? `${v.temp_c}°C` : null,
        v.pulse ? `HR ${v.pulse}` : null,
        v.spo2 ? `SpO2 ${v.spo2}%` : null,
        v.urine_protein && v.urine_protein !== "nil" ? `Prot ${v.urine_protein}` : null,
        v.symptoms?.length ? v.symptoms.map((s) => symptomName(s)).join(", ") : null,
        v.notes || null,
      ].filter(Boolean).join(" · ")),
      v.attachment_b64 ? h("img", { class: "attach-thumb", src: v.attachment_b64, alt: "MCP/Lab" }) : null,
      h("span", { class: "chip" }, (v.entered_via ? v.entered_via + " · " : "") + (v.state === "queued" ? t("queued_state") : t("sent_state")))))),
    h("button", { class: "btn btn-danger-quiet no-print", onclick: async () => {
      if (await confirmDialog({ title: t("withdraw_title"), body: t("withdraw_body"), confirmLabel: t("withdraw_confirm"), danger: true, holdMs: 900 })) {
        await withdrawWoman(w.code); toast(t("withdraw_done"), "ok"); ctx.go("/women");
      } } }, t("withdraw")));
}

// -------------------------------------------------------------------------------------- register
export async function register(ctx) {
  const villages = (await kvGet("villages")) || [];
  const root = h("section", { class: "page" });
  const consent = { mode: "spoken", language: getLang(), agreed: false, readback: false };

  const stepConsent = () => {
    const idx = Math.max(0, LANGS.findIndex(([l]) => l === consent.language));
    const [, curName] = LANGS[idx];
    clear(root).append(
      h("button", { type: "button", class: "btn btn-quiet", onclick: () => ctx.go("/") }, "‹ " + t("back")),
      h("h1", null, t("consent_title")), h("p", { class: "muted" }, t("consent_hint")),
      h("blockquote", { class: "script", lang: consent.language }, tIn(consent.language, "consent_script")),
      h("div", { class: "row" },
        speakBtn(() => tIn(consent.language, "consent_script"), () => consent.language),
        h("button", { type: "button", class: "btn btn-secondary", onclick: () => {
          consent.language = LANGS[(idx + 1) % LANGS.length][0];
          stepConsent();
        } }, "🌐 " + curName + " ↻")),
      h("fieldset", { class: "fieldset" }, h("legend", null, t("consent_mode")),
        ["spoken", "assisted"].map((m) => h("label", { class: "choice" }, h("input", { type: "radio", name: "mode", checked: consent.mode === m, onchange: () => (consent.mode = m) }), t("mode_" + m)))),
      h("label", { class: "choice" }, h("input", { type: "checkbox", checked: consent.agreed, onchange: (e) => (consent.agreed = e.target.checked) }), t("ack_agreed")),
      h("label", { class: "choice" }, h("input", { type: "checkbox", checked: consent.readback, onchange: (e) => (consent.readback = e.target.checked) }), t("ack_readback")),
      h("p", { id: "cerr", class: "error", role: "alert" }),
      h("button", { class: "btn btn-primary btn-xl", onclick: () => {
        if (!consent.agreed || !consent.readback) { document.getElementById("cerr").textContent = t("consent_needed"); return; }
        consent.at = new Date().toISOString(); stepDetails();
      } }, t("continue")));
  };

  const stepDetails = () => {
    const name = h("input", { class: "input", autocomplete: "off", maxlength: 80 });
    const age = h("input", { class: "input", type: "number", inputmode: "numeric", min: 10, max: 60 });
    const vil = h("select", { class: "input" }, h("option", { value: "" }, t("choose")), villages.map((v) => h("option", { value: v.id }, v.name)));
    const phone = h("input", { class: "input", type: "tel", inputmode: "tel", autocomplete: "off", maxlength: 15 });
    const familyPhone = h("input", { class: "input", type: "tel", inputmode: "tel", autocomplete: "off", maxlength: 15 });
    const abha = h("input", { class: "input", autocomplete: "off", maxlength: 20 });
    const gravida = h("input", { class: "input", type: "number", inputmode: "numeric", min: 1, max: 20 });
    const bgSel = h("select", { class: "input", "aria-label": t("blood_group") },
      h("option", { value: "" }, t("bg_unknown")),
      ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((g) => h("option", { value: g }, g)));
    let hrHistory = false;
    const abhaNote = h("p", { class: "muted small" });
    const err = h("p", { class: "error", role: "alert" });
    clear(root).append(
      h("button", { type: "button", class: "btn btn-quiet", onclick: () => stepConsent() }, "‹ " + t("back")),
      h("h1", null, t("details_title")),
      field(t("name"), name), field(t("age"), age), field(t("village"), vil),
      field(t("phone"), phone, t("phone_hint")),
      field(t("family_phone"), familyPhone, t("family_phone_hint")),
      field(t("abha"), abha, null), abhaNote,
      h("button", { type: "button", class: "btn btn-secondary", onclick: (e) => withProgress(e.currentTarget, async () => {
        try { const r = await api("/api/integrations/abdm/lookup?abha=" + encodeURIComponent(abha.value)); if (r.found) { if (r.age) age.value = r.age; abhaNote.textContent = r.age ? t("abha_found", { age: r.age, hb: r.last_hb ?? "–" }) : (r.abha_ref || "OK"); } else abhaNote.textContent = t("abha_none"); }
        catch { abhaNote.textContent = t("voice_offline"); }
      }) }, t("abha_lookup")),
      field(t("gravida"), gravida),
      field(t("blood_group"), bgSel),
      h("label", { class: "choice" }, h("input", { type: "checkbox", onchange: (e) => (hrHistory = e.target.checked) }), t("high_risk_history")),
      err,
      h("button", { type: "button", class: "btn btn-primary btn-xl", onclick: (e) => withProgress(e.currentTarget, async () => {
        if (!name.value.trim()) { err.textContent = t("v_name"); return; }
        const a = parseInt(age.value, 10);
        if (!(a >= 10 && a <= 60)) { err.textContent = t("v_age"); return; }
        const g = gravida.value ? parseInt(gravida.value, 10) : null;
        const op = await registerWoman({ display_name: name.value.trim(), age: a, village_id: vil.value ? Number(vil.value) : null,
          villageName: vil.selectedOptions[0]?.textContent && vil.value ? vil.selectedOptions[0].textContent : null, phone: phone.value.trim() || null, family_phone: familyPhone.value.trim() || null, abha_ref: abha.value.trim() || null,
          gravida: g && g >= 1 && g <= 20 ? g : null, high_risk_history: hrHistory, blood_group: bgSel.value || null,
          consent: { given: true, method: consent.mode, language: consent.language, read_back_confirmed: true, given_at: consent.at } });
        stepDone(op);
      }) }, t("save_register")));
  };

  const stepDone = (op) => {
    clear(root).append(h("h1", null, carePulse(t("registered_ok"))), h("p", { class: "big-name" }, op.display_name),
      h("div", { class: "card code-card" }, h("span", { class: "muted" }, t("her_code")), h("strong", { class: "code" }, prettyCode(op.code)), codeBarcode(op.code)),
      h("p", { class: "muted" }, t("code_hint", { code: op.code })),
      h("button", { class: "btn btn-primary btn-xl", onclick: () => ctx.go("/visit/" + op.code) }, t("new_visit")),
      h("button", { class: "btn btn-quiet", onclick: () => ctx.go("/") }, t("next_visit")));
    syncNow();
  };
  stepConsent();
  return root;
}

// ----------------------------------------------------------------------------------------- visit
function voiceCard(onApply) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const hasRec = typeof navigator !== "undefined" && navigator.mediaDevices && typeof MediaRecorder !== "undefined";
  const box = h("div", { class: "card voice" });
  const msg = h("p", { class: "muted", "aria-live": "polite" });
  const heard = h("div");
  const dictateBox = h("input", { class: "input", placeholder: t("voice_type_hint"), "aria-label": t("voice_type_hint") });
  let rec = null, mediaRec = null, chunks = [];

  const showReadback = (r) => {
    clear(heard);
    if (!r.heard_anything) { msg.textContent = t("voice_nothing"); return; }
    msg.textContent = "";
    heard.append(h("div", { class: "readback" }, h("small", null, t("voice_heard")), h("p", { class: "readback-text" }, r.readback), h("strong", null, t("voice_correct")),
      h("div", { class: "row" },
        h("button", { class: "btn btn-primary", type: "button", onclick: () => { onApply(r.fields); clear(heard); } }, t("voice_yes")),
        speakBtn(r.readback, getLang),
        h("button", { class: "btn btn-quiet", type: "button", onclick: () => { clear(heard); } }, t("voice_retry")))));
  };

  const parseTranscript = async (transcript) => {
    if (navigator.onLine) {
      try {
        const r = await api("/api/voice/parse", { method: "POST", body: { transcript, lang: getLang() } });
        return showReadback(r);
      } catch {}
    }
    showReadback(parseOffline(transcript, getLang()));
  };

  const btn = h("button", { class: "btn btn-secondary", type: "button", onclick: () => (rec ? rec.stop() : startSR()) }, t("voice_start"));
  async function startSR() {
    if (!SR) { msg.textContent = t("voice_unsupported"); return; }
    if (!navigator.onLine) { msg.textContent = t("voice_offline"); return; }
    clear(heard);
    rec = new SR(); rec.lang = SPEECH_LANG[getLang()]; rec.interimResults = false; rec.maxAlternatives = 1;
    rec.onstart = () => { btn.textContent = t("voice_stop"); msg.textContent = t("voice_listening"); };
    rec.onerror = () => { msg.textContent = t("voice_nothing"); };
    rec.onend = () => { rec = null; btn.textContent = t("voice_start"); };
    rec.onresult = async (e) => {
      const transcript = e.results[0][0].transcript;
      dictateBox.value = transcript;
      await parseTranscript(transcript);
    };
    rec.start();
  }

  const recBtn = hasRec ? h("button", { class: "btn btn-quiet", type: "button", onclick: () => (mediaRec ? stopAudio() : startAudio()) }, t("voice_record")) : null;
  async function startAudio() {
    if (!navigator.onLine) { msg.textContent = t("voice_offline"); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      chunks = [];
      mediaRec = new MediaRecorder(stream);
      mediaRec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      mediaRec.onstop = async () => {
        stream.getTracks().forEach((tr) => tr.stop());
        const blob = new Blob(chunks, { type: "audio/webm" });
        mediaRec = null; recBtn.textContent = t("voice_record");
        const fd = new FormData();
        fd.append("audio", blob, "visit.webm");
        try {
          const r = await api(`/api/voice/transcribe?lang=${encodeURIComponent(getLang())}`, { method: "POST", body: fd, timeout: 45000 });
          if (r.transcript) dictateBox.value = r.transcript;
          showReadback(r);
        } catch (err) {
          msg.textContent = err.status === 501 ? t("voice_unsupported") : t("voice_nothing");
        }
      };
      mediaRec.start();
      recBtn.textContent = t("voice_stop");
      msg.textContent = t("voice_recording");
    } catch {
      msg.textContent = t("voice_unsupported");
    }
  }
  function stopAudio() { if (mediaRec && mediaRec.state !== "inactive") mediaRec.stop(); }

  const QUICK_PHRASES = {
    mr: [["BP 150/100", "रक्तदाब १५० बाय १००"], ["Hb 8.5", "हिमोग्लोबिन ८.५"], ["डोकेदुखी", "डोकेदुखी"], ["रक्तस्राव", "रक्तस्राव"], ["पायांवर सूज", "पायांवर सूज"], ["बाळ हलत नाही", "बाळ हलत नाही"]],
    hi: [["BP 150/100", "बीपी 150/100"], ["Hb 8.5", "हीमोग्लोबिन 8.5"], ["सिरदर्द", "सिरदर्द"], ["रक्तस्राव", "रक्तस्राव"], ["पैरों में सूजन", "पैरों में सूजन"], ["बच्चा हिल नहीं रहा", "बच्चा हिल नहीं रहा"]],
    en: [["BP 150/100", "BP 150/100"], ["Hb 8.5", "Hb 8.5"], ["Headache", "headache"], ["Bleeding", "bleeding"], ["Swelling", "swelling"], ["Less movement", "baby not moving"]],
  };
  const quickRow = h("div", { class: "chips" }, (QUICK_PHRASES[getLang()] || QUICK_PHRASES.mr).map(([lbl, phrase]) =>
    h("button", { type: "button", class: "chip-toggle", onclick: () => {
      const cur = dictateBox.value.trim();
      dictateBox.value = cur ? (cur.includes(phrase) ? cur : `${cur} ${phrase}`) : phrase;
      parseTranscript(dictateBox.value);
    } }, "+ " + lbl)));

  const parseBtn = h("button", { class: "btn btn-quiet", type: "button", onclick: () => parseTranscript(dictateBox.value) }, t("voice_parse_btn"));
  box.append(h("strong", null, t("voice_title")), h("div", { class: "row" }, btn, recBtn), quickRow, dictateBox, parseBtn, msg, heard);
  return box;
}

export async function visitForm(ctx, preset) {
  const women = (await womenAll()).sort((a, b) => a.display_name.localeCompare(b.display_name));
  const root = h("section", { class: "page" });
  if (!women.length) return h("section", { class: "page" }, h("p", { class: "empty" }, t("no_women")), h("button", { class: "btn btn-primary", onclick: () => ctx.go("/register") }, t("register_woman")));
  const sel = h("select", { class: "input" }, h("option", { value: "" }, t("choose")), women.map((w) => h("option", { value: w.code, selected: w.code === preset }, `${w.display_name} (${prettyCode(w.code)})`)));
  const prevNote = h("p", { class: "muted small" });
  const updatePrev = () => {
    const w = women.find((x) => x.code === sel.value);
    const last = w?.visits?.[0];
    prevNote.textContent = last ? `${t("last_recorded", { t: fmtAgo(last.visit_date) })}${last.bp_sys ? ` · BP ${last.bp_sys}/${last.bp_dia}` : ""}${last.hb ? ` · Hb ${last.hb}` : ""}` : "";
  };
  sel.addEventListener("change", updatePrev);
  updatePrev();
  const num = (name, min, max, step) => h("input", { class: "input num", type: "number", inputmode: step ? "decimal" : "numeric", min, max, step, name, "aria-label": name });
  const weeks = num("weeks", 1, 45), pncDays = num("postpartum_days", 0, 42), sys = num("sys", 50, 300), dia = num("dia", 30, 200), hb = num("hb", 3, 18, "0.1");
  const tempIn = num("temp_c", 34, 43, "0.1"), pulseIn = num("pulse", 35, 220), spo2In = num("spo2", 50, 100);
  const uprotSel = h("select", { class: "input", name: "urine_protein", "aria-label": t("urine_protein") },
    [["", "uprot_none"], ["nil", "uprot_nil"], ["trace", "uprot_trace"], ["+1", "uprot_p1"], ["+2", "uprot_p2"]].map(([k, lbl]) => h("option", { value: k }, t(lbl))));
  const babyTempIn = num("baby_temp_c", 32, 42, "0.1"), babyRespIn = num("baby_resp_rate", 15, 120), babyWtIn = num("baby_weight_kg", 0.4, 12.0, "0.1");
  let kmcStarted = false, jaundiceSeen = false;
  const immChosen = new Set();
  const IMMS = ["opv1", "penta1", "rota1", "ipv1", "opv2", "penta2", "measles1"];
  let attachData = null;
  const attachPreview = h("div", { class: "stack" });
  const photoIn = h("input", { type: "file", accept: "image/*", capture: "environment", class: "input", onchange: async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      attachData = await compressPhoto(f);
      clear(attachPreview).append(
        h("span", { class: "ok small" }, t("attach_ready")),
        h("img", { class: "attach-thumb", src: attachData, alt: "MCP card" }),
        h("button", { type: "button", class: "btn btn-quiet", onclick: () => { attachData = null; photoIn.value = ""; clear(attachPreview); } }, t("attach_remove")));
    } catch { toast(t("error_generic"), "err"); }
  } });
  const lmp = h("input", { class: "input", type: "date", max: new Date().toISOString().slice(0, 10), "aria-label": t("lmp_date"), oninput: () => {
    if (!lmp.value) return;
    const diffW = Math.floor((Date.now() - new Date(lmp.value).getTime()) / (7 * 86400000));
    if (diffW >= 1 && diffW <= 45) weeks.value = String(diffW);
  } });
  const ancWrap = h("div", null, field(t("lmp_date"), lmp, t("lmp_hint")), field(t("weeks"), weeks));
  const pncWrap = h("div", { hidden: true },
    field(t("pnc_days"), pncDays),
    h("div", { class: "pair" }, field(t("baby_temp"), babyTempIn), field(t("baby_resp"), babyRespIn)),
    field(t("baby_weight_visit"), babyWtIn),
    h("label", { class: "choice" }, h("input", { type: "checkbox", onchange: (e) => (kmcStarted = e.target.checked) }), t("kmc_started")),
    h("label", { class: "choice" }, h("input", { type: "checkbox", onchange: (e) => (jaundiceSeen = e.target.checked) }), t("jaundice_seen")),
    h("span", { class: "field-label" }, t("imm_title")),
    h("div", { class: "chips" }, IMMS.map((im) =>
      h("button", { type: "button", class: "chip-toggle", "aria-pressed": "false", onclick: (e) => {
        immChosen.has(im) ? immChosen.delete(im) : immChosen.add(im);
        e.currentTarget.setAttribute("aria-pressed", immChosen.has(im));
      } }, t("imm_" + im)))));
  const ifaIn = num("ifa_given", 0, 360);
  const tdSel = h("select", { class: "input", name: "td_dose" },
    [["", "td_none"], ["td1", "td_td1"], ["td2", "td_td2"], ["booster", "td_booster"]].map(([k, lbl]) => h("option", { value: k }, t(lbl))));
  let calcGiven = false;
  const birthChosen = new Set();
  const notesIn = h("textarea", { class: "input", name: "notes", rows: 2, maxlength: 500, placeholder: t("visit_notes_hint"), "aria-label": t("visit_notes") });
  const birthWrap = h("div", { hidden: true },
    h("span", { class: "field-label" }, t("birth_doses")),
    h("div", { class: "chips" }, ["bcg", "opv0", "hepb"].map((d) =>
      h("button", { type: "button", class: "chip-toggle", "aria-pressed": "false", onclick: (e) => {
        birthChosen.has(d) ? birthChosen.delete(d) : birthChosen.add(d);
        e.currentTarget.setAttribute("aria-pressed", birthChosen.has(d));
      } }, t("dose_" + d)))));
  let visitType = "anc";
  const setVisitType = (k) => {
    visitType = k;
    typeSeg.querySelectorAll(".seg-btn").forEach((x, idx) => x.classList.toggle("on", (idx === 0 ? "anc" : "pnc") === k));
    ancWrap.hidden = k !== "anc";
    pncWrap.hidden = k !== "pnc";
    birthWrap.hidden = k !== "pnc";
  };
  const typeSeg = initTabGlide(h("div", { class: "seg", role: "group" }, [["anc", "vt_anc"], ["pnc", "vt_pnc"]].map(([k, lbl]) =>
    h("button", { type: "button", class: "seg-btn" + (visitType === k ? " on" : ""), onclick: () => setVisitType(k) }, t(lbl)))));
  const syncWomanVisitMode = () => {
    const w = women.find((x) => x.code === sel.value);
    if (w?.delivery_date) {
      setVisitType("pnc");
      if (!pncDays.value) {
        const d = Math.max(0, Math.min(42, Math.floor((Date.now() - new Date(w.delivery_date).getTime()) / 86400000)));
        pncDays.value = String(d);
      }
    }
  };
  sel.addEventListener("change", syncWomanVisitMode);
  syncWomanVisitMode();
  const chosen = new Set();
  let via = "app", assisted = false;
  const err = h("p", { class: "error", role: "alert" });
  const chips = h("div", { class: "chips" }, CRITICAL_FIRST.filter((s) => ALL_SYMPTOMS.includes(s)).map((s) =>
    h("button", { type: "button", class: "chip-toggle", "aria-pressed": "false", onclick: (e) => {
      chosen.has(s) ? chosen.delete(s) : chosen.add(s); e.currentTarget.setAttribute("aria-pressed", chosen.has(s)); } }, ...symChipContent(s))));
  const apply = (f) => {
    via = "voice";
    if (f.weeks != null) weeks.value = f.weeks;
    if (f.bp_sys != null) { sys.value = f.bp_sys; dia.value = f.bp_dia; }
    if (f.hb != null) hb.value = f.hb;
    if (f.temp_c != null) tempIn.value = f.temp_c;
    if (f.pulse != null) pulseIn.value = f.pulse;
    if (f.spo2 != null) spo2In.value = f.spo2;
    chosen.clear(); chips.querySelectorAll("button").forEach((b, i) => { const code = CRITICAL_FIRST.filter((s) => ALL_SYMPTOMS.includes(s))[i]; const on = f.symptoms.includes(code); if (on) chosen.add(code); b.setAttribute("aria-pressed", on); });
  };
  const val = (el) => (el.value === "" ? null : Number(el.value));
  const inRange = (v, lo, hi) => v === null || (v >= lo && v <= hi);

  root.append(h("button", { class: "btn btn-quiet", onclick: () => ctx.go("/") }, "‹ " + t("back")), h("h1", null, t("visit_title")),
    field(t("choose_woman"), sel), prevNote, field(t("visit_type"), typeSeg), voiceCard(apply),
    ancWrap, pncWrap,
    h("fieldset", { class: "fieldset" }, h("legend", null, t("bp")), h("div", { class: "pair" }, field(t("sys"), sys), h("span", { class: "slash" }, "/"), field(t("dia"), dia)), h("span", { class: "hint" }, t("bp_guide"))),
    field(t("hb"), hb, t("hb_hint")),
    h("details", { class: "fieldset" },
      h("summary", { class: "btn-summary" }, t("vitals_extra_title")),
      field(t("temp_c"), tempIn, t("temp_hint")),
      h("div", { class: "pair" }, field(t("pulse_bpm"), pulseIn, t("pulse_hint")), field(t("spo2_pct"), spo2In, t("spo2_hint"))),
      field(t("urine_protein"), uprotSel)),
    h("fieldset", { class: "fieldset" }, h("legend", null, t("symptoms")), chips),
    h("details", { class: "fieldset" },
      h("summary", { class: "btn-summary" }, t("prev_title")),
      field(t("ifa_given"), ifaIn, t("ifa_hint")),
      h("label", { class: "choice" }, h("input", { type: "checkbox", onchange: (e) => (calcGiven = e.target.checked) }), t("calcium_given")),
      field(t("td_dose"), tdSel),
      birthWrap),
    field(t("attach_photo"), photoIn, t("attach_hint")),
    attachPreview,
    field(t("visit_notes"), notesIn),
    h("label", { class: "choice" }, h("input", { type: "checkbox", onchange: (e) => (assisted = e.target.checked) }), t("assisted_visit")),
    err,
    h("button", { class: "btn btn-primary btn-xl", onclick: (e) => withProgress(e.currentTarget, async () => {
      err.textContent = "";
      if (!sel.value) { err.textContent = t("v_woman"); return; }
      const v = {
        visit_type: visitType,
        weeks: visitType === "anc" ? val(weeks) : null,
        postpartum_days: visitType === "pnc" ? val(pncDays) : null,
        bp_sys: val(sys), bp_dia: val(dia), hb: val(hb),
        temp_c: val(tempIn), pulse: val(pulseIn), spo2: val(spo2In), urine_protein: uprotSel.value || null,
        baby_temp_c: visitType === "pnc" ? val(babyTempIn) : null,
        baby_resp_rate: visitType === "pnc" ? val(babyRespIn) : null,
        kmc_started: visitType === "pnc" ? kmcStarted : false,
        jaundice_seen: visitType === "pnc" ? jaundiceSeen : false,
        baby_weight_kg: visitType === "pnc" ? val(babyWtIn) : null,
        immunisations_given: visitType === "pnc" ? [...immChosen] : [],
        attachment_b64: attachData,
        ifa_given: val(ifaIn), calcium_given: calcGiven, td_dose: tdSel.value || null,
        birth_doses_given: visitType === "pnc" ? [...birthChosen] : [],
        notes: notesIn.value.trim(),
      };
      if ((v.bp_sys === null) !== (v.bp_dia === null)) { err.textContent = t("v_bp"); return; }
      if (!inRange(v.weeks, 1, 45) || !inRange(v.postpartum_days, 0, 42) || !inRange(v.bp_sys, 50, 300) || !inRange(v.bp_dia, 30, 200) || !inRange(v.hb, 3, 18) || !inRange(v.temp_c, 34, 43) || !inRange(v.pulse, 35, 220) || !inRange(v.spo2, 50, 100) || !inRange(v.baby_temp_c, 32, 42) || !inRange(v.baby_resp_rate, 15, 120) || !inRange(v.baby_weight_kg, 0.4, 12) || !inRange(v.ifa_given, 0, 360) || (v.bp_sys !== null && v.bp_dia >= v.bp_sys)) { err.textContent = t("v_range"); return; }
      const { op, risk } = await recordVisit(sel.value, { ...v, symptoms: [...chosen], entered_via: via, readback_confirmed: true, assisted });
      ctx.lastResult = { code: sel.value, id: op.client_uuid, risk };
      if (navigator.onLine) await Promise.race([syncNow(), new Promise((r) => setTimeout(r, 2500))]);
      ctx.go("/result");
    }) }, t("save_visit")));
  return root;
}

export async function result(ctx) {
  const r = ctx.lastResult;
  if (!r) { ctx.go("/"); return h("div"); }
  const [w, cachedPhc] = await Promise.all([womanGet(r.code), kvGet("phcInfo").catch(() => null)]);
  const phcInfo = cachedPhc || ctx.user?.phc || null;
  const item = (await queueAll()).find((i) => i.id === r.id);
  const v = w?.visits.find((x) => x.client_uuid === r.id);
  const risk = v?.risk || r.risk; // server's answer replaces the phone's provisional one once synced
  const sent = !item;
  const key = risk.uncertain && risk.level === "low" ? "uncertain" : risk.level;
  const spokenSummary = `${t("lvl_" + key)}. ${t("adv_" + risk.advice)}`;
  return h("section", { class: "page" },
    h("h1", null, t("result_title")), h("p", { class: "big-name" }, w ? w.display_name : ""),
    riskTile(risk, { big: true }), h("p", { class: "advice" }, t("adv_" + risk.advice)),
    speakBtn(spokenSummary, getLang, key),
    risk.advice === "call_108" ? h("a", { class: "btn btn-danger btn-xl no-print", href: "tel:108", onclick: () => {
      const s = getSession();
      if (navigator.onLine && s?.token) {
        fetch("/api/events/108", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json", Authorization: "Bearer " + s.token }, body: JSON.stringify({ woman_code: r.code, visit_uuid: r.id }) }).catch(() => {});
      }
    } }, t("call_108")) : null,
    risk.level === "high" ? facilityDirectoryCard(phcInfo) : null,
    h("h2", null, t("why")), reasonList(risk.reasons),
    risk.needs_officer ? h("p", { class: "note" }, t("officer_review_note")) : null,
    h("p", { class: "note" }, carePulse(sent ? t("saved_sent") : t("saved_queued"))),
    !sent ? h("p", { class: "muted small" }, t("provisional")) : null,
    h("div", { class: "row no-print" },
      h("button", { class: "btn btn-primary btn-xl", onclick: () => ctx.go("/") }, t("next_visit")),
      w && (risk.needs_officer || risk.level === "high") ? h("button", { type: "button", class: "btn btn-secondary btn-slip", onclick: () => openReferralSlipDialog({ woman: w, visit: v || { risk }, referral: v?.referral || null, phc: phcInfo }) }, "📄 " + t("slip_btn")) : null,
      h("button", { class: "btn btn-quiet", onclick: () => window.print() }, t("print_card"))));
}

// ------------------------------------------------------------------------------------- sync page
export async function syncPage(ctx) {
  const q = await queueAll();
  const hasFailed = q.some((i) => i.status === "failed");
  const describe = (i) => (i.op.op === "create_woman" ? `${t("register_woman")}: ${i.op.display_name}` : i.op.op === "create_visit" ? `${t("new_visit")}: ${prettyCode(i.op.woman_code)}` : i.op.op === "record_delivery" ? `${t("rec_delivery")}: ${prettyCode(i.op.woman_code)}` : i.op.op === "update_birth_plan" ? `${t("birth_plan_title")}: ${prettyCode(i.op.woman_code)}` : i.op.op === "log_missed_visit" ? `${t("reschedule_btn")}: ${prettyCode(i.op.woman_code)}` : `${t("withdraw")}: ${prettyCode(i.op.woman_code)}`);
  const restoreInput = h("input", { type: "file", accept: "application/json", style: "display:none", onchange: async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      const parsed = JSON.parse(await f.text());
      const n = await importQueueBackup(parsed?.queue || parsed);
      toast(t("restore_ok", { n }), "ok");
      ctx.render();
    } catch {
      toast(t("restore_bad"), "err");
    }
    restoreInput.value = "";
  } });
  return h("section", { class: "page" },
    h("button", { type: "button", class: "btn btn-quiet", onclick: () => ctx.go("/") }, "‹ " + t("back")),
    h("h1", null, t("sync_title")),
    h("p", { class: state.online ? "ok" : "muted" }, state.online ? t("online") : t("offline")),
    h("p", { class: "muted" }, state.lastSync ? t("last_sync", { t: fmtAgo(state.lastSync) }) : t("last_sync_never")),
    hasFailed ? h("div", { class: "note" },
      h("p", { style: "margin:0 0 .5rem" }, t("sync_conflict_hint")),
      state.online ? h("button", { type: "button", class: "btn btn-secondary", onclick: (e) => withProgress(e.currentTarget, async () => { await refreshFromServer(); ctx.render(); }) }, t("refresh_status")) : null) : null,
    h("div", { class: "row" },
      h("button", { class: "btn btn-primary", disabled: !state.online, onclick: (e) => withProgress(e.currentTarget, async () => { await syncNow(); ctx.render(); }) }, t("sync_now")),
      restoreInput,
      h("button", { type: "button", class: "btn btn-quiet btn-restore-queue", onclick: () => restoreInput.click() }, "📥 " + t("restore_queue")),
      q.length ? h("button", { class: "btn btn-quiet", onclick: () => {
        const blob = new Blob([JSON.stringify({ exported_at: new Date().toISOString(), queue: q }, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = `asha-saathi-queue-${new Date().toISOString().slice(0, 10)}.json`;
        document.body.append(a); a.click(); a.remove(); URL.revokeObjectURL(url);
      } }, t("backup_queue")) : null),
    q.length ? h("div", { class: "stack" }, q.map((i) => h("div", { class: "card" + (i.status === "failed" ? " failed" : "") },
      h("strong", null, describe(i)), h("span", { class: "muted small" }, i.status === "failed" ? `${t("sync_failed")}: ${i.error}` : t("queued_state")),
      i.status === "failed" ? h("div", { class: "row" },
        h("button", { class: "btn btn-secondary", onclick: async () => { await retryFailed(); ctx.render(); } }, t("sync_retry")),
        h("button", { class: "btn btn-quiet", onclick: async () => {
          const code = i.op.woman_code || i.op.code;
          const srv = code ? await womanGet(code).catch(() => null) : null;
          const dlg = h("dialog", { class: "dialog" },
            h("h2", null, t("sync_diff_title")),
            h("div", { class: "diff-grid" },
              h("div", null, h("strong", { class: "small" }, t("sync_diff_local")), h("pre", { class: "note mono small", style: "white-space:pre-wrap" }, JSON.stringify(i.op, null, 2))),
              h("div", null, h("strong", { class: "small" }, t("sync_diff_server")), h("pre", { class: "note mono small", style: "white-space:pre-wrap" }, srv ? JSON.stringify({ code: srv.code, status: srv.status, last_level: srv.last_level, delivery_date: srv.delivery_date, next_visit_due: srv.next_visit_due }, null, 2) : "Not found / withdrawn"))),
            h("div", { class: "row" },
              h("button", { type: "button", class: "btn btn-primary", onclick: async () => { dlg.close(); await retryFailed(); ctx.render(); } }, t("sync_retry")),
              h("button", { type: "button", class: "btn btn-danger-quiet", onclick: async () => { dlg.close(); await dismissItem(i.id); ctx.render(); } }, t("sync_dismiss")),
              h("button", { type: "button", class: "btn btn-quiet", onclick: () => dlg.close() }, t("close"))));
          dlg.addEventListener("close", () => dlg.remove());
          document.body.append(dlg);
          dlg.showModal();
        } }, t("sync_diff_btn")),
        h("button", { class: "btn btn-quiet", onclick: async () => { await dismissItem(i.id); ctx.render(); } }, t("sync_dismiss"))) : null)))
      : h("p", { class: "empty" }, t("sync_empty")));
}
