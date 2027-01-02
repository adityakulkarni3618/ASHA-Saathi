import { api } from "./api.js";
import { t, getLang } from "./i18n.js";
import { h, clear, confirmDialog, fmtDateTime, speakBtn, scanQrDialog, canScanQr, toast, withProgress, reasonList } from "./ui.js?v=33";

export function statusPage(ctx) {
  const out = h("div", { class: "card status-out", "aria-live": "polite" });
  const input = h("input", { class: "input code-input", maxlength: 12, autocomplete: "off", autocapitalize: "characters", "aria-label": t("status_enter"), placeholder: "ABCD-2345" });
  const check = async () => {
    clear(out);
    try {
      const r = await api("/api/public/status/" + encodeURIComponent(input.value), { auth: false });
      const label = t("st_" + r.status);
      const kids = [h("strong", { class: "status-word" }, label), speakBtn(label, getLang)];
      if (r.updated_at) kids.push(h("span", { class: "muted" }, fmtDateTime(r.updated_at)));
      out.append(...kids);
    } catch (e) {
      out.append(h("span", { class: "muted" }, e.network ? t("voice_offline") : t("status_notfound")));
    }
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") check(); });

  const wPhone = h("input", { class: "input", type: "tel", inputmode: "tel", maxlength: 15, placeholder: "9876543210", "aria-label": t("phone") });
  const wMsg = h("p", { class: "error", role: "alert" });
  const doWithdraw = async () => {
    wMsg.textContent = "";
    if (!input.value.trim() || !wPhone.value.trim()) { wMsg.textContent = t("pub_withdraw_fail"); return; }
    if (!(await confirmDialog({ title: t("withdraw_title"), body: t("withdraw_body"), confirmLabel: t("withdraw_confirm"), danger: true, holdMs: 900 }))) return;
    try {
      await api("/api/public/withdraw", { method: "POST", body: { code: input.value.trim(), phone: wPhone.value.trim() }, auth: false });
      clear(out);
      toast(t("withdraw_done"), "ok");
      input.value = ""; wPhone.value = "";
    } catch (e) {
      wMsg.textContent = e.network ? t("voice_offline") : t("pub_withdraw_fail");
    }
  };

  return h("section", { class: "page" },
    h("h1", null, t("status_title")),
    h("label", { class: "field" }, h("span", { class: "field-label" }, t("status_enter")),
      h("div", { class: "row" }, input, canScanQr() ? h("button", { type: "button", class: "btn btn-secondary", onclick: () => scanQrDialog((code) => { input.value = code; check(); }) }, t("scan_card")) : null)),
    h("button", { type: "button", class: "btn btn-primary btn-xl", onclick: (e) => withProgress(e.currentTarget, check) }, t("status_check")),
    out,
    h("p", { class: "muted small" }, t("status_sms")),
    h("details", { class: "card", style: "display:block;margin-top:1.2rem" },
      h("summary", { class: "btn-summary" }, t("pub_withdraw_title")),
      h("p", { class: "muted small", style: "margin-top:.6rem" }, t("pub_withdraw_hint")),
      h("label", { class: "field" }, h("span", { class: "field-label" }, t("phone")), wPhone),
      wMsg,
      h("button", { type: "button", class: "btn btn-danger-quiet", style: "margin-top:.4rem", onclick: doWithdraw }, t("pub_withdraw_btn"))),
    h("button", { type: "button", class: "btn btn-quiet", style: "margin-top:1rem", onclick: () => ctx.go("/") }, "‹ " + t("back")));
}

export async function fruPassPage(ctx, token) {
  const root = h("section", { class: "page" }, h("button", { type: "button", class: "btn btn-quiet", onclick: () => ctx.go("/") }, "‹ " + t("back")));
  if (!token) return root.append(h("p", { class: "empty" }, "Missing FRU Arrival Pass token.")), root;
  const load = async () => {
    const p = await api(`/api/public/fru-pass/${encodeURIComponent(token)}`, { auth: false });
    clear(root);
    const outSel = h("select", { class: "input" },
      [["arrived", "Arrived at Hospital"], ["treated_phc", "Stabilized / Treated"], ["referred_fru", "Admitted to FRU"], ["delivered", "Delivered"]].map(([k, lbl]) =>
        h("option", { value: k, selected: p.outcome === k }, lbl)));
    const noteIn = h("input", { class: "input", value: p.outcome_note || "", placeholder: "Arrival / admission note", maxlength: 300 });
    root.append(
      h("button", { type: "button", class: "btn btn-quiet", onclick: () => ctx.go("/") }, "‹ " + t("back")),
      h("h1", null, "🏥 Scoped FRU Arrival Pass"),
      h("p", { class: "muted small" }, [p.external_ref || p.woman_code, `${p.age} yrs`, p.blood_group ? (p.rh_negative ? `${p.blood_group} Rh−` : p.blood_group) : null, p.village || "n/a", p.phc_name, p.fru_name].filter(Boolean).join(" · ")),
      h("div", { class: "card", style: "flex-direction:column;align-items:stretch;gap:.4rem" },
        h("div", { class: "facility-head" },
          h("strong", null, `Risk: ${String(p.risk_level || "").toUpperCase()}${p.critical ? " (CRITICAL)" : ""}`),
          h("span", { class: "chip ok" }, `Outcome: ${p.outcome}`)),
        h("p", { class: "small", style: "margin:0" }, [
          p.bp ? `BP ${p.bp}` : null,
          p.hb != null ? `Hb ${p.hb}` : null,
          p.temp_c != null ? `${p.temp_c}°C` : null,
          p.pulse != null ? `Pulse ${p.pulse}` : null,
          p.spo2 != null ? `SpO2 ${p.spo2}%` : null,
          p.urine_protein ? `Protein ${p.urine_protein}` : null,
        ].filter(Boolean).join(" · ") || "No vitals recorded"),
        p.decision_note ? h("p", { class: "note" }, p.decision_note) : null,
        p.attachment_b64 ? h("img", { class: "attach-thumb", src: p.attachment_b64, alt: "MCP/Lab Slip" }) : null,
        reasonList(p.reasons || [], "en")),
      h("div", { class: "card", style: "flex-direction:column;align-items:stretch;gap:.45rem;margin-top:.75rem" },
        h("h2", { style: "margin:0" }, "FRU Desk Check-in"),
        outSel, noteIn,
        h("button", { type: "button", class: "btn btn-primary", onclick: (e) => withProgress(e.currentTarget, async () => {
          await api(`/api/public/fru-pass/${encodeURIComponent(token)}/checkin`, { method: "POST", body: { outcome: outSel.value, note: noteIn.value }, auth: false });
          toast("FRU check-in recorded", "ok");
          await load();
        }) }, "Check In / Update Outcome")));
  };
  try {
    await load();
  } catch (e) {
    root.append(h("p", { class: "error" }, e.message || "Arrival pass not found or inactive."));
  }
  return root;
}
