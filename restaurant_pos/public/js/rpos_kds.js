// Restaurant POS portal: printer routing, rush orders and the customer token display (blueprint 3.3 / 3.4).
// print_kot / print_bill go to the printers routed for the document (kitchen station, order type): a network printer
// through the server (ESC/POS), the till's printer through QZ Tray when it runs, else the browser dialog as before.
// Masters > Printers & display. Mixed into the RPOS class (page/rpos/rpos.js). Server: kds.py, kds_core.py.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const NOT_READY = () => `<p class="rp-muted">${__("Run bench migrate to finish installing printers and the token display.")}</p>`;
const CONN = ["Browser dialog", "Network (ESC/POS)", "Local (QZ Tray)"];

function style_once() {
	if (document.getElementById("rp-kds2-css")) return;
	const st = document.createElement("style");
	st.id = "rp-kds2-css";
	st.textContent = `
		.rp-kot.rush { box-shadow: 0 0 0 3px var(--rp-red); }
		.rp-kot-rush { background: var(--rp-red); color: var(--text-on-red); font-weight: 700; padding: 4px 10px; border-radius: var(--radius-sm) var(--radius-sm) 0 0; margin: -1px -1px 6px; }
		.rp-kot-ib { width: 26px; height: 26px; border-radius: 50%; border: 2px solid var(--rp-line); background: var(--surface); margin-inline-end: 6px; vertical-align: middle; display: inline-flex; align-items: center; justify-content: center; padding: 0; cursor: pointer; }
		.rp-kot-i.is-Preparing .rp-kot-ib { border-color: var(--rp-billed); color: var(--rp-billed); }
		.rp-kot-i.is-Ready { opacity: .6; } .rp-kot-i.is-Ready .rp-kot-ib { border-color: var(--rp-free); background: var(--rp-free); color: var(--text-on-red); }
		.rp-kot-ib svg { width: 14px; height: 14px; }
	`;
	document.head.appendChild(st);
}
style_once();

window.RP_MASTERS = window.RP_MASTERS || [];
window.RP_MASTERS.push({
	group: __("Head office"),
	items: [["printers", "printer", __("Printers & display"), __("Routing, network printers, token screen")]],
});

// QZ Tray (https://qz.io) prints raw to a printer on this till when it is installed and running
async function qz_raw(printer, html) {
	const qz = window.qz;
	if (!qz || !qz.websocket) return false;
	try {
		if (!qz.websocket.isActive()) await qz.websocket.connect({ retries: 0, delay: 0 });
		const cfg = qz.configs.create(printer || null);
		await qz.print(cfg, [{ type: "pixel", format: "html", flavor: "plain", data: html }]);
		return true;
	} catch (e) {
		return false;
	}
}

window.RPOSKds = {
	async _print_plan(document, station, order_type) {
		this._pplan = this._pplan || {};
		const key = `${document}|${station || ""}|${order_type || ""}`;
		if (this._pplan[key] && Date.now() - this._pplan[key].t < 300000) return this._pplan[key].p;
		let p = [];
		try {
			p = await this.call("kds.plan", { document, station: station || null, order_type: order_type || null }, false);
		} catch (e) {
			p = [];
		}
		this._pplan[key] = { t: Date.now(), p };
		return p;
	},

	async _routed(document, name, station, order_type, reprint, browser) {
		const plan = await this._print_plan(document, station, order_type);
		if (!plan.length) return browser();
		let fallback = false;
		for (const p of plan) {
			if (p.connection === "Network (ESC/POS)") {
				const r = await this.call("kds.print_network", { document, name, printer: p.name, copies: p.copies, reprint: reprint ? 1 : 0 }, false).catch(() => ({ ok: false }));
				if (!r.ok) {
					frappe.show_alert({ message: __("{0} did not print: using the print dialog", [esc(p.printer_name)]), indicator: "orange" }, 8);
					fallback = true;
				}
			} else if (p.connection === "Local (QZ Tray)") {
				this._qz_target = p.qz_printer_name;
				fallback = true; // the browser layout is sent to QZ Tray below, or to the dialog when QZ is not running
			} else {
				fallback = true;
			}
		}
		if (fallback) browser();
	},

	print_kot(k, reprint) {
		return this._routed("KOT", k.name, k.station, k.order_type, reprint, () => this.print_kot_browser(k, reprint));
	},

	print_bill(b, reprint) {
		const doc = b.status === "Paid" ? "Receipt" : "Bill";
		if (!b.name) return this.print_bill_browser(b, reprint); // a preview that is not saved
		return this._routed(doc, b.name, null, b.order_type, reprint, () => this.print_bill_browser(b, reprint));
	},

	// a QZ Tray target set by the routing takes the next browser print
	print_html_routed(html, css) {
		const target = this._qz_target;
		this._qz_target = null;
		if (target && window.qz) {
			const page = `<html><head><meta charset="utf-8"><style>body{font:12px "Courier New",monospace}${css || ""}</style></head><body>${html}</body></html>`;
			return qz_raw(target, page).then((ok) => ok || this.print_html_dialog(html, css));
		}
		return this.print_html_dialog(html, css);
	},

	async m_rush() {
		const o = this.order;
		const rush = o.priority !== "Rush";
		let reason = null;
		if (rush) {
			reason = await this.ask_reason(__("Why is this order a rush?"), [__("Guest in a hurry"), __("VIP guest"), __("Late order"), __("Remade dish"), __("Rider waiting")]);
			if (!reason) return;
		}
		await this.call("kds.set_priority", { order: o.name, rush: rush ? 1 : 0, reason });
		this.toast(rush ? __("Sent to the top of the kitchen screen") : __("Rush removed"));
		this.load_order && this.load_order(o.name);
	},

	async m_collect_token() {
		await this.call("kds.collect_token", { order: this.order.name });
		this.toast(__("Token {0} handed over", [this.order.token_no]));
		this.load_order && this.load_order(this.order.name);
	},

	async master_printers($b) {
		const key = this._mkey;
		const d = await this.call("kds.printers", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		const pname = (n) => (d.printers.find((p) => p.name === n) || {}).printer_name || n;
		this.m_wrap($b, `<button class="rp-btn primary" data-np>${icon("plus")} ${__("Printer")}</button><button class="rp-btn" data-nr ${d.printers.length ? "" : "disabled"}>${icon("plus")} ${__("Route")}</button><button class="rp-btn" data-tok>${icon("grid")} ${__("Open token display")}</button><button class="rp-btn" data-web>${icon("link")} ${__("Website & kiosk links")}</button>`,
			`<p class="rp-muted">${__("Without routes everything prints through the browser dialog as before. A network printer is reached from the server (same network or a VPN); a printer on the till itself works through QZ Tray, else the dialog.")}</p>
			<h4>${__("Printers")}</h4>${d.printers.length ? `<table class="rp-tbl"><thead><tr><th>${__("Printer")}</th><th>${__("Connection")}</th><th>${__("Address")}</th><th>${__("Last result")}</th><th></th></tr></thead><tbody>
			${d.printers.map((p) => `<tr style="${p.enabled ? "" : "opacity:.5"}"><td><b>${esc(p.printer_name)}</b></td><td>${esc(__(p.connection))}</td><td>${esc(p.connection === "Network (ESC/POS)" ? `${p.host}:${p.port || 9100}` : p.qz_printer_name || "")}</td>
				<td>${p.last_status ? `<span class="rp-badge ${p.last_status === "OK" ? "ok" : "bad"}">${esc(__(p.last_status))}</span> <small>${esc(p.last_error || String(p.last_printed || "").slice(0, 16))}</small>` : ""}</td>
				<td class="r">${p.connection === "Network (ESC/POS)" ? `<button class="rp-btn sm" data-test="${esc(p.name)}">${__("Test")}</button>` : ""}<button class="rp-btn sm" data-ep="${esc(p.name)}">${icon("edit")}</button></td></tr>`).join("")}</tbody></table>` : `<p class="rp-muted">${__("No printers yet.")}</p>`}
			<h4>${__("Routes")}</h4>${d.routes.length ? `<table class="rp-tbl"><thead><tr><th>${__("Document")}</th><th>${__("Station")}</th><th>${__("Order type")}</th><th>${__("Printer")}</th><th class="r">${__("Copies")}</th><th></th></tr></thead><tbody>
			${d.routes.map((r) => `<tr style="${r.enabled ? "" : "opacity:.5"}"><td>${esc(__(r.document))}</td><td>${esc(r.station || __("Any"))}</td><td>${esc(r.order_type ? __(r.order_type) : __("Any"))}</td><td>${esc(pname(r.printer))}</td><td class="r">${r.copies || 1}</td>
				<td class="r"><button class="rp-btn sm" data-er="${esc(r.name)}">${icon("edit")}</button><button class="rp-btn sm ghost" data-dr="${esc(r.name)}">${icon("trash")}</button></td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No routes: e.g. KOT · Bar station → Bar printer; KOT · any → Kitchen printer; Receipt → Counter printer.")}</p>`}`);
		const reload = () => { this._pplan = {}; this.master_printers($b.off()); };
		const pform = (p = { enabled: 1, connection: "Browser dialog", port: 9100, chars_per_line: 48, cut_paper: 1 }) => {
			const m = this.modal({ title: p.name ? __("Edit printer") : __("New printer"),
				body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Name")}</label><input class="f-n" value="${esc(p.printer_name || "")}"></div>
					<div class="rp-field"><label>${__("Connection")}</label><select class="f-c">${CONN.map((c) => `<option value="${c}" ${c === p.connection ? "selected" : ""}>${__(c)}</option>`).join("")}</select></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("IP address (network)")}</label><input class="f-h" value="${esc(p.host || "")}" placeholder="192.168.1.50"></div><div class="rp-field"><label>${__("Port")}</label><input type="number" class="f-p" value="${p.port || 9100}"></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Printer name on the till (QZ Tray)")}</label><input class="f-q" value="${esc(p.qz_printer_name || "")}"></div><div class="rp-field"><label>${__("Characters per line")}</label><select class="f-w">${[48, 42, 32].map((w) => `<option ${Number(p.chars_per_line) === w ? "selected" : ""}>${w}</option>`).join("")}</select></div></div>
					<label class="rp-check"><input type="checkbox" class="f-cut" ${p.cut_paper ? "checked" : ""}> ${__("Cut after printing")}</label>
					<label class="rp-check"><input type="checkbox" class="f-dr" ${p.open_drawer ? "checked" : ""}> ${__("Open the cash drawer on receipts")}</label>
					<label class="rp-check"><input type="checkbox" class="f-en" ${p.enabled ? "checked" : ""}> ${__("Enabled")}</label>`,
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				await this.call("kds.save_printer", { data: JSON.stringify({ name: p.name || null, printer_name: m.$.find(".f-n").val(), connection: m.$.find(".f-c").val(), host: m.$.find(".f-h").val(),
					port: m.$.find(".f-p").val() || 9100, qz_printer_name: m.$.find(".f-q").val(), chars_per_line: m.$.find(".f-w").val(), cut_paper: m.$.find(".f-cut").is(":checked") ? 1 : 0,
					open_drawer: m.$.find(".f-dr").is(":checked") ? 1 : 0, enabled: m.$.find(".f-en").is(":checked") ? 1 : 0 }) });
				m.close(true);
				reload();
			});
		};
		const rform = (r = { document: "KOT", copies: 1, enabled: 1 }) => {
			const m = this.modal({ title: __("Printer route"),
				body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Document")}</label><select class="f-d">${["KOT", "Bill", "Receipt", "Token"].map((x) => `<option ${x === r.document ? "selected" : ""}>${x}</option>`).join("")}</select></div>
					<div class="rp-field"><label>${__("Printer")}</label><select class="f-p">${d.printers.map((p) => `<option value="${esc(p.name)}" ${p.name === r.printer ? "selected" : ""}>${esc(p.printer_name)}</option>`).join("")}</select></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Kitchen station (KOT)")}</label><select class="f-s"><option value="">${__("Any")}</option>${d.stations.map((s) => `<option value="${esc(s.name)}" ${s.name === r.station ? "selected" : ""}>${esc(s.station_name || s.name)}</option>`).join("")}</select></div>
					<div class="rp-field"><label>${__("Order type")}</label><select class="f-o">${["", "Dine-in", "Takeaway", "Delivery"].map((x) => `<option value="${x}" ${x === (r.order_type || "") ? "selected" : ""}>${x ? __(x) : __("Any")}</option>`).join("")}</select></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Copies")}</label><input type="number" min="1" max="5" class="f-c" value="${r.copies || 1}"></div><label class="rp-check" style="align-self:end"><input type="checkbox" class="f-en" ${r.enabled ? "checked" : ""}> ${__("Enabled")}</label></div>
					<p class="rp-muted">${__("The most specific matching routes print (station and order type beat a general route).")}</p>`,
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				await this.call("kds.save_route", { data: JSON.stringify({ name: r.name || null, document: m.$.find(".f-d").val(), printer: m.$.find(".f-p").val(), station: m.$.find(".f-s").val(),
					order_type: m.$.find(".f-o").val(), copies: m.$.find(".f-c").val(), enabled: m.$.find(".f-en").is(":checked") ? 1 : 0 }) });
				m.close(true);
				reload();
			});
		};
		$b.on("click", "[data-np]", () => pform());
		$b.on("click", "[data-ep]", (e) => pform(d.printers.find((x) => x.name === e.currentTarget.dataset.ep)));
		$b.on("click", "[data-nr]", () => rform());
		$b.on("click", "[data-er]", (e) => rform(d.routes.find((x) => x.name === e.currentTarget.dataset.er)));
		$b.on("click", "[data-dr]", async (e) => { await this.call("kds.delete_route", { name: e.currentTarget.dataset.dr }); reload(); });
		$b.on("click", "[data-test]", async (e) => { const r = await this.call("kds.test_printer", { name: e.currentTarget.dataset.test }); this.toast(r.ok ? __("Test page sent") : r.message || __("Failed")); reload(); });
		$b.on("click", "[data-web]", async () => {
			const l = await this.call("webshop.links", {});
			frappe.msgprint(`<p><b>${__("Website ordering")}</b> ${l.web_on ? "" : `<span class="rp-badge warn">${__("off in Settings")}</span>`}<br><a href="${esc(l.website)}" target="_blank">${esc(l.website)}</a></p>
				<p><b>${__("Self-order kiosk (keep this link private: it is tied to this outlet)")}</b> ${l.kiosk_on ? "" : `<span class="rp-badge warn">${__("off in Settings")}</span>`}<br><a href="${esc(l.kiosk)}" target="_blank">${esc(l.kiosk)}</a></p>`);
		});
		$b.on("click", "[data-tok]", async () => {
			const url = await this.call("kds.token_link", {});
			frappe.msgprint(`<p>${__("Open this link on the screen at the counter (full screen). Turn the display on in Settings > Kitchen display and tokens.")}</p><p><a href="${esc(url)}" target="_blank">${esc(url)}</a></p>`);
		});
	},
};

window.RP_SETTINGS = window.RP_SETTINGS || [];
window.RP_SETTINGS.push({
	key: "token_display", title: __("Kitchen display and tokens"), icon: "grid",
	html: (st, inp, chk) => `${chk("s-kib", st.kds_item_bump ?? 1, __("Kitchen screen: tick each dish ready, not only the whole ticket"))}
		${chk("s-tkd", st.token_display, __("Give orders a token number and show it on the customer display"))}
		<div class="rp-grid2"><div class="rp-field"><label>${__("Tokens for")}</label><select class="rp-input s-tks">${["Takeaway and delivery pickup", "All orders"].map((x) => `<option value="${x}" ${(st.token_scope || "Takeaway and delivery pickup") === x ? "selected" : ""}>${__(x)}</option>`).join("")}</select></div>
		${inp("s-tkm", st.token_show_minutes ?? 10, __("Keep a ready token on screen (minutes)"), "number", 'min="1"')}</div>`,
	read: (c, v) => ({ kds_item_bump: c(".s-kib"), token_display: c(".s-tkd"), token_scope: v(".s-tks"), token_show_minutes: v(".s-tkm") }),
});
window.RP_SETTINGS.push({
	key: "web_ordering", title: __("Website and kiosk ordering"), icon: "link",
	html: (st, inp, chk) => `${chk("s-wo", st.web_ordering, __("Take orders on the website (/order)"))}
		<div class="rp-grid2"><div class="rp-field"><label>${__("Website order types")}</label><select class="rp-input s-wt">${["Takeaway and delivery", "Takeaway only", "Delivery only"].map((x) => `<option value="${x}" ${(st.web_order_types || "Takeaway and delivery") === x ? "selected" : ""}>${__(x)}</option>`).join("")}</select></div>
		<div class="rp-field"><label>${__("Website payment")}</label><select class="rp-input s-wp">${["Pay at pickup / on delivery", "Payment link after accepting", "Either (guest chooses)"].map((x) => `<option value="${x}" ${(st.web_payment || "Pay at pickup / on delivery") === x ? "selected" : ""}>${__(x)}</option>`).join("")}</select></div></div>
		${chk("s-wa", st.web_needs_accept ?? 1, __("Staff accept website orders before the kitchen starts"))}
		<div class="rp-grid2">${inp("s-wl", st.web_lead_minutes ?? 20, __("Earliest pickup / delivery (minutes)"), "number", 'min="0"')}${inp("s-wm", st.web_max_orders_15min || 0, __("Most website orders per 15 minutes (0 = no limit)"), "number", 'min="0"')}
		${inp("s-wf", (st.web_open_from || "").slice(0, 5), __("Website orders from"), "time")}${inp("s-wu", (st.web_open_to || "").slice(0, 5), __("Website orders until"), "time")}</div>
		${chk("s-ko", st.kiosk_ordering, __("Self-order kiosk (/kiosk): guests order on a screen and pay at the counter"))}
		<div class="rp-grid2">${inp("s-ki", st.kiosk_idle_seconds ?? 90, __("Kiosk back to start after (seconds idle)"), "number", 'min="20"')}</div>
		<p class="rp-muted">${__("Links: Masters > Head office > Printers & display > Website & kiosk links.")}</p>`,
	read: (c, v) => ({ web_ordering: c(".s-wo"), web_order_types: v(".s-wt"), web_payment: v(".s-wp"), web_needs_accept: c(".s-wa"), web_lead_minutes: v(".s-wl"),
		web_max_orders_15min: v(".s-wm"), web_open_from: v(".s-wf") || null, web_open_to: v(".s-wu") || null, kiosk_ordering: c(".s-ko"), kiosk_idle_seconds: v(".s-ki") }),
});
})();
