// Restaurant POS portal: customers, loyalty, QR table ordering and delivery-platform settlements.
// Mixed into the RPOS class (see page/rpos/rpos.js). Server: customers.py, loyalty.py, qr_order.py,
// channels/replay.py, channels/settlement.py.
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
window.RPOSGuest = {
	// ================================================================== guest (QR) orders on the order screen
	guest_rows(o) {
		return (o.items || []).filter((r) => r.from_qr && r.kot_status === "Pending" && !r.voided);
	},
	guest_block(o) {
		const rows = this.guest_rows(o);
		if (!rows.length) return "";
		const tot = rows.reduce((s, r) => s + r.qty * r.rate, 0);
		return `<div class="rp-online" style="border-inline-start:4px solid var(--rp-gold, #c8962e)">
			<span class="rp-chname">${icon("bell")} <b>${__("Guest order from the table QR")}</b></span>
			${rows.map((r) => `<small>${format_number(r.qty, null, 0)} × ${esc(r.item_name)}${r.variant ? ` (${esc(r.variant)})` : ""}${r.modifiers ? ` · ${esc(r.modifiers)}` : ""}${r.notes ? ` · ${__("Note")}: ${esc(r.notes)}` : ""}</small>`).join("")}
			<small><b>${this.fmt(tot)}</b></small>
			<div class="rp-online-acc"><button class="rp-btn danger" data-a="qr_reject">${icon("x")} ${__("Reject")}</button>
				<button class="rp-btn green" data-a="qr_accept">${icon("check")} ${__("Accept and send to kitchen")}</button></div></div>`;
	},
	async a_qr_accept() {
		const o = await this.call("qr_order.accept", { order: this.order.name });
		this.show_order(o);
		(o.new_kots || []).forEach((k) => this.boot.outlet.auto_print_kot && this.print_kot && this.print_kot(k));
		this.toast(__("Guest order sent to the kitchen"));
	},
	async a_qr_reject() {
		const reason = await this.text_prompt(__("Why is the guest order rejected?"), __("e.g. wrong table, item not available"));
		if (!reason) return;
		const o = await this.call("qr_order.reject", { order: this.order.name, reason });
		if (o.status === "Cancelled") return this.go_tables();
		this.show_order(o);
	},
	text_prompt(title, placeholder, optional) {
		return new Promise((resolve) => {
			const m = this.modal({ title, body: `<input class="rp-input rp-tp" maxlength="140" placeholder="${esc(placeholder || "")}" style="width:100%">`,
				footer: `<button class="rp-btn primary" data-ok>${__("OK")}</button>`, on_close: () => resolve(null) });
			m.$.find(".rp-tp").trigger("focus");
			m.$.on("click", "[data-ok]", () => {
				const v = m.$.find(".rp-tp").val().trim();
				if (!v && !optional) return;
				m.close(true);
				resolve(v);
			});
		});
	},
	on_qr_order(d) {
		if (!d.waiting) return;
		frappe.utils.play_sound && frappe.utils.play_sound("incoming-call");
		this.toast(__("Table {0}: a guest ordered from the QR menu", [d.table_name || ""]));
	},

	// ================================================================== customer profile
	async a_customer_profile() {
		if (this.order && this.order.customer) this.customer_profile(this.order.customer);
	},
	async customer_profile(customer) {
		const p = await this.call("customers.profile", { customer });
		const lp = p.loyalty;
		const kv = (l, v) => `<div class="kv" style="display:flex;justify-content:space-between;padding:3px 0"><span class="rp-muted">${l}</span><b>${v}</b></div>`;
		const m = this.modal({
			title: p.customer_name,
			wide: true,
			body: `${this.crm_profile_html ? this.crm_profile_html(p) : ""}<div class="rp-grid2"><div>
				${p.mobile_no ? kv(__("Mobile"), esc(p.mobile_no)) : ""}
				${kv(__("Visits"), p.visits)}${kv(__("Total spent"), this.fmt(p.spent))}${kv(__("Average bill"), this.fmt(p.avg_bill))}
				${kv(__("Last visit"), p.last_visit ? this.d(p.last_visit) : "—")}
				${p.platform_orders ? kv(__("Delivery-app orders"), p.platform_orders) : ""}
				${p.credit_due ? kv(__("Owed on credit"), `<span style="color:var(--rp-red)">${this.fmt(p.credit_due)}</span>`) : ""}
				${lp ? kv(__("Loyalty points"), `${lp.points} · ${this.fmt(lp.value)}${lp.tier ? ` · ${esc(lp.tier)}` : ""}`) : ""}
				</div><div>
				<div class="rp-label">${__("Favourite dishes")}</div>
				${p.favourites.length ? p.favourites.map((f) => `<div>${format_number(f.qty, null, 0)} × ${esc(f.item_name)}</div>`).join("") : `<small class="rp-muted">—</small>`}
				<div class="rp-label" style="margin-top:10px">${__("Delivery addresses")}</div>
				${p.addresses.length ? p.addresses.map((a) => `<div><small>${icon("map")} ${esc(a.text)}</small></div>`).join("") : `<small class="rp-muted">—</small>`}
				</div></div>
				<div class="rp-label" style="margin-top:12px">${__("Latest bills")}</div>
				${p.recent.length ? `<table class="rp-tbl"><tbody>${p.recent.map((b) => `<tr><td>${this.d(b.posting_date)}</td><td>${esc(b.table_name || __(b.order_type))}</td>
					<td>${esc(__(b.status))}${b.loyalty_points ? ` · ${b.loyalty_points} ${__("pts")}` : ""}</td><td style="text-align:end">${this.fmt(b.payable_amount)}</td>
					<td><button class="rp-btn sm" data-bill="${esc(b.name)}">${icon("receipt")}</button></td></tr>`).join("")}</tbody></table>` : `<small class="rp-muted">${__("No bills yet")}</small>`}`,
			footer: this.order && this.order.customer === customer ? "" : "",
		});
		if (this.crm_profile_bind) {
			this.crm_profile_bind(m, p, () => {
				m.close(true);
				this.customer_profile(customer);
			});
		}
		m.$.on("click", "[data-bill]", async (e) => {
			const b = await this.call("get_bill", { bill: e.currentTarget.dataset.bill });
			m.close(true);
			this.receipt_preview && this.receipt_preview(b);
		});
	},

	// ================================================================== delivery address
	pick_address(customer) {
		return new Promise(async (resolve) => {
			let rows = [];
			try {
				rows = await this.call("customers.addresses", { customer }, false);
			} catch (e) { /* no address access: just type one */ }
			const m = this.modal({
				title: __("Delivery address"),
				body: `${rows.map((a) => `<button class="rp-list-row" data-ad="${esc(a.text)}"><span class="grow">${icon("map")} ${esc(a.text)}</span></button>`).join("")}
					<div class="rp-label" style="margin-top:10px">${__("New address")}</div>
					<input class="rp-input ad-l1" placeholder="${__("Street, building, flat")}" style="width:100%;margin-bottom:6px">
					<div class="rp-grid2"><input class="rp-input ad-l2" placeholder="${__("District / landmark")}"><input class="rp-input ad-city" placeholder="${__("City")}"></div>
					<label class="rp-check"><input type="checkbox" class="ad-save" checked> ${__("Save for next time")}</label>`,
				footer: `<button class="rp-btn" data-skip>${__("Skip")}</button><button class="rp-btn primary" data-use>${__("Use this address")}</button>`,
				on_close: () => resolve(null),
			});
			m.$.on("click", "[data-ad]", (e) => {
				m.close(true);
				resolve(e.currentTarget.dataset.ad);
			});
			m.$.on("click", "[data-skip]", () => {
				m.close(true);
				resolve(null);
			});
			m.$.on("click", "[data-use]", async () => {
				const l1 = m.$.find(".ad-l1").val().trim();
				if (!l1) return this.toast(__("Enter the street and building"));
				const l2 = m.$.find(".ad-l2").val().trim();
				const city = m.$.find(".ad-city").val().trim();
				let text = [l1, l2, city].filter(Boolean).join(", ");
				if (m.$.find(".ad-save").is(":checked")) {
					const r = await this.call("customers.save_address", { customer, address_line1: l1, address_line2: l2, city });
					text = r.text;
				}
				m.close(true);
				resolve(text);
			});
		});
	},

	// ================================================================== loyalty at payment (payment_modal hook)
	loyalty_block(b) {
		const lp = b.loyalty;
		if (!lp) return "";
		const used = Number(b.loyalty_points) || 0;
		return `<div class="rp-psum-tot" style="margin-top:6px">
			${used ? `<div class="disc"><span>${__("Loyalty points")} · ${used}</span><span>-${this.fmt(b.loyalty_amount)}</span></div>` : ""}
			<div><span>${icon("star")} ${__("{0} points available ({1})", [lp.balance, this.fmt(lp.value)])}</span>
			${lp.balance || used ? `<button class="rp-btn sm ${used ? "on" : ""}" data-loy>${used ? __("Change points") : __("Use points")}</button>` : ""}</span></div></div>`;
	},
	loyalty_bind(m, get_b, refresh) {
		m.$.on("click", "[data-loy]", async () => {
			const b = get_b();
			const lp = b.loyalty || {};
			const factor = lp.balance ? lp.value / lp.balance : 0;
			const max_by_bill = factor ? Math.floor((Number(b.payable_amount) + Number(b.loyalty_amount || 0)) / factor) : 0;
			const max = Math.min(lp.balance + (Number(b.loyalty_points) || 0), max_by_bill || lp.balance);
			const n = await this.number_prompt(__("Points to use (up to {0}, 0 = none)", [max]), b.loyalty_points || max);
			if (n == null) return;
			try {
				await refresh({ loyalty_points: Math.max(0, Math.min(max, Math.floor(Number(n) || 0))) });
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},
	loyalty_receipt_html(b) {
		const lp = b.loyalty;
		if (!lp || (b.status !== "Paid" && b.status !== "Refunded")) return "";
		const n2 = (v) => format_number(v || 0, null, 2);
		return `${lp.redeemed ? `<div class="kv"><span>${__("Loyalty points")} (${lp.redeemed})<span class="ar">نقاط الولاء</span></span><span>${n2(lp.redeemed_amount)}</span></div>` : ""}
			<div class="kv"><span>${__("Points earned {0} · balance {1}", [lp.earned || 0, lp.balance || 0])}</span><span></span></div>`;
	},

	// ================================================================== masters: QR codes, customers & loyalty, delivery apps
	async master_qr($b) {
		const key = this._mkey;
		const d = await this.call("qr_order.qr_sheet", { floor: this._qr_floor || "" }, false);
		if (this._mkey !== key) return;
		const floors = this.boot.floors || [];
		this.m_wrap($b, `<select class="rp-input qr-fl" style="width:auto"><option value="">${__("All floors")}</option>${floors.map((f) => `<option value="${esc(f.name)}" ${this._qr_floor === f.name ? "selected" : ""}>${esc(f.floor_name)}</option>`).join("")}</select>
			<button class="rp-btn primary" data-qp>${icon("printer")} ${__("Print QR codes")}</button>`,
			`<p class="rp-muted">${d.ordering ? __("Guests scan the code on their table to see the menu and order. Turn this off in Settings > POS rules.")
				: __("Guests scan the code on their table to see the menu. Ordering from the table is off (Settings > POS rules > QR menu).")}</p>
			<div class="rp-tgrid">${d.tables.map((t) => `<div class="rp-tcard" style="height:auto;padding:10px"><b>${esc(t.table_name)}</b><img src="${t.qr}" style="width:120px;height:120px" alt="">
				<small><a href="${esc(t.url)}" target="_blank" rel="noopener">${__("Open")}</a> · <a href="#" data-regen="${esc(t.table)}">${__("New code")}</a></small></div>`).join("")}</div>`);
		$b.find(".qr-fl").on("change", (e) => {
			this._qr_floor = e.target.value;
			this.master_qr($b);
		});
		$b.on("click", "[data-regen]", async (e) => {
			e.preventDefault();
			if (!window.confirm(__("The printed code of this table will stop working. Make a new one?"))) return;
			await this.call("qr_order.table_qr", { table: e.currentTarget.dataset.regen, regenerate: 1 });
			this.master_qr($b);
		});
		$b.on("click", "[data-qp]", () => {
			const w = window.open("", "_blank");
			if (!w) return this.toast(__("Allow pop-ups to print"));
			w.document.write(`<html><head><meta charset="utf-8"><title>QR</title><style>
				body{font-family:system-ui,Tahoma,sans-serif;margin:10mm} .g{display:grid;grid-template-columns:repeat(3,1fr);gap:8mm}
				.c{border:1px dashed #999;border-radius:6px;padding:6mm;text-align:center;break-inside:avoid} .c img{width:45mm;height:45mm}
				.c h2{margin:2mm 0;font-size:18px} .c p{margin:0;font-size:12px}</style></head><body><div class="g">
				${d.tables.map((t) => `<div class="c"><h2>${esc(d.outlet)}</h2><img src="${t.qr}"><h2>${__("Table")} ${esc(t.table_name)} · طاولة</h2>
					<p>${d.ordering ? __("Scan to see the menu and order") + " · امسح للاطلاع على القائمة والطلب" : __("Scan to see the menu") + " · امسح للاطلاع على القائمة"}</p></div>`).join("")}
				</div><script>setTimeout(()=>print(),400)<\/script></body></html>`);
			w.document.close();
		});
	},
	async master_customers($b) {
		const key = this._mkey;
		const admin = this.is_admin();
		let lp = null;
		try {
			lp = await this.call("loyalty.customer_points", { customer: this.boot.outlet.customer || "" }, false);
		} catch (e) { /* no program */ }
		if (this._mkey !== key) return;
		this.m_wrap($b, `<div class="rp-searchbox" style="flex:1">${icon("search")}<input class="cu-s" placeholder="${__("Search by name or mobile")}"></div>`,
			`<div class="rp-steps-box" style="margin-bottom:10px"><b>${icon("star")} ${__("Loyalty")}</b>
				<p class="rp-muted" style="margin:4px 0">${lp && lp.program ? __("Program {0}: every named customer earns points on each paid bill and can use them at payment.", [esc(lp.program)])
					: __("No loyalty program on this outlet yet.")}</p>
				${admin && !(lp && lp.program) ? `<button class="rp-btn primary" data-lpsetup>${icon("plus")} ${__("Start a loyalty program (1 point per riyal, 1 point = 0.05)")}</button>` : ""}</div>
			<div class="cu-res"></div>`);
		const search = async (txt) => {
			const rows = await this.call("search_customers", { txt }, false);
			$b.find(".cu-res").html(rows.length ? rows.map((r) => `<button class="rp-list-row" data-cu="${esc(r.name)}"><span class="grow"><b>${esc(r.customer_name)}</b> <small>${esc(r.mobile_no || "")}</small></span>
				${r.loyalty_program ? icon("star") : ""}${icon("chevron", "chev")}</button>`).join("") : `<small class="rp-muted">${__("No match")}</small>`);
		};
		let timer;
		$b.on("input", ".cu-s", (e) => {
			clearTimeout(timer);
			timer = setTimeout(() => search(e.target.value), 250);
		});
		$b.on("click", "[data-cu]", (e) => this.customer_profile(e.currentTarget.dataset.cu));
		$b.on("click", "[data-lpsetup]", async () => {
			try {
				const name = await this.call("loyalty.setup_default_program", {});
				this.toast(__("Loyalty program {0} is on", [name]));
				this.master_customers($b);
			} catch (e) {
				this.toast(err_text(e));
			}
		});
		search("");
	},
	async master_platforms($b) {
		const key = this._mkey;
		const d = await this.call("channels.settlement.list_settlements", {}, false);
		if (this._mkey !== key) return;
		const modes = (this.boot.outlet.payment_modes || []).filter((p) => !p.is_credit);
		const pname = (c) => (d.platforms.find((p) => p.customer === c) || {}).name || c;
		this.m_wrap($b, `<button class="rp-btn primary" data-pimp>${icon("upload")} ${__("Import a platform statement")}</button>
			<button class="rp-btn" data-ptest>${icon("check")} ${__("Test Grubtech connection")}</button>
			<button class="rp-btn" data-preplay>${icon("refresh")} ${__("Replay a platform order")}</button>`,
			`<div class="rp-card-b rp-plat-intro"><p class="rp-muted">${__("Each payout statement from HungerStation, Jahez, Keeta... is checked order by order against your POS and your agreed commission (Settings > Delivery). Posting books the payout with the statement's own commission and fees.")}</p>
			${d.platforms.length ? "" : `<p class="rp-plat-warn">${icon("alert")} ${__("Add the delivery platforms and their terms in Settings > Delivery first.")}</p>`}</div>
			${d.rows.length ? `<div class="rp-scroll-x"><table class="rp-tbl"><thead><tr><th>${__("Platform")}</th><th>${__("Period")}</th><th class="r">${__("Payout")}</th><th class="r">${__("Charged vs terms")}</th><th class="r">${__("Issues")}</th><th>${__("Status")}</th><th></th></tr></thead><tbody>
			${d.rows.map((r) => `<tr><td><b>${esc(pname(r.platform))}</b></td><td>${this.d(r.from_date)} – ${this.d(r.to_date)}</td><td class="r">${this.fmt(r.payout_amount)}</td>
				<td class="r" style="color:${Math.abs(r.commission_difference) > 0.5 ? "var(--rp-red)" : ""}">${this.fmt(r.commission_difference)}</td>
				<td class="r">${r.differs_count + r.not_in_pos_count + r.missing_count}</td><td>${this.badge_for ? this.badge_for(r.status) : esc(r.status)}</td>
				<td class="r"><button class="rp-btn sm" data-pset="${esc(r.name)}">${__("Open")}</button></td></tr>`).join("")}</tbody></table></div>`
				: `<div class="rp-empty">${icon("truck")}<b>${__("No statements yet")}</b><p class="rp-muted">${__("Import a payout statement from a delivery platform to check it against your POS orders.")}</p></div>`}`);
		$b.on("click", "[data-pset]", (e) => this.settlement_modal(e.currentTarget.dataset.pset, modes, () => this.master_platforms($b)));
		$b.on("click", "[data-ptest]", () => this.grubtech_test());
		$b.on("click", "[data-preplay]", () => this.replay_modal());
		$b.on("click", "[data-pimp]", () => {
			if (!d.platforms.length) return this.toast(__("Add the delivery platforms in Settings > Delivery first"));
			const today = this.today();
			const m = this.modal({
				title: __("Import a platform statement"),
				wide: true,
				body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Platform")}</label><select class="rp-input pi-p">${d.platforms.map((p) => `<option value="${esc(p.customer)}">${esc(p.name)}</option>`).join("")}</select></div>
					<div class="rp-field"><label>${__("Payout received")}</label><input class="rp-input pi-amt" type="number" step="0.01" placeholder="${__("Leave empty = sum of net payout")}"></div>
					<div class="rp-field"><label>${__("From")}</label>${this.date_in("pi-f", frappe.datetime.add_days(today, -7))}</div>
					<div class="rp-field"><label>${__("To")}</label>${this.date_in("pi-t", today)}</div>
					<div class="rp-field"><label>${__("Payout date")}</label>${this.date_in("pi-d", today)}</div>
					<div class="rp-field"><label>${__("Statement reference")}</label><input class="rp-input pi-ref"></div></div>
					<div class="rp-field"><label>${__("Statement file (.csv or .xlsx)")}</label><input type="file" class="pi-file" accept=".csv,.xlsx,.xls,text/csv"></div>
					<details><summary>${__("…or paste the CSV")}</summary><textarea class="rp-input pi-csv" rows="6" style="width:100%;font-family:monospace" placeholder="order_id,order_date,gross,commission,other_fees,vat,net_payout"></textarea></details>
					<p class="rp-muted">${__("Columns are recognised by name (English or Arabic): order number, date, order value, commission, fees, VAT, net payout.")}</p>`,
				footer: `<button class="rp-btn primary" data-go>${icon("check")} ${__("Import and check")}</button>`,
			});
			m.$.on("click", "[data-go]", async () => {
				const args = { platform: m.$.find(".pi-p").val(), from_date: m.$.find(".pi-f").val(), to_date: m.$.find(".pi-t").val(),
					payout_date: m.$.find(".pi-d").val(), payout_amount: m.$.find(".pi-amt").val(), reference: m.$.find(".pi-ref").val() };
				const file = m.$.find(".pi-file")[0].files[0];
				try {
					if (file) args.file_url = await this.upload_private(file);
					else args.content = m.$.find(".pi-csv").val();
					const r = await this.call("channels.settlement.import_statement", args);
					m.close(true);
					this.master_platforms($b);
					this.settlement_modal(r.name, modes, () => this.master_platforms($b));
				} catch (e) {
					this.toast(err_text(e));
				}
			});
		});
	},
	async upload_private(file) {
		const fd = new FormData();
		fd.append("file", file, file.name);
		fd.append("is_private", 1);
		fd.append("folder", "Home");
		const r = await fetch("/api/method/upload_file", { method: "POST", body: fd, headers: { "X-Frappe-CSRF-Token": frappe.csrf_token } });
		const j = await r.json().catch(() => ({}));
		if (!r.ok || !j.message) throw new Error(__("Upload failed"));
		return j.message.file_url;
	},
	async settlement_modal(name, modes, after) {
		const s = await this.call("channels.settlement.settlement", { name });
		const tone = { Matched: "ok", "Amount differs": "warn", "Not in POS": "bad", "Missing from statement": "bad" };
		const kv = (l, v) => `<div style="display:flex;justify-content:space-between"><span class="rp-muted">${l}</span><b>${v}</b></div>`;
		const m = this.modal({
			title: `${s.platform_name || s.platform} · ${this.d(s.from_date)} – ${this.d(s.to_date)}`,
			xwide: true,
			body: `<div class="rp-grid2"><div>${kv(__("Order value on statement"), this.fmt(s.total_gross))}${kv(__("Commission charged"), this.fmt(s.total_commission))}
				${kv(__("Other fees"), this.fmt(s.total_fees))}${kv(__("VAT on fees"), this.fmt(s.total_vat))}${kv(__("Payout"), this.fmt(s.payout_amount))}</div>
				<div>${kv(__("Expected by your terms"), this.fmt(s.expected_commission))}${kv(__("Charged minus expected"), `<span style="color:${Math.abs(s.commission_difference) > 0.5 ? "var(--rp-red)" : ""}">${this.fmt(s.commission_difference)}</span>`)}
				${kv(__("Matched"), s.matched_count)}${kv(__("Amount differs"), s.differs_count)}${kv(__("Not in POS"), s.not_in_pos_count)}
				${kv(__("Delivered but missing from statement"), `${s.missing_count} · ${this.fmt(s.missing_amount)}`)}</div></div>
				<div style="max-height:45vh;overflow:auto;margin-top:10px"><table class="rp-tbl"><thead><tr><th>${__("Order")}</th><th>${__("Date")}</th><th>${__("Value")}</th><th>${__("POS")}</th>
				<th>${__("Charged")}</th><th>${__("Expected")}</th><th>${__("Diff")}</th><th>${__("Match")}</th></tr></thead><tbody>
				${s.lines.map((l) => `<tr><td>${esc(l.external_order_id || "")}</td><td>${l.order_date ? this.d(l.order_date) : ""}</td><td>${this.fmt(l.gross)}</td><td>${this.fmt(l.pos_amount)}</td>
					<td>${this.fmt((l.commission || 0) + (l.other_fees || 0))}</td><td>${this.fmt(l.expected_commission)}</td><td>${this.fmt(l.difference)}</td>
					<td><span class="rp-badge ${tone[l.match_status] || ""}" title="${esc(l.note || "")}">${esc(__(l.match_status || ""))}</span>${l.note ? `<br><small class="rp-muted">${esc(l.note)}</small>` : ""}</td></tr>`).join("")}</tbody></table></div>
				${s.status === "Posted" ? `<p class="rp-muted">${__("Posted as Journal Entry {0}", [esc(s.journal_entry)])}</p>` : ""}`,
			footer: s.status === "Posted" ? "" : `<button class="rp-btn" data-rec>${icon("refresh")} ${__("Check again")}</button>
				<select class="rp-input st-mode" style="width:auto">${modes.map((p) => `<option>${esc(p.mode)}</option>`).join("")}</select>
				<button class="rp-btn primary" data-post>${icon("check")} ${__("Post payout")}</button>`,
		});
		m.$.on("click", "[data-rec]", async () => {
			await this.call("channels.settlement.reconcile", { name });
			m.close(true);
			this.settlement_modal(name, modes, after);
		});
		m.$.on("click", "[data-post]", async () => {
			if (!window.confirm(__("Book the payout of {0} with commission and fees of {1}?", [this.fmt(s.payout_amount), this.fmt(s.total_commission + s.total_fees)]))) return;
			try {
				await this.call("channels.settlement.post", { name, mode_of_payment: m.$.find(".st-mode").val() });
				m.close(true);
				this.toast(__("Payout posted"));
				after && after();
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},
	async grubtech_test() {
		const r = await this.call("channels.replay.test_grubtech", {});
		this.modal({
			title: __("Grubtech connection"),
			body: `${r.checks.map((c) => `<div style="display:flex;gap:8px;padding:4px 0">${icon(c.ok ? "check" : "x")}<span class="grow">${esc(c.label)}</span><small class="rp-muted">${esc(c.detail || "")}</small></div>`).join("")}
				<p style="margin-top:10px;color:${r.ok ? "" : "var(--rp-red)"}">${esc(r.message)}</p>`,
		});
	},
	replay_modal() {
		const m = this.modal({
			title: __("Replay a platform order"),
			xwide: true,
			body: `<p class="rp-muted">${__("Paste an order exactly as Grubtech or Deliverect sent it (from the channel log or the Grubtech portal), or load a sample. It goes through the same code as a live order and appears as a TEST order; the platform is never called back.")}</p>
				<div class="rp-toolbar">${["hungerstation", "jahez", "keeta"].map((p) => `<button class="rp-btn sm" data-smp="${p}">${{ hungerstation: "HungerStation", jahez: "Jahez", keeta: "Keeta" }[p]} ${__("sample")}</button>`).join("")}</div>
				<textarea class="rp-input rp-pl" rows="12" style="width:100%;font-family:monospace;font-size:12px" placeholder='{"id": "...", "items": [...]}'></textarea>
				<div class="rp-res" style="margin-top:8px"></div>`,
			footer: `<button class="rp-btn primary" data-run>${icon("send")} ${__("Run")}</button>`,
		});
		m.$.on("click", "[data-smp]", async (e) => m.$.find(".rp-pl").val(await this.call("channels.replay.sample", { platform: e.currentTarget.dataset.smp })));
		m.$.on("click", "[data-run]", async () => {
			const r = await this.call("channels.replay.replay", { payload: m.$.find(".rp-pl").val() });
			const p = r.parsed || {};
			m.$.find(".rp-res").html(`<div class="rp-balance ${r.ok ? "ok" : ""}" style="${r.ok ? "" : "color:var(--rp-red)"}">${r.ok ? __("Order {0} created ({1}).", [esc(r.order), esc(r.result)]) : esc(r.error || r.result || "")}</div>
				${r.ok && r.error ? `<p style="color:var(--rp-red)">${esc(r.error)}</p>` : ""}
				${r.provider ? `<p><b>${esc(r.provider)}</b> · ${esc(p.channel || "")} #${esc(p.display || "")} · ${esc(__(p.order_type || ""))} · ${p.paid ? __("Paid online") : __("Collect payment")}
				${p.total != null ? ` · ${__("Platform total")} ${this.fmt(p.total)}` : ""}${r.pos ? ` · ${__("POS total")} ${this.fmt(r.pos.net_total)}` : ""}</p>
				<p class="rp-muted">${esc([p.customer_name, p.phone, p.address].filter(Boolean).join(" · "))}</p>
				${(r.items || []).map((i) => `<div><small>${i.qty} × ${esc(i.name || i.plu)} @ ${this.fmt(i.rate)}${(i.modifiers || []).length ? " · " + esc(i.modifiers.join(", ")) : ""}</small></div>`).join("")}` : ""}
				${r.pos && r.pos.external_note ? `<p class="rp-muted">${esc(r.pos.external_note)}</p>` : ""}`);
		});
	},
};
})();
