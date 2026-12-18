// Restaurant POS portal: what stands behind the Deliveries screen (rpos_daily.js): delivery zones, the rider's link and the
// proof of delivery. Mixed into the RPOS class (page/rpos/rpos.js). Server: delivery.py, delivery_core.py.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const NOT_READY = () => `<p class="rp-muted">${__("Run bench migrate to finish installing delivery management.")}</p>`;
window.RP_MASTERS = window.RP_MASTERS || [];
window.RP_MASTERS.push({
	group: __("Delivery"),
	before: __("Customers"),
	items: [["dzones", "map", __("Delivery zones"), __("Areas, charges, minimum order, promise")]],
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
	// the rider's own page for one order: shown from the Deliveries screen, to send by WhatsApp or copy
	async dlv_share(order) {
		const r = await this.call("delivery.assign_link", { order }, false);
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

	// Settings ask for a code or a photo at the door: Deliveries > Delivered opens this instead of the name prompt
	dlv_proof(job) {
		const o = this.dlv.rows.find((x) => x.job === job) || {};
		const cash = !o.external_paid && o.status !== "Paid" ? Number(o.to_collect) || 0 : 0;
		const m = this.modal({ title: __("Delivered: {0}", [o.name || ""]),
			body: `<p class="rp-muted">${this.dlv.proof === "Customer code" ? __("Ask the guest for their 4-digit code.") : __("Enter the guest's code, or take a photo at the door.")}</p>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Customer code")}</label><input class="f-code" inputmode="numeric" maxlength="4"></div>
				<div class="rp-field"><label>${__("Received by")}</label><input class="f-rcv"></div></div>
				<div class="rp-field"><label>${__("Photo at the door")}</label><input type="file" class="f-photo" accept="image/*" capture="environment"></div>
				${cash ? `<div class="rp-field"><label>${__("Cash collected")}</label><input class="f-cash" type="number" step="0.01" value="${esc(cash)}"></div>` : ""}
				${this.can("manage") ? `<p class="rp-muted">${__("As a manager you may confirm without proof; it is recorded as manager confirmed.")}</p>` : ""}`,
			footer: `<button class="rp-btn green" data-go>${icon("check")} ${__("Delivered")}</button>` });
		m.$.on("click", "[data-go]", (e) => this.once(e, async () => {
			const file = m.$.find(".f-photo")[0].files[0];
			const photo = file ? await new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(file); }) : null;
			await this.call("operations.move_delivery", { job, status: "Delivered", note: m.$.find(".f-rcv").val(), code: m.$.find(".f-code").val() || null, photo,
				cash_collected: cash ? m.$.find(".f-cash").val() : null });
			m.close(true);
			this.load_deliveries();
		}));
	},

	// ================================================================== masters: zones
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
