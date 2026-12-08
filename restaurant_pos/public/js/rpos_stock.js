// Restaurant POS portal: stock consumption, supplier statements and payments, partial receiving.
// Mixed into the RPOS class (see page/rpos/rpos.js). Server: consumption.py, purchasing.py, reports_ops (supplier_statement).
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
window.RPOSStock = {
	// yes / no as a promise (frappe.confirm is callback based)
	stock_confirm(message) {
		return new Promise((resolve) => frappe.confirm(message, () => resolve(true), () => resolve(false)));
	},

	// ================================================================== purchase deliveries (partial receiving)
	purchase_deliveries_html(d) {
		const rows = d.deliveries || [];
		return `<div style="margin-top:14px"><div class="rp-label">${__("Deliveries")}</div>
			<table class="rp-tbl"><thead><tr><th>${__("Received on")}</th><th>${__("Items")}</th><th class="r">${__("Amount")}</th><th>${__("Supplier invoice")}</th><th>${__("ERPNext")}</th></tr></thead><tbody>
			${rows.map((x) => `<tr><td>${esc(this.d(x.received_on))}</td><td>${esc(x.lines || "")}</td><td class="r">${this.fmt(x.grand_amount)}</td>
				<td>${esc(x.supplier_invoice_no || "-")}</td>
				<td>${x.purchase_receipt ? `${icon("check")} ${esc(x.purchase_receipt)}${x.purchase_invoice ? `<br><small class="rp-muted">${esc(x.purchase_invoice)}</small>` : ""}`
					: `<span class="rp-muted" title="${esc(x.stock_note || "")}">${icon("alert")} ${esc((x.stock_note || __("Not posted")).slice(0, 80))}</span>`}</td></tr>`).join("")}
			</tbody></table></div>`;
	},

	// ================================================================== suppliers: statement and payment
	supplier_statement(supplier) {
		// the statement report, filtered to this supplier, for the last 12 months
		const today = this.today();
		this._rp = this._rp || { key: null, period: "7", from: null, to: null };
		this._rp.fv = this._rp.fv || {};
		this._rp.key = "supplier_statement";
		this._rp.fv.supplier_statement = { supplier };
		this._rp.period = "custom";
		this._rp.from = frappe.datetime.add_days(today, -364);
		this._rp.to = today;
		this.go_reports();
	},
	async supplier_pay_dialog(sup) {
		const info = await this.call("purchasing.supplier_payment_info", { supplier: sup.name });
		const m = this.modal({
			title: __("Pay {0}", [info.supplier_name || info.supplier]),
			wide: true,
			body: `${info.invoices.length
				? `<table class="rp-tbl"><thead><tr><th>${__("Invoice")}</th><th>${__("Supplier no.")}</th><th>${__("Due")}</th><th class="r">${__("Outstanding")}</th></tr></thead><tbody>
					${info.invoices.map((r) => `<tr><td>${esc(r.name)}</td><td>${esc(r.bill_no || "")}</td><td>${esc(this.d(r.due_date))}</td><td class="r">${this.fmt(r.outstanding_amount)}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No open invoices from this supplier. A payment now is recorded as an advance.")}</p>`}
				<div class="rp-grid3" style="margin-top:12px"><div class="rp-field"><label>${__("Amount")}</label><input type="number" class="sp-a" min="0" step="any" value="${esc(info.due || "")}"></div>
				<div class="rp-field"><label>${__("Paid from")}</label><select class="sp-m">${info.modes.map((x) => `<option>${esc(x)}</option>`).join("")}</select></div>
				<div class="rp-field"><label>${__("Reference")}</label><input class="sp-ref" placeholder="${__("Transfer or cheque no.")}"></div></div>
				<p class="rp-muted">${__("Allocated to the oldest open invoices first.")}</p>`,
			footer: `<button class="rp-btn ghost" data-stmt>${icon("receipt")} ${__("Statement")}</button><span class="grow"></span><button class="rp-btn primary big" data-ok>${__("Post payment")}</button>`,
		});
		m.$.on("click", "[data-stmt]", () => (m.close(true), this.supplier_statement(sup.name)));
		m.$.on("click", "[data-ok]", async () => {
			const amount = Number(m.$.find(".sp-a").val()) || 0;
			if (amount <= 0) return this.toast(__("Enter the amount paid"));
			const pe = await this.call("ksa.posting.pay_supplier", { supplier: sup.name, amount, mode_of_payment: m.$.find(".sp-m").val(), reference: m.$.find(".sp-ref").val() || null });
			m.close(true);
			this.toast(__("Payment posted: {0}", [pe]));
		});
	},

	// ================================================================== Masters > Ingredient stock (sales consumption)
	async master_stockuse($b) {
		const s = await this.call("consumption.status", {}, false);
		if (this._mkey !== "stockuse" || !$b.closest("body").length) return;
		const off = !s.enabled
			? `<p class="rp-badge warn">${__("Off: turn on \"Take recipe ingredients out of stock on every sale\" in Settings > Purchasing.")}</p>`
			: !s.warehouse ? `<p class="rp-badge warn">${__("Set a warehouse on the outlet first.")}</p>` : "";
		$b.html(`<div class="rp-scroll rp-pad" style="flex:1">
			<div class="rp-card"><div class="rp-card-b">
				<p class="rp-muted" style="margin-top:0">${__("Every paid bill takes the raw materials of its dishes' recipes out of the outlet's store (one Stock Entry per bill, at cost). Refunds do not bring them back: the food was cooked. A bill whose stock could not be taken out (usually not enough stock recorded) stays paid and is tried again every hour for 7 days.")}</p>
				${off}
				<div class="rp-stats"><div><div class="rp-label">${__("Bills posted today")}</div><b>${esc(String(s.today_bills || 0))}</b></div>
				<div><div class="rp-label">${__("Ingredients used today (cost)")}</div><b>${this.fmt(s.today_value)}</b></div>
				<div><div class="rp-label">${__("Waiting to be taken out")}</div><b>${esc(String(s.failed.length))}</b></div></div>
			</div></div>
			<div class="rp-card" style="margin-top:16px"><div class="rp-card-h"><h3>${__("Bills whose ingredients are not out of stock yet")}</h3><span class="grow"></span>
				${s.failed.length ? `<button class="rp-btn" data-sall>${icon("refresh")} ${__("Retry all")}</button>` : ""}</div>
			<table class="rp-tbl"><thead><tr><th>${__("Bill")}</th><th>${__("Date")}</th><th>${__("Table / type")}</th><th class="r">${__("Amount")}</th><th>${__("Why")}</th><th></th></tr></thead><tbody>
			${s.failed.map((r) => `<tr><td><b>${esc(r.name)}</b></td><td>${esc(this.d(r.posting_date))}</td><td>${esc(r.table_name || "")}</td><td class="r">${this.fmt(r.payable_amount)}</td>
				<td class="rp-muted">${esc(r.reason || "")}</td><td class="r"><button class="rp-btn sm" data-sone="${esc(r.name)}">${__("Retry")}</button></td></tr>`).join("")
				|| `<tr><td colspan="6" class="rp-empty">${__("Nothing waiting: every paid bill's ingredients are out of stock.")}</td></tr>`}</tbody></table></div></div>`);
		const retry = async (bill) => {
			const r = await this.call("consumption.retry", bill ? { bill } : {});
			this.toast(__("Posted {0}, still failing {1}", [r.Posted || 0, r.Failed || 0]));
			this.master_stockuse($b.off());
		};
		$b.on("click", "[data-sall]", () => retry(null));
		$b.on("click", "[data-sone]", (e) => retry(e.currentTarget.dataset.sone));
	},
};
})();
