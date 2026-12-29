// Interactive bilingual Field Guide / Sandbox Walkthrough for ASHAs (writes zero patient data).
import { t } from "./i18n.js";
import { h, clear, speakBtn } from "./ui.js?v=33";

const STEPS = [
  ["tour_s1_t", "tour_s1_b", "🗣️"],
  ["tour_s2_t", "tour_s2_b", "🎙️"],
  ["tour_s3_t", "tour_s3_b", "🚑"],
  ["tour_s4_t", "tour_s4_b", "🔒"],
];

export function openGuidedTour(onFinish = () => {}) {
  let step = 0;
  const box = h("div");
  const dlg = h("dialog", { class: "dialog tour-dialog" }, box);

  const renderStep = () => {
    const [tk, bk, ico] = STEPS[step];
    clear(box).append(
      h("div", { class: "row", style: "justify-content:space-between;align-items:center;margin:0 0 .5rem" },
        h("span", { class: "chip" }, `${step + 1} / ${STEPS.length}`),
        h("button", { type: "button", class: "btn btn-quiet", style: "min-height:36px;padding:.2rem .6rem", onclick: () => {
          try { localStorage.setItem("asha_tour_done", "1"); } catch {}
          dlg.close();
          onFinish();
        } }, t("close"))),
      h("div", { class: "tour-hero" }, ico),
      h("h2", { style: "margin:.35rem 0" }, t(tk)),
      h("p", { class: "muted", style: "margin:.25rem 0 .75rem" }, t(bk)),
      speakBtn(() => `${t(tk)}. ${t(bk)}`),
      h("div", { class: "row", style: "justify-content:space-between;margin-top:.85rem" },
        step > 0 ? h("button", { type: "button", class: "btn btn-quiet", onclick: () => { step--; renderStep(); } }, "‹ " + t("back")) : h("span"),
        step < STEPS.length - 1
          ? h("button", { type: "button", class: "btn btn-primary", onclick: () => { step++; renderStep(); } }, t("continue") + " ›")
          : h("button", { type: "button", class: "btn btn-primary", onclick: () => {
            try { localStorage.setItem("asha_tour_done", "1"); } catch {}
            dlg.close();
            onFinish();
          } }, t("tour_done_btn"))));
  };

  renderStep();
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}
