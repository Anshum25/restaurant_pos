// Restaurant POS portal: delivery management. The live delivery board (assign riders or a partner, pickup, out for
// delivery, delivered with proof, failed / returned, cash handed in), riders and delivery zones.
// Mixed into the RPOS class (page/rpos/rpos.js). Server: delivery.py, delivery_core.py. Workflows: MODULE_WORKFLOWS.md (M6).
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const NOT_READY = () => `<p class="rp-muted">${__("Run bench migrate to finish installing delivery management.")}</p>`;
const COLS = ["Waiting", "Assigned", "Picked Up", "Out for Delivery", "Failed"];
const NEXT = { Assigned: ["Picked Up"], "Picked Up": ["Out for Delivery", "Returned"], "Out for Delivery": ["Delivered", "Failed"], Failed: ["Out for Delivery", "Returned"] };
const BTN = { "Picked Up": ["bag", ""], "Out for Delivery": ["truck", "primary"], Delivered: ["check", "green"], Failed: ["alert", "danger"], Returned: ["back", ""] };

function style_once() {
	if (document.getElementById("rp-dlv-css")) return;
	const st = document.createElement("style");
	st.id = "rp-dlv-css";
	st.textContent = `
		.rp-dlv-cols { display: grid; grid-template-columns: repeat(5, minmax(220px, 1fr)); gap: 12px; overflow-x: auto; padding-block-end: 8px; }
		.rp-dlv-col h4 { margin: 0 0 8px; display: flex; justify-content: space-between; }
		.rp-dlv-card { border: 1px solid var(--rp-line, #e5d9cc); border-radius: 12px; padding: 10px; margin-block-end: 8px; background: var(--rp-card, #fff); }
		.rp-dlv-card.late { border-color: var(--rp-red, #9e2a2b); box-shadow: inset 3px 0 0 var(--rp-red, #9e2a2b); }
		.rp-dlv-card .a { font-size: 12px; color: var(--rp-muted, #7a6a5c); margin: 4px 0; }
		.rp-dlv-card .acts { display: flex; flex-wrap: wrap; gap: 4px; margin-block-start: 6px; }
		.rp-dlv-riders { display: flex; flex-wrap: wrap; gap: 8px; margin-block-end: 12px; }
		.rp-dlv-rider { border: 1px solid var(--rp-line, #e5d9cc); border-radius: 10px; padding: 6px 10px; display: flex; gap: 8px; align-items: center; }
		.rp-dlv-rider.off { opacity: .55; }
	`;
	document.head.appendChild(st);
}

window.RP_NAV_EXTRA = window.RP_NAV_EXTRA || [];
window.RP_NAV_EXTRA.push({ group: __("Service"), item: ["delivery", __("Delivery board"), "truck", "pay"] });
window.RP_MASTERS = window.RP_MASTERS || [];
window.RP_MASTERS.push({
	group: __("Delivery"),
	before: __("Customers"),
	items: [["riders", "truck", __("Riders"), __("In-house riders and partner fleets")], ["dzones", "map", __("Delivery zones"), __("Areas, charges, minimum order, promise")]],
});
window.RP_RT = window.RP_RT || [];
window.RP_RT.push(function (d) {
	if (d.event !== "delivery" && !(d.event === "order" && this.screen === "delivery")) return false;
	if (this.screen === "delivery") {
		clearTimeout(this._dlv_t);
		this._dlv_t = setTimeout(() => this.load_delivery(), 400);
	}
	return d.event === "delivery";
});

window.RP_SETTINGS = window.RP_SETTINGS || [];
window.RP_SETTINGS.push({
	key: "delivery_proof", title: __("Delivery"), icon: "truck",
	html: (st, inp, chk) => `${chk("s-dnz", st.delivery_needs_zone, __("Refuse delivery orders to an address outside every zone"))}
		<div class="rp-grid2"><div class="rp-field"><label>${__("Proof of delivery")}</label><select class="rp-input s-dpr">${[["None", __("Not needed")], ["Customer code", __("Customer's 4-digit code")], ["Code or photo", __("Code or a photo at the door")]].map(([v, l]) => `<option value="${v}" ${(st.delivery_proof || "None") === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
		${inp("s-dlm", st.delivery_late_minutes ?? 45, __("Late after (minutes) when the zone has none"), "number", 'min="1"')}</div>`,
	read: (c, v) => ({ delivery_needs_zone: c(".s-dnz"), delivery_proof: v(".s-dpr"), delivery_late_minutes: v(".s-dlm") }),
});

window.RPOSDlv = {
	async go_delivery() {
		style_once();
		this.order = null;
		const $c = this.shell("delivery", __("Delivery board"), this.boot.outlet.outlet_name);
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-dlv"></div></div>`);
		await this.load_delivery();
		clearInterval(this._dlv_clock);
		this._dlv_clock = setInterval(() => (this.screen === "delivery" ? this.load_delivery() : clearInterval(this._dlv_clock)), 60000);
	},

	mins_since(t) {
		return t ? Math.max(0, Math.round((Date.now() - new Date(String(t).replace(" ", "T")).getTime()) / 60000)) : 0;
	},

	async load_delivery() {
		const $w = this.$root.find(".rp-dlv");
		if (!$w.length) return;
		let d;
		try {
			d = await this.call("delivery.board", {}, false);
		} catch (e) {
			return;
		}
		if (!d.ready) return $w.html(NOT_READY());
		this._dlv = d;
		const open = d.orders.filter((o) => COLS.includes(o.d_status));
		const done = d.orders.filter((o) => !COLS.includes(o.d_status));
		const rider_name = (n) => (d.riders.find((r) => r.name === n) || {}).rider_name || n || "";
		const card = (o) => {
			const late = o.promised_at && new Date(String(o.promised_at).replace(" ", "T")) < new Date();
			const acts = [];
			if (["Waiting", "Assigned"].includes(o.d_status)) acts.push(`<button class="rp-btn sm ${o.d_status === "Waiting" ? "primary" : ""}" data-asg="${esc(o.name)}">${icon("users")} ${o.d_status === "Waiting" ? __("Assign") : __("Change")}</button>`);
			(NEXT[o.d_status] || []).forEach((s) => acts.push(`<button class="rp-btn sm ${BTN[s][1]}" data-st="${esc(s)}" data-as="${esc(o.assignment)}" data-o="${esc(o.name)}">${icon(BTN[s][0])} ${__(s)}</button>`));
			if (o.assignment && o.d_status !== "Waiting") acts.push(`<button class="rp-btn sm ghost" data-link="${esc(o.name)}" title="${__("Rider link")}">${icon("link")}</button>`);
			if (o.d_status === "Assigned") acts.push(`<button class="rp-btn sm ghost" data-st="Waiting" data-as="${esc(o.assignment)}" title="${__("Unassign")}">${icon("x")}</button>`);
			return `<div class="rp-dlv-card ${late && COLS.includes(o.d_status) ? "late" : ""}">
				<div style="display:flex;justify-content:space-between;gap:6px"><b>${esc(o.channel_name ? `${o.channel_name} ` : "")}${esc(o.name)}</b>
					<span class="rp-badge ${late ? "bad" : ""}">${this.mins_since(o.creation)} ${__("min")}</span></div>
				<div>${esc(o.customer_name || o.customer || "")} ${o.mobile_no ? `· <a href="tel:${esc(o.mobile_no)}">${esc(o.mobile_no)}</a>` : ""}</div>
				<div class="a">${icon("map")} ${esc(o.delivery_address || __("No address"))}</div>
				<div class="a">${o.food_ready ? `<span class="rp-badge ok">${__("Food ready")}</span>` : `<span class="rp-badge">${__("In the kitchen")}</span>`}
					${o.rider || o.partner ? ` · ${icon("truck")} ${esc(rider_name(o.rider) || o.partner)}` : ""}
					${Number(o.collect_amount) ? ` · ${__("Collect")} <b>${this.fmt(o.collect_amount)}</b>` : ""}
					${Number(o.delivery_charge) ? ` · ${__("Charge")} ${this.fmt(o.delivery_charge)}` : ""}</div>
				${o.fail_reason ? `<div class="a" style="color:var(--rp-red)">${esc(o.fail_reason)}</div>` : ""}
				<div class="acts">${acts.join("")}<button class="rp-btn sm ghost" data-open="${esc(o.name)}" title="${__("Open order")}">${icon("chevron")}</button></div></div>`;
		};
		$w.html(`<div class="rp-dlv-riders">${d.riders.map((r) => `<div class="rp-dlv-rider ${r.on_shift ? "" : "off"}">${icon("truck")}<b>${esc(r.rider_name)}</b>
				<small class="rp-muted">${r.open} ${__("open")} · ${r.delivered_today} ${__("today")}${r.partner ? ` · ${esc(r.partner)}` : ""}</small>
				<label class="rp-check" style="margin:0"><input type="checkbox" data-shift="${esc(r.name)}" ${r.on_shift ? "checked" : ""}> ${__("On shift")}</label>
				${Number(r.cash_to_hand_in) ? `<button class="rp-btn sm" data-cash="${esc(r.name)}">${__("Cash in")} ${this.fmt(r.cash_to_hand_in)}</button>` : ""}</div>`).join("")
				|| `<p class="rp-muted">${__("No riders yet: add them in Masters > Riders. A partner fleet can still be named when assigning.")}</p>`}</div>
			<div class="rp-dlv-cols">${COLS.map((c) => { const xs = open.filter((o) => o.d_status === c); return `<div class="rp-dlv-col"><h4><span>${esc(__(c))}</span><span class="rp-badge">${xs.length}</span></h4>${xs.map(card).join("") || `<p class="rp-muted">-</p>`}</div>`; }).join("")}</div>
			<div class="rp-card" style="margin-top:14px"><h4>${__("Done today")} (${done.length})</h4>
			${done.length ? `<table class="rp-tbl"><thead><tr><th>${__("Order")}</th><th>${__("Customer")}</th><th>${__("Rider")}</th><th>${__("Status")}</th><th class="r">${__("Minutes")}</th><th class="r">${__("Cash")}</th></tr></thead><tbody>
				${done.map((o) => `<tr><td>${esc(o.name)}</td><td>${esc(o.customer_name || "")}</td><td>${esc(rider_name(o.rider) || o.partner || "")}</td>
					<td><span class="rp-badge ${o.d_status === "Delivered" ? (o.late ? "warn" : "ok") : "bad"}">${esc(__(o.d_status))}</span></td>
					<td class="r">${o.minutes ?? ""}</td><td class="r">${Number(o.cash_collected) ? this.fmt(o.cash_collected) + (o.cash_handed_in ? " ✓" : "") : ""}</td></tr>`).join("")}</tbody></table>` : `<p class="rp-muted">-</p>`}</div>`);
		$w.off();
		$w.on("click", "[data-asg]", (e) => this.dlv_assign(e.currentTarget.dataset.asg));
		$w.on("click", "[data-st]", (e) => this.dlv_status(e.currentTarget.dataset.as, e.currentTarget.dataset.st, e.currentTarget.dataset.o));
		$w.on("click", "[data-open]", (e) => this.load_order && this.load_order(e.currentTarget.dataset.open));
		$w.on("change", "[data-shift]", async (e) => {
			await this.call("delivery.set_on_shift", { name: e.currentTarget.dataset.shift, on_shift: e.currentTarget.checked ? 1 : 0 }, false);
		});
		$w.on("click", "[data-cash]", async (e) => {
			const r = await this.call("delivery.hand_in_cash", { rider: e.currentTarget.dataset.cash });
			this.toast(__("{0} handed in for {1} deliveries", [this.fmt(r.total), r.count]));
			this.load_delivery();
		});
		$w.on("click", "[data-link]", async (e) => {
			const r = await this.call("delivery.assign_link", { order: e.currentTarget.dataset.link }, false).catch(() => null);
			if (r) this.dlv_share(r);
		});
	},

	dlv_share(r) {
		const m = this.modal({ title: __("Rider link"),
			body: `<p class="rp-muted">${__("The rider opens this on their phone: address, call the guest, picked up, delivered with proof. No login needed; it stops working the day after delivery.")}</p>
				<input class="rp-input" value="${esc(r.rider_link)}" readonly onclick="this.select()">
				${r.phone ? `<p><a class="rp-btn" target="_blank" href="https://wa.me/${esc(String(r.phone).replace(/\D/g, ""))}?text=${encodeURIComponent(r.rider_link)}">${icon("send")} WhatsApp</a></p>` : ""}`,
			footer: `<button class="rp-btn primary" data-copy>${__("Copy")}</button>` });
		m.$.on("click", "[data-copy]", () => {
			frappe.utils.copy_to_clipboard ? frappe.utils.copy_to_clipboard(r.rider_link) : navigator.clipboard.writeText(r.rider_link);
			m.close(true);
		});
	},

	dlv_assign(order) {
		const d = this._dlv;
		const riders = d.riders.filter((r) => r.on_shift);
		const m = this.modal({ title: __("Who delivers {0}?", [order]),
			body: `${riders.length ? `<div class="rp-opts">${riders.map((r) => `<button class="rp-opt ${r.name === d.suggested ? "on" : ""}" data-r="${esc(r.name)}">${esc(r.rider_name)} <small>(${r.open} ${__("open")})</small>${r.name === d.suggested ? ` · ${__("suggested")}` : ""}</button>`).join("")}</div>` : `<p class="rp-muted">${__("No rider on shift.")}</p>`}
				<div class="rp-field" style="margin-top:10px"><label>${__("Or a delivery partner (company name)")}</label><input class="f-partner"></div>`,
			footer: `<button class="rp-btn primary" data-go>${__("Assign")}</button>` });
		let chosen = d.suggested && riders.some((r) => r.name === d.suggested) ? d.suggested : null;
		m.$.on("click", "[data-r]", (e) => {
			chosen = e.currentTarget.dataset.r;
			m.$.find("[data-r]").removeClass("on");
			$(e.currentTarget).addClass("on");
		});
		m.$.on("click", "[data-go]", async () => {
			const partner = m.$.find(".f-partner").val().trim();
			const r = await this.call("delivery.assign", { order, rider: partner ? null : chosen, partner: partner || null });
			m.close(true);
			this.toast(__("Assigned"));
			const rider = d.riders.find((x) => x.name === chosen);
			if (!partner && rider) this.dlv_share({ rider_link: r.rider_link, phone: rider.phone });
			this.load_delivery();
		});
	},

	async dlv_status(assignment, status, order) {
		const proof = (this._dlv && this._dlv.proof) || "None";
		const o = (this._dlv.orders || []).find((x) => x.assignment === assignment) || {};
		if (status === "Delivered") {
			const m = this.modal({ title: __("Delivered: {0}", [order || ""]),
				body: `${proof !== "None" ? `<p class="rp-muted">${proof === "Customer code" ? __("Ask the guest for their 4-digit code.") : __("Enter the guest's code, or take a photo at the door.")}</p>` : ""}
					<div class="rp-grid2"><div class="rp-field"><label>${__("Customer code")}</label><input class="f-code" inputmode="numeric" maxlength="4"></div>
					<div class="rp-field"><label>${__("Received by")}</label><input class="f-rcv"></div></div>
					<div class="rp-field"><label>${__("Photo at the door")}</label><input type="file" class="f-photo" accept="image/*" capture="environment"></div>
					${Number(o.collect_amount) ? `<div class="rp-field"><label>${__("Cash collected")}</label><input class="f-cash" type="number" step="0.01" value="${esc(o.collect_amount)}"></div>` : ""}
					${this.is_manager() && proof !== "None" ? `<p class="rp-muted">${__("As a manager you may confirm without proof; it is recorded as manager confirmed.")}</p>` : ""}`,
				footer: `<button class="rp-btn green big" data-go>${icon("check")} ${__("Delivered")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				const file = m.$.find(".f-photo")[0].files[0];
				const photo = file ? await new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(file); }) : null;
				const args = { assignment, status, code: m.$.find(".f-code").val() || null, received_by: m.$.find(".f-rcv").val() || null, photo,
					cash_collected: m.$.find(".f-cash").length ? m.$.find(".f-cash").val() : null };
				try {
					await this.call("delivery.set_status", args);
				} catch (e) {
					return;
				}
				m.close(true);
				this.toast(__("Delivered"));
				this.load_delivery();
			});
			return;
		}
		let note = null;
		if (["Failed", "Returned"].includes(status)) {
			note = await this.ask_reason(__("What happened?"), [__("Customer not answering"), __("Wrong address"), __("Customer refused"), __("Food damaged"), __("Rider problem")]);
			if (!note) return;
		}
		await this.call("delivery.set_status", { assignment, status, note });
		this.load_delivery();
	},

	// ================================================================== masters: riders, zones
	async master_riders($b) {
		const key = this._mkey;
		let rows;
		try {
			rows = await this.call("delivery.list_riders", { include_disabled: 1 }, false);
		} catch (e) {
			return this.m_wrap($b, "", NOT_READY());
		}
		if (this._mkey !== key) return;
		this.m_wrap($b, `<button class="rp-btn primary" data-new>${icon("plus")} ${__("Rider")}</button>`,
			rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Rider")}</th><th>${__("Mobile")}</th><th>${__("Type")}</th><th>${__("Vehicle")}</th><th class="r">${__("Open")}</th><th class="r">${__("Today")}</th><th>${__("Active")}</th><th></th></tr></thead><tbody>
				${rows.map((r) => `<tr><td><b>${esc(r.rider_name)}</b></td><td>${esc(r.phone || "")}</td><td>${esc(__(r.rider_type))}${r.partner ? ` · ${esc(r.partner)}` : ""}</td><td>${esc(r.vehicle || "")}</td>
					<td class="r">${r.open}</td><td class="r">${r.delivered_today}</td><td>${r.enabled ? icon("check") : "-"}</td><td class="r"><button class="rp-btn sm" data-ed="${esc(r.name)}">${icon("edit")}</button></td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No riders yet.")}</p>`);
		const reload = () => this.master_riders($b.off());
		const form = (r = {}) => {
			const m = this.modal({ title: r.name ? __("Edit rider") : __("New rider"),
				body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Name")}</label><input class="f-n" value="${esc(r.rider_name || "")}"></div>
					<div class="rp-field"><label>${__("Mobile")}</label><input class="f-p" value="${esc(r.phone || "")}"></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Type")}</label><select class="f-t">${["In-house", "Delivery partner"].map((t) => `<option value="${t}" ${r.rider_type === t ? "selected" : ""}>${__(t)}</option>`).join("")}</select></div>
					<div class="rp-field"><label>${__("Partner company")}</label><input class="f-pt" value="${esc(r.partner || "")}"></div></div>
					<div class="rp-field"><label>${__("Vehicle / plate")}</label><input class="f-v" value="${esc(r.vehicle || "")}"></div>
					<label class="rp-check"><input type="checkbox" class="f-e" ${r.name ? (r.enabled ? "checked" : "") : "checked"}> ${__("Active")}</label>`,
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				await this.call("delivery.save_rider", { name: r.name || null, rider_name: m.$.find(".f-n").val(), phone: m.$.find(".f-p").val(), rider_type: m.$.find(".f-t").val(),
					partner: m.$.find(".f-pt").val(), vehicle: m.$.find(".f-v").val(), enabled: m.$.find(".f-e").is(":checked") ? 1 : 0, on_shift: r.name ? r.on_shift : 1 });
				m.close(true);
				reload();
			});
		};
		$b.on("click", "[data-new]", () => form());
		$b.on("click", "[data-ed]", (e) => form(rows.find((x) => x.name === e.currentTarget.dataset.ed)));
	},

	async master_dzones($b) {
		const key = this._mkey;
		const d = await this.call("delivery.list_zones", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		this.m_wrap($b, `<button class="rp-btn primary" data-new>${icon("plus")} ${__("Zone")}</button><button class="rp-btn" data-test>${icon("search")} ${__("Check an address")}</button>`,
			`<p class="rp-muted">${__("The first zone (lowest order number) that names the address's district, city or postcode, or is within its km of the outlet, prices the delivery. The charge goes on the bill as a Delivery Charge line.")}
				${d.has_location ? "" : ` ${__("Set the outlet's location in Settings to use distances.")}`}</p>
			${d.rows.length ? `<table class="rp-tbl"><thead><tr><th>#</th><th>${__("Zone")}</th><th>${__("Areas")}</th><th class="r">${__("Km")}</th><th class="r">${__("Charge")}</th><th class="r">${__("Free from")}</th><th class="r">${__("Minimum")}</th><th class="r">${__("Minutes")}</th><th></th></tr></thead><tbody>
				${d.rows.map((z) => `<tr style="${z.enabled ? "" : "opacity:.5"}"><td>${z.priority || 0}</td><td><b>${esc(z.zone_name)}</b></td><td><small>${esc((z.localities || "").split("\n").join(", "))}</small></td>
					<td class="r">${Number(z.max_km) || "-"}</td><td class="r">${this.fmt(z.delivery_charge)}</td><td class="r">${Number(z.free_above) ? this.fmt(z.free_above) : "-"}</td>
					<td class="r">${Number(z.min_order) ? this.fmt(z.min_order) : "-"}</td><td class="r">${z.est_minutes}</td>
					<td class="r"><button class="rp-btn sm" data-ed="${esc(z.name)}">${icon("edit")}</button> <button class="rp-btn sm ghost" data-del="${esc(z.name)}">${icon("trash")}</button></td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No zones: delivery is free and goes anywhere.")}</p>`}`);
		const reload = () => this.master_dzones($b.off());
		const form = (z = {}) => {
			const m = this.modal({ title: z.name ? __("Edit zone") : __("New zone"),
				body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Zone name")}</label><input class="f-n" value="${esc(z.zone_name || "")}"></div>
					<div class="rp-field"><label>${__("Order (first match wins)")}</label><input class="f-pr" type="number" value="${esc(z.priority || 0)}"></div></div>
					<div class="rp-field"><label>${__("Areas, districts, postcodes (one per line)")}</label><textarea class="f-l" rows="3" style="width:100%">${esc(z.localities || "")}</textarea></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Or up to km from the outlet")}</label><input class="f-km" type="number" step="any" value="${esc(z.max_km || "")}"></div>
					<div class="rp-field"><label>${__("Delivery charge")}</label><input class="f-c" type="number" step="any" value="${esc(z.delivery_charge || "")}"></div>
					<div class="rp-field"><label>${__("Free delivery from")}</label><input class="f-f" type="number" step="any" value="${esc(z.free_above || "")}"></div>
					<div class="rp-field"><label>${__("Minimum order")}</label><input class="f-m" type="number" step="any" value="${esc(z.min_order || "")}"></div>
					<div class="rp-field"><label>${__("Promised minutes")}</label><input class="f-e" type="number" value="${esc(z.est_minutes || 45)}"></div></div>
					<label class="rp-check"><input type="checkbox" class="f-on" ${z.name ? (z.enabled ? "checked" : "") : "checked"}> ${__("Enabled")}</label>`,
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				await this.call("delivery.save_zone", { name: z.name || null, zone_name: m.$.find(".f-n").val(), priority: m.$.find(".f-pr").val(), localities: m.$.find(".f-l").val(),
					max_km: m.$.find(".f-km").val() || 0, delivery_charge: m.$.find(".f-c").val() || 0, free_above: m.$.find(".f-f").val() || 0, min_order: m.$.find(".f-m").val() || 0,
					est_minutes: m.$.find(".f-e").val() || 45, enabled: m.$.find(".f-on").is(":checked") ? 1 : 0 });
				m.close(true);
				reload();
			});
		};
		$b.on("click", "[data-new]", () => form());
		$b.on("click", "[data-ed]", (e) => form(d.rows.find((x) => x.name === e.currentTarget.dataset.ed)));
		$b.on("click", "[data-del]", async (e) => {
			if (!(await this.confirm(__("Delete this zone?")))) return;
			await this.call("delivery.delete_zone", { name: e.currentTarget.dataset.del });
			reload();
		});
		$b.on("click", "[data-test]", async () => {
			const a = await this.text_prompt(__("Address to check"), "Olaya, Riyadh");
			if (!a) return;
			const q = await this.call("delivery.check_address", { address: a, order_value: 0 });
			frappe.msgprint(q.zone ? __("Zone {0}: charge {1}, {2} minutes{3}", [esc(q.zone_name), this.fmt(q.charge), q.est_minutes, q.problem ? ` · ${esc(q.problem)}` : ""])
				: q.serviceable ? __("No zones set: delivered free.") : __("Outside every zone."));
		});
	},
};
})();
