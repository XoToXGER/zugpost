"use strict";
// Kleine Werkzeuge: DOM, Aufrufe in den Kern, Seiten, Menüs, Dialoge
const $ = s => document.querySelector(s), IN_APP = !!window.zp;
function h(tag, p, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(p || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (k === "cls") e.className = v; else if (k === "style") Object.assign(e.style, v);
    else if (["value", "checked", "disabled", "selected"].includes(k)) e[k] = v; else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(9).filter(x => x != null && x !== false)); return e;
}
function icon(n) { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), p = document.createElementNS("http://www.w3.org/2000/svg", "path"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true"); p.setAttribute("d", ICONS[n] || ICONS.more); if (n === "more") s.style.strokeWidth = 3.4; s.append(p); return s; }
const ib = (ic, tip, on, o) => h("button", { cls: "ib" + (o && o.on ? " on" : ""), title: tip, "aria-label": tip, onclick: on, disabled: o && o.off }, icon(ic));
const btn = (t, on, cls, ic) => h("button", { cls: "btn " + (cls || ""), type: "button", onclick: on }, ic && icon(ic), t);
const S = { set: {}, accounts: [], folders: null, cats: [], mod: 0, key: "unified", tablet: false, wide: false };

// --- Aufrufe -------------------------------------------------------------
let seq = 0; const wait = {}; const listeners = {};
const on = (ev, f) => (listeners[ev] = listeners[ev] || []).push(f), fire = (ev, d) => (listeners[ev] || []).forEach(f => f(d));
if (IN_APP) window.zp.onmessage = m => { const d = JSON.parse(m.data); if (d.ev) fire(d.ev, d.data); else if (wait[d.id]) { const [a, b] = wait[d.id]; delete wait[d.id]; d.ok ? a(d.data) : b(Object.assign(new Error(d.error || "Fehler"), { ask: d.ask })); } };
function raw(fn, args) {
  if (IN_APP) return new Promise((a, b) => { const id = ++seq; wait[id] = [a, b]; window.zp.postMessage(JSON.stringify({ id, fn, args: args || {} })); });
  if (fn.startsWith("sys.")) return devSys(fn.slice(4), args || {});
  return fetch("/api/" + fn, { method: "POST", body: JSON.stringify(args || {}) }).then(r => r.json()).then(d => { if (d.ok) return d.data; throw Object.assign(new Error(d.error), { ask: d.ask }); });
}
const rpc = (fn, args) => raw(fn, args), sys = (fn, args) => raw("sys." + fn, args);
const safe = f => async (...a) => { try { return await f(...a); } catch (e) { console.warn(e); tell(e.ask ? "Hinweis" : "Das hat nicht geklappt", e.message); } };
const go = (fn, args) => safe(rpc)(fn, args);
if (!IN_APP) { (async () => { let n = (await (await fetch("/events?n=0")).json()).n; for (;;) try { const r = await (await fetch("/events?n=" + n)).json(); n = r.n; r.ev.forEach(x => { x = JSON.parse(x); fire(x.ev, x.data); }); } catch { await new Promise(r => setTimeout(r, 2000)); } })(); }
async function devSys(fn, a) {
  window.sysLog = window.sysLog || []; window.sysLog.push([fn, a]);
  if (fn === "pick") return window.devFiles ? window.devFiles.splice(0) : new Promise(res => { const i = h("input", { type: "file", multiple: a.multiple }); i.onchange = async () => res(await Promise.all([...i.files].map(async f => (await fetch("/file/" + encodeURIComponent(f.name), { method: "POST", headers: { "Content-Type": f.type || "application/octet-stream" }, body: f })).json()))); i.click(); });
  if (fn === "scan") return window.devScan || null;
  if (fn === "status") return { calendar: true, contacts: true, notify: true, battery: true, exact: true }; if (fn === "lock") { const l = window.devLock = window.devLock || { on: false, after: 60, able: true }; if (a.what === "set") { "on" in a && (l.on = a.on); "after" in a && (l.after = a.after); return true; } return { ...l }; } if (fn === "clipget") return window.devClip || { html: "", text: "" }; if (fn === "read") return window.devData || "";
  return true;
}

// --- Seiten, Zurück ---------------------------------------------------------
const stack = [];
function page(title, body, o = {}) {
  const p = h("div", { cls: "page", role: "dialog", "aria-label": title }), t = h("h1", {}, title), close = () => { const i = stack.indexOf(me); if (i >= 0) { stack.splice(i, 1); w.remove(); o.closed && o.closed(); } };
  const back = async () => { if (o.leave && !(await o.leave())) return; close(); }; const w = S.tablet ? h("div", { cls: "pagew" + (o.wide ? " wide" : "") }, p) : p, me = { back, w, close };
  p.append(h("div", { cls: "bar" }, ib(S.tablet && !o.arrow ? "close" : "back", "Zurück", back), t, ...(o.actions || [])), ...(o.raw ? [body].flat() : [h("div", { cls: "body" }, body)])); document.body.append(w); stack.push(me); me.title = x => t.textContent = x; me.page = p; return me;
}
function overlay(w, cls) { const me = { back: () => me.close(), close: v => { const i = stack.indexOf(me); if (i >= 0) { stack.splice(i, 1); w.remove(); me.done && me.done(v); } } }; w.addEventListener("click", e => e.target === w && me.back()); document.body.append(w); stack.push(me); return me; }
window.zpBack = () => { if (stack.length) { stack[stack.length - 1].back(); return true; } return back2(); };
let back2 = () => false;
const isOpen = () => stack.length > 0;

// Menü: [Text, Symbol, Funktion, {bad, on, sub}] oder "-"; am Handy von unten, am Tablet neben dem Knopf
function menu(items, at, title) {
  items = items.filter(Boolean); const w = h("div", { cls: "sheetw" }), pop = S.tablet && at && at.getBoundingClientRect, box = h("div", { cls: pop ? "pop" : "sheet", role: "menu" }); if (pop) w.style.background = "transparent"; if (title) box.append(h("h3", {}, title)); let me;
  for (const x of items) box.append(x === "-" ? h("hr") : h("button", { cls: "mi" + (x[3] && x[3].bad ? " bad" : "") + (x[3] && x[3].dim ? " dim" : "") + (x[3] && x[3].on ? " on" : ""), role: "menuitem", onclick: () => { me.close(); x[2] && x[2](); } }, x[3] && x[3].color ? h("i", { cls: "dot", style: { background: x[3].color } }) : x[1] && icon(x[1]), h("span", { cls: "t" }, x[0], x[3] && x[3].sub && h("small", {}, x[3].sub)), x[3] && x[3].on && icon("check")));
  w.append(box); me = overlay(w);
  if (pop) { const r = at.getBoundingClientRect(), b = box.getBoundingClientRect(); box.style.left = Math.max(8, Math.min(r.left, innerWidth - b.width - 8)) + "px"; box.style.top = Math.max(8, r.bottom + 4 + b.height < innerHeight ? r.bottom + 4 : Math.max(8, innerHeight - b.height - 8)) + "px"; } return me;
}
function dialog(title, body, buttons) { const w = h("div", { cls: "sheetw c" }); return new Promise(res => { const d = h("div", { cls: "dlg", role: "alertdialog", "aria-label": title }, title && h("h3", {}, title), body, h("div", { cls: "row" }, buttons.map(([t, v, c]) => btn(t, async () => { const r = typeof v === "function" ? await v() : v; if (r !== undefined) me.close(r); }, c)))); w.append(d); const me = overlay(w); me.done = v => res(v); const f = d.querySelector("input,textarea"); f && setTimeout(() => f.focus(), 60); }); }
const tell = (t, x) => dialog(t, h("p", {}, x), [["OK", true, "pri"]]);
const ask = (t, x, yes = "Ja", bad = false, no = "Abbrechen") => dialog(t, h("p", {}, x), [[no, false], [yes, true, bad ? "bad" : "pri"]]);
function prompt2(t, v = "", ph = "", type = "text", hint = "") { const i = h("input", { value: v, placeholder: ph, type }); i.addEventListener("keydown", e => e.key === "Enter" && i.closest(".dlg").querySelector(".btn.pri").click()); return dialog(t, h("div", {}, i, hint && h("p", { cls: "hint" }, hint)), [["Abbrechen", null], ["OK", () => i.value.trim(), "pri"]]); }
let tt; function toast(t, act, fn, ms = 4500) { const o = $("#toast"); o && o.remove(); clearTimeout(tt); if (!t) return; const e = h("div", { id: "toast", role: "status" }, h("span", {}, t), act && h("button", { onclick: () => { e.remove(); fn(); } }, act)); document.body.append(e); tt = setTimeout(() => e.remove(), ms); }

// --- Formulare -----------------------------------------------------------------
const field = (l, x, hint) => h("div", { cls: "f" }, h("label", {}, l), x, hint && h("div", { cls: "hint" }, hint));
const inp = (o = {}) => h("input", { autocomplete: "off", autocapitalize: o.type === "email" || o.type === "url" ? "none" : null, ...o });
const sel = (pairs, v, on) => h("select", { onchange: on && (e => on(e.target.value)) }, pairs.map(([k, t]) => h("option", { value: k, selected: String(k) === String(v) }, t)));
const sw = (t, v, on, sub) => { const c = h("input", { type: "checkbox", checked: !!v, "aria-label": t, onchange: () => on && on(c.checked) }); const e = h("label", { cls: "sw1" }, h("span", { cls: "t" }, t, sub && h("small", {}, sub)), c); e.box = c; return e; };
const li = (t, ic, on, sub, right) => h("button", { cls: "mi", onclick: on }, ic && icon(ic), h("span", { cls: "t" }, t, sub && h("small", {}, sub)), right);

// --- Anzeige ----------------------------------------------------------------------
const Z = n => String(n).padStart(2, "0"), WT = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"], WTL = ["Sonntag", "Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag"], MON = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
const iso = d => `${d.getFullYear()}-${Z(d.getMonth() + 1)}-${Z(d.getDate())}`, isot = d => iso(d) + `T${Z(d.getHours())}:${Z(d.getMinutes())}`, D = s => { const [a, b] = s.split("T"), [y, m, t] = a.split("-").map(Number), [H, M] = (b || "0:0").split(":").map(Number); return new Date(y, m - 1, t, H, M); }, plus = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n, d.getHours(), d.getMinutes()), day0 = d => new Date(d.getFullYear(), d.getMonth(), d.getDate()), hm = d => `${Z(d.getHours())}:${Z(d.getMinutes())}`;
function when(t) { const d = new Date(t * 1000), n = new Date(); if (iso(d) === iso(n)) return hm(d); if (iso(d) === iso(plus(n, -1))) return "Gestern"; if (n - d < 6 * 864e5 && d < n) return WT[d.getDay()]; return `${d.getDate()}.${d.getMonth() + 1}.` + (d.getFullYear() === n.getFullYear() ? "" : String(d.getFullYear()).slice(2)); }
const long = t => { const d = new Date(t * 1000); return `${WTL[d.getDay()]}, ${d.getDate()}. ${MON[d.getMonth()]} ${d.getFullYear()}, ${hm(d)} Uhr`; }, ddmm = s => { const d = D(s); return `${WT[d.getDay()]}, ${Z(d.getDate())}.${Z(d.getMonth() + 1)}.${d.getFullYear()}`; };
const size = n => n > 1048576 ? (n / 1048576).toFixed(1).replace(".", ",") + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
const AV = ["#2f6f8f", "#76508f", "#4f7f3a", "#a8761a", "#b8412f", "#3d6b6b", "#8a4b66", "#5a6b2f"];
function avatar(n, m) { let x = 0; for (const c of (m || n)) x = (x * 31 + c.charCodeAt(0)) >>> 0; const w = (n || m || "?").replace(/["'()<>]/g, "").trim().split(/[\s@.]+/); return h("div", { cls: "av", style: { background: AV[x % AV.length] }, "aria-hidden": "true" }, ((w[0] || "?")[0] + (w.length > 1 && !n.includes("@") && w[w.length - 1][0] || "")).toUpperCase()); }
const catColor = n => (S.cats.find(c => c.name === n) || {}).color || "#69757b", chip = n => h("span", { cls: "chip", style: { background: catColor(n) } }, n);
const empty = (ic, t, b) => h("div", { cls: "empty" }, icon(ic), t, b && h("div", {}, b));
function longPress(el, fn) { let t, x, y; el.addEventListener("pointerdown", e => { x = e.clientX; y = e.clientY; t = setTimeout(() => { t = null; el.dataset.lp = 1; fn(e); }, 480); }); const off = () => { clearTimeout(t); }; el.addEventListener("pointermove", e => (Math.abs(e.clientX - x) > 9 || Math.abs(e.clientY - y) > 9) && off()); ["pointerup", "pointercancel", "pointerleave"].forEach(k => el.addEventListener(k, off)); el.addEventListener("contextmenu", e => { e.preventDefault(); if (e.pointerType === "mouse" || e.button === 2) { off(); fn(e); } }); el.addEventListener("click", e => { if (el.dataset.lp) { delete el.dataset.lp; e.stopImmediatePropagation(); e.preventDefault(); } }, true); }
const debounce = (f, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => f(...a), ms); }; };
async function setting(k, v) { S.set[k] = v; await go("set", { key: k, value: v }); }
async function openUrl(u) { if (/^mailto:/i.test(u)) return Compose.mailto(u); if (!/^(https?|tel|geo):/i.test(u)) return tell("Verknüpfung", "Diese Art von Verknüpfung öffnet Zugpost nicht:\n" + u.slice(0, 300)); sys("url", { url: u }); }

// Fremdes HTML nur mit einer kleinen Auswahl an Elementen und Eigenschaften übernehmen
const OKT = new Set("A B STRONG I EM U S STRIKE P DIV SPAN BR UL OL LI BLOCKQUOTE PRE CODE H1 H2 H3 H4 TABLE TBODY THEAD TFOOT TR TD TH IMG FONT HR SUB SUP CENTER".split(" ")), OKA = new Set("href src alt width height align valign bgcolor color face size border cellpadding cellspacing colspan rowspan style name".split(" "));
function clean(html) {
  const d = new DOMParser().parseFromString(html, "text/html"), out = document.createElement("div");
  (function walk(from, to) { for (const n of from.childNodes) { if (n.nodeType === 3) to.append(n.data); else if (n.nodeType === 1) { if (/^(SCRIPT|STYLE|TITLE|HEAD|IFRAME|OBJECT|EMBED|SVG|MATH|TEMPLATE|NOSCRIPT|FORM)$/i.test(n.tagName)) continue; if (!OKT.has(n.tagName)) { walk(n, to); continue; } if (n.tagName === "IMG" && !/^data:image\//i.test(n.getAttribute("src") || "")) continue; const e = document.createElement(n.tagName); for (const a of n.attributes) { if (!OKA.has(a.name)) continue; if (a.name === "href" && !/^(https?:|mailto:|tel:)/i.test(a.value)) continue; if (a.name === "style" && /url\(|expression|position|javascript/i.test(a.value)) continue; e.setAttribute(a.name, a.value); } if (n.classList && n.classList.contains("zpsig")) e.className = "zpsig"; to.append(e); walk(n, e); } } })(d.body, out); return out;
}
