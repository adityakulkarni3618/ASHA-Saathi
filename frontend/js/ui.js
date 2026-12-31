// Small DOM helpers. All text goes through text nodes, never innerHTML, so nothing a user or the
// server sends can inject markup.
import { t, reasonText, getLang, SPEECH_LANG } from "./i18n.js";
import { qrSvg } from "./qr.js";
import { scanRealFace } from "./face.js";

export function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

const NS = "http://www.w3.org/2000/svg";
function svg(paths, size = 28) {
  const s = document.createElementNS(NS, "svg");
  s.setAttribute("viewBox", "0 0 32 32"); s.setAttribute("width", size); s.setAttribute("height", size);
  s.setAttribute("aria-hidden", "true"); s.setAttribute("fill", "none"); s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", "3"); s.setAttribute("stroke-linecap", "round"); s.setAttribute("stroke-linejoin", "round");
  for (const d of paths) { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); s.append(p); }
  return s;
}
// Each risk level has its own shape as well as its own colour, so it reads without colour vision.
const SHAPES = {
  low: ["M16 3a13 13 0 1 0 0.01 0z", "M9.5 16.5l4.5 4.5 8.5-9.5"],
  watch: ["M16 3.5L29 27H3z", "M16 12v7", "M16 23.2v.1"],
  high: ["M11 3h10l8 8v10l-8 8H11l-8-8V11z", "M16 9.5v9", "M16 22.5v.1"],
  uncertain: ["M5 5h22v22H5z", "M12.5 12.5a3.6 3.6 0 1 1 5 3.3c-1.2.6-1.5 1.2-1.5 2.4", "M16 23.2v.1"],
};
export const levelKey = (level, uncertain) => (uncertain && level === "low" ? "uncertain" : level);
export const icon = (name, size) => svg(SHAPES[name] || [], size);

// Offline scannable ISO QR code SVG for printed cards (zero external dependencies).
export function codeBarcode(code) {
  return qrSvg("ASHA:" + String(code || "").replace(/[^A-Z0-9]/gi, "").toUpperCase(), 116);
}

export function canScanQr() {
  return typeof window !== "undefined" && "BarcodeDetector" in window && navigator.mediaDevices?.getUserMedia;
}

export async function scanQrDialog(onCode) {
  if (!canScanQr()) { toast(t("scan_unsupported"), "err"); return; }
  let stream = null, raf = 0;
  const video = h("video", { playsinline: true, muted: true, style: "width:100%;border-radius:12px;background:#000" });
  const dlg = h("dialog", { class: "dialog" },
    h("h2", null, t("scan_card")),
    h("p", { class: "muted small" }, t("scan_hint")),
    video,
    h("div", { class: "row" }, h("button", { class: "btn btn-quiet", onclick: () => dlg.close() }, t("cancel"))));
  const cleanup = () => {
    if (raf) cancelAnimationFrame(raf);
    if (stream) stream.getTracks().forEach((tr) => tr.stop());
    dlg.remove();
  };
  dlg.addEventListener("close", cleanup);
  document.body.append(dlg);
  dlg.showModal();
  try {
    stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    video.srcObject = stream;
    await video.play();
    const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
    const tick = async () => {
      if (!dlg.open) return;
      try {
        const codes = await detector.detect(video);
        if (codes.length && codes[0].rawValue) {
          const clean = codes[0].rawValue.replace(/^ASHA:/i, "").replace(/[^A-Z0-9]/gi, "").toUpperCase();
          if (clean.length === 8) { dlg.close(); onCode(clean); return; }
        }
      } catch {}
      raf = requestAnimationFrame(tick);
    };
    tick();
  } catch {
    dlg.close();
    toast(t("scan_unsupported"), "err");
  }
}

export function riskTile(risk, { big = false } = {}) {
  const key = levelKey(risk.level, risk.uncertain);
  return h("div", { class: `risk risk-${key}${big ? " risk-big" : ""}`, role: "status" },
    h("span", { class: "risk-icon" }, icon(key, big ? 44 : 26)),
    h("span", { class: "risk-text" }, h("strong", null, t("lvl_" + key)), big && h("small", null, t("conf", { n: risk.confidence }))));
}
export const riskDot = (level, uncertain) => h("span", { class: `dot dot-${levelKey(level, uncertain)}`, title: t("lvl_" + levelKey(level, uncertain)) }, icon(levelKey(level, uncertain), 16));

export function reasonList(reasons, lang = getLang()) {
  const shown = reasons.filter((r) => r.points > 0 || r.severity === "info" || r.code.startsWith("trend_"));
  return h("ul", { class: "reasons" }, shown.map((r) => h("li", { class: `reason reason-${r.severity}` }, reasonText(r, lang))));
}

export function field(label, input, hint, error) {
  return h("label", { class: "field" }, h("span", { class: "field-label" }, label), input, hint && h("span", { class: "hint" }, hint), error && h("span", { class: "error", role: "alert" }, error));
}

export function toast(msg, kind = "") {
  const box = document.getElementById("toasts");
  const el = h("div", { class: `toast ${kind}`, role: "status" }, msg);
  box.append(el);
  setTimeout(() => el.remove(), 4200);
}

export function confirmDialog({ title, body, confirmLabel, danger = false, holdMs = 0 }) {
  return new Promise((resolve) => {
    let okBtn;
    let done = false;
    const finish = (val) => {
      if (done) return;
      done = true;
      dlg.close();
      dlg.remove();
      resolve(val);
    };
    if (holdMs > 0) {
      let timer = 0;
      const fillBar = h("span", { class: "hold-fill", "aria-hidden": "true" });
      okBtn = h("button", { class: `btn btn-hold ${danger ? "btn-danger" : "btn-primary"}`, type: "button", style: `--hold-ms:${holdMs}ms` },
        fillBar, h("span", { class: "hold-label" }, confirmLabel));
      const startHold = () => {
        if (done || timer) return;
        okBtn.classList.add("holding");
        timer = setTimeout(() => finish(true), holdMs);
      };
      const cancelHold = () => {
        clearTimeout(timer);
        timer = 0;
        okBtn.classList.remove("holding");
      };
      okBtn.addEventListener("pointerdown", (e) => { if (e.button === 0 || e.pointerType !== "mouse") startHold(); });
      ["pointerup", "pointerleave", "pointercancel"].forEach((ev) => okBtn.addEventListener(ev, cancelHold));
      okBtn.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) startHold(); });
      okBtn.addEventListener("keyup", cancelHold);
    } else {
      okBtn = h("button", { class: `btn ${danger ? "btn-danger" : "btn-primary"}`, onclick: () => finish(true) }, confirmLabel);
    }
    const dlg = h("dialog", { class: "dialog" },
      h("h2", null, title), h("p", null, body),
      holdMs > 0 ? h("p", { class: "muted small" }, t("hold_hint")) : null,
      h("div", { class: "row" },
        h("button", { class: "btn btn-quiet", onclick: () => finish(false) }, t("cancel")),
        okBtn));
    dlg.addEventListener("close", () => finish(false));
    document.body.append(dlg);
    dlg.showModal();
  });
}

const dtf = (opts) => new Intl.DateTimeFormat(getLang() === "en" ? "en-IN" : getLang() + "-IN", opts);
export const fmtDate = (iso) => (iso ? dtf({ day: "numeric", month: "short" }).format(new Date(iso)) : "–");
export const fmtDateTime = (iso) => (iso ? dtf({ day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(iso)) : "–");
export const fmtAgo = (iso) => {
  if (!iso) return "–";
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : fmtDate(iso);
};
export function playRiskCue(cueKey = "watch") {
  const safe = ["low", "watch", "high", "uncertain"].includes(cueKey) ? cueKey : "watch";
  try {
    const a = new Audio(`/audio/${safe}.wav`);
    a.play().catch(() => {});
    return true;
  } catch {
    return false;
  }
}

export function speak(text, lang = getLang(), cueKey = "watch") {
  playRiskCue(cueKey);
  if (typeof window === "undefined" || !("speechSynthesis" in window) || !text) return false;
  try {
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    const target = SPEECH_LANG[lang] || "en-IN";
    u.lang = target;
    const voices = window.speechSynthesis.getVoices?.() || [];
    const match = voices.find((v) => v.lang?.toLowerCase().startsWith(lang));
    if (match) u.voice = match;
    u.rate = 0.92;
    window.speechSynthesis.speak(u);
    return true;
  } catch {
    return false;
  }
}

export function speakBtn(textOrFn, langOrFn = getLang, cueKey = "watch") {
  return h("button", {
    type: "button",
    class: "btn btn-quiet btn-speak no-print",
    onclick: () => {
      const txt = typeof textOrFn === "function" ? textOrFn() : textOrFn;
      const lng = typeof langOrFn === "function" ? langOrFn() : langOrFn;
      speak(txt, lng, cueKey);
    },
  }, "🔊 " + t("listen"));
}

export const clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); return el; };

// 04. Tab Pill Glide: slides a smooth GPU pill behind .on inside .seg or .tabs containers
export function initTabGlide(container, selector = ".on") {
  if (!container) return container;
  const pill = document.createElement("span");
  pill.className = "glide-pill";
  pill.setAttribute("aria-hidden", "true");
  container.prepend(pill);

  const sync = () => {
    const active = container.querySelector(selector);
    if (!active || active.offsetWidth === 0) {
      container.classList.remove("has-glide");
      return;
    }
    container.style.setProperty("--gx", active.offsetLeft + "px");
    container.style.setProperty("--gy", active.offsetTop + "px");
    container.style.setProperty("--gw", active.offsetWidth + "px");
    container.style.setProperty("--gh", active.offsetHeight + "px");
    container.classList.add("has-glide");
  };
  container.addEventListener("click", () => requestAnimationFrame(sync));
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(sync).observe(container);
  requestAnimationFrame(sync);
  return container;
}

// 10. Liquid Care Pulse SVG (reassuring care-saved indicator)
export function carePulse(label) {
  const s = document.createElementNS(NS, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("aria-hidden", "true");
  const p = document.createElementNS(NS, "path");
  p.setAttribute("d", "M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z");
  p.setAttribute("fill", "currentColor");
  s.append(p);
  const iconWrap = h("span", { class: "care-pulse" }, s);
  return label ? h("span", { class: "care-badge" }, iconWrap, h("span", null, label)) : iconWrap;
}

// 05. Skeleton Handoff placeholder while async route loads
export function skeletonPage(wide = false) {
  return h("section", { class: "page" + (wide ? " wide" : ""), "aria-busy": "true", "aria-label": t("loading") },
    h("div", { class: "skel skel-title" }),
    h("div", { class: "skel-row" }, h("div", { class: "skel skel-box" }), h("div", { class: "skel skel-box" }), h("div", { class: "skel skel-box" })),
    h("div", { class: "skel skel-card" }),
    h("div", { class: "skel skel-card" }),
    h("div", { class: "skel skel-card" }));
}

// 06. Button to Progress helper (prevents double clicks and shows crisp spinner)
export async function withProgress(btn, fn) {
  if (!btn || btn.disabled) return;
  const spin = h("span", { class: "btn-spin", "aria-hidden": "true" });
  const prevDisabled = btn.disabled;
  btn.disabled = true;
  btn.classList.add("btn-progress");
  btn.prepend(spin);
  try {
    return await fn();
  } finally {
    spin.remove();
    btn.classList.remove("btn-progress");
    btn.disabled = prevDisabled;
  }
}

// 07. Origin-Aware Menu / Dialog spring based on last pointer tap location
if (typeof window !== "undefined" && typeof HTMLDialogElement !== "undefined") {
  let lastTap = null;
  window.addEventListener("pointerdown", (e) => {
    lastTap = { x: e.clientX, y: e.clientY, at: Date.now() };
  }, { capture: true, passive: true });
  const origShowModal = HTMLDialogElement.prototype.showModal;
  HTMLDialogElement.prototype.showModal = function () {
    if (lastTap && Date.now() - lastTap.at < 800) {
      const dx = Math.max(-220, Math.min(220, Math.round(lastTap.x - window.innerWidth / 2)));
      const dy = Math.max(-220, Math.min(220, Math.round(lastTap.y - window.innerHeight / 2)));
      this.style.setProperty("--dx", dx + "px");
      this.style.setProperty("--dy", dy + "px");
    }
    return origShowModal.call(this);
  };
}

// 03. Magnetic Button & 09. Velocity Tilt (enabled only on desktop fine-pointer devices)
if (typeof window !== "undefined" && window.matchMedia) {
  const canHover = window.matchMedia("(hover: hover) and (pointer: fine)").matches;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (canHover && !reduced) {
    let activeMag = null;
    let activeTilt = null;
    let lastX = 0, lastY = 0;

    document.addEventListener("pointermove", (e) => {
      const btn = e.target?.closest?.(".btn-primary, .btn-secondary");
      if (activeMag && activeMag !== btn) {
        activeMag.style.removeProperty("--mx");
        activeMag.style.removeProperty("--my");
      }
      activeMag = btn || null;
      if (btn && !btn.disabled) {
        const r = btn.getBoundingClientRect();
        const dx = ((e.clientX - (r.left + r.width / 2)) / Math.max(1, r.width / 2)) * 4;
        const dy = ((e.clientY - (r.top + r.height / 2)) / Math.max(1, r.height / 2)) * 3;
        btn.style.setProperty("--mx", dx.toFixed(1) + "px");
        btn.style.setProperty("--my", dy.toFixed(1) + "px");
      }

      const card = e.target?.closest?.(".stat, .mini-stat");
      if (activeTilt && activeTilt !== card) {
        activeTilt.style.removeProperty("--rx");
        activeTilt.style.removeProperty("--ry");
      }
      activeTilt = card || null;
      if (card) {
        const r = card.getBoundingClientRect();
        const nx = (e.clientX - (r.left + r.width / 2)) / Math.max(1, r.width / 2);
        const ny = (e.clientY - (r.top + r.height / 2)) / Math.max(1, r.height / 2);
        const vx = Math.max(-1.5, Math.min(1.5, (e.clientX - lastX) * 0.08));
        const vy = Math.max(-1.5, Math.min(1.5, (e.clientY - lastY) * 0.08));
        card.style.setProperty("--ry", Math.max(-4.5, Math.min(4.5, nx * 3.5 + vx)).toFixed(2) + "deg");
        card.style.setProperty("--rx", Math.max(-4.5, Math.min(4.5, -ny * 3.5 - vy)).toFixed(2) + "deg");
      }
      lastX = e.clientX;
      lastY = e.clientY;
    }, { passive: true });
  }
}

// 11. Face ID / Biometric Scan -> Processing -> Unlocked -> Swirling Wave Splash
function faceMeshSvg() {
  const s = document.createElementNS(NS, "svg");
  s.setAttribute("viewBox", "0 0 100 100");
  s.setAttribute("width", "104");
  s.setAttribute("height", "104");
  s.setAttribute("aria-hidden", "true");
  const add = (tag, attrs) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    s.append(el);
  };
  // Outer scanner corner brackets
  for (const d of ["M12 28V16a4 4 0 0 1 4-4h12", "M72 12h12a4 4 0 0 1 4 4v12", "M12 72v12a4 4 0 0 0 4 4h12", "M72 88h12a4 4 0 0 0 4-4V72"]) {
    add("path", { d, fill: "none", stroke: "#2ee58a", "stroke-width": "3", "stroke-linecap": "round" });
  }
  // Wireframe 3D face mesh lines
  for (const d of [
    "M50 22c-14 0-22 11-22 26 0 16 9 30 22 30s22-14 22-30c0-15-8-26-22-26z",
    "M50 22v56",
    "M30 42c6-4 14-4 20 0 6-4 14-4 20 0",
    "M32 49c4-3 10-3 14 0 M54 49c4-3 10-3 14 0",
    "M46 46v12l4 3 4-3V46",
    "M40 65c6 5 14 5 20 0",
    "M31 56l19 6 19-6 M34 33l16 5 16-5",
  ]) {
    add("path", { d, fill: "none", stroke: "rgba(46,229,138,0.75)", "stroke-width": "1.35", "stroke-linecap": "round" });
  }
  return s;
}

function showWaveSplash(onReveal) {
  const waveSvg = document.createElementNS(NS, "svg");
  waveSvg.setAttribute("viewBox", "0 0 1440 900");
  waveSvg.setAttribute("preserveAspectRatio", "none");
  [
    ["M0,360 C320,210 680,520 1440,260 L1440,900 L0,900 Z", "#0b5d51", "0.88"],
    ["M0,480 C440,340 920,620 1440,380 L1440,900 L0,900 Z", "#1b7a98", "0.75"],
    ["M0,620 C480,480 960,720 1440,510 L1440,900 L0,900 Z", "#35499e", "0.65"],
  ].forEach(([d, fill, opacity]) => {
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", d);
    p.setAttribute("fill", fill);
    p.setAttribute("opacity", opacity);
    waveSvg.append(p);
  });
  const splash = h("div", { class: "wave-splash", style: "pointer-events:none", "aria-hidden": "true" },
    h("div", { class: "wave-layers" }, waveSvg),
    h("div", { class: "wave-logo" },
      h("div", { class: "wave-logo-badge" }, h("img", { src: "/icons/icon-192.png", alt: "" })),
      h("strong", null, t("app_name"))));
  document.body.append(splash);
  if (onReveal) onReveal();
  setTimeout(() => splash.remove(), 820);
}

// 13. Shared Inline Vitals Trend Sparkline (Systolic BP + Haemoglobin)
export function vitalsSparkline(points, ariaLabel = "Vitals trend across recent visits") {
  const pts = (points || []).filter((p) => p && (p.sys != null || p.hb != null));
  if (pts.length < 2) return null;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 260 66");
  svg.setAttribute("class", "spark");
  svg.setAttribute("aria-label", ariaLabel);

  const drawSeries = (vals, minV, maxV, color) => {
    const valid = vals.map((val, i) => (val == null ? null : {
      x: 12 + (i * 236) / Math.max(1, vals.length - 1),
      y: 56 - ((Math.max(minV, Math.min(maxV, val)) - minV) / (maxV - minV)) * 44,
    })).filter(Boolean);
    if (valid.length < 2) return;
    const poly = document.createElementNS(NS, "polyline");
    poly.setAttribute("fill", "none");
    poly.setAttribute("stroke", color);
    poly.setAttribute("stroke-width", "2.5");
    poly.setAttribute("points", valid.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" "));
    svg.append(poly);
    valid.forEach((p) => {
      const c = document.createElementNS(NS, "circle");
      c.setAttribute("cx", p.x.toFixed(1));
      c.setAttribute("cy", p.y.toFixed(1));
      c.setAttribute("r", "3.2");
      c.setAttribute("fill", color);
      svg.append(c);
    });
  };
  drawSeries(pts.map((p) => p.sys), 80, 180, "#a8221b");
  drawSeries(pts.map((p) => p.hb), 5, 14, "#0b5d51");
  return h("div", { class: "spark-wrap" },
    svg,
    h("div", { class: "row small muted" },
      h("span", { style: "color:#a8221b;font-weight:700" }, "● Systolic BP"),
      h("span", { style: "color:#0b5d51;font-weight:700" }, "● Haemoglobin")));
}

export function programChartSvg(days) {
  if (!Array.isArray(days) || !days.length) return null;
  const maxTotal = Math.max(1, ...days.map((d) => d.total || 0));
  const w = 320, hPx = 112, barW = 24, gap = (w - 28 - days.length * barW) / Math.max(1, days.length - 1);
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${w} ${hPx + 22}`);
  svg.setAttribute("class", "trend-chart");
  svg.setAttribute("aria-label", "7-day visits by risk level");

  const add = (tag, attrs, txt) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
    if (txt != null) el.textContent = String(txt);
    svg.append(el);
  };

  days.forEach((d, idx) => {
    const x = 14 + idx * (barW + gap);
    const scale = (n) => Math.round(((n || 0) / maxTotal) * (hPx - 14));
    let yCur = hPx;
    for (const [k, color] of [["low", "#157347"], ["watch", "#c47f00"], ["high", "#a8221b"]]) {
      const segH = scale(d[k]);
      if (segH > 0) {
        yCur -= segH;
        add("rect", { x: x.toFixed(1), y: yCur, width: barW, height: segH, rx: 3, fill: color });
      }
    }
    if ((d.total || 0) === 0) {
      add("rect", { x: x.toFixed(1), y: hPx - 3, width: barW, height: 3, rx: 1.5, fill: "#cbd5d1" });
    } else {
      add("text", { x: (x + barW / 2).toFixed(1), y: Math.max(10, yCur - 3), "text-anchor": "middle", "font-size": "9.5", fill: "currentColor" }, d.total);
    }
    add("text", { x: (x + barW / 2).toFixed(1), y: hPx + 14, "text-anchor": "middle", "font-size": "9", opacity: "0.72", fill: "currentColor" }, String(d.date || "").slice(5));
  });

  return h("div", { class: "card chart-card" },
    h("strong", null, "7-Day Screening Volume & Risk Mix"),
    svg,
    h("div", { class: "row small muted", style: "margin:0" },
      h("span", { style: "color:#157347;font-weight:700" }, "● Low"),
      h("span", { style: "color:#c47f00;font-weight:700" }, "● Watch"),
      h("span", { style: "color:#a8221b;font-weight:700" }, "● High")));
}

export function slaGaugeSvg(pct) {
  const val = pct == null ? null : Math.max(0, Math.min(100, Number(pct)));
  const r = 28, c = 2 * Math.PI * r;
  const dash = val == null ? 0 : (val / 100) * c;
  const color = val == null ? "#94a3b8" : val >= 85 ? "#157347" : val >= 60 ? "#c47f00" : "#a8221b";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 72 72");
  svg.setAttribute("width", "72");
  svg.setAttribute("height", "72");
  svg.setAttribute("aria-label", "SLA compliance gauge");
  const mk = (attrs, txt) => {
    const el = document.createElementNS(NS, txt != null ? "text" : "circle");
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
    if (txt != null) el.textContent = txt;
    svg.append(el);
  };
  mk({ cx: 36, cy: 36, r, fill: "none", stroke: "#dce5e1", "stroke-width": 7 });
  if (dash > 0) {
    mk({ cx: 36, cy: 36, r, fill: "none", stroke: color, "stroke-width": 7, "stroke-linecap": "round", "stroke-dasharray": `${dash.toFixed(1)} ${c.toFixed(1)}`, transform: "rotate(-90 36 36)" });
  }
  mk({ x: 36, y: 40, "text-anchor": "middle", "font-size": "13.5", "font-weight": "800", fill: "currentColor" }, val == null ? "–" : `${Math.round(val)}%`);
  return h("div", { class: "card chart-card sla-gauge-card" },
    svg,
    h("div", null, h("strong", null, "30-Min SLA Compliance"), h("p", { class: "muted small", style: "margin:.2rem 0 0" }, val == null ? "No decided referrals yet." : "Share of referrals decided within SLA window.")));
}

export function playBiometricSequence({ verifyFn, onDone, realFace = false, expectedVectors = null, onFaceCaptured = null } = {}) {
  const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  if (reduced && !realFace) {
    return (verifyFn ? Promise.resolve().then(verifyFn) : Promise.resolve())
      .then(() => { if (onDone) onDone(); return { ok: true }; })
      .catch(() => ({ ok: false, reason: "verify_failed" }));
  }
  return new Promise((resolve) => {
    let cancelled = false;
    const camEl = realFace ? h("video", { class: "bio-cam", playsinline: true, muted: true }) : null;
    const stage = h("div", { class: "bio-stage" }, camEl, faceMeshSvg(), h("div", { class: "bio-laser" }));
    const label = h("div", { class: "bio-label" }, realFace ? t("bio_center_face") : t("bio_scanning"));
    const cancelBtn = h("button", { type: "button", class: "bio-cancel", onclick: () => { cancelled = true; backdrop.remove(); resolve({ ok: false, reason: "cancelled" }); } }, t("cancel"));
    const backdrop = h("div", { class: "bio-backdrop", role: "dialog", "aria-modal": "true" },
      h("div", { class: "bio-card" }, stage, label, cancelBtn));
    document.body.append(backdrop);

    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    (async () => {
      try {
        if (realFace) {
          const faceRes = await scanRealFace(camEl, {
            expectedVectors,
            isCancelled: () => cancelled,
          });
          if (!faceRes.ok) {
            backdrop.remove();
            resolve(faceRes);
            return;
          }
          if (onFaceCaptured && faceRes.vectors?.length) {
            await onFaceCaptured(faceRes.vectors);
          }
        }
        await Promise.all([wait(realFace ? 180 : 420), verifyFn ? verifyFn() : Promise.resolve()]);
        if (cancelled) return;
        clear(stage).append(h("div", { class: "bio-spin" }));
        label.textContent = t("bio_processing");
        cancelBtn.hidden = true;
        await wait(320);
        if (cancelled) return;

        const chk = document.createElementNS(NS, "svg");
        chk.setAttribute("viewBox", "0 0 32 32");
        chk.setAttribute("width", "42");
        chk.setAttribute("height", "42");
        const cp = document.createElementNS(NS, "path");
        cp.setAttribute("d", "M7 16.5l6 6 12-13");
        cp.setAttribute("fill", "none");
        cp.setAttribute("stroke", "#2ee58a");
        cp.setAttribute("stroke-width", "3.2");
        cp.setAttribute("stroke-linecap", "round");
        cp.setAttribute("stroke-linejoin", "round");
        cp.setAttribute("class", "bio-check-path");
        chk.append(cp);

        clear(stage).append(h("div", { class: "bio-check-wrap" }, chk));
        label.textContent = t("bio_unlocked");
        await wait(280);
        if (cancelled) return;

        backdrop.remove();
        showWaveSplash(onDone);
        resolve({ ok: true });
      } catch {
        backdrop.remove();
        resolve({ ok: false, reason: "verify_failed" });
      }
    })();
  });
}

// 12. Maternal Care Hero Vector SVG + UI Field Icons for Login Page
export function uiIcon(kind) {
  const s = document.createElementNS(NS, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("width", "20");
  s.setAttribute("height", "20");
  s.setAttribute("fill", "none");
  s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", "2");
  s.setAttribute("stroke-linecap", "round");
  s.setAttribute("stroke-linejoin", "round");
  s.setAttribute("aria-hidden", "true");
  const paths = {
    user: ["M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2", "M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z"],
    lock: ["M5 11h14v10H5z", "M7 11V7a5 5 0 0 1 10 0v4"],
    eye: ["M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z", "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z"],
    eyeOff: ["M17.94 17.94A10.94 10.94 0 0 1 12 20c-7 0-11-8-11-8a21.77 21.77 0 0 1 5.06-6.94", "M1 1l22 22", "M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a21.8 21.8 0 0 1-2.16 3.19"],
    face: ["M4 8V6a2 2 0 0 1 2-2h2", "M16 4h2a2 2 0 0 1 2 2v2", "M4 16v2a2 2 0 0 0 2 2h2", "M16 20h2a2 2 0 0 0 2-2v-2", "M9 10v1", "M15 10v1", "M9.5 15a3.5 3.5 0 0 0 5 0"],
    search: ["M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z", "M21 21l-4.35-4.35"],
    home: ["M3 10.5L12 3l9 7.5", "M5 9.5V20h14V9.5", "M9 20v-6h6v6"],
    users: ["M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2", "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z", "M23 21v-2a4 4 0 0 0-3-3.87", "M16 3.13a4 4 0 0 1 0 7.75"],
    sync: ["M21 12a9 9 0 0 1-15.5 6.3L3 16", "M3 12A9 9 0 0 1 18.5 5.7L21 8", "M3 20v-4h4", "M21 4v4h-4"],
    refresh: ["M23 4v6h-6", "M1 20v-6h6", "M3.51 9a9 9 0 0 1 14.85-3.36L23 10", "M1 14l4.64 4.36A9 9 0 0 0 20.49 15"],
    sun: ["M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10z", "M12 1v2", "M12 21v2", "M4.22 4.22l1.42 1.42", "M18.36 18.36l1.42 1.42", "M1 12h2", "M21 12h2", "M4.22 19.78l1.42-1.42", "M18.36 5.64l1.42-1.42"],
    moon: ["M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"],
    globe: ["M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20z", "M2 12h20", "M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"],
    logout: ["M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4", "M16 17l5-5-5-5", "M21 12H9"],
    menu: ["M4 7h16", "M4 12h16", "M4 17h16"],
    chevron: ["M6 9l6 6 6-6"],
    bleed: ["M12 2.7l5.6 5.6a8 8 0 1 1-11.2 0z"],
    heartPulse: ["M22 12h-4l-3 9L9 3l-3 9H2"],
    thermometer: ["M14 14.76V3.5a2.5 2.5 0 0 0-5 0v11.26a4.5 4.5 0 1 0 5 0z"],
    baby: ["M9 12h.01", "M15 12h.01", "M10 16c.5.3 1.2.5 2 .5s1.5-.2 2-.5", "M19 6.3a9 9 0 0 1 1.8 3.9 2 2 0 0 1 0 3.6 9 9 0 0 1-17.6 0 2 2 0 0 1 0-3.6A9 9 0 0 1 12 3c2 0 3.5 1.1 3.5 2.5s-.9 2.5-2 2.5"],
    alert: ["M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z", "M12 9v4", "M12 17h.01"],
    map: ["M1 6v16l7-4 8 4 7-4V2l-7 4-8-4-7 4z", "M8 2v16", "M16 6v16"],
    truck: ["M1 3h15v13H1z", "M16 8h4l3 3v5h-7V8z", "M5.5 18.5a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0", "M16.5 18.5a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0"],
    camera: ["M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z", "M12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8z"],
    clipboard: ["M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2", "M9 2h6v4H9z"],
  }[kind] || [];
  for (const d of paths) {
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", d);
    s.append(p);
  }
  return s;
}

export function ashaHeroVector() {
  const s = document.createElementNS(NS, "svg");
  s.setAttribute("viewBox", "0 0 120 120");
  s.setAttribute("class", "login-illus");
  s.setAttribute("aria-hidden", "true");
  const add = (tag, attrs) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    s.append(el);
  };
  // Soft luminous backdrop shapes
  add("circle", { cx: "64", cy: "62", r: "46", fill: "rgba(156,242,197,0.18)" });
  add("circle", { cx: "42", cy: "32", r: "14", fill: "rgba(242,163,58,0.22)" });
  // Protective medical heart badge
  add("path", { d: "M60 98s-26-15-26-36a15 15 0 0 1 26-10 15 15 0 0 1 26 10c0 21-26 36-26 36z", fill: "#9cf2c5" });
  // Stylized ASHA health worker figure + maternal care cross inside
  add("circle", { cx: "60", cy: "54", r: "9", fill: "#09473e" });
  add("path", { d: "M46 80c1-9 7-14 14-14s13 5 14 14", fill: "#09473e" });
  // Golden sun/care sparkle + pulse line
  add("path", { d: "M22 66h12l5-10 7 18 6-11h10", fill: "none", stroke: "#f2a33a", "stroke-width": "3.2", "stroke-linecap": "round", "stroke-linejoin": "round" });
  add("circle", { cx: "88", cy: "32", r: "5", fill: "#f2a33a" });
  return s;
}
