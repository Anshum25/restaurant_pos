// Restaurant POS portal: procurement controls. Approval rules and month budgets, the check before an order is placed
// (approval, budget, price alerts), quotation requests with comparison and award, repeat-order templates, supplier
// invoices with the 3-way match. Mixed into the RPOS class (page/rpos/rpos.js).
// Server: procurement.py, procurement_core.py, procurement_reports.py. Workflows: docs/MODULE_WORKFLOWS.md (M4).
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const err_text = (e) => {
	try {
		const m = JSON.parse(JSON.parse((e && e._server_messages) || "[]")[0] || "{}").message;
		if (m) return String(m).replace(/<[^>]+>/g, "");
	} catch (x) { /* not a server message */ }
	return (e && e.message) || __("Did not work");
};
const NOT_READY = () => `<p class="rp-muted">${__("Run bench migrate to finish installing the procurement features.")}</p>`;
const INV_CLS = { Matched: "ok", Posted: "ok", Mismatch: "warn", Rejected: "bad" };
const RFQ_CLS = { Open: "warn", Awarded: "ok", Cancelled: "" };

window.RPOSProc = {
	// ================================================================== before an order is placed
	// -> {budget_override} to go on, or null when the user stops (or may not place it)
	async proc_preflight(items, material_request) {
		let c;
		try {
			c = await this.call("procurement.check_order", { items, material_request: material_request || null }, false);
		} catch (e) {
			return {}; // older server: create_purchase still checks
		}
		if (c.problem) {
			frappe.msgprint({ title: __("Approval needed"), message: esc(c.problem), indicator: "orange" });
			return null;
		}
		const lines = [];
		(c.alerts || []).forEach((a) => lines.push(`${icon("alert")} ${__("{0}: {1} is {2}% above the recent average of {3}", [esc(a.item_name), this.fmt(a.rate), a.change, this.fmt(a.average)])}`));
		const over = (c.budget || []).filter((b) => b.over > 0);
		over.forEach((b) => lines.push(`${icon("alert")} ${__("Budget {0}: {1} of {2} used, this order adds {3}: {4} over", [esc(b.category || __("all purchases")), this.fmt(b.spent), this.fmt(b.budget), this.fmt(b.new), this.fmt(b.over)])}`));
		if (over.length && !c.can_override) {
			frappe.msgprint({ title: __("Over budget"), message: `${lines.join("<br>")}<br><br>${__("An Admin can place this order.")}`, indicator: "red" });
			return null;
		}
		if (over.length) {
			const reason = await this.text_prompt(__("This order goes over the month's budget. Why place it anyway?"), lines.map((l) => l.replace(/<[^>]+>/g, "")).join(" · "));
			return reason ? { budget_override: reason } : null;
		}
		if (lines.length && !(await this.confirm(`${lines.join("<br>")}<br><br>${__("Place the order anyway?")}`))) return null;
		return {};
	},

	// ================================================================== approval rules and budgets
	async master_proccontrols($b) {
		const key = this._mkey;
		const d = await this.call("procurement.controls", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		const admin = this.is_admin();
		const doc_label = { "Material Request": __("Material requests"), "Purchase Order": __("Purchase orders") };
		const st = d.settings || {};
		this.m_wrap($b, admin ? `<button class="rp-btn" data-rule-new>${icon("plus")} ${__("Approval rule")}</button><button class="rp-btn primary" data-bud-new>${icon("plus")} ${__("Budget")}</button>` : "",
			`<div class="rp-card"><div class="rp-card-h"><h3>${__("Approval rules")}</h3></div>
			<p class="rp-muted">${__("An Admin approves anything. A Manager approves a material request, or places a purchase order, when every category in it is within the Manager limit below, and never their own request. No rule = only an Admin. An order made from an approved request needs no second approval.")}</p>
			${d.rules.length ? `<table class="rp-tbl"><thead><tr><th>${__("Applies to")}</th><th>${__("Category")}</th><th class="r">${__("Manager may approve up to")}</th><th>${__("Outlet")}</th><th>${__("Enabled")}</th><th></th></tr></thead><tbody>
				${d.rules.map((r) => `<tr><td>${doc_label[r.document] || esc(r.document)}</td><td>${esc(r.category || __("All purchases"))}</td><td class="r"><b>${this.fmt(r.up_to)}</b></td>
					<td>${esc(r.outlet || __("All outlets"))}</td><td>${r.enabled ? icon("check") : "-"}</td>
					<td class="r">${admin ? `<button class="rp-btn sm" data-rule="${esc(r.name)}">${icon("edit")}</button> <button class="rp-btn sm ghost" data-rule-del="${esc(r.name)}">${icon("trash")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No rules: only an Admin approves requests and places orders.")}</p>`}</div>
			<div class="rp-card" style="margin-top:14px"><div class="rp-card-h"><h3>${__("Monthly purchase budgets")}</h3></div>
			<p class="rp-muted">${__("What this outlet may order in a month, for all purchases or one category. A Manager cannot place an order that goes over; an Admin can, with a reason that is logged.")}</p>
			${d.budgets.length ? `<table class="rp-tbl"><thead><tr><th>${__("Month")}</th><th>${__("Category")}</th><th class="r">${__("Budget")}</th><th class="r">${__("Ordered")}</th><th class="r">${__("Left")}</th><th></th></tr></thead><tbody>
				${d.budgets.map((b) => `<tr><td>${esc(String(b.month).slice(0, 7))}</td><td>${esc(b.category || __("All purchases"))}</td><td class="r">${this.fmt(b.amount)}</td><td class="r">${this.fmt(b.spent)}</td>
					<td class="r" style="${b.amount - b.spent < 0 ? "color:var(--rp-red)" : ""}"><b>${this.fmt(b.amount - b.spent)}</b></td>
					<td class="r">${admin ? `<button class="rp-btn sm" data-bud="${esc(b.name)}">${icon("edit")}</button> <button class="rp-btn sm ghost" data-bud-del="${esc(b.name)}">${icon("trash")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No budgets set.")}</p>`}</div>
			<p class="rp-muted" style="margin-top:12px">${__("Supplier invoice matching")}: <b>${st.invoice_match ? __("on") : __("off")}</b> · ${__("Price alert above")} <b>${Number(st.price_alert_percent) || 0}%</b> ${admin ? `· ${__("change in Settings")}` : ""}</p>`);
		const reload = () => this.master_proccontrols($b.off());
		const rule_form = (r = {}) => {
			const m = this.modal({
				title: r.name ? __("Edit approval rule") : __("New approval rule"),
				body: `<div class="rp-field"><label>${__("Applies to")}</label><select class="f-doc">${Object.entries(doc_label).map(([k, v]) => `<option value="${k}" ${r.document === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
					<div class="rp-field"><label>${__("Material category (empty = all purchases)")}</label><input class="f-cat" list="pc-cats" value="${esc(r.category || "")}"><datalist id="pc-cats">${d.categories.map((c) => `<option value="${esc(c)}">`).join("")}</datalist></div>
					<div class="rp-field"><label>${__("A Manager may approve up to")}</label><input class="f-up" type="number" min="0" step="any" value="${esc(r.up_to ?? "")}"></div>
					<label class="rp-check"><input type="checkbox" class="f-here" ${r.outlet ? "checked" : ""}> ${__("Only at this outlet")}</label>
					<label class="rp-check"><input type="checkbox" class="f-en" ${r.enabled === 0 ? "" : "checked"}> ${__("Enabled")}</label>`,
				footer: `<button class="rp-btn primary big" data-ok>${__("Save")}</button>`,
			});
			m.$.on("click", "[data-ok]", async () => {
				await this.call("procurement.save_rule", { name: r.name || null, document: m.$.find(".f-doc").val(), category: m.$.find(".f-cat").val(), up_to: m.$.find(".f-up").val(),
					this_outlet: m.$.find(".f-here").is(":checked") ? 1 : 0, enabled: m.$.find(".f-en").is(":checked") ? 1 : 0 });
				m.close(true);
				reload();
			});
		};
		const budget_form = (b = {}) => {
			const m = this.modal({
				title: b.name ? __("Edit budget") : __("New budget"),
				body: `<div class="rp-field"><label>${__("Month")}</label><input type="month" class="rp-input f-mon" value="${esc(String(b.month || d.month).slice(0, 7))}"></div>
					<div class="rp-field"><label>${__("Material category (empty = all purchases)")}</label><input class="f-cat" list="pc-cats2" value="${esc(b.category || "")}"><datalist id="pc-cats2">${d.categories.map((c) => `<option value="${esc(c)}">`).join("")}</datalist></div>
					<div class="rp-field"><label>${__("Budget (before VAT)")}</label><input class="f-amt" type="number" min="0" step="any" value="${esc(b.amount ?? "")}"></div>`,
				footer: `<button class="rp-btn primary big" data-ok>${__("Save")}</button>`,
			});
			m.$.on("click", "[data-ok]", async () => {
				const mon = m.$.find(".f-mon").val();
				if (!mon) return this.toast(__("Choose the month"));
				await this.call("procurement.save_budget", { name: b.name || null, month: `${mon}-01`, category: m.$.find(".f-cat").val(), amount: m.$.find(".f-amt").val() });
				m.close(true);
				reload();
			});
		};
		$b.on("click", "[data-rule-new]", () => rule_form());
		$b.on("click", "[data-rule]", (e) => rule_form(d.rules.find((r) => r.name === e.currentTarget.dataset.rule)));
		$b.on("click", "[data-bud-new]", () => budget_form());
		$b.on("click", "[data-bud]", (e) => budget_form(d.budgets.find((r) => r.name === e.currentTarget.dataset.bud)));
		$b.on("click", "[data-rule-del]", async (e) => {
			if (!(await this.confirm(__("Delete this rule?")))) return;
			await this.call("procurement.delete_rule", { name: e.currentTarget.dataset.ruleDel });
			reload();
		});
		$b.on("click", "[data-bud-del]", async (e) => {
			if (!(await this.confirm(__("Delete this budget?")))) return;
			await this.call("procurement.delete_budget", { name: e.currentTarget.dataset.budDel });
			reload();
		});
	},

	// ================================================================== quotation requests
	async master_quotes($b) {
		const key = this._mkey;
		const d = await this.call("procurement.list_rfqs", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		this.m_wrap($b, `<button class="rp-btn primary" data-rfq-new>${icon("plus")} ${__("Ask for quotes")}</button>`,
			`<p class="rp-muted">${__("List what you need, enter each supplier's prices as they come in, compare side by side, then order: one purchase order per chosen supplier.")}</p>
			${d.rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Request")}</th><th>${__("Title")}</th><th>${__("Quotes due")}</th><th>${__("Status")}</th><th>${__("Orders")}</th><th></th></tr></thead><tbody>
				${d.rows.map((r) => `<tr><td><b>${esc(r.name)}</b></td><td>${esc(r.title || "")}</td><td>${r.due_date ? esc(this.d(r.due_date)) : "-"}</td>
					<td><span class="rp-badge ${RFQ_CLS[r.status] || ""}">${esc(__(r.status))}</span></td><td class="rp-muted">${esc(r.purchases || "")}</td>
					<td class="r"><button class="rp-btn sm" data-rfq="${esc(r.name)}">${__("Open")}</button></td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No quotation requests yet.")}</p>`}`);
		const reload = () => this.master_quotes($b.off());
		$b.on("click", "[data-rfq-new]", () => this.rfq_new([], null, reload));
		$b.on("click", "[data-rfq]", async (e) => this.rfq_screen(await this.call("procurement.get_rfq", { name: e.currentTarget.dataset.rfq }), reload));
	},
	async rfq_new(rows, material_request, done) {
		const suppliers = await this.call("purchasing.list_suppliers", {}, false);
		const m = this.modal({
			title: __("Ask suppliers for quotes"),
			xwide: true,
			body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Title")}</label><input class="f-title" placeholder="${__("Weekly vegetables")}"></div>
				<div class="rp-field"><label>${__("Quotes due by")}</label>${this.date_in("f-due", frappe.datetime.add_days(this.today(), 2))}</div></div>
				${this.material_picker_html(rows, false)}
				<div class="rp-field" style="margin-top:10px"><label>${__("Suppliers to ask")}</label>
				<div class="f-ask" style="display:flex;flex-wrap:wrap;gap:6px 16px;max-height:140px;overflow:auto">${suppliers.map((s) => `<label class="rp-check"><input type="checkbox" value="${esc(s.name)}"> ${esc(s.supplier_name)}</label>`).join("") || `<span class="rp-muted">${__("No suppliers yet.")}</span>`}</div>
				<small class="rp-muted">${__("Nothing is sent from here: print the request or send it yourself. You can also add a supplier later by entering its quote.")}</small></div>
				<div class="rp-field" style="margin-top:10px"><label>${__("Notes")}</label><textarea class="f-notes" rows="2"></textarea></div>`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Create request")}</button>`,
		});
		this.bind_material_picker(m, rows, false);
		m.$.on("click", "[data-ok]", async () => {
			const items = rows.filter((r) => Number(r.qty) > 0).map((r) => ({ item: r.item, qty: r.qty }));
			if (!items.length) return this.toast(__("Add at least one item"));
			const doc = await this.call("procurement.create_rfq", { items, title: m.$.find(".f-title").val(), due_date: m.$.find(".f-due").val() || null, notes: m.$.find(".f-notes").val(), material_request: material_request || null,
				suppliers: m.$.find(".f-ask input:checked").map((i, el) => el.value).get() });
			m.close(true);
			this.erp_warn(doc.erp_note);
			done && done();
			this.rfq_screen(doc, done);
		});
	},
	rfq_screen(d, done) {
		const open = d.status === "Open";
		const sups = Object.keys(d.compare.suppliers || {}).sort();
		const sname = (s) => d.supplier_names[s] || s;
		const quote = (s, item) => (d.quotes || []).find((q) => q.supplier === s && q.item === item);
		const m = this.modal({
			title: `${d.name} · ${esc(d.title || "")} · ${__(d.status)}`,
			xwide: true,
			body: `${d.notes ? `<p>${esc(d.notes)}</p>` : ""}
				<div class="rp-scroll-x"><table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th class="r">${__("Qty")}</th>
				${sups.map((s) => `<th class="r">${esc(sname(s))}</th>`).join("")}${open && sups.length ? `<th>${__("Order from")}</th>` : ""}</tr></thead><tbody>
				${d.items.map((i) => {
					const c = d.compare.items[i.item] || {};
					return `<tr><td><b>${esc(i.item_name)}</b> <small class="rp-muted">${esc(i.uom || "")}</small></td><td class="r">${this.num(i.qty, 2)}</td>
					${sups.map((s) => {
						const q = quote(s, i.item);
						const valid = (c.offers || []).some((o) => o[0] === s);
						return `<td class="r" style="${c.best === s ? "font-weight:700;color:var(--rp-green)" : ""}">${q ? (valid ? `${this.fmt(q.rate)}${q.delivery_days ? `<br><small class="rp-muted">${__("{0} days", [q.delivery_days])}</small>` : ""}` : `<span class="rp-muted" title="${esc(__("Cannot supply or expired"))}">—</span>`) : ""}${q && q.awarded ? ` ${icon("check")}` : ""}</td>`;
					}).join("")}
					${open && sups.length ? `<td><select class="rp-input aw" data-aw="${esc(i.item)}" style="min-width:140px"><option value="">${__("Skip")}</option>${(c.offers || []).map((o) => `<option value="${esc(o[0])}" ${o[0] === c.best ? "selected" : ""}>${esc(sname(o[0]))} · ${this.fmt(o[1])}</option>`).join("")}</select></td>` : ""}</tr>`;
				}).join("")}
				${sups.length ? `<tr><td colspan="2"><b>${__("Total for what each quotes")}</b></td>${sups.map((s) => `<td class="r"><b>${this.fmt(d.compare.suppliers[s].total)}</b>${d.compare.suppliers[s].full ? "" : `<br><small class="rp-muted">${__("{0} of {1} items", [d.compare.suppliers[s].covered, d.items.length])}</small>`}</td>`).join("")}${open ? "<td></td>" : ""}</tr>` : ""}
				</tbody></table></div>
				${sups.length ? `<p style="margin-top:10px">${__("Cheapest item by item")}: <b>${this.fmt(d.compare.split_total)}</b>${d.compare.best_full ? ` · ${__("Cheapest single supplier for everything")}: <b>${esc(sname(d.compare.best_full[0]))} ${this.fmt(d.compare.best_full[1])}</b>` : ""}</p>` : `<p class="rp-muted">${__("No quotes entered yet.")}</p>`}
				${d.purchases ? `<p>${__("Purchase orders")}: <b>${esc(d.purchases)}</b></p>` : ""}
				${d.erp_rfqs ? `<p class="rp-muted">${__("In ERPNext")}: ${esc([d.erp_rfqs, ...new Set((d.quotes || []).map((q) => q.supplier_quotation).filter(Boolean))].join(", "))}</p>` : ""}`,
			footer: `${open ? `<button class="rp-btn danger" data-rc>${__("Cancel request")}</button><span class="grow"></span><button class="rp-btn" data-print>${icon("printer")} ${__("Print for suppliers")}</button>
				<button class="rp-btn" data-q>${icon("plus")} ${__("Enter a quote")}</button>${sups.length ? `<button class="rp-btn primary big" data-award>${icon("truck")} ${__("Order")}</button>` : ""}` : ""}`,
		});
		const redraw = (doc) => (m.close(true), this.rfq_screen(doc, done));
		m.$.on("click", "[data-print]", () => {
			this.print_html(`<h1>${__("REQUEST FOR QUOTATION")}</h1><div class="c">${esc(this.boot.outlet.outlet_name)}</div><hr>
				<table><tr><td>${esc(d.name)}</td><td class="r">${d.due_date ? `${__("Due")} ${esc(this.d(d.due_date))}` : ""}</td></tr></table><hr>
				<table>${d.items.map((i) => `<tr><td>${esc(i.item_name)}</td><td class="r">${this.num(i.qty, 2)} ${esc(i.uom || "")}</td><td class="r">________</td></tr>`).join("")}</table>`);
		});
		m.$.on("click", "[data-q]", () => this.rfq_quote_form(d, redraw));
		m.$.on("click", "[data-rc]", async () => {
			if (!(await this.confirm(__("Cancel request {0}?", [d.name])))) return;
			const res = await this.call("procurement.cancel_rfq", { name: d.name });
			m.close(true);
			this.erp_warn(res && res.erp_note);
			done && done();
		});
		m.$.on("click", "[data-award]", async () => {
			const awards = {};
			m.$.find("[data-aw]").each((i, el) => (awards[el.dataset.aw] = el.value || ""));
			const items = d.items.filter((i) => awards[i.item]).map((i) => ({ item: i.item, qty: i.qty, rate: (quote(awards[i.item], i.item) || {}).rate }));
			if (!items.length) return this.toast(__("Choose at least one supplier"));
			const n = new Set(Object.values(awards).filter(Boolean)).size;
			if (!(await this.confirm(__("Place {0} purchase order(s)?", [n])))) return;
			const go = await this.proc_preflight(items, d.material_request);
			if (!go) return;
			try {
				const res = await this.call("procurement.award_rfq", { name: d.name, awards, budget_override: go.budget_override || null });
				this.toast(__("Placed: {0}", [res.purchases.join(", ")]));
				redraw(res.rfq);
				this.erp_warn(res.erp_note);
				done && done();
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},
	async rfq_quote_form(d, redraw) {
		const suppliers = await this.call("purchasing.list_suppliers", {}, false);
		const m = this.modal({
			title: __("Quote for {0}", [d.name]),
			xwide: true,
			body: `<div class="rp-field" style="max-width:360px"><label>${__("Supplier")}</label><select class="f-sup"><option value="">${__("Choose supplier")}</option>${suppliers.map((s) => `<option value="${esc(s.name)}">${esc(s.supplier_name)}</option>`).join("")}</select></div>
				<table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th class="r">${__("Qty")}</th><th class="r">${__("Rate")}</th><th>${__("Can supply")}</th><th class="r">${__("Delivery (days)")}</th><th>${__("Valid until")}</th><th>${__("Note")}</th></tr></thead><tbody>
				${d.items.map((i) => `<tr data-qi="${esc(i.item)}"><td><b>${esc(i.item_name)}</b> <small class="rp-muted">${esc(i.uom || "")}</small></td><td class="r">${this.num(i.qty, 2)}</td>
					<td class="r"><input type="number" min="0" step="any" class="q-rate" style="max-width:110px"></td><td><input type="checkbox" class="q-av" checked></td>
					<td class="r"><input type="number" min="0" step="1" class="q-days" style="max-width:80px"></td><td>${this.date_in("q-valid", "")}</td><td><input class="rp-input q-note"></td></tr>`).join("")}</tbody></table>`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Save quote")}</button>`,
		});
		const fill = (s) => m.$.find("[data-qi]").each((i, el) => {
			const q = (d.quotes || []).find((x) => x.supplier === s && x.item === el.dataset.qi) || {};
			const $r = $(el);
			$r.find(".q-rate").val(q.rate || "");
			$r.find(".q-av").prop("checked", q.available !== 0);
			$r.find(".q-days").val(q.delivery_days || "");
			$r.find(".q-valid").val(q.valid_until || "");
			$r.find(".q-note").val(q.note || "");
		});
		m.$.on("change", ".f-sup", (e) => fill(e.target.value));
		m.$.on("click", "[data-ok]", async () => {
			const supplier = m.$.find(".f-sup").val();
			if (!supplier) return this.toast(__("Choose a supplier"));
			const lines = [];
			m.$.find("[data-qi]").each((i, el) => {
				const $r = $(el);
				lines.push({ item: el.dataset.qi, rate: $r.find(".q-rate").val(), available: $r.find(".q-av").is(":checked") ? 1 : 0, delivery_days: $r.find(".q-days").val(), valid_until: $r.find(".q-valid").val(), note: $r.find(".q-note").val() });
			});
			const doc = await this.call("procurement.save_quote", { name: d.name, supplier, lines });
			m.close(true);
			redraw(doc);
			this.erp_warn(doc.erp_note);
		});
	},

	// ================================================================== repeat-order templates
	async master_templates($b) {
		const key = this._mkey;
		const d = await this.call("procurement.list_templates", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		this.m_wrap($b, `<button class="rp-btn primary" data-tpl-new>${icon("plus")} ${__("New template")}</button>`,
			`<p class="rp-muted">${__("The orders you place again and again (the weekly vegetables, the dairy run). Order again opens a new purchase order with the items, quantities and today's last rates; change anything before placing it.")}</p>
			${d.rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Template")}</th><th>${__("Supplier")}</th><th class="r">${__("Items")}</th><th>${__("Last used")}</th><th></th></tr></thead><tbody>
				${d.rows.map((r) => `<tr><td><b>${esc(r.template_name)}</b>${r.notes ? `<br><small class="rp-muted">${esc(r.notes)}</small>` : ""}</td><td>${esc(r.supplier || "")}</td><td class="r">${r.items}</td>
					<td>${r.last_used ? esc(this.d(r.last_used)) : "-"}</td>
					<td class="r" style="white-space:nowrap"><button class="rp-btn sm primary" data-tpl-use="${esc(r.name)}">${icon("truck")} ${__("Order again")}</button>
					<button class="rp-btn sm" data-tpl-edit="${esc(r.name)}">${icon("edit")}</button> <button class="rp-btn sm ghost" data-tpl-del="${esc(r.name)}">${icon("trash")}</button></td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No templates yet. Make one here, or with Save as template on a purchase order.")}</p>`}`);
		const reload = () => this.master_templates($b.off());
		const form = async (t) => {
			const suppliers = await this.call("purchasing.list_suppliers", {}, false);
			const rows = t ? (await this.call("procurement.use_template", { name: t.name }, false)).rows : [];
			const m = this.modal({
				title: t ? __("Edit template") : __("New template"),
				xwide: true,
				body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Name")}</label><input class="f-name" value="${esc((t && t.template_name) || "")}"></div>
					<div class="rp-field"><label>${__("Supplier")}</label><select class="f-sup"><option value="">-</option>${suppliers.map((s) => `<option value="${esc(s.name)}" ${t && t.supplier === s.name ? "selected" : ""}>${esc(s.supplier_name)}</option>`).join("")}</select></div></div>
					${this.material_picker_html(rows, true)}
					<div class="rp-field" style="margin-top:10px"><label>${__("Notes")}</label><input class="f-notes" value="${esc((t && t.notes) || "")}"></div>`,
				footer: `<button class="rp-btn primary big" data-ok>${__("Save template")}</button>`,
			});
			this.bind_material_picker(m, rows, true);
			m.$.on("click", "[data-ok]", async () => {
				const items = rows.filter((r) => Number(r.qty) > 0).map((r) => ({ item: r.item, qty: r.qty, rate: r.rate }));
				await this.call("procurement.save_template", { name: t ? t.name : null, template_name: m.$.find(".f-name").val(), supplier: m.$.find(".f-sup").val() || null, notes: m.$.find(".f-notes").val(), items });
				m.close(true);
				reload();
			});
		};
		$b.on("click", "[data-tpl-new]", () => form(null));
		$b.on("click", "[data-tpl-edit]", (e) => form(d.rows.find((r) => r.name === e.currentTarget.dataset.tplEdit)));
		$b.on("click", "[data-tpl-use]", async (e) => {
			const res = await this.call("procurement.use_template", { name: e.currentTarget.dataset.tplUse });
			this.purchase_form(res.rows);
		});
		$b.on("click", "[data-tpl-del]", async (e) => {
			if (!(await this.confirm(__("Delete this template?")))) return;
			await this.call("procurement.delete_template", { name: e.currentTarget.dataset.tplDel });
			reload();
		});
	},
	async template_from_purchase(d) {
		const name = await this.text_prompt(__("Name the template"), d.supplier_name || d.supplier);
		if (!name) return;
		await this.call("procurement.save_template", { template_name: name, from_purchase: d.name, items: "[]" });
		this.toast(__("Template saved: Inventory > Order templates"));
	},

	// ================================================================== supplier invoices (3-way match)
	async master_supinvoices($b) {
		const key = this._mkey;
		const d = await this.call("procurement.awaiting_invoices", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		const admin = this.is_admin();
		this.m_wrap($b, "",
			`${d.match_on ? `<p class="rp-muted">${__("Enter the supplier's invoice for each delivery. It is checked against the order price and the quantity received: when it matches, the Purchase Invoice is posted at once; when it does not, an Admin approves or rejects it. The same invoice number of a supplier is never accepted twice.")}</p>`
				: `<p class="rp-badge warn">${__("Invoice matching is off: when goods arrive with the supplier's invoice number and date, the Purchase Invoice is posted at once (if the outlet posts them). Deliveries without them wait here. Turn matching on in Settings.")}</p>`}
			<div class="rp-card"><div class="rp-card-h"><h3>${__("Deliveries waiting for an invoice")} (${d.rows.length})</h3></div>
			${d.rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Received")}</th><th>${__("Supplier")}</th><th>${__("Order")}</th><th>${__("Lines")}</th><th class="r">${__("Total")}</th><th></th></tr></thead><tbody>
				${d.rows.map((r) => `<tr><td>${esc(String(r.received_on || "").slice(0, 16))}</td><td>${esc(r.supplier_name || r.supplier)}</td><td>${esc(r.purchase)}<br><small class="rp-muted">${esc(r.purchase_receipt)}</small></td>
					<td><small>${esc(r.lines || "")}</small></td><td class="r">${this.fmt(r.grand_amount)}</td>
					<td class="r"><button class="rp-btn sm primary" data-inv="${esc(r.purchase_receipt)}">${icon("receipt")} ${__("Enter invoice")}</button></td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("Nothing waiting.")}</p>`}</div>
			<div class="rp-card" style="margin-top:14px"><div class="rp-card-h"><h3>${__("Supplier invoices")}</h3></div>
			${d.invoices.length ? `<table class="rp-tbl"><thead><tr><th>${__("Entry")}</th><th>${__("Supplier")}</th><th>${__("Invoice no")}</th><th>${__("Date")}</th><th class="r">${__("Total")}</th><th class="r">${__("Over-billed")}</th><th>${__("Status")}</th><th></th></tr></thead><tbody>
				${d.invoices.map((r) => `<tr><td><b>${esc(r.name)}</b><br><small class="rp-muted">${esc(r.purchase)}</small></td><td>${esc(r.supplier)}</td><td>${esc(r.invoice_no)}</td><td>${r.invoice_date ? esc(this.d(r.invoice_date)) : ""}</td>
					<td class="r">${this.fmt(r.grand_amount)}</td><td class="r">${Number(r.difference) ? `<b style="color:var(--rp-red)">${this.fmt(r.difference)}</b>` : "-"}</td>
					<td><span class="rp-badge ${INV_CLS[r.status] || ""}">${esc(__(r.status))}</span>${r.purchase_invoice ? `<br><small class="rp-muted">${esc(r.purchase_invoice)}</small>` : ""}${r.problems ? `<br><small>${esc(r.problems)}</small>` : ""}</td>
					<td class="r">${admin && r.status === "Mismatch" ? `<button class="rp-btn sm green" data-iapp="${esc(r.name)}">${icon("check")} ${__("Approve")}</button> <button class="rp-btn sm danger" data-irej="${esc(r.name)}">${icon("x")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No supplier invoices entered yet.")}</p>`}</div>`);
		const reload = () => this.master_supinvoices($b.off());
		$b.on("click", "[data-inv]", async (e) => this.supplier_invoice_form(e.currentTarget.dataset.inv, reload));
		const decide = async (name, action) => {
			const note = await this.text_prompt(action === "approve" ? __("Why post it as the supplier billed it?") : __("Why reject it?"), "");
			if (!note) return;
			await this.call("procurement.decide_invoice", { name, action, note });
			this.toast(action === "approve" ? __("Purchase Invoice posted") : __("Rejected"));
			reload();
		};
		$b.on("click", "[data-iapp]", (e) => decide(e.currentTarget.dataset.iapp, "approve"));
		$b.on("click", "[data-irej]", (e) => decide(e.currentTarget.dataset.irej, "reject"));
	},
	async supplier_invoice_form(purchase_receipt, done) {
		const f = await this.call("procurement.invoice_form", { purchase_receipt });
		const m = this.modal({
			title: __("Supplier invoice · {0}", [f.supplier_name || f.supplier]),
			xwide: true,
			body: `<div class="rp-grid3"><div class="rp-field"><label>${__("Invoice no")}</label><input class="f-no" value="${esc(f.invoice_no || "")}"></div>
				<div class="rp-field"><label>${__("Date on the supplier's invoice")}</label>${this.date_in("f-date", f.invoice_date || "")}</div>
				<div class="rp-field"><label>${__("Order / delivery")}</label>${esc(f.purchase)}<br><small class="rp-muted">${esc(purchase_receipt)}</small></div></div>
				<table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th class="r">${__("Received")}</th><th class="r">${__("Order rate")}</th><th class="r">${__("Invoiced qty")}</th><th class="r">${__("Invoiced rate")}</th><th class="r">${__("Amount")}</th></tr></thead><tbody>
				${f.lines.map((l, i) => `<tr data-il="${i}"><td><b>${esc(l.item_name)}</b></td><td class="r">${this.num(l.received_qty, 2)}</td><td class="r">${this.fmt(l.ordered_rate)}</td>
					<td class="r"><input type="number" min="0" step="any" class="i-q" value="${esc(l.received_qty)}" style="max-width:100px"></td>
					<td class="r"><input type="number" min="0" step="any" class="i-r" value="${esc(l.ordered_rate)}" style="max-width:110px"></td><td class="r i-a"></td></tr>`).join("")}</tbody></table>
				<div class="rp-grid3" style="margin-top:12px"><div class="rp-field"><label>${__("Net on the invoice")}</label><input class="f-net" type="number" step="any"></div>
				<div class="rp-field"><label>${__("VAT on the invoice")}</label><input class="f-tax" type="number" step="any"></div>
				<div class="rp-field"><label>${__("Total on the invoice")}</label><input class="f-gt" type="number" step="any"></div></div>
				<label class="rp-check"><input type="checkbox" class="f-nd"> ${__("I checked: this is not a duplicate of an invoice with the same amount")}</label>`,
			footer: `<button class="rp-btn primary big" data-ok>${icon("check")} ${__("Match and post")}</button>`,
		});
		const sum = () => {
			let net = 0;
			m.$.find("[data-il]").each((i, el) => {
				const a = (Number($(el).find(".i-q").val()) || 0) * (Number($(el).find(".i-r").val()) || 0);
				net += a;
				$(el).find(".i-a").text(this.fmt(a));
			});
			const tax = Math.round(net * (Number(f.tax_rate) || 0)) / 100;
			m.$.find(".f-net").attr("placeholder", net.toFixed(2));
			m.$.find(".f-tax").attr("placeholder", tax.toFixed(2));
			m.$.find(".f-gt").attr("placeholder", (net + tax).toFixed(2));
		};
		sum();
		m.$.on("input", ".i-q, .i-r", sum);
		m.$.on("click", "[data-ok]", async () => {
			const lines = f.lines.map((l, i) => {
				const $r = m.$.find(`[data-il="${i}"]`);
				return { item: l.item, invoiced_qty: $r.find(".i-q").val(), invoiced_rate: $r.find(".i-r").val() };
			});
			const val = (c) => (m.$.find(c).val() === "" ? null : m.$.find(c).val());
			if (!(m.$.find(".f-no").val() || "").trim()) return this.toast(__("Enter the supplier's invoice number"));
			if (!val(".f-date")) return this.toast(__("Enter the date on the supplier's invoice"));
			try {
				const res = await this.call("procurement.enter_invoice", { purchase_receipt, invoice_no: m.$.find(".f-no").val(), invoice_date: m.$.find(".f-date").val() || null, lines,
					net_amount: val(".f-net"), tax_amount: val(".f-tax") || m.$.find(".f-tax").attr("placeholder"), grand_amount: val(".f-gt"), not_duplicate: m.$.find(".f-nd").is(":checked") ? 1 : 0 });
				m.close(true);
				if (res.status === "Posted") this.toast(__("Matched: Purchase Invoice {0} posted", [res.purchase_invoice]));
				else frappe.msgprint({ title: __("Does not match"), message: `${esc(res.problems || "").replace(/\n/g, "<br>")}<br><br>${__("An Admin must approve or reject it (Inventory > Supplier invoices).")}`, indicator: "orange" });
				done && done();
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},
};
})();
