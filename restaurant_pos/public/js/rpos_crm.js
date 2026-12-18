// Restaurant POS portal: CRM. Guest profile (tags, preferences, allergies, dates, consent, value, vouchers),
// coupons on the pay screen, feedback QR on receipts, and the Coupons / Campaigns / Feedback masters.
// Mixed into the RPOS class (see page/rpos/rpos.js). Server: crm.py, crm_reports.py.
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
const SEG_CLS = { VIP: "ok", Loyal: "ok", Regular: "", New: "", "At risk": "warn", Lapsed: "bad" };
const offer_text = (fmt, t, v, cap) => (t === "Percent" ? `${Number(v)}%${Number(cap) ? " · " + __("max {0}", [fmt(cap)]) : ""}` : fmt(v));

window.RPOSCrm = {
	// ================================================================== guest profile (inside customers.profile modal)
	crm_profile_html(p) {
		const c = p.crm;
		if (!c) return "";
		const m = c.metrics;
		const kv = (l, v) => `<div style="display:flex;justify-content:space-between;padding:3px 0"><span class="rp-muted">${l}</span><b>${v}</b></div>`;
		const ok = (v) => (v ? `<span class="rp-badge ok">${__("Yes")}</span>` : `<span class="rp-badge">${__("No")}</span>`);
		return `<div class="rp-crm" style="margin:0 0 12px">
			${c.allergies ? `<div class="rp-balance" style="background:#fdecea;color:#8a1c12;margin:0 0 8px">${icon("alert")} <b>${__("Allergies / dietary")}:</b> ${esc(c.allergies)}</div>` : ""}
			<div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:8px">
				${c.segment ? `<span class="rp-badge ${SEG_CLS[c.segment] || ""}">${esc(__(c.segment))}</span>` : ""}
				${m && m.status !== c.segment ? `<span class="rp-badge ${SEG_CLS[m.status] || ""}">${esc(__(m.status))}</span>` : ""}
				${c.tags.map((t) => `<span class="rp-badge">#${esc(t)}</span>`).join("")}
				${c.open_complaints ? `<span class="rp-badge bad">${__("{0} open complaint(s)", [c.open_complaints])}</span>` : ""}
			</div>
			<div class="rp-grid2"><div>
				${m ? kv(__("Lifetime value"), this.fmt(m.clv)) + kv(__("Yearly value"), this.fmt(m.annual_value))
					+ kv(__("Usual gap"), m.avg_gap != null ? __("{0} days", [m.avg_gap]) : "—") + kv(__("Days since last visit"), m.days_since) : ""}
				${c.credit_limit ? kv(__("Credit limit"), this.fmt(c.credit_limit)) : ""}
				${c.birthday ? kv(__("Birthday"), this.d(c.birthday)) : ""}${c.anniversary ? kv(__("Anniversary"), this.d(c.anniversary)) : ""}
			</div><div>
				${c.preferences ? `<div class="rp-label">${__("Preferences")}</div><div>${esc(c.preferences)}</div>` : ""}
				${c.notes ? `<div class="rp-label">${__("Notes")}</div><div>${esc(c.notes)}</div>` : ""}
				<div class="rp-label">${__("Offers by")}</div>
				${kv("SMS", ok(c.consent.consent_sms))}${kv("WhatsApp", ok(c.consent.consent_whatsapp))}${kv(__("Email"), ok(c.consent.consent_email))}
				${c.consent_updated_on ? `<small class="rp-muted">${esc(c.consent_source || "")} · ${esc(String(c.consent_updated_on).slice(0, 16))}</small>` : ""}
			</div></div>
			${c.vouchers.length ? `<div class="rp-label" style="margin-top:8px">${__("Vouchers the guest can use")}</div>
				${c.vouchers.map((v) => `<div>${icon("gift")} <b>${esc(v.code)}</b> · ${offer_text((x) => this.fmt(x), v.discount_type, v.discount_value, v.max_discount)}${v.valid_to ? ` · ${__("until {0}", [this.d(v.valid_to)])}` : ""}</div>`).join("")}` : ""}
			<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px">
				<button class="rp-btn sm" data-crm-edit>${icon("edit")} ${__("Guest details & consent")}</button>
				<button class="rp-btn sm" data-crm-fb>${icon("star")} ${__("Log feedback / complaint")}</button>
				${this.is_manager() ? `<button class="rp-btn sm" data-crm-vo>${icon("gift")} ${__("Give a voucher")}</button>` : ""}
			</div></div>`;
	},
	crm_profile_bind(m, p, reopen) {
		if (!p.crm) return;
		m.$.on("click", "[data-crm-edit]", () => this.crm_edit_guest(p, reopen));
		m.$.on("click", "[data-crm-fb]", () => this.crm_feedback_form({ customer: p.customer, customer_name: p.customer_name }));
		m.$.on("click", "[data-crm-vo]", () => this.crm_voucher_form(p.customer, p.customer_name, reopen));
	},
	crm_edit_guest(p, done) {
		const c = p.crm;
		const chk = (k, l) => `<label class="rp-check"><input type="checkbox" data-c="${k}" ${c.consent[k] ? "checked" : ""}> ${l}</label>`;
		const m = this.modal({
			title: p.customer_name,
			wide: true,
			body: `<div class="rp-label">${__("Tags")}</div><input class="rp-input g-tags" style="width:100%" value="${esc(c.tags.join(", "))}" placeholder="${__("VIP, Vegan, Corporate")}">
				<div class="rp-label">${__("Allergies / dietary")}</div><input class="rp-input g-all" style="width:100%" value="${esc(c.allergies || "")}" placeholder="${__("e.g. nuts, gluten free")}">
				<div class="rp-label">${__("Preferences")}</div><input class="rp-input g-pref" style="width:100%" value="${esc(c.preferences || "")}" placeholder="${__("e.g. window table, less spicy")}">
				<div class="rp-grid2" style="margin-top:6px"><div><div class="rp-label">${__("Birthday")}</div><input type="date" class="rp-input g-bd" value="${esc(c.birthday || "")}"></div>
				<div><div class="rp-label">${__("Anniversary")}</div><input type="date" class="rp-input g-an" value="${esc(c.anniversary || "")}"></div></div>
				<div class="rp-label">${__("Notes")}</div><input class="rp-input g-notes" style="width:100%" value="${esc(c.notes || "")}">
				<div class="rp-label" style="margin-top:10px">${__("The guest agrees to receive offers by")}</div>
				${chk("consent_sms", "SMS")} ${chk("consent_whatsapp", "WhatsApp")} ${chk("consent_email", __("Email"))}
				<p class="rp-muted" style="font-size:12px">${__("Only tick what the guest said yes to. Every change is recorded with the time and your name.")}</p>`,
			footer: `<button class="rp-btn primary" data-ok>${__("Save")}</button>`,
		});
		m.$.on("click", "[data-ok]", async () => {
			const v = (s) => m.$.find(s).val();
			const args = { customer: p.customer, tags: v(".g-tags"), allergies: v(".g-all"), preferences: v(".g-pref"),
				birthday: v(".g-bd") || null, anniversary: v(".g-an") || null, notes: v(".g-notes") };
			m.$.find("[data-c]").each((i, el) => (args[el.dataset.c] = el.checked ? 1 : 0));
			try {
				await this.call("crm.save_profile", args);
				m.close(true);
				this.toast(__("Saved"));
				done && done();
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},
	crm_stars(name, val) {
		return `<span class="rp-stars" data-sk="${name}">${[1, 2, 3, 4, 5].map((n) => `<button class="rp-btn sm ghost" data-st="${n}" style="padding:2px 4px;font-size:20px;color:${n <= val ? "#e0a21b" : "#cbbfb3"}">★</button>`).join("")}</span>`;
	},
	crm_feedback_form(ctx) {
		const vals = { rating: 0, food: 0, service: 0, ambience: 0 };
		let kind = "Feedback";
		const m = this.modal({
			title: ctx.customer_name ? __("Feedback · {0}", [ctx.customer_name]) : __("Feedback"),
			body: `<div class="rp-seg" style="margin-bottom:10px"><button class="on" data-kind="Feedback">${__("Feedback")}</button><button data-kind="Complaint">${__("Complaint")}</button></div>
				<div class="fb-stars"></div>
				<div class="rp-label">${__("What did the guest say?")}</div><textarea class="rp-input fb-c" rows="3" style="width:100%"></textarea>`,
			footer: `<button class="rp-btn primary" data-ok>${__("Save")}</button>`,
		});
		const draw = () => m.$.find(".fb-stars").html([["rating", __("Overall")], ["food", __("Food")], ["service", __("Service")], ["ambience", __("Ambience")]]
			.map(([k, l]) => `<div style="display:flex;justify-content:space-between;align-items:center"><span>${l}</span>${this.crm_stars(k, vals[k])}</div>`).join(""));
		draw();
		m.$.on("click", "[data-st]", (e) => {
			vals[$(e.currentTarget).closest("[data-sk]").data("sk")] = Number(e.currentTarget.dataset.st);
			draw();
		});
		m.$.on("click", "[data-kind]", (e) => {
			kind = e.currentTarget.dataset.kind;
			m.$.find("[data-kind]").each((i, el) => el.classList.toggle("on", el.dataset.kind === kind));
		});
		m.$.on("click", "[data-ok]", async () => {
			try {
				await this.call("crm.log_feedback", { kind, comment: m.$.find(".fb-c").val(), rating: vals.rating || null, food: vals.food || null,
					service: vals.service || null, ambience: vals.ambience || null, customer: ctx.customer || null, bill: ctx.bill || null,
					order: ctx.order || null });
				m.close(true);
				this.toast(kind === "Complaint" ? __("Complaint logged: a manager will follow it up") : __("Thank you, feedback saved"));
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},
	crm_offer_inputs(prefix, t = "Percent") {
		return `<div class="rp-grid2"><select class="rp-input ${prefix}-t"><option value="Percent" ${t === "Percent" ? "selected" : ""}>%</option><option value="Amount" ${t === "Amount" ? "selected" : ""}>${__("Amount")}</option></select>
			<input type="number" min="0" step="0.01" class="rp-input ${prefix}-v" placeholder="${__("Value")}"></div>`;
	},
	crm_voucher_form(customer, name, done) {
		const m = this.modal({
			title: __("Voucher for {0}", [name]),
			body: `${this.crm_offer_inputs("vo")}
				<div class="rp-grid2" style="margin-top:6px"><div><div class="rp-label">${__("Valid for (days)")}</div><input type="number" class="rp-input vo-d" value="30" min="1"></div>
				<div><div class="rp-label">${__("Maximum discount")}</div><input type="number" class="rp-input vo-cap" min="0" placeholder="0"></div></div>
				<div class="rp-label">${__("Why")}</div><input class="rp-input vo-n" style="width:100%" placeholder="${__("e.g. long wait on Friday")}">`,
			footer: `<button class="rp-btn primary" data-ok>${__("Give voucher")}</button>`,
		});
		m.$.on("click", "[data-ok]", async () => {
			try {
				const r = await this.call("crm.give_voucher", { customer, discount_type: m.$.find(".vo-t").val(), value: m.$.find(".vo-v").val(),
					valid_days: m.$.find(".vo-d").val(), max_discount: m.$.find(".vo-cap").val() || 0, note: m.$.find(".vo-n").val() });
				m.close(true);
				frappe.msgprint(__("Voucher code {0}, valid until {1}. The guest gives this code at payment.", [`<b>${esc(r.code)}</b>`, this.d(r.valid_to)]));
				done && done();
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},
	// a quick warning when a guest with allergies is put on an order
	async guest_alert(customer) {
		if (!customer || customer === this.boot.outlet.customer) return;
		try {
			const p = await this.call("customers.profile", { customer }, false);
			if (p.crm && p.crm.allergies) frappe.msgprint({ title: __("Allergies · {0}", [p.customer_name]), message: esc(p.crm.allergies), indicator: "red" });
		} catch (e) { /* profile not readable: no alert */ }
	},

	// ================================================================== pay screen: coupon
	coupon_btn(b) {
		return b.coupon_code
			? `<button class="rp-btn sm on" data-coupon-rm title="${__("Remove coupon")}">${icon("gift")} ${esc(b.coupon_code)} ${icon("x")}</button>`
			: `<button class="rp-btn sm" data-coupon>${icon("gift")} ${__("Coupon")}</button>`;
	},
	coupon_bind(m, get_b, refresh) {
		m.$.on("click", "[data-coupon]", async () => {
			const code = await this.text_prompt(__("Coupon or voucher code"), "SAVE10");
			if (!code) return;
			try {
				await refresh({ coupon: code });
				this.toast(__("Coupon applied"));
			} catch (e) {
				this.toast(err_text(e));
			}
		});
		m.$.on("click", "[data-coupon-rm]", async () => {
			try {
				await refresh({ coupon: "", discount_type: "", discount_value: 0, discount_reason: "" });
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},

	// ================================================================== receipt: feedback QR
	feedback_receipt_html(b) {
		const f = b.feedback;
		if (!f) return "";
		return `<div class="qr"><img src="${f.qr}" alt="QR"><small>${__("Tell us how we did")} · قيّم زيارتك</small></div>`;
	},

	// ================================================================== masters: coupons
	async master_coupons($b) {
		const key = this._mkey;
		const d = await this.call("crm.list_coupons", { include_disabled: this._cp_all ? 1 : 0 }, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", `<p class="rp-muted">${__("Run bench migrate to finish installing the CRM features.")}</p>`);
		this.m_wrap($b, `<label class="rp-check"><input type="checkbox" class="cp-all" ${this._cp_all ? "checked" : ""}> ${__("Show switched off")}</label>
			<span class="grow"></span><button class="rp-btn primary" data-cp-new>${icon("plus")} ${__("New coupon")}</button>`,
			d.rows.length ? `<div class="rp-scroll-x"><table class="rp-tbl"><thead><tr><th>${__("Code")}</th><th>${__("Title")}</th><th>${__("Offer")}</th><th>${__("Valid")}</th>
				<th class="r">${__("Used")}</th><th>${__("For")}</th><th></th></tr></thead><tbody>
				${d.rows.map((r) => `<tr style="${r.disabled || r.expired ? "opacity:.55" : ""}"><td><b>${esc(r.code)}</b>${r.coupon_type === "Voucher" ? ` <span class="rp-badge">${__("Voucher")}</span>` : ""}</td>
					<td>${esc(r.title || "")}</td><td>${offer_text((x) => this.fmt(x), r.discount_type, r.discount_value, r.max_discount)}${Number(r.min_bill) ? ` · ${__("min {0}", [this.fmt(r.min_bill)])}` : ""}</td>
					<td>${r.valid_from ? this.d(r.valid_from) : ""}${r.valid_to ? " – " + this.d(r.valid_to) : ""}${r.expired ? ` <span class="rp-badge bad">${__("Expired")}</span>` : ""}</td>
					<td class="r">${r.uses}${Number(r.max_uses) ? " / " + r.max_uses : ""}</td><td>${esc(r.customer || r.outlet || __("Everyone"))}</td>
					<td class="r"><button class="rp-btn sm" data-cp="${esc(r.code)}">${__("Edit")}</button></td></tr>`).join("")}</tbody></table></div>`
				: `<p class="rp-muted">${__("No coupons yet. A coupon is a code guests give at payment for a discount; vouchers for one guest are given from their profile.")}</p>`);
		$b.find(".cp-all").on("change", (e) => {
			this._cp_all = e.target.checked;
			this.master_coupons($b);
		});
		$b.on("click", "[data-cp-new]", () => this.coupon_form(null, () => this.master_coupons($b)));
		$b.on("click", "[data-cp]", (e) => this.coupon_form(d.rows.find((r) => r.code === e.currentTarget.dataset.cp), () => this.master_coupons($b)));
	},
	coupon_form(r, done) {
		r = r || { discount_type: "Percent", coupon_type: "Coupon" };
		const inp = (cls, val, type = "text", ph = "") => `<input type="${type}" class="rp-input ${cls}" value="${esc(val == null ? "" : val)}" placeholder="${esc(ph)}" style="width:100%">`;
		const m = this.modal({
			title: r.code ? __("Coupon {0}", [r.code]) : __("New coupon"),
			wide: true,
			body: `<div class="rp-grid2"><div><div class="rp-label">${__("Code")}</div>${r.code ? `<b>${esc(r.code)}</b>` : inp("cp-code", "", "text", "SAVE10")}</div>
				<div><div class="rp-label">${__("Title")}</div>${inp("cp-title", r.title)}</div></div>
				<div class="rp-grid2"><div><div class="rp-label">${__("Discount")}</div><div class="rp-grid2"><select class="rp-input cp-t"><option value="Percent" ${r.discount_type === "Percent" ? "selected" : ""}>%</option>
					<option value="Amount" ${r.discount_type === "Amount" ? "selected" : ""}>${__("Amount")}</option></select>${inp("cp-v", r.discount_value, "number")}</div></div>
				<div><div class="rp-label">${__("Maximum discount (0 = no cap)")}</div>${inp("cp-cap", r.max_discount || 0, "number")}</div></div>
				<div class="rp-grid2"><div><div class="rp-label">${__("Minimum bill")}</div>${inp("cp-min", r.min_bill || 0, "number")}</div>
				<div><div class="rp-label">${__("Valid from / to")}</div><div class="rp-grid2">${inp("cp-from", r.valid_from, "date")}${inp("cp-to", r.valid_to, "date")}</div></div></div>
				<div class="rp-grid2"><div><div class="rp-label">${__("Maximum uses (0 = unlimited)")}</div>${inp("cp-max", r.max_uses || 0, "number")}</div>
				<div><div class="rp-label">${__("Uses per guest (0 = unlimited)")}</div>${inp("cp-pc", r.max_uses_per_customer || 0, "number")}</div></div>
				<div class="rp-grid2"><div><div class="rp-label">${__("Only for guest (customer ID, optional)")}</div>${inp("cp-cu", r.customer)}</div>
				<div><div class="rp-label">${__("Only at this outlet")}</div><label class="rp-check"><input type="checkbox" class="cp-ou" ${r.outlet ? "checked" : ""}> ${esc(this.boot.outlet.outlet_name)}</label></div></div>
				<label class="rp-check"><input type="checkbox" class="cp-off" ${r.disabled ? "checked" : ""}> ${__("Switched off")}</label>`,
			footer: `<button class="rp-btn primary" data-ok>${__("Save")}</button>`,
		});
		m.$.on("click", "[data-ok]", async () => {
			const v = (s) => m.$.find(s).val();
			try {
				await this.call("crm.save_coupon", {
					code: r.code || v(".cp-code"), title: v(".cp-title"), coupon_type: r.coupon_type || "Coupon", discount_type: v(".cp-t"),
					discount_value: v(".cp-v"), max_discount: v(".cp-cap") || 0, min_bill: v(".cp-min") || 0, valid_from: v(".cp-from") || null,
					valid_to: v(".cp-to") || null, max_uses: v(".cp-max") || 0, max_uses_per_customer: v(".cp-pc") || 0, customer: v(".cp-cu") || null,
					outlet: m.$.find(".cp-ou").is(":checked") ? this.boot.outlet.name : null, disabled: m.$.find(".cp-off").is(":checked") ? 1 : 0,
				});
				m.close(true);
				done && done();
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},

	// ================================================================== masters: campaigns
	async master_campaigns($b) {
		const key = this._mkey;
		const d = await this.call("crm.list_campaigns", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", `<p class="rp-muted">${__("Run bench migrate to finish installing the CRM features.")}</p>`);
		const when = (r) => (r.trigger === "Win-back" ? __("Not seen for {0} days", [r.lapsed_days])
			: r.trigger === "One-off" ? (r.run_on ? __("On {0}", [this.d(r.run_on)]) : __("Sent by hand"))
			: Number(r.days_before) ? __("{0}: {1} days before", [__(r.trigger), r.days_before]) : __("{0}: on the day", [__(r.trigger)]));
		this.m_wrap($b, `<span class="grow"></span><button class="rp-btn primary" data-cg-new>${icon("plus")} ${__("New campaign")}</button>`,
			`<p class="rp-muted">${__("Campaigns go out every day by themselves, only to guests who agreed to offers on that channel (guest profile). Each guest gets a campaign once per occasion; with an offer, every message carries a personal one-use voucher.")}</p>
			${d.sms_ready ? "" : `<p class="rp-muted">${icon("alert")} ${__("SMS needs a gateway in ERPNext SMS Settings. Email uses the site's outgoing email account.")}</p>`}
			${d.rows.length ? `<div class="rp-scroll-x"><table class="rp-tbl"><thead><tr><th>${__("Campaign")}</th><th>${__("When")}</th><th>${__("Channel")}</th><th>${__("Offer")}</th>
				<th class="r">${__("Sent")}</th><th class="r">${__("Failed")}</th><th class="r">${__("Redeemed")}</th><th></th></tr></thead><tbody>
				${d.rows.map((r) => `<tr style="${r.enabled ? "" : "opacity:.6"}"><td><b>${esc(r.name)}</b>${r.enabled ? "" : ` <span class="rp-badge">${__("Off")}</span>`}${r.tag ? ` <span class="rp-badge">#${esc(r.tag)}</span>` : ""}</td>
					<td>${when(r)}</td><td>${esc(r.channel)}</td><td>${r.offer_discount_type ? offer_text((x) => this.fmt(x), r.offer_discount_type, r.offer_value, r.offer_max_discount) : "—"}</td>
					<td class="r">${r.sent}</td><td class="r">${r.failed}</td><td class="r">${r.redeemed}</td>
					<td class="r" style="white-space:nowrap"><button class="rp-btn sm" data-cg-pv="${esc(r.name)}">${__("Preview")}</button>
					<button class="rp-btn sm" data-cg="${esc(r.name)}">${__("Edit")}</button></td></tr>`).join("")}</tbody></table></div>`
				: `<p class="rp-muted">${__("No campaigns yet.")}</p>`}`);
		$b.on("click", "[data-cg-new]", () => this.campaign_form(null, d.tags, () => this.master_campaigns($b)));
		$b.on("click", "[data-cg]", (e) => this.campaign_form(d.rows.find((r) => r.name === e.currentTarget.dataset.cg), d.tags, () => this.master_campaigns($b)));
		$b.on("click", "[data-cg-pv]", (e) => this.campaign_preview(e.currentTarget.dataset.cgPv, () => this.master_campaigns($b)));
	},
	campaign_form(r, tags, done) {
		r = r || { trigger: "Birthday", channel: "Email", days_before: 0, lapsed_days: 60, offer_valid_days: 30,
			message: __("Happy birthday {name}! Enjoy {offer} off your next visit with code {coupon}, valid until {valid_to}.") };
		const sel = (cls, opts, val) => `<select class="rp-input ${cls}">${opts.map(([v, l]) => `<option value="${esc(v)}" ${v === (val || "") ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
		const inp = (cls, val, type = "text") => `<input type="${type}" class="rp-input ${cls}" value="${esc(val == null ? "" : val)}" style="width:100%">`;
		const m = this.modal({
			title: r.name ? r.name : __("New campaign"),
			wide: true,
			body: `${r.name ? "" : `<div class="rp-label">${__("Name")}</div>${inp("cg-n", "")}`}
				<div class="rp-grid2"><div><div class="rp-label">${__("Send to")}</div>${sel("cg-tr", [["Birthday", __("Birthdays")], ["Anniversary", __("Anniversaries")], ["Win-back", __("Guests not seen for a while")], ["One-off", __("Everyone matching, once")]], r.trigger)}</div>
				<div><div class="rp-label">${__("Channel")}</div>${sel("cg-ch", [["Email", __("Email")], ["SMS", "SMS"]], r.channel)}</div></div>
				<div class="rp-grid2"><div class="cg-w cg-w-date"><div class="rp-label">${__("Days before the date")}</div>${inp("cg-db", r.days_before, "number")}</div>
				<div class="cg-w cg-w-wb"><div class="rp-label">${__("Not seen for (days)")}</div>${inp("cg-ld", r.lapsed_days, "number")}</div>
				<div class="cg-w cg-w-one"><div class="rp-label">${__("Send on")}</div>${inp("cg-ro", r.run_on, "date")}</div>
				<div><div class="rp-label">${__("Only guests tagged")}</div><input class="rp-input cg-tag" list="cg-tags" value="${esc(r.tag || "")}" style="width:100%"><datalist id="cg-tags">${(tags || []).map((t) => `<option value="${esc(t)}">`).join("")}</datalist></div></div>
				<div class="rp-grid2"><div><div class="rp-label">${__("Minimum visits")}</div>${inp("cg-mv", r.min_visits || 0, "number")}</div>
				<div><div class="rp-label">${__("Only guests of this outlet")}</div><label class="rp-check"><input type="checkbox" class="cg-ou" ${r.outlet ? "checked" : ""}> ${esc(this.boot.outlet.outlet_name)}</label></div></div>
				<div class="rp-label" style="margin-top:8px">${__("Offer (optional): each guest gets a one-use voucher")}</div>
				<div class="rp-grid2">${sel("cg-ot", [["", __("No offer")], ["Percent", "%"], ["Amount", __("Amount")]], r.offer_discount_type)}${inp("cg-ov", r.offer_value || "", "number")}</div>
				<div class="rp-grid2"><div><div class="rp-label">${__("Maximum discount")}</div>${inp("cg-oc", r.offer_max_discount || 0, "number")}</div>
				<div><div class="rp-label">${__("Voucher valid for (days)")}</div>${inp("cg-vd", r.offer_valid_days || 30, "number")}</div></div>
				<div class="rp-label cg-subj-l">${__("Email subject")}</div>${inp("cg-sub", r.subject)}
				<div class="rp-label">${__("Message")}</div><textarea class="rp-input cg-msg" rows="4" style="width:100%">${esc(r.message || "")}</textarea>
				<small class="rp-muted">${__("You can use {name} {offer} {coupon} {valid_to} {outlet}")}</small>
				<label class="rp-check" style="margin-top:8px"><input type="checkbox" class="cg-on" ${r.enabled ? "checked" : ""}> ${__("Switched on (sends every day by itself)")}</label>`,
			footer: `<button class="rp-btn primary" data-ok>${__("Save")}</button>`,
		});
		const show = () => {
			const t = m.$.find(".cg-tr").val();
			m.$.find(".cg-w-date").toggle(t === "Birthday" || t === "Anniversary");
			m.$.find(".cg-w-wb").toggle(t === "Win-back");
			m.$.find(".cg-w-one").toggle(t === "One-off");
			m.$.find(".cg-sub, .cg-subj-l").toggle(m.$.find(".cg-ch").val() === "Email");
		};
		show();
		m.$.on("change", ".cg-tr, .cg-ch", show);
		m.$.on("click", "[data-ok]", async () => {
			const v = (s) => m.$.find(s).val();
			try {
				await this.call("crm.save_campaign", {
					campaign_name: r.name || v(".cg-n"), trigger: v(".cg-tr"), channel: v(".cg-ch"), message: v(".cg-msg"),
					enabled: m.$.find(".cg-on").is(":checked") ? 1 : 0, days_before: v(".cg-db") || 0, lapsed_days: v(".cg-ld") || 60,
					run_on: v(".cg-ro") || null, tag: v(".cg-tag"), min_visits: v(".cg-mv") || 0,
					outlet: m.$.find(".cg-ou").is(":checked") ? this.boot.outlet.name : null, subject: v(".cg-sub"),
					offer_discount_type: v(".cg-ot") || null, offer_value: v(".cg-ov") || 0, offer_max_discount: v(".cg-oc") || 0,
					offer_valid_days: v(".cg-vd") || 30,
				});
				m.close(true);
				done && done();
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},
	async campaign_preview(name, done) {
		const p = await this.call("crm.preview_campaign", { name });
		const m = this.modal({
			title: name,
			body: `<p>${__("{0} guest(s) would get it now ({1} agreed to this channel).", [p.count, p.consented])}</p>
				${p.guests.length ? `<p class="rp-muted">${p.guests.map(esc).join(", ")}${p.count > p.guests.length ? " …" : ""}</p>` : ""}
				<div class="rp-label">${__("Message")}</div><div class="rp-card-b" style="white-space:pre-wrap">${esc(p.message)}</div>`,
			footer: p.count ? `<button class="rp-btn primary" data-send>${icon("send")} ${__("Send now to {0}", [p.count])}</button>` : "",
		});
		m.$.on("click", "[data-send]", async () => {
			if (!window.confirm(__("Send to {0} guest(s) now?", [p.count]))) return;
			try {
				const r = await this.call("crm.send_campaign_now", { name });
				m.close(true);
				this.toast(__("Sent {0}, failed {1}", [r.sent, r.failed]));
				done && done();
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},

	// ================================================================== masters: feedback and complaints
	async master_feedback($b) {
		const key = this._mkey;
		const st = this._fb_status == null ? "Open" : this._fb_status;
		const d = await this.call("crm.list_feedback", { status: st || null }, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", `<p class="rp-muted">${__("Run bench migrate to finish installing the CRM features.")}</p>`);
		const stars = (n) => (n ? "★".repeat(n) + "☆".repeat(5 - n) : "");
		this.m_wrap($b, `<div class="rp-seg">${[["Open", __("Open")], ["In progress", __("In progress")], ["Resolved", __("Resolved")], ["", __("All")]]
			.map(([v, l]) => `<button class="${st === v ? "on" : ""}" data-fbst="${esc(v)}">${l}</button>`).join("")}</div>
			<span class="grow"></span><button class="rp-btn" data-fb-new>${icon("plus")} ${__("Log feedback")}</button>`,
			d.rows.length ? d.rows.map((r) => `<div class="rp-list-row" style="display:block;text-align:start">
				<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span class="rp-badge ${r.kind === "Complaint" ? "bad" : "ok"}">${esc(__(r.kind))}</span>
					<b style="color:#e0a21b">${stars(r.rating)}</b><b>${esc(r.customer_name || r.customer || r.contact || __("Guest"))}</b>
					<small class="rp-muted">${esc(String(r.creation).slice(0, 16))} · ${esc(__(r.source))}${r.bill ? " · " + esc(r.bill) : ""}</small>
					<span class="grow"></span><span class="rp-badge">${esc(__(r.status))}</span>
					${r.status !== "Resolved" ? `<button class="rp-btn sm" data-fb="${esc(r.name)}">${__("Resolve")}</button>` : ""}</div>
				${r.comment ? `<div style="margin-top:4px">${esc(r.comment)}</div>` : ""}
				${r.contact ? `<small class="rp-muted">${__("Contact")}: ${esc(r.contact)}</small>` : ""}
				${r.resolution ? `<div class="rp-muted" style="margin-top:4px">${icon("check")} ${esc(r.resolution)}${r.compensation_coupon ? ` · ${__("voucher")} <b>${esc(r.compensation_coupon)}</b>` : ""}</div>` : ""}
				</div>`).join("") : `<p class="rp-muted">${__("Nothing here.")}</p>`);
		$b.on("click", "[data-fbst]", (e) => {
			this._fb_status = e.currentTarget.dataset.fbst;
			this.master_feedback($b);
		});
		$b.on("click", "[data-fb-new]", () => this.crm_feedback_form({}));
		$b.on("click", "[data-fb]", (e) => this.feedback_resolve(d.rows.find((r) => r.name === e.currentTarget.dataset.fb), () => this.master_feedback($b)));
	},
	feedback_resolve(r, done) {
		const m = this.modal({
			title: __("Resolve · {0}", [r.customer_name || r.customer || r.name]),
			body: `${r.comment ? `<p>${esc(r.comment)}</p>` : ""}
				<div class="rp-label">${__("What was done")}</div><textarea class="rp-input fr-res" rows="3" style="width:100%">${esc(r.resolution || "")}</textarea>
				${r.customer ? `<div class="rp-label" style="margin-top:8px">${__("Sorry voucher (optional)")}</div>${this.crm_offer_inputs("fr")}` : ""}
				<div class="rp-seg" style="margin-top:10px"><button data-frs="In progress">${__("Keep open (in progress)")}</button><button class="on" data-frs="Resolved">${__("Resolved")}</button></div>`,
			footer: `<button class="rp-btn primary" data-ok>${__("Save")}</button>`,
		});
		let status = "Resolved";
		m.$.on("click", "[data-frs]", (e) => {
			status = e.currentTarget.dataset.frs;
			m.$.find("[data-frs]").each((i, el) => el.classList.toggle("on", el.dataset.frs === status));
		});
		m.$.on("click", "[data-ok]", async () => {
			try {
				const res = await this.call("crm.resolve_feedback", { name: r.name, resolution: m.$.find(".fr-res").val(), status,
					voucher_type: m.$.find(".fr-v").val() ? m.$.find("select.fr-t").val() : null,
					voucher_value: m.$.find(".fr-v").val() || 0 });
				m.close(true);
				if (res.voucher) frappe.msgprint(__("Voucher code {0} for the guest.", [`<b>${esc(res.voucher)}</b>`]));
				done && done();
			} catch (e) {
				this.toast(err_text(e));
			}
		});
	},
};
})();
