// Restaurant POS portal: back-office home screens. "home" is the manager's sales dashboard for one business day,
// "invhome" the inventory home (closing stock tracker, purchase suggestions, stock worth, low stock).
// Mixed into the RPOS class (see page/rpos/rpos.js). Server side: restaurant_pos/office.py (home, inventory_home).
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const F = "office.";

// channels in a fixed order with fixed colours: colour follows the channel, never its rank
const CHANNELS = [
	["Dine-in", "var(--series-1)"],
	["Takeaway", "var(--series-2)"],
	["Delivery", "var(--series-3)"],
];
// payment modes: the validated categorical order, never cycled; the rest fold into "Other"
const MODE_COLORS = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)", "var(--series-6)", "var(--series-7)"];
const OTHER_COLOR = "var(--esp-400)";

const arr = (v) => (Array.isArray(v) ? v : []);
const num = (v) => {
	const x = Number(v);
	return Number.isFinite(x) ? x : 0;
};
const int = (v) => Math.round(num(v));
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, num(v)));
const pct_txt = (v) => {
	const x = num(v);
	return `${x >= 10 || x === 0 ? Math.round(x) : Math.round(x * 10) / 10}%`;
};
// axis labels: 1.2k, 3.4M
const compact = (v) => {
	const a = Math.abs(v);
	if (a >= 1e6) return `${Math.round(v / 1e5) / 10}M`;
	if (a >= 1e3) return `${Math.round(v / 1e2) / 10}k`;
	return `${Math.round(v)}`;
};
// a round axis top at or above v
const nice_max = (v) => {
	if (!(v > 0)) return 1;
	const step = Math.pow(10, Math.floor(Math.log10(v)));
	for (const m of [1, 2, 2.5, 5, 10]) if (m * step >= v) return m * step;
	return 10 * step;
};
// SVG text is plain text: escape it like HTML
const svg_t = (s) => esc(String(s == null ? "" : s));

// styles of these screens only; logical properties so Arabic (RTL) mirrors correctly
function style_once() {
	if (document.getElementById("rp-office-css")) return;
	const st = document.createElement("style");
	st.id = "rp-office-css";
	st.textContent = `
		.of { display: grid; gap: 16px; max-inline-size: 1680px; margin-inline: auto; inline-size: 100%; }
		.of-wrap { background: var(--canvas-warm); }
		.of-top { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
		.of-top .t { flex: 1; min-inline-size: 180px; }
		.of-top .t b { display: block; font-family: var(--font-display); font-size: 18px; font-weight: 600; color: var(--text); }
		.of-top .t small { color: var(--text-3); font-size: 12.5px; }
		.of-top .ctl { display: flex; align-items: center; gap: 8px; }
		.of-top input.rp-input, .of-top select.rp-input { inline-size: auto; min-block-size: 38px; }
		.of-grid { display: grid; grid-template-columns: minmax(0, 2.2fr) minmax(280px, 1fr); gap: 16px; align-items: start; }
		.of-main { display: grid; gap: 16px; min-inline-size: 0; container: ofm / inline-size; }
		.of-side { display: grid; gap: 16px; min-inline-size: 0; align-content: start; }
		.of-col { display: grid; gap: 16px; min-inline-size: 0; }
		.of-row2 { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 16px; align-items: stretch; }
		.of-card { background: var(--surface); border: 1px solid var(--border-strong); border-radius: var(--radius-md); box-shadow: var(--shadow-1); min-inline-size: 0; display: flex; flex-direction: column; }
		.of-ch { display: flex; align-items: center; gap: 10px; padding: 14px 16px; border-block-end: 1px solid var(--rule-faint); }
		.of-ch .ic { display: grid; place-items: center; flex: 0 0 30px; block-size: 30px; border-radius: var(--radius-sm); background: var(--surface-red-soft); color: var(--text-red); }
		.of-ch .ic .rp-ic { inline-size: 16px; block-size: 16px; }
		.of-ch .tt { flex: 1; min-inline-size: 0; }
		.of-ch h3 { margin: 0; font-size: 15px; font-weight: 600; color: var(--text); }
		.of-ch small { display: block; color: var(--text-3); font-size: 12px; }
		.of-ch .acts { display: flex; align-items: center; gap: 8px; margin-inline-start: auto; }
		.of-cb { padding: 16px; flex: 1; min-inline-size: 0; }
		.of-k { color: var(--text-3); font-size: 12px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px; }
		.of-big { font-family: var(--font-num); font-size: 26px; font-weight: 700; color: var(--text); letter-spacing: -0.4px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
		.of-mid { font-family: var(--font-num); font-size: 20px; font-weight: 700; color: var(--text); font-variant-numeric: tabular-nums; }
		.of-muted { color: var(--text-3); font-size: 12.5px; }
		.of-num { font-variant-numeric: tabular-nums; white-space: nowrap; }
		[dir="rtl"] .of-num, [dir="rtl"] .of-big, [dir="rtl"] .of-mid { unicode-bidi: isolate; }
		.of-seg { display: inline-flex; padding: 3px; gap: 2px; border-radius: var(--radius-sm); background: var(--surface-cream); }
		.of-seg button { border: 0; background: transparent; padding: 5px 12px; border-radius: 6px; font-size: 12.5px; font-weight: 500; color: var(--text-2); white-space: nowrap; }
		.of-seg button.on { background: var(--surface); color: var(--text-red); font-weight: 600; box-shadow: var(--shadow-1); }
		.of-bar { block-size: 6px; border-radius: var(--radius-full); background: var(--track); overflow: hidden; }
		.of-bar > i { display: block; block-size: 100%; border-radius: inherit; background: var(--c, var(--series-1)); }
		.of-empty { padding: 26px 12px; text-align: center; color: var(--text-3); font-size: 13px; }
		.of-empty .rp-ic { display: block; margin: 0 auto 6px; inline-size: 22px; block-size: 22px; }

		/* sales statistics */
		.of-salesc { container: ofs / inline-size; }
		.of-sales { display: grid; grid-template-columns: minmax(280px, 1fr) minmax(0, 1.8fr); gap: 18px; }
		.of-tot { padding: 16px; border-radius: var(--radius-md); background: var(--canvas-warm); border: 1px solid var(--border); display: flex; flex-direction: column; gap: 10px; min-inline-size: 0; }
		.of-tot .meta { display: flex; justify-content: space-between; gap: 8px; color: var(--text-3); font-size: 12.5px; }
		.of-stack { display: flex; gap: 2px; block-size: 8px; border-radius: var(--radius-full); overflow: hidden; background: var(--track); }
		.of-stack i { display: block; min-inline-size: 3px; background: var(--c); }
		.of-modes { list-style: none; margin: 0; padding: 0; display: grid; gap: 7px; }
		.of-modes li { display: grid; grid-template-columns: 10px minmax(0, 1fr) auto 46px; align-items: center; gap: 8px; font-size: 13px; }
		.of-modes li > i { inline-size: 10px; block-size: 10px; border-radius: 3px; background: var(--c); }
		.of-modes li span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-2); }
		.of-modes li small { text-align: end; color: var(--text-3); }
		.of-lines { display: grid; gap: 6px; padding-block-start: 10px; border-block-start: 1px dashed var(--rule-soft); margin-block-start: auto; }
		.of-lines div { display: flex; justify-content: space-between; gap: 8px; font-size: 13px; color: var(--text-2); }
		.of-lines div.warn b { color: var(--text-amber); }
		.of-lines div.bad b { color: var(--text-red); }
		.of-chartbox { display: flex; flex-direction: column; gap: 10px; min-inline-size: 0; }
		.of-chh { display: flex; align-items: flex-start; gap: 10px; flex-wrap: wrap; }
		.of-chh .tt { flex: 1; min-inline-size: 120px; }
		.of-chh .tt b { display: block; font-size: 14px; color: var(--text); }
		.of-chh .tt small { color: var(--text-3); font-size: 12px; }
		.of-chips { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
		.of-chip { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: var(--radius-full); background: var(--surface-cream); color: var(--text-2); font-size: 12px; font-weight: 500; }
		.of-chip i { inline-size: 8px; block-size: 8px; border-radius: 50%; background: var(--c); }
		.of-chip.tot { background: transparent; padding-inline: 0; margin-inline-start: auto; }
		.of-chip.tot b { font-size: 15px; color: var(--text); }
		.of-legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: var(--text-2); }
		.of-legend span { display: inline-flex; align-items: center; gap: 6px; }
		.of-legend i { inline-size: 10px; block-size: 10px; border-radius: 3px; background: var(--c); }
		.of-chart { position: relative; min-block-size: 160px; }
		.of-chart svg { display: block; inline-size: 100%; block-size: auto; direction: ltr; overflow: visible; }
		.of-chart .grid line { stroke: var(--rule-soft); stroke-width: 1; }
		.of-chart .grid text, .of-chart .xl text { fill: var(--text-3); font-size: 10.5px; font-family: var(--font-num); }
		.of-chart .hit rect.bg { fill: transparent; }
		.of-chart .hit:hover rect.bg { fill: var(--state-hover); }
		.of-chart .seg { stroke: var(--surface); stroke-width: 0; }
		.of-chart .ln { fill: none; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
		.of-chart .dot { stroke: var(--surface); stroke-width: 2; }
		.of-chart .dot:hover { r: 6; }
		.of-chart .none { position: absolute; inset: 0; display: grid; place-items: center; color: var(--text-3); font-size: 13px; pointer-events: none; }

		/* channel cards */
		.of-ch3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; }
		.of-chan { padding: 14px 16px; display: grid; gap: 8px; border-block-start: 3px solid var(--c); border-start-start-radius: var(--radius-md); border-start-end-radius: var(--radius-md); }
		.of-chan .h { display: flex; align-items: center; gap: 8px; color: var(--text-2); font-size: 13px; font-weight: 600; }
		.of-chan .h .rp-ic { inline-size: 16px; block-size: 16px; color: var(--c); }
		.of-chan .f { display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; color: var(--text-3); font-size: 12px; }

		/* item performance, expenses */
		.of-items { list-style: none; margin: 0; padding: 0; }
		.of-items li { display: grid; grid-template-columns: 24px minmax(0, 1fr) auto; gap: 10px; align-items: center; padding: 9px 0; border-block-end: 1px solid var(--rule-faint); font-size: 13px; }
		.of-items li:last-child { border-block-end: 0; }
		.of-items .n { display: grid; place-items: center; inline-size: 22px; block-size: 22px; border-radius: 6px; background: var(--surface-cream); color: var(--text-2); font-size: 11px; font-weight: 700; }
		.of-items .nm { min-inline-size: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text); }
		.of-items .nm small { color: var(--text-3); margin-inline-start: 4px; }
		.of-kv { display: grid; gap: 0; margin-block: 12px; }
		.of-kv div { display: flex; justify-content: space-between; gap: 8px; padding: 9px 0; border-block-end: 1px solid var(--rule-faint); font-size: 13px; color: var(--text-2); }
		.of-kv div:last-child { border-block-end: 0; }
		.of-kv b { color: var(--text); }
		.of-kv .in b { color: var(--success); }

		/* side cards */
		.of-snap { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 6px 12px; align-items: end; }
		.of-spark svg { display: block; inline-size: 100%; block-size: auto; direction: ltr; margin-block-start: 10px; }
		.of-spark .ln { fill: none; stroke: var(--series-1); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
		.of-spark .ar { fill: var(--series-1-soft); }
		.of-spark .pt { fill: var(--series-1); stroke: var(--surface); stroke-width: 2; }
		.of-spark .ht { fill: transparent; }
		.of-spark .ax { display: flex; justify-content: space-between; color: var(--text-3); font-size: 11px; margin-block-start: 4px; }
		.of-delta { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: var(--radius-full); font-size: 12px; font-weight: 600; background: var(--surface-cream); color: var(--text-2); }
		.of-delta.up { background: var(--st-ready-bg); color: var(--st-ready-fg); }
		.of-delta.down { background: var(--st-late-bg); color: var(--st-late-fg); }
		.of-leak h4 { margin: 0 0 4px; font-size: 12px; font-weight: 600; color: var(--text-3); text-transform: uppercase; letter-spacing: 0.3px; }
		.of-leak + .of-leak { margin-block-start: 14px; }
		.of-leak div { display: flex; justify-content: space-between; gap: 8px; padding: 7px 0; border-block-end: 1px solid var(--rule-faint); font-size: 13px; color: var(--text-2); }
		.of-leak div:last-child { border-block-end: 0; }
		.of-leak b { color: var(--text); }
		.of-leak b.hot { color: var(--text-red); }
		.of-acts { display: grid; gap: 8px; }
		.of-act { display: flex; align-items: center; gap: 10px; inline-size: 100%; padding: 10px 12px; border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--surface); color: var(--text); text-align: start; }
		.of-act:hover { background: var(--state-hover); border-color: var(--border-red); }
		.of-act .c { display: grid; place-items: center; min-inline-size: 28px; block-size: 24px; padding-inline: 6px; border-radius: var(--radius-full); background: var(--action); color: var(--text-on-red); font-size: 12px; font-weight: 700; }
		.of-act .l { flex: 1; min-inline-size: 0; font-size: 13px; font-weight: 500; }
		.of-act .rp-i-chevron { color: var(--text-3); }
		[dir="rtl"] .of-act .rp-i-chevron, [dir="rtl"] .of-sug .rp-i-chevron { transform: scaleX(-1); }
		.of-clear { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: var(--radius-sm); background: var(--st-ready-bg); color: var(--st-ready-fg); font-weight: 600; font-size: 13px; }

		/* inventory home */
		.of-trkc { container: oft / inline-size; }
		.of-trk { display: grid; grid-template-columns: minmax(220px, 0.8fr) minmax(0, 1.6fr); gap: 22px; }
		.of-acc { display: grid; gap: 8px; align-content: start; }
		.of-acc .pc { font-family: var(--font-num); font-size: 34px; font-weight: 700; color: var(--text); line-height: 1.1; }
		.of-acc .pc small { font-size: 13px; font-weight: 500; color: var(--text-3); margin-inline-start: 6px; }
		.of-st { display: flex; align-items: center; gap: 8px; font-size: 13px; font-weight: 600; }
		.of-st.ok { color: var(--success); } .of-st.bad { color: var(--text-red); }
		.of-st .rp-ic { inline-size: 16px; block-size: 16px; }
		.of-acc .of-bar { block-size: 8px; }
		.of-mh { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-block-end: 12px; }
		.of-mh b { flex: 1; font-size: 14px; color: var(--text); }
		.of-mh select.rp-input { inline-size: auto; min-block-size: 34px; padding-block: 4px; }
		.of-days { display: grid; grid-template-columns: repeat(auto-fill, minmax(34px, 1fr)); gap: 6px; }
		.of-days span { display: grid; place-items: center; block-size: 32px; border-radius: var(--radius-sm); font-size: 12px; font-weight: 600; font-variant-numeric: tabular-nums; border: 1.5px solid transparent; }
		.of-days .done { background: var(--st-ready-bg); color: var(--st-ready-fg); border-color: var(--st-ready-dot); }
		.of-days .missed { background: var(--surface); color: var(--text-red); border-color: var(--red-400); }
		.of-days .today { background: var(--surface); color: var(--text); border: 1.5px dashed var(--text-2); }
		.of-days .future { background: var(--surface-cream); color: var(--text-3); }
		.of-dlg { display: flex; flex-wrap: wrap; gap: 12px; margin-block: 12px; font-size: 12px; color: var(--text-3); }
		.of-dlg span { display: inline-flex; align-items: center; gap: 6px; }
		.of-dlg i { inline-size: 12px; block-size: 12px; border-radius: 4px; border: 1.5px solid transparent; }
		.of-dlg .done { background: var(--st-ready-bg); border-color: var(--st-ready-dot); }
		.of-dlg .missed { border-color: var(--red-400); }
		.of-dlg .today { border: 1.5px dashed var(--text-2); }
		.of-dlg .future { background: var(--surface-cream); }
		.of-sugs { display: flex; gap: 12px; overflow-x: auto; padding-block-end: 4px; scroll-snap-type: x proximity; }
		.of-sug { flex: 0 0 230px; scroll-snap-align: start; display: grid; gap: 6px; padding: 14px; text-align: start; border: 1px solid var(--border-strong); border-radius: var(--radius-md); background: var(--surface); color: var(--text); }
		.of-sug:hover { border-color: var(--border-red); background: var(--state-hover); }
		.of-sug .s { display: flex; align-items: center; gap: 8px; font-weight: 600; font-size: 13.5px; min-inline-size: 0; }
		.of-sug .s span { flex: 1; min-inline-size: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.of-sug .s .rp-ic { inline-size: 16px; block-size: 16px; color: var(--text-3); }
		.of-sug .r { display: flex; justify-content: space-between; gap: 8px; font-size: 12.5px; color: var(--text-3); }
		.of-sug .r b { color: var(--text); }
		.of-inv { display: grid; gap: 14px; }
		.of-inv .btns { display: flex; flex-wrap: wrap; gap: 8px; }
		.of-tbl { inline-size: 100%; border-collapse: collapse; font-size: 13px; }
		.of-tbl th { text-align: start; padding: 8px 10px; font-size: 11.5px; font-weight: 600; color: var(--text-3); text-transform: uppercase; letter-spacing: 0.3px; background: var(--tbl-head); }
		.of-tbl td { padding: 9px 10px; border-block-end: 1px solid var(--rule-faint); color: var(--text); }
		.of-tbl .r { text-align: end; font-variant-numeric: tabular-nums; white-space: nowrap; }
		.of-tbl .bad { color: var(--text-red); font-weight: 600; }
		.of-tbl small { display: block; color: var(--text-3); }
		.of-scrollx { overflow-x: auto; max-block-size: 360px; overflow-y: auto; }
		.of-recent { list-style: none; margin: 0; padding: 0; }
		.of-recent li { display: flex; align-items: center; gap: 12px; padding: 10px 0; border-block-end: 1px solid var(--rule-faint); }
		.of-recent li:last-child { border-block-end: 0; }
		.of-recent .ic { display: grid; place-items: center; flex: 0 0 32px; block-size: 32px; border-radius: var(--radius-sm); background: var(--surface-cream); color: var(--icon-strong); }
		.of-recent .ic .rp-ic { inline-size: 16px; block-size: 16px; }
		.of-recent .tx { flex: 1; min-inline-size: 0; }
		.of-recent .tx b { display: block; font-size: 13px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.of-recent .tx small { color: var(--text-3); font-size: 12px; }
		.of-recent .dt { color: var(--text-3); font-size: 12px; white-space: nowrap; }

		@container ofs (max-width: 760px) { .of-sales { grid-template-columns: minmax(0, 1fr); } }
		@container ofm (max-width: 640px) { .of-ch3 { grid-template-columns: minmax(0, 1fr); } }
		@container ofm (max-width: 700px) { .of-row2 { grid-template-columns: minmax(0, 1fr); } }
		@container oft (max-width: 640px) { .of-trk { grid-template-columns: minmax(0, 1fr); } }
		@media (max-width: 1100px) {
			.of-grid { grid-template-columns: minmax(0, 1fr); }
			.of-side { grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); align-items: start; }
		}
		@media (max-width: 900px) { .of-invrow { grid-template-columns: minmax(0, 1fr); } }
		@media (max-width: 767px) {
			.of-wrap.rp-pad { padding: 12px; }
			.of, .of-col, .of-grid, .of-main, .of-side, .of-row2, .of-ch3 { gap: 12px; }
			.of-cb { padding: 12px; }
			.of-ch { padding: 12px; }
			.of-big { font-size: 22px; }
			.of-top .ctl { inline-size: 100%; }
			.of-top .ctl input.rp-input { flex: 1; }
			.of-chip.tot { margin-inline-start: 0; inline-size: 100%; }
			.of-sug { flex-basis: 200px; }
		}
	`;
	document.head.appendChild(st);
}

const card = (ic, title, body, { sub = "", acts = "", cls = "" } = {}) => `<section class="of-card ${cls}">
	<div class="of-ch">${ic ? `<span class="ic">${icon(ic)}</span>` : ""}<div class="tt"><h3>${title}</h3>${sub ? `<small>${sub}</small>` : ""}</div>${acts ? `<div class="acts">${acts}</div>` : ""}</div>
	<div class="of-cb">${body}</div></section>`;
const empty = (ic, text) => `<div class="of-empty">${icon(ic)}${text}</div>`;
const seg = (list, cur, attr) => `<span class="of-seg" role="tablist">${list.map(([v, l]) => `<button type="button" role="tab" aria-selected="${v === cur}" class="${v === cur ? "on" : ""}" ${attr}="${esc(v)}">${l}</button>`).join("")}</span>`;
const bar = (p, color) => `<div class="of-bar"><i style="inline-size:${clamp(p, 0, 100)}%;--c:${color}"></i></div>`;

// a smooth path through points (Catmull-Rom as cubic Bezier)
function smooth(pts) {
	if (!pts.length) return "";
	if (pts.length === 1) return `M${pts[0][0]},${pts[0][1]}`;
	let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
	for (let i = 0; i < pts.length - 1; i++) {
		const p0 = pts[i - 1] || pts[i];
		const p1 = pts[i];
		const p2 = pts[i + 1];
		const p3 = pts[i + 2] || p2;
		const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
		const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
		d += ` C${c1[0].toFixed(1)},${c1[1].toFixed(1)} ${c2[0].toFixed(1)},${c2[1].toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
	}
	return d;
}
// a bar segment with rounded top corners only (the end away from the baseline)
function top_rounded(x, y, w, h) {
	const r = Math.min(4, h, w / 2);
	return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}

window.RPOSOffice = {
	// one shell for both screens: a padded scrolling body on the light canvas
	office_shell(screen, title) {
		style_once();
		this.order = null;
		this.cart = [];
		this.dirty = false;
		const $c = this.shell(screen, title, this.outlet_sub(), "");
		$c.html(`<div class="rp-scroll rp-pad of-wrap" style="flex:1"><div class="of"><div class="of-top"></div><div class="of-body"><div class="of-empty">${__("Loading...")}</div></div></div></div>`);
		return $c.find(".of");
	},
	of_fail($b) {
		$b.find(".of-body").html(card("", __("Could not load"), empty("alert", __("Something went wrong while loading this page. Try again."))));
	},

	// ================================================================== home: sales dashboard
	go_home(day) {
		this._of = Object.assign({ chart: "column", items: "top" }, this._of || {});
		this._of.day = day || this.srv_today();
		const $b = this.office_shell("home", __("Dashboard"));
		const today = this.srv_today();
		$b.find(".of-top").html(`<div class="t"><b>${__("Business overview")}</b><small class="of-sub"></small></div>
			<div class="ctl"><input type="date" class="rp-input of-day" value="${esc(this._of.day)}" max="${esc(today)}" aria-label="${__("Business day")}">
			<button type="button" class="rp-btn icon of-ref" title="${__("Refresh")}" aria-label="${__("Refresh")}">${icon("refresh")}</button></div>`);
		$b.on("change", ".of-day", (e) => {
			const v = e.currentTarget.value;
			if (!v || !/^\d{4}-\d{2}-\d{2}$/.test(v)) return;
			this._of.day = v > today ? today : v;
			this.load_home();
		});
		$b.on("click", ".of-ref", () => this.load_home());
		$b.on("click", "[data-ofc]", (e) => {
			this._of.chart = e.currentTarget.dataset.ofc;
			this.draw_home_chart();
		});
		$b.on("click", "[data-ofi]", (e) => {
			this._of.items = e.currentTarget.dataset.ofi;
			this.draw_home_items();
		});
		// today keeps itself fresh while it is on screen
		this._tint = setInterval(() => {
			if (this.screen === "home" && this._of.day === this.srv_today() && document.visibilityState === "visible") this.load_home(true);
		}, 120000);
		return this.load_home();
	},
	async load_home(quiet) {
		const seq = (this._of_seq = (this._of_seq || 0) + 1);
		const $b = this.$root.find(".of");
		const $ref = $b.find(".of-ref").prop("disabled", true);
		let r;
		try {
			r = await this.call(F + "home", { day: this._of.day }, false);
		} catch (e) {
			if (seq === this._of_seq && this.screen === "home" && !quiet) this.of_fail($b);
			return;
		} finally {
			$ref.prop("disabled", false);
		}
		if (seq !== this._of_seq || this.screen !== "home") return;
		this.home_data = r || {};
		if (this.home_data.day) this._of.day = this.home_data.day;
		$b.find(".of-day").val(this._of.day);
		this.draw_home();
	},
	draw_home() {
		const r = this.home_data;
		const $b = this.$root.find(".of");
		const st = r.status || {};
		const day = r.day || this._of.day;
		const wd = moment(day, "YYYY-MM-DD", true);
		$b.find(".of-sub").text(`${wd.isValid() ? __(wd.format("dddd")) + " · " : ""}${this.d(day)}`);

		// total sales box
		const total = num(r.total);
		const modes = arr(r.modes).filter((m) => num(m.amount));
		let shown = modes.slice(0, 7).map((m, i) => ({ mode: m.mode, amount: num(m.amount), pct: num(m.pct), c: MODE_COLORS[i] }));
		if (modes.length > 7) {
			const rest = modes.slice(7);
			shown.push({ mode: __("Other"), amount: rest.reduce((s, m) => s + num(m.amount), 0), pct: rest.reduce((s, m) => s + num(m.pct), 0), c: OTHER_COLOR });
		}
		const tot_box = `<div class="of-tot">
			<div class="of-k">${__("Total sales")}</div>
			<div class="meta"><span>${esc(this.d(day))}</span><span class="of-num">${__("{0} orders", [int(r.orders)])}</span></div>
			<div class="of-big">${this.fmt(total)}</div>
			<div class="of-stack" role="img" aria-label="${__("Payment modes")}">${shown.map((m) => `<i style="flex:${Math.max(0.5, m.pct)} 1 0;--c:${m.c}" title="${esc(m.mode)}: ${esc(this.fmt(m.amount))} (${pct_txt(m.pct)})"></i>`).join("")}</div>
			${shown.length ? `<ul class="of-modes">${shown.map((m) => `<li><i style="--c:${m.c}"></i><span title="${esc(m.mode)}">${esc(m.mode)}</span><b class="of-num">${this.fmt(m.amount)}</b><small class="of-num">${pct_txt(m.pct)}</small></li>`).join("")}</ul>` : `<div class="of-muted">${__("No payments on this day.")}</div>`}
			<div class="of-lines">
				<div class="${num(r.due) ? "warn" : ""}"><span>${__("Due payment")}</span><b class="of-num">${this.fmt(r.due)}</b></div>
				<div class="${num(r.unpaid) ? "bad" : ""}"><span>${__("Not paid")}</span><b class="of-num">${this.fmt(r.unpaid)}</b></div>
			</div></div>`;
		const n_ok = int(st.successful);
		const n_comp = int(st.complimentary);
		const n_can = int(st.cancelled);
		const n_all = n_ok + n_comp + n_can || int(r.orders);
		const chart_box = `<div class="of-chartbox">
			<div class="of-chh"><div class="tt"><b>${__("Sales")}</b><small>${__("By channel")}</small></div>
				<span class="of-chsw">${seg([["column", __("Column")], ["line", __("Line")]], this._of.chart, "data-ofc")}</span></div>
			<div class="of-chips">
				<span class="of-chip" style="--c:var(--st-ready-dot)"><i></i>${__("{0} successful", [n_ok])}</span>
				<span class="of-chip" style="--c:var(--st-cook-dot)"><i></i>${__("{0} complimentary", [n_comp])}</span>
				<span class="of-chip" style="--c:var(--st-late-dot)"><i></i>${__("{0} cancelled", [n_can])}</span>
				<span class="of-chip tot">${__("Total orders")}&nbsp;<b class="of-num">${n_all}</b></span>
			</div>
			<div class="of-legend">${CHANNELS.map(([t, c]) => `<span><i style="--c:${c}"></i>${__(t)}</span>`).join("")}</div>
			<div class="of-chart"></div></div>`;
		const sales = card("chart", __("Sales statistics"), `<div class="of-salesc"><div class="of-sales">${tot_box}${chart_box}</div></div>`);

		// channel cards
		const chans = arr(r.channels);
		const ch_icon = { "Dine-in": "layout", Takeaway: "bag", Delivery: "truck" };
		const ch3 = `<div class="of-ch3">${CHANNELS.map(([t, c]) => {
			const x = chans.find((y) => y && y.type === t) || {};
			const tat = x.tat_min == null || x.tat_min === "" ? null : int(x.tat_min);
			return `<section class="of-card of-chan" style="--c:${c}">
				<div class="h">${icon(ch_icon[t])}<span>${__(t)}</span></div>
				<div class="of-mid">${this.fmt(x.amount)}</div>
				${bar(x.pct, c)}
				<div class="f"><span class="of-num">${__("{0} orders", [int(x.orders)])} · ${pct_txt(x.pct)}</span>
				${t === "Dine-in" ? `<span>${__("Avg turnaround")} <b class="of-num">${tat == null ? "-" : __("{0} min", [tat])}</b></span>` : ""}</div></section>`;
		}).join("")}</div>`;

		// item performance + expenses
		const items = card("star", __("Item performance"), `<div class="of-itemsb"></div>`, {
			sub: r.item_from ? `${esc(this.d(r.item_from))} - ${esc(this.d(day))}` : "",
			acts: `<span class="of-itsw">${seg([["top", __("Top")], ["low", __("Low")]], this._of.items, "data-ofi")}</span>`,
		});
		const cash = r.cash || {};
		const exp = card("package", __("Expenses & withdrawals"), `<div class="of-k">${__("Total outflow")}</div><div class="of-big">${this.fmt(cash.outflow)}</div>
			<div class="of-kv">
				<div><span>${__("Expenses")}</span><b class="of-num">${this.fmt(cash.expenses)}</b></div>
				<div><span>${__("Withdrawals")}</span><b class="of-num">${this.fmt(cash.withdrawals)}</b></div>
				<div class="in"><span>${__("Cash top-up")}</span><b class="of-num">${this.fmt(cash.topups)}</b></div>
			</div>
			${this.can("pay") ? `<button type="button" class="rp-btn sm" data-a="nav" data-s="cashbook">${icon("package")} ${__("Open cash book")}</button>` : ""}`);

		$b.find(".of-body").html(`<div class="of-grid">
			<div class="of-main">${sales}${ch3}<div class="of-row2">${items}${exp}</div></div>
			<aside class="of-side">${this.home_snapshot(r)}${this.home_leakage(r)}${this.home_actions(r)}</aside></div>`);
		this.draw_home_chart();
		this.draw_home_items();
	},
	draw_home_chart() {
		const $b = this.$root.find(".of");
		$b.find(".of-chsw").html(seg([["column", __("Column")], ["line", __("Line")]], this._of.chart, "data-ofc"));
		const buckets = arr((this.home_data || {}).buckets);
		const $c = $b.find(".of-chart");
		if (!buckets.length) {
			$c.html(empty("chart", __("No sales on this day.")));
			return;
		}
		const phone = this.is_phone();
		const W = phone ? 360 : 640;
		const H = phone ? 210 : 230;
		const L = 42; // y labels
		const R = 6;
		const T = 10;
		const B = 34; // x labels (two lines)
		const pw = W - L - R;
		const ph = H - T - B;
		const vals = buckets.map((k) => CHANNELS.map(([t]) => Math.max(0, num(k && k[t]))));
		const line = this._of.chart === "line";
		const peak = Math.max(0, ...vals.map((v) => (line ? Math.max(...v) : v[0] + v[1] + v[2])));
		const top = nice_max(peak);
		const y = (v) => T + ph - (v / top) * ph;
		const slot = pw / buckets.length;
		const bw = Math.min(slot * 0.5, 44);
		const cx = (i) => L + slot * i + slot / 2;
		let s = `<g class="grid">`;
		for (let i = 0; i <= 4; i++) {
			const v = (top / 4) * i;
			const yy = y(v).toFixed(1);
			s += `<line x1="${L}" x2="${W - R}" y1="${yy}" y2="${yy}"></line><text x="${L - 6}" y="${yy}" dy="3.5" text-anchor="end">${compact(v)}</text>`;
		}
		s += `</g>`;
		// hover targets: one per bucket, the whole column, with every channel's value
		s += buckets.map((k, i) => {
			const v = vals[i];
			const tip = `${svg_t(k && k.label)}\n${CHANNELS.map(([t], j) => `${svg_t(__(t))}: ${svg_t(this.fmt(v[j]))}`).join("\n")}\n${svg_t(__("Total"))}: ${svg_t(this.fmt(v[0] + v[1] + v[2]))}`;
			return `<g class="hit"><title>${tip}</title><rect class="bg" x="${(L + slot * i + 2).toFixed(1)}" y="${T}" width="${(slot - 4).toFixed(1)}" height="${ph}" rx="6"></rect>${line ? "" : this.of_stack(cx(i) - bw / 2, bw, v, y, tip)}</g>`;
		}).join("");
		if (line) {
			s += CHANNELS.map(([t, c], j) => `<path class="ln" stroke="${c}" d="${smooth(vals.map((v, i) => [cx(i), y(v[j])]))}"></path>`).join("");
			s += CHANNELS.map(([t, c], j) => vals.map((v, i) => `<circle class="dot" cx="${cx(i).toFixed(1)}" cy="${y(v[j]).toFixed(1)}" r="4" fill="${c}"><title>${svg_t(buckets[i] && buckets[i].label)}\n${svg_t(__(t))}: ${svg_t(this.fmt(v[j]))}</title></circle>`).join("")).join("");
		}
		// x labels as two lines: "06:00" over "10:00"
		s += `<g class="xl">${buckets.map((k, i) => {
			const parts = String((k && k.label) || "").split(/\s*-\s*/);
			return `<text x="${cx(i).toFixed(1)}" y="${H - B + 14}" text-anchor="middle">${svg_t(parts[0])}${parts[1] ? `<tspan x="${cx(i).toFixed(1)}" dy="12">${svg_t(parts[1])}</tspan>` : ""}</text>`;
		}).join("")}</g>`;
		$c.html(`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${__("Sales by channel")}">${s}</svg>${peak ? "" : `<div class="none">${__("No sales on this day.")}</div>`}`);
	},
	// stacked column: Dine-in at the baseline, 2px surface gap between segments, rounded top
	of_stack(x, w, v, y, tip) {
		let base = 0;
		const top_i = [2, 1, 0].find((j) => v[j] > 0);
		return CHANNELS.map(([t, c], j) => {
			if (!(v[j] > 0)) return "";
			const y0 = y(base);
			base += v[j];
			const y1 = y(base);
			const gap = j > 0 && base - v[j] > 0 ? 2 : 0;
			const h = Math.max(0, y0 - y1 - gap);
			if (h < 0.5) return "";
			const d = j === top_i ? top_rounded(x, y1, w, h) : `M${x},${y1} H${x + w} V${y1 + h} H${x} Z`;
			return `<path class="seg" fill="${c}" d="${d}"><title>${tip}</title></path>`;
		}).join("");
	},
	draw_home_items() {
		const r = this.home_data || {};
		const $b = this.$root.find(".of");
		$b.find(".of-itsw").html(seg([["top", __("Top")], ["low", __("Low")]], this._of.items, "data-ofi"));
		const rows = arr(this._of.items === "low" ? r.items_low : r.items_top).slice(0, 5);
		$b.find(".of-itemsb").html(rows.length
			? `<ul class="of-items">${rows.map((x, i) => `<li><span class="n">${i + 1}</span>
				<span class="nm" title="${esc(x.item_name)}">${esc(x.item_name)}<small class="of-num">(${__("{0} sold", [this.num(x.qty, num(x.qty) % 1 ? 2 : 0)])})</small></span>
				<b class="of-num">${this.fmt(x.amount)}</b></li>`).join("")}</ul>`
			: empty("star", __("No items sold in this period.")));
	},
	home_snapshot(r) {
		const sn = r.snapshot || {};
		const sd = moment(sn.day || "", "YYYY-MM-DD", true);
		const prev = num(sn.total);
		const cur = num(r.total);
		let delta = "";
		if (prev > 0) {
			const p = ((cur - prev) / prev) * 100;
			delta = `<span class="of-delta ${p >= 0 ? "up" : "down"} of-num">${p >= 0 ? "+" : ""}${pct_txt(p)}</span>`;
		}
		const trend = arr(sn.trend).map((t) => ({ d: t && t.d, v: Math.max(0, num(t && t.v)) }));
		let spark = "";
		if (trend.length > 1) {
			const W = 260;
			const H = 56;
			const P = 5;
			const mx = Math.max(...trend.map((t) => t.v)) || 1;
			const pts = trend.map((t, i) => [P + (i * (W - 2 * P)) / (trend.length - 1), P + (H - 2 * P) * (1 - t.v / mx)]);
			const path = smooth(pts);
			const area = `${path} L${pts[pts.length - 1][0].toFixed(1)},${H} L${pts[0][0].toFixed(1)},${H} Z`;
			const last = pts[pts.length - 1];
			spark = `<div class="of-spark"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${__("Sales trend")}">
				<path class="ar" d="${area}"></path><path class="ln" d="${path}"></path>
				<circle class="pt" cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="4"></circle>
				${trend.map((t, i) => `<circle class="ht" cx="${pts[i][0].toFixed(1)}" cy="${pts[i][1].toFixed(1)}" r="9"><title>${svg_t(this.d(t.d))}: ${svg_t(this.fmt(t.v))}</title></circle>`).join("")}
				</svg><div class="ax"><span>${esc(this.d(trend[0].d))}</span><span>${esc(this.d(trend[trend.length - 1].d))}</span></div></div>`;
		}
		const body = `<div class="of-snap"><div><div class="of-k">${__("Total sales")}</div><div class="of-big">${this.fmt(prev)}</div></div>
			<div style="text-align:end"><div class="of-k">${__("Orders")}</div><div class="of-mid">${int(sn.orders)}</div></div></div>
			${delta ? `<div class="of-muted" style="margin-block-start:8px">${delta} ${__("{0} vs this day", [esc(this.d(r.day || this._of.day))])}</div>` : ""}
			${spark || ""}`;
		return card("clock", __("Daily snapshot"), body, { sub: sd.isValid() ? `${esc(__(sd.format("dddd")))} · ${esc(this.d(sn.day))}` : "" });
	},
	home_leakage(r) {
		const k = r.leakage || {};
		const row = (label, v, money) => {
			const x = num(v);
			return `<div><span>${label}</span><b class="of-num ${x > 0 ? "hot" : ""}">${money ? this.fmt(x) : int(x)}</b></div>`;
		};
		return card("alert", __("Revenue leakage"), `
			<div class="of-leak"><h4>${__("KOTs")}</h4>${row(__("Cancelled"), k.kot_cancelled)}${row(__("Modified"), k.kot_modified)}${row(__("Shifted"), k.kot_shifted)}</div>
			<div class="of-leak"><h4>${__("Bills")}</h4>${row(__("Modified"), k.bills_modified)}${row(__("Re-printed"), k.bills_reprinted)}${row(__("Waived off"), k.waived_off, true)}</div>`);
	},
	home_actions(r) {
		const ic = { requests: "clipboard", kitchen: "monitor", live: "flame", dues: "user", dayend: "lock", stockcount: "layers" };
		const acts = arr(r.actions).filter((a) => a && int(a.count) > 0);
		const body = acts.length
			? `<div class="of-acts">${acts.map((a) => `<button type="button" class="of-act" data-a="nav" data-s="${esc(a.screen || "")}">
				<span class="c of-num">${int(a.count)}</span>${icon(ic[a.screen] || "bell")}<span class="l">${esc(a.label || a.key || "")}</span>${icon("chevron")}</button>`).join("")}</div>`
			: `<div class="of-clear">${icon("check")}${__("All clear")}</div>`;
		return card("bell", __("Action center"), body);
	},

	// ================================================================== inventory home
	go_invhome(month) {
		this._ofm = /^\d{4}-\d{2}$/.test(month || "") ? month : this.srv_today().slice(0, 7);
		const $b = this.office_shell("invhome", __("Inventory"));
		$b.find(".of-top").html(`<div class="t"><b>${__("Inventory overview")}</b><small>${__("Closing stock, purchases and stock levels")}</small></div>
			<div class="ctl"><button type="button" class="rp-btn icon of-ref" title="${__("Refresh")}" aria-label="${__("Refresh")}">${icon("refresh")}</button></div>`);
		$b.on("click", ".of-ref", () => this.load_invhome());
		$b.on("change", ".of-month", (e) => {
			const v = e.currentTarget.value;
			if (!/^\d{4}-\d{2}$/.test(v)) return;
			this._ofm = v;
			this.load_invhome();
		});
		return this.load_invhome();
	},
	async load_invhome() {
		const seq = (this._of_seq = (this._of_seq || 0) + 1);
		const $b = this.$root.find(".of");
		const $ref = $b.find(".of-ref").prop("disabled", true);
		let r;
		try {
			r = await this.call(F + "inventory_home", { month: this._ofm }, false);
		} catch (e) {
			if (seq === this._of_seq && this.screen === "invhome") this.of_fail($b);
			return;
		} finally {
			$ref.prop("disabled", false);
		}
		if (seq !== this._of_seq || this.screen !== "invhome") return;
		r = r || {};
		if (/^\d{4}-\d{2}$/.test(r.month || "")) this._ofm = r.month;
		this.draw_invhome(r);
	},
	of_month_label(m) {
		const x = moment(`${m}-01`, "YYYY-MM-DD", true);
		return x.isValid() ? this.fmt_moment(x, "MMMM YYYY") : m;
	},
	draw_invhome(r) {
		const $b = this.$root.find(".of");
		const today = this.srv_today();
		const cur_month = today.slice(0, 7);
		const month = this._ofm;

		// tracker
		const acc = clamp(r.accuracy, 0, 100);
		const counted = int(r.counted);
		const missed = int(r.missed);
		const good = acc >= 80;
		const months = [];
		const m0 = moment(`${cur_month}-01`, "YYYY-MM-DD");
		for (let i = 0; i < 6; i++) months.push(m0.clone().subtract(i, "months").format("YYYY-MM"));
		if (!months.includes(month)) months.push(month);
		const st_label = { done: __("Closing stock updated"), missed: __("Missed"), today: __("Today"), future: __("Upcoming") };
		const days = arr(r.days).filter((x) => x && x.d);
		const trk = `<div class="of-trkc"><div class="of-trk">
			<div class="of-acc">
				<div class="pc of-num">${Math.round(acc)}%<small>${__("update accuracy")}</small></div>
				<div class="of-st ${good ? "ok" : "bad"}">${icon(good ? "check" : "alert")}${good ? __("Stock records are up to date") : __("Stock records are not up to date")}</div>
				${bar(acc, good ? "var(--success)" : "var(--action)")}
				<div class="of-muted">${month === cur_month ? __("Closing stock has been updated on {0} days this month", [counted]) : __("Closing stock was updated on {0} days in {1}", [counted, esc(this.of_month_label(month))])}</div>
				<div class="of-muted" style="${missed ? "color:var(--text-red);font-weight:600" : ""}">${__("{0} days missed", [missed])}</div>
			</div>
			<div>
				<div class="of-mh"><b>${esc(this.of_month_label(month))}</b>
					<select class="rp-input of-month" aria-label="${__("Month")}">${months.map((m) => `<option value="${esc(m)}" ${m === month ? "selected" : ""}>${esc(this.of_month_label(m))}</option>`).join("")}</select></div>
				${days.length ? `<div class="of-days">${days.map((x) => {
					const state = ["done", "missed", "today", "future"].includes(x.state) ? x.state : "future";
					return `<span class="${state}" title="${esc(this.d(x.d))} · ${esc(st_label[state])}">${int(String(x.d).slice(8, 10))}</span>`;
				}).join("")}</div>` : empty("layers", __("No days to show."))}
				<div class="of-dlg">${["done", "missed", "today", "future"].map((k) => `<span><i class="${k}"></i>${st_label[k]}</span>`).join("")}</div>
				${this.can("manage") ? `<button type="button" class="rp-btn primary sm" data-a="nav" data-s="stockcount">${icon("layers")} ${__("Update today's closing")}</button>` : ""}
			</div></div></div>`;

		// purchase suggestions
		const sugs = arr(r.suggestions).filter(Boolean);
		const sug_body = sugs.length
			? `<div class="of-sugs">${sugs.map((x) => `<button type="button" class="of-sug" data-a="nav" data-s="reorder">
				<span class="s">${icon("truck")}<span title="${esc(x.supplier_name || x.supplier || "")}">${esc(x.supplier_name || x.supplier || __("No supplier"))}</span>${icon("chevron")}</span>
				<span class="r"><span>${__("Suggested items")}</span><b class="of-num">${int(x.items)}</b></span>
				<span class="r"><span>${__("Amount")}</span><b class="of-num">${this.fmt(x.amount)}</b></span></button>`).join("")}</div>`
			: empty("check", __("Nothing to order right now."));

		// current inventory + low stock
		const inv = card("package", __("Current inventory"), `<div class="of-inv">
			<div><div class="of-k">${__("Stock worth")}</div><div class="of-big">${this.fmt(r.worth)}</div></div>
			<div class="of-kv" style="margin:0"><div><span>${__("Items in stock")}</span><b class="of-num">${int(r.items_in_stock)}</b></div></div>
			<div class="btns"><button type="button" class="rp-btn sm" data-a="nav" data-s="stockcount">${icon("layers")} ${__("Count stock")}</button>
			<button type="button" class="rp-btn sm" data-a="nav" data-s="reportlist" data-k="inventory">${icon("chart")} ${__("Stock reports")}</button></div></div>`);
		const low = arr(r.low).filter(Boolean);
		const q = (v) => this.num(v, num(v) % 1 ? 2 : 0);
		const low_card = card("alert", __("Low stock alert"), low.length
			? `<div class="of-scrollx"><table class="of-tbl"><thead><tr><th>${__("Item")}</th><th class="r">${__("Quantity")}</th><th class="r">${__("Reorder level")}</th></tr></thead>
				<tbody>${low.map((x) => `<tr><td>${esc(x.item_name || x.item_code)}${x.item_name && x.item_code && x.item_name !== x.item_code ? `<small>${esc(x.item_code)}</small>` : ""}</td>
				<td class="r ${num(x.qty) <= 0 ? "bad" : ""}">${q(x.qty)} ${esc(x.uom || "")}</td><td class="r">${q(x.reorder_level)}</td></tr>`).join("")}</tbody></table></div>`
			: empty("check", __("No item is below its reorder level.")), { sub: low.length ? __("{0} items", [low.length]) : "" });

		// recent activity
		const kinds = { count: ["layers", __("Stock count"), "stockcount"], purchase: ["truck", __("Purchase"), "purchasing"], waste: ["trash", __("Waste"), ""] };
		const recent = arr(r.recent).filter(Boolean).slice(0, 8);
		const rec = card("clock", __("Recent activity"), recent.length
			? `<ul class="of-recent">${recent.map((x) => {
				const k = kinds[x.kind] || ["info", "", ""];
				return `<li><span class="ic">${icon(k[0])}</span><span class="tx"><b title="${esc(x.title || "")}">${esc(x.title || x.name || "")}</b>
					<small>${k[1]}${x.name ? ` · ${esc(x.name)}` : ""}</small></span><span class="dt">${esc(this.d(x.date))}</span></li>`;
			}).join("")}</ul>`
			: empty("clock", __("No recent activity.")));

		$b.find(".of-body").html(`<div class="of-col">
			${card("layers", __("Daily stock closing tracker"), trk)}
			${card("refresh", __("Smart purchase suggestions"), sug_body, { sub: __("From real usage") })}
			<div class="of-row2 of-invrow">${inv}${low_card}</div>
			${rec}</div>`);
	},
};
})();
