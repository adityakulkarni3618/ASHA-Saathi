import { api } from "./api.js";
import { t, getLang } from "./i18n.js";
import { h, clear, confirmDialog, fmtDateTime, speakBtn, scanQrDialog, canScanQr, toast, withProgress } from "./ui.js?v=33";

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
