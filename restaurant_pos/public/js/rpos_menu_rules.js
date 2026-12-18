// Restaurant POS: menu rules for the till, mirrored from restaurant_pos/menu_core.py so the menu on screen matches what
// the server accepts (the server always re-checks: api._price_line -> menu_rules.apply). No DOM, no Frappe: the same
// file is loaded by the POS page (window.RPMenu) and by tests/test_menu_parity.py under Node (module.exports).
(function (root) {
	const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

	// "06:30" / "06:30:00" -> minutes after midnight; empty -> null; not a time -> NaN
	function minutes(t) {
		if (t === null || t === undefined || t === "") return null;
		const p = String(t).trim().split(":");
		if (p.length < 2) return NaN;
		const h = Number(p[0]);
		const m = Number(p[1]);
		if (!Number.isInteger(h) || !Number.isInteger(m) || h < 0 || h > 24 || m < 0 || m > 59 || (h === 24 && m)) return NaN;
		return h === 24 ? 1440 : h * 60 + m;
	}

	// same rules as menu_core.in_schedule: weekday 0 = Monday, now_min = minutes after midnight.
	// A schedule that cannot be read never hides a dish (menu_rules._on_sale).
	const FULL = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
	// "mon" / "Monday" -> "Mon"; anything else -> null (menu_core.parse_days refuses it)
	function day(d) {
		const k = String(d).trim().toLowerCase();
		const i = DAYS.findIndex((x, n) => x.toLowerCase() === k || FULL[n] === k);
		return i < 0 ? null : DAYS[i];
	}

	function in_schedule(days, from, to, weekday, now_min) {
		const list = String(days || "").split(",").map((d) => d.trim()).filter(Boolean).map(day);
		if (list.includes(null)) return true;
		const day_ok = (wd) => !list.length || list.includes(DAYS[((wd % 7) + 7) % 7]);
		let f = minutes(from);
		let t = minutes(to);
		if (Number.isNaN(f) || Number.isNaN(t)) return true;
		if (f === null && t === null) return day_ok(weekday);
		if (f === null) f = 0;
		if (t === null) t = 1440;
		if (f === t) return day_ok(weekday);
		if (f < t) return day_ok(weekday) && now_min >= f && now_min < t;
		if (now_min >= f) return day_ok(weekday);
		if (now_min < t) return day_ok(weekday - 1);
		return false;
	}

	function schedule_text(days, from, to) {
		const hm = (m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
		const f = minutes(from);
		const t = minutes(to);
		const span = f !== null || t !== null ? `${hm(f === null || Number.isNaN(f) ? 0 : f)}-${hm(t === null || Number.isNaN(t) ? 1440 : t)}` : "";
		return [String(days || "").split(",").map((d) => d.trim()).filter(Boolean).join(","), span].filter(Boolean).join(" ");
	}

	// menu_core.round_money: 12 significant digits, then half-up to 2 decimals on the decimal value (40.5 x 1.15 -> 46.58)
	const round2 = (x) => (Math.abs(Number(x)) < 0.001 ? 0 : Number(Math.round(Number(Number(x).toPrecision(12)) + "e2") + "e-2"));

	// same rules as menu_core.channel_price -> [price, sold_on_channel]
	function channel_price(base, rows, channel, is_portion) {
		base = Number(base) || 0;
		const r = (rows || []).find((x) => x.channel === channel);
		if (!r) return [base, true];
		if (Number(r.unavailable)) return [base, false];
		const fixed = Number(r.rate) || 0;
		if (fixed > 0 && !is_portion) return [round2(fixed), true];
		const markup = Number(r.markup_percent) || 0;
		if (markup) return [round2(base * (1 + markup / 100)), true];
		return [base, true];
	}

	// {category: parent} helpers (menu_core.ancestors / descendants)
	function ancestors(parents, name) {
		const out = [];
		const seen = new Set([name]);
		let p = parents[name];
		while (p && !seen.has(p)) {
			out.push(p);
			seen.add(p);
			p = parents[p];
		}
		return out;
	}
	function descendants(parents, root) {
		const kids = {};
		Object.entries(parents).forEach(([c, p]) => p && (kids[p] = kids[p] || []).push(c));
		const out = new Set();
		const stack = [root];
		while (stack.length) {
			const c = stack.pop();
			if (out.has(c)) continue;
			out.add(c);
			(kids[c] || []).forEach((k) => stack.push(k));
		}
		return out;
	}

	const api = { DAYS, CHANNELS: ["Dine-in", "Takeaway", "Delivery", "QR", "Online"], minutes, in_schedule, schedule_text, channel_price, ancestors, descendants };
	root.RPMenu = api;
	if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
