// Restaurant POS portal: inventory control. Stock counts with variance approval, lots and expiry, staff meals and
// complimentary food, and the quality check on the receive screen. Mixed into the RPOS class (page/rpos/rpos.js).
// Server: inventory.py, inventory_core.py, inventory_reports.py.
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
const NOT_READY = () => `<p class="rp-muted">${__("Run bench migrate to finish installing the inventory features.")}</p>`;
const ST_CLS = { Draft: "", "Pending Approval": "warn", Approved: "ok", Rejected: "bad", Cancelled: "" };

window.RPOSInv = {
	// ================================================================== stock count
	// every material or one category, blind if wanted, with its own approval limit: opened from the Stock count screen
	a_full_counts() {
		const $h = this.daily_shell("stockcount", __("Full stock counts"), `<button class="rp-btn" data-a="nav" data-s="stockcount">${icon("back")} ${__("Daily count")}</button>`).parent();
		const $b = $(`<div style="display:flex;flex-direction:column;flex:1;min-height:0"></div>`);
		$h.empty().append($b);
		this.draw_full_counts($b);
	},
	async draw_full_counts($b) {
		const d = await this.call("inventory.list_counts", {}, false);
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		const open = d.rows.find((r) => r.status === "Draft" || r.status === "Pending Approval");
		this.m_wrap($b, `${this.is_manager() && !open ? `<select class="rp-input sc-cat" style="max-width:220px"><option value="">${__("All raw materials")}</option>${d.categories.map((c) => `<option>${esc(c)}</option>`).join("")}</select>
				<label class="rp-check"><input type="checkbox" class="sc-blind" ${d.blind_default ? "checked" : ""}> ${__("Blind count")}</label>
				<button class="rp-btn primary" data-sc-new>${icon("plus")} ${__("Start a count")}</button>` : ""}
				${open ? `<button class="rp-btn primary" data-sc="${esc(open.name)}">${icon("clipboard")} ${__("Open count {0}", [esc(open.name)])}</button>` : ""}`,
			`<p class="rp-muted" style="margin:0;padding:12px 14px">${__("Count what is on the shelf, submit, then a manager approves: the store is set to the counted quantities at the moment of the count. A Manager approves variances up to {0} (not their own count); above that an Admin approves.", [this.fmt(d.limit)])}</p>
			${d.rows.length ? `<div class="rp-scroll-x"><table class="rp-tbl"><thead><tr><th>${__("Count")}</th><th>${__("Started")}</th><th>${__("Category")}</th><th>${__("Status")}</th>
				<th class="r">${__("Net variance")}</th><th class="r">${__("Shortage + excess")}</th><th></th></tr></thead><tbody>
				${d.rows.map((r) => `<tr><td><b>${esc(r.name)}</b>${r.blind ? ` <span class="rp-badge">${__("Blind")}</span>` : ""}</td><td>${esc(String(r.creation).slice(0, 16))}</td>
					<td>${esc(r.category || __("All"))}</td><td><span class="rp-badge ${ST_CLS[r.status] || ""}">${esc(__(r.status))}</span></td>
					<td class="r">${r.status === "Draft" ? "" : this.fmt(r.net_value)}</td><td class="r">${r.status === "Draft" ? "" : this.fmt(r.abs_value)}</td>
					<td class="r"><button class="rp-btn sm" data-sc="${esc(r.name)}">${__("Open")}</button></td></tr>`).join("")}</tbody></table></div>`
				: `<p class="rp-muted">${__("No counts yet.")}</p>`}`);
		$b.on("click", "[data-sc-new]", async () => {
			try {
				const c = await this.call("inventory.start_count", { category: $b.find(".sc-cat").val() || null, blind: $b.find(".sc-blind").is(":checked") ? 1 : 0 });
				this.count_screen(c, () => this.draw_full_counts($b.off()));
			} catch (e) {
				this.toast(err_text(e));
			}
		});
		$b.on("click", "[data-sc]", async (e) => {
			const c = await this.call("inventory.get_count", { name: e.currentTarget.dataset.sc });
			this.count_screen(c, () => this.draw_full_counts($b.off()));
		});
	},
	count_screen(c, done) {
		const draft = c.status === "Draft";
		const pending = c.status === "Pending Approval";
		const show_sys = !c.hidden;
		const row = (r) => {
			const v = Number(r.variance_qty) || 0;
			return `<tr data-row="${esc(r.item)}" data-name="${esc((r.item_name || "").toLowerCase())}"><td><b>${esc(r.item_name)}</b> <small class="rp-muted">${esc(r.uom || "")}</small></td>
				${show_sys ? `<td class="r">${this.num(r.system_qty, 2)}</td>` : ""}
				<td class="r">${draft ? `<input type="number" min="0" step="any" class="sc-q" value="${r.counted ? esc(r.counted_qty) : ""}" style="max-width:110px" inputmode="decimal">` : r.counted ? this.num(r.counted_qty, 2) : `<span class="rp-muted">—</span>`}</td>
				${show_sys && !draft ? `<td class="r" style="color:${v < 0 ? "var(--rp-red)" : v > 0 ? "var(--rp-green)" : ""}">${r.counted ? this.num(v, 2) : ""}</td><td class="r">${r.counted ? this.fmt(r.variance_value) : ""}</td>` : ""}
				<td>${draft ? `<input class="rp-input sc-r" value="${esc(r.reason || "")}" placeholder="${__("Reason (optional)")}" style="max-width:180px">` : esc(r.reason || "")}</td></tr>`;
		};
		const m = this.modal({
			title: `${__("Stock count")} ${c.name} · ${__(c.status)}`,
			xwide: true,
			body: `${pending || c.status === "Approved" || c.status === "Rejected" ? `<div class="rp-sum" style="max-width:420px;margin-bottom:10px">
					<div><span>${__("Shortage")}</span><span>${this.fmt(c.shortage_value)}</span></div><div><span>${__("Excess")}</span><span>${this.fmt(c.excess_value)}</span></div>
					<div class="gt"><span>${__("Net variance")}</span><span>${this.fmt(c.net_value)}</span></div></div>` : ""}
				${c.hidden ? `<p class="rp-muted">${icon("alert")} ${__("Blind count: count what you see, the system quantity is hidden until the count is submitted.")}</p>` : ""}
				${draft ? `<p class="rp-muted">${__("Leave an item empty if it was not counted: it keeps the system quantity. Save as you go; Submit when the counting is finished.")}</p>` : ""}
				${c.posting_note ? `<p>${icon("check")} ${esc(c.posting_note)}</p>` : ""}
				${c.decision_note ? `<p><b>${__("Approval note")}:</b> ${esc(c.decision_note)}</p>` : ""}
				<div class="rp-searchbox" style="margin-bottom:8px">${icon("search")}<input class="sc-s" placeholder="${__("Find a material")}"></div>
				<div style="max-height:55vh;overflow:auto"><table class="rp-tbl"><thead><tr><th>${__("Material")}</th>${show_sys ? `<th class="r">${__("System")}</th>` : ""}<th class="r">${__("Counted")}</th>
					${show_sys && !draft ? `<th class="r">${__("Variance")}</th><th class="r">${__("Value")}</th>` : ""}<th>${__("Reason")}</th></tr></thead>
				<tbody>${c.items.map(row).join("")}</tbody></table></div>
				${pending && c.can_decide ? `<div class="rp-label" style="margin-top:10px">${__("Approval note")}</div><input class="rp-input sc-note" style="width:100%">` : ""}`,
			footer: draft ? `${this.is_manager() ? `<button class="rp-btn danger" data-cancel>${__("Cancel count")}</button>` : ""}<span class="grow"></span>
					<button class="rp-btn" data-save>${__("Save")}</button><button class="rp-btn primary" data-submit>${icon("check")} ${__("Submit for approval")}</button>`
				: pending ? (c.can_decide ? `${this.is_manager() ? `<button class="rp-btn danger" data-cancel>${__("Cancel count")}</button>` : ""}<span class="grow"></span>
					<button class="rp-btn" data-reject>${__("Reject")}</button><button class="rp-btn green" data-approve>${icon("check")} ${__("Approve and adjust stock")}</button>`
					: `<span class="rp-muted">${__("Waiting for a manager or admin to approve.")}</span>`) : "",
			on_close: () => done && done(),
		});
		m.$.on("input", ".sc-s", (e) => {
			const q = e.target.value.toLowerCase();
			m.$.find("[data-row]").each((i, el) => (el.style.display = !q || el.dataset.name.includes(q) ? "" : "none"));
		});
		const lines = () => m.$.find("[data-row]").toArray().map((el) => ({ item: el.dataset.row, counted_qty: $(el).find(".sc-q").val(), reason: $(el).find(".sc-r").val() }));
		const act = async (method, args, msg) => {
			try {
				const res = await this.call(method, args);
				m.close(true);
				if (msg) this.toast(msg);
				if (res && res.status !== "Cancelled") this.count_screen(res, done);
				else done && done();
			} catch (e) {
				this.toast(err_text(e));
			}
		};
		m.$.on("click", "[data-save]", () => act("inventory.save_counts", { name: c.name, lines: lines() }, __("Saved")));
		m.$.on("click", "[data-submit]", async () => {
			const left = lines().filter((l) => l.counted_qty === "").length;
			if (left && !window.confirm(__("{0} item(s) not counted keep their system quantity. Submit?", [left]))) return;
			act("inventory.submit_count", { name: c.name, lines: lines() }, __("Submitted for approval"));
		});
		m.$.on("click", "[data-approve]", () => act("inventory.decide_count", { name: c.name, action: "approve", note: m.$.find(".sc-note").val() }, __("Approved")));
		m.$.on("click", "[data-reject]", () => {
			const note = (m.$.find(".sc-note").val() || "").trim();
			if (!note) return this.toast(__("Write why it is rejected"));
			act("inventory.decide_count", { name: c.name, action: "reject", note }, __("Rejected"));
		});
		m.$.on("click", "[data-cancel]", () => {
			if (window.confirm(__("Cancel this count? Nothing in the store changes."))) act("inventory.cancel_count", { name: c.name });
		});
	},

	// ================================================================== lots and expiry
	async master_lots($b) {
		const key = this._mkey;
		const d = await this.call("inventory.lots", { include_ok: this._lots_all ? 1 : 0 }, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		const cls = { Expired: "bad", Expiring: "warn", OK: "ok" };
		this.m_wrap($b, `<label class="rp-check"><input type="checkbox" class="lt-all" ${this._lots_all ? "checked" : ""}> ${__("Show every lot, not only expired and expiring")}</label>
			<span class="grow"></span>${this.is_manager() ? `<button class="rp-btn" data-lt-new>${icon("plus")} ${__("Add a lot")}</button>` : ""}`,
			`<p class="rp-muted">${__("Lots come from deliveries (lot number or expiry entered on receiving, or the material's shelf life) and from prepared batches. What is left of each lot is estimated from the stock on hand, oldest used first. Expiring = within {0} days.", [d.warn_days])}</p>
			${d.rows.length ? `<div class="rp-scroll-x"><table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th>${__("Lot")}</th><th>${__("Received")}</th><th>${__("Expiry")}</th><th>${__("State")}</th>
				<th class="r">${__("Left")}</th><th></th></tr></thead><tbody>
				${d.rows.map((r) => `<tr><td><b>${esc(r.item_name)}</b></td><td>${esc(r.lot_no || "")} <small class="rp-muted">${esc(__(r.source))}</small></td><td>${this.d(r.received_on)}</td>
					<td>${r.expiry_date ? this.d(r.expiry_date) : "—"}</td>
					<td>${r.state ? `<span class="rp-badge ${cls[r.state]}">${esc(__(r.state))}${r.days_left != null ? ` · ${r.days_left < 0 ? __("{0} days ago", [-r.days_left]) : __("{0} days", [r.days_left])}` : ""}</span>` : ""}</td>
					<td class="r">${this.num(r.remaining, 2)} ${esc(r.uom || "")}</td>
					<td class="r">${this.is_manager() ? `<button class="rp-btn sm ${r.state === "Expired" ? "danger" : ""}" data-lt-wo="${esc(r.name)}" data-left="${r.remaining}">${icon("trash")} ${__("Write off")}</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`
				: `<p class="rp-muted">${icon("check")} ${this._lots_all ? __("No lots on the shelf.") : __("Nothing expired or expiring.")}</p>`}`);
		$b.find(".lt-all").on("change", (e) => {
			this._lots_all = e.target.checked;
			this.master_lots($b.off());
		});
		$b.on("click", "[data-lt-wo]", async (e) => {
			const lot = e.currentTarget.dataset.ltWo;
			const q = await this.number_prompt(__("Quantity to write off (up to {0})", [e.currentTarget.dataset.left]), e.currentTarget.dataset.left);
			if (q == null) return;
			try {
				const r = await this.call("inventory.write_off_lot", { lot, qty: q });
				this.toast(__("Written off: {0} ({1})", [r.stock_entry, this.fmt(r.value)]));
				this.master_lots($b.off());
			} catch (err) {
				this.toast(err_text(err));
			}
		});
		$b.on("click", "[data-lt-new]", () => {
			const m = this.modal({
				title: __("Add a lot"),
				body: `<div class="rp-label">${__("Material")}</div><select class="rp-input lt-i" style="width:100%">${d.materials.map((x) => `<option value="${esc(x.item)}">${esc(x.item_name)} (${esc(x.uom || "")})</option>`).join("")}</select>
					<div class="rp-grid2"><div><div class="rp-label">${__("Quantity")}</div><input type="number" min="0" step="any" class="rp-input lt-q"></div>
					<div><div class="rp-label">${__("Lot / batch no")}</div><input class="rp-input lt-n"></div></div>
					<div class="rp-grid2"><div><div class="rp-label">${__("Received")}</div><input type="date" class="rp-input lt-r" value="${esc(this.today())}"></div>
					<div><div class="rp-label">${__("Expiry date")}</div><input type="date" class="rp-input lt-e"></div></div>`,
				footer: `<button class="rp-btn primary" data-ok>${__("Save")}</button>`,
			});
			m.$.on("click", "[data-ok]", async () => {
				try {
					await this.call("inventory.save_lot", { item: m.$.find(".lt-i").val(), qty: m.$.find(".lt-q").val(), received_on: m.$.find(".lt-r").val(),
						expiry_date: m.$.find(".lt-e").val() || null, lot_no: m.$.find(".lt-n").val() });
					m.close(true);
					this.master_lots($b.off());
				} catch (err) {
					this.toast(err_text(err));
				}
			});
		});
	},

	// ================================================================== staff meals and complimentary
	async master_issues($b) {
		const key = this._mkey;
		const [mats, rows] = await Promise.all([this.call("purchasing.list_materials", {}, false), this.call("inventory.issue_list", {}, false)]);
		if (this._mkey !== key) return;
		const list = (mats.materials || mats || []).filter((x) => !x.disabled);
		const dishes = (this.boot.items || []).filter((i) => !i.disabled);
		const line = (kind) => `<div class="rp-toolbar is-l" data-kind="${kind}">
			<select class="rp-input is-i" style="max-width:320px"><option value="">${kind === "dish" ? __("Dish") : __("Material")}</option>
			${kind === "dish" ? dishes.map((i) => `<option value="${esc(i.name)}">${esc(i.item_name)}</option>`).join("") : list.map((x) => `<option value="${esc(x.item || x.name)}">${esc(x.item_name)} (${esc(x.uom || "")})</option>`).join("")}</select>
			<input type="number" class="rp-input is-q" min="0" step="any" placeholder="${__("Qty")}" style="max-width:110px"><button class="rp-btn ghost sm" data-is-del>${icon("x")}</button></div>`;
		$b.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-card"><div class="rp-card-h"><h3>${__("Issue stock")}</h3></div><div class="rp-card-b">
			<p class="rp-muted">${__("Food that leaves the store without a sale. Staff meals go to the Staff Meals expense, food given away outside a bill to Complimentary Food. A dish takes out its recipe. Complimentary bills on the POS already take their stock out.")}</p>
			<div class="rp-seg" style="margin-bottom:10px"><button class="on" data-is-p="Staff meal">${__("Staff meal")}</button><button data-is-p="Complimentary">${__("Complimentary")}</button></div>
			<div class="is-lines">${line("dish")}</div>
			<button class="rp-btn ghost" data-is-add="dish">${icon("plus")} ${__("Add dish")}</button> <button class="rp-btn ghost" data-is-add="mat">${icon("plus")} ${__("Add material")}</button>
			<div class="rp-grid2" style="margin-top:10px"><div class="rp-field"><label>${__("For whom")}</label><input class="is-w" placeholder="${__("e.g. lunch shift, 6 staff")}"></div>
			<div class="rp-field"><label>${__("Note")}</label><input class="is-n"></div></div>
			<button class="rp-btn primary" data-is-post>${icon("check")} ${__("Take out of stock")}</button></div></div>
			<div class="rp-card" style="margin-top:16px"><div class="rp-card-h"><h3>${__("Recent")}</h3></div>
			<table class="rp-tbl"><thead><tr><th>${__("Date")}</th><th>${__("Entry")}</th><th>${__("Purpose")}</th><th>${__("What")}</th><th class="r">${__("Cost")}</th></tr></thead><tbody>
			${rows.map((r) => `<tr><td>${esc(this.d(r.posting_date))}</td><td>${esc(r.name)}</td><td>${esc(__(r.purpose))}</td><td class="rp-muted">${esc((r.remarks || "").slice(0, 100))}</td><td class="r">${this.fmt(r.value)}</td></tr>`).join("")
				|| `<tr><td colspan="5" class="rp-empty">${__("Nothing issued yet")}</td></tr>`}</tbody></table></div></div>`);
		let purpose = "Staff meal";
		$b.on("click", "[data-is-p]", (e) => {
			purpose = e.currentTarget.dataset.isP;
			$b.find("[data-is-p]").each((i, el) => el.classList.toggle("on", el.dataset.isP === purpose));
		});
		$b.on("click", "[data-is-add]", (e) => $b.find(".is-lines").append(line(e.currentTarget.dataset.isAdd)));
		$b.on("click", "[data-is-del]", (e) => $(e.currentTarget).closest(".is-l").remove());
		$b.on("click", "[data-is-post]", async () => {
			const get = (kind) => $b.find(`.is-l[data-kind="${kind}"]`).toArray().map((el) => ({ code: $(el).find(".is-i").val(), qty: $(el).find(".is-q").val() })).filter((x) => x.code && Number(x.qty) > 0);
			const dl = get("dish").map((x) => ({ menu_item: x.code, qty: x.qty }));
			const ml = get("mat").map((x) => ({ item_code: x.code, qty: x.qty }));
			if (!dl.length && !ml.length) return this.toast(__("Choose a dish or material and quantity"));
			try {
				const r = await this.call("inventory.issue_stock", { purpose, dishes: dl, items: ml, for_whom: $b.find(".is-w").val(), note: $b.find(".is-n").val() });
				this.toast(__("Taken out of stock: {0} ({1})", [r.stock_entry, this.fmt(r.value)]));
				this.master_issues($b.off());
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},

	// ================================================================== receive screen: quality check (purchase_detail)
	qc_html(d) {
		const qc = d.qc;
		if (!qc) return "";
		const open = d.status === "Ordered" || d.status === "Partly Received";
		const done = (d.checks || []).length ? `<div class="rp-label" style="margin-top:12px">${__("Checks on earlier deliveries")}</div>
			<table class="rp-tbl"><tbody>${d.checks.map((c) => `<tr><td>${esc(String(c.creation).slice(0, 16))}</td><td>${esc(c.item_name)}</td>
				<td><span class="rp-badge ${c.result === "Pass" ? "ok" : c.result === "Fail" ? "bad" : "warn"}">${esc(__(c.result))}</span></td>
				<td>${c.rejected_qty ? __("{0} rejected: {1}", [this.num(c.rejected_qty, 2), esc(c.reject_reason || "")]) : ""}</td>
				<td>${c.temperature != null ? esc(c.temperature) + "°C" : ""}</td><td>${esc(c.lot_no || "")} ${c.expiry_date ? this.d(c.expiry_date) : ""}</td></tr>`).join("")}</tbody></table>` : "";
		if (!(open && this.is_manager())) return done;
		const temp = (i) => (qc.items[i.name] || {}).qc_temp_check;
		return `<label class="rp-check" style="margin-top:12px"><input type="checkbox" class="qc-on" ${qc.on ? "checked disabled" : ""}> ${__("Quality check, lots and expiry for this delivery")}</label>
			<div class="qc-box" style="${qc.on ? "" : "display:none"}"><table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th class="r">${__("Rejected")}</th><th>${__("Why")}</th>
				<th class="r">°C</th><th>${__("Lot no")}</th><th>${__("Expiry")}</th></tr></thead><tbody>
			${d.items.map((i) => `<tr data-qc="${esc(i.name)}"><td>${esc(i.item_name)}</td>
				<td class="r"><input type="number" min="0" step="any" class="qc-rj" style="max-width:90px" placeholder="0"></td>
				<td><input class="rp-input qc-why" list="qc-reasons" style="max-width:170px"></td>
				<td class="r">${temp(i) ? `<input type="number" step="0.1" class="qc-t" style="max-width:80px" placeholder="${__("max {0}", [(qc.items[i.name] || {}).qc_max_temp])}">` : `<span class="rp-muted">—</span>`}</td>
				<td><input class="rp-input qc-lot" style="max-width:120px"></td><td><input type="date" class="rp-input qc-exp"></td></tr>`).join("")}</tbody></table>
			<datalist id="qc-reasons">${[__("Damaged"), __("Wrong item"), __("Too warm"), __("Short shelf life"), __("Poor quality"), __("Packaging broken")].map((r) => `<option>${esc(r)}</option>`).join("")}</datalist>
			<p class="rp-muted" style="font-size:12px">${__("Rejected goods go back with the driver: they are not received into stock and stay open on the order.")}</p></div>${done}`;
	},
	qc_bind(m) {
		m.$.on("change", ".qc-on", (e) => m.$.find(".qc-box").toggle(e.target.checked));
	},
	qc_values(m, item) {
		const $r = m.$.find(`[data-qc="${CSS.escape(item.name)}"]`);
		if (!$r.length || !m.$.find(".qc-on").is(":checked")) return {};
		const v = (s) => $r.find(s).val();
		return { rejected_qty: v(".qc-rj") || 0, reject_reason: v(".qc-why") || "", temperature: v(".qc-t") ?? "", lot_no: v(".qc-lot") || "", expiry_date: v(".qc-exp") || "" };
	},
};
})();
