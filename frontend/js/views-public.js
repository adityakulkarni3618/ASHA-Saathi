import { api } from "./api.js";
import { t } from "./i18n.js";
import { h, clear, fmtDateTime } from "./ui.js";

export function statusPage(ctx) {
  const out = h("div", { class: "card status-out", "aria-live": "polite" });
  const input = h("input", { class: "input code-input", maxlength: 12, autocomplete: "off", autocapitalize: "characters", "aria-label": t("status_enter"), placeholder: "ABCD-2345" });
  const check = async () => {
    clear(out);
    try { const r = await api("/api/public/status/" + encodeURIComponent(input.value), { auth: false });
      out.append(h("strong", { class: "status-word" }, t("st_" + r.status)), r.updated_at ? h("span", { class: "muted" }, fmtDateTime(r.updated_at)) : null);
    } catch (e) { out.append(h("span", { class: "muted" }, e.network ? t("voice_offline") : t("status_notfound"))); }
  };
  return h("section", { class: "page" }, h("h1", null, t("status_title")), h("label", { class: "field" }, h("span", { class: "field-label" }, t("status_enter")), input),
    h("button", { class: "btn btn-primary btn-xl", onclick: check }, t("status_check")), out, h("p", { class: "muted small" }, t("status_sms")),
    h("button", { class: "btn btn-quiet", onclick: () => ctx.go("/") }, "‹ " + t("back")));
}
