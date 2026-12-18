// Restaurant POS portal: Saudi compliance screens, mixed into the RPOS class (see page/rpos/rpos.js).
//   Masters > Saudi setup   checklist of the Saudi requirements, chart of accounts, ZATCA (Fatoora) onboarding
//   Masters > Month-end     GOSI / end-of-service accrual, VAT period close, Zakat provision, platform payouts, supplier payments
//   Masters > Wastage       spoiled / expired stock to the Food Wastage account
//   Bills > Refund          credit note + paying the money back, printed for the guest
// Server side: restaurant_pos/ksa/*.py
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const Z = "ksa.zatca_setup.";
const P = "ksa.posting.";
const BADGE = { ok: ["ok", "check", "Done"], warn: ["warn", "alert", "Check"], todo: ["bad", "x", "To do"] };
const AREA = {
	zatca: "1. ZATCA e-invoicing (Phase 2)", receipt: "2. Tax invoice receipt", accounts: "3. Chart of accounts",
	opening: "4. Opening balances", posting: "5. Automatic posting",
};

function ks_style() {
	if (document.getElementById("rp-ks-css")) return;
	const st = document.createElement("style");
	st.id = "rp-ks-css";
	st.textContent = `
		.ks-page { max-inline-size: 1180px; }
		.ks-steps { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 0; margin: 4px 0 18px; counter-reset: ks; }
		.ks-step { position: relative; padding: 0 8px; text-align: center; }
		.ks-step::before { content: ""; position: absolute; inset-block-start: 15px; inset-inline-start: calc(-50% + 18px); inline-size: calc(100% - 36px); block-size: 2px; background: var(--rp-line); }
		.ks-step:first-child::before { display: none; }
		.ks-step.done::before, .ks-step.cur::before { background: var(--rp-green); }
		.ks-dot { position: relative; z-index: 1; display: inline-flex; align-items: center; justify-content: center; inline-size: 32px; block-size: 32px; border-radius: 50%;
			background: var(--rp-surface); border: 2px solid var(--rp-line-2); color: var(--rp-muted); font-weight: 700; font-size: 13px; }
		.ks-dot svg { inline-size: 16px; block-size: 16px; }
		.ks-step.done .ks-dot { background: var(--rp-green); border-color: var(--rp-green); color: #fff; }
		.ks-step.cur .ks-dot { border-color: var(--rp-brand); color: var(--rp-brand); box-shadow: 0 0 0 4px var(--rp-brand-soft); }
		.ks-step .t { display: block; margin-top: 8px; font-weight: 600; font-size: 13px; color: var(--rp-ink); }
		.ks-step .d { display: block; margin-top: 2px; font-size: 12px; color: var(--rp-muted); line-height: 1.35; }
		.ks-step .s { display: inline-block; margin-top: 6px; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .4px; color: var(--rp-muted); }
		.ks-step.done .s { color: var(--rp-green); }
		.ks-step.cur .s { color: var(--rp-brand); }
		.ks-now { border: 1px solid var(--rp-line); border-radius: var(--rp-radius); padding: 16px 18px; background: #fbfcfa; }
		.ks-now h4 { margin: 0 0 6px; font-size: 15px; }
		.ks-now p { margin: 0 0 10px; color: var(--rp-ink-2); }
		.ks-now .acts { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 12px; }
		.ks-alert { display: flex; gap: 10px; align-items: flex-start; padding: 10px 12px; border-radius: 10px; background: var(--rp-gold-soft); color: #7a5208; font-size: 13px; line-height: 1.45; margin: 0 0 4px; }
		.ks-alert svg { flex: 0 0 auto; inline-size: 18px; block-size: 18px; margin-top: 1px; }
		.ks-more { margin-top: 14px; }
		.ks-more summary { cursor: pointer; font-weight: 600; color: var(--rp-ink-2); padding: 6px 0; }
		.ks-more .rp-grid3 { margin-top: 10px; }
		.ks-list .ks-area td { background: var(--rp-sunk); font-size: 12px; font-weight: 700; letter-spacing: .4px; text-transform: uppercase; color: var(--rp-ink-2); padding-block: 8px; }
		.ks-list td { vertical-align: middle; }
		.ks-list td small { display: block; color: var(--rp-muted); font-size: 12px; margin-top: 2px; }
		.ks-list td.st { inline-size: 110px; text-align: end; }
		.ks-prog { display: flex; align-items: center; gap: 10px; color: var(--rp-muted); font-size: 13px; }
		.ks-bar { inline-size: 140px; block-size: 6px; border-radius: 99px; background: var(--rp-sunk); overflow: hidden; }
		.ks-bar i { display: block; block-size: 100%; background: var(--rp-green); }
		@media (max-width: 900px) {
			.ks-steps { grid-template-columns: repeat(3, minmax(0, 1fr)); row-gap: 18px; }
			.ks-step:nth-child(4)::before { display: none; }
		}
	`;
	document.head.appendChild(st);
}

window.RPOSKsa = {
	// ================================================================== Saudi setup
	async master_saudi($b) {
		const s = await this.call(Z + "get_state", {}, false);
		if (this._mkey !== "saudi" || !$b.closest("body").length) return;
		this.$ks = $b;
		this._ks = s;
		ks_style();
		$b.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="ks-page"><div class="ks-z"></div><div class="ks-c" style="margin-top:16px"></div></div></div>`);
		$b.on("click", "[data-ks]", (e) => this["ks_" + e.currentTarget.dataset.ks](e.currentTarget));
		this.ks_draw();
	},
	ks_draw() {
		const s = this._ks;
		const z = s.zatca || {};
		const groups = {};
		const list = s.checklist || [];
		list.forEach((c) => (groups[c.area] = groups[c.area] || []).push(c));
		const done = list.filter((c) => c.state === "ok").length;
		const pct = list.length ? Math.round((done / list.length) * 100) : 0;
		// the ZATCA server is shown on the ZATCA card, so it is not repeated on every row
		const detail = (c) => (c.detail && c.detail !== z.server ? `<small>${esc(c.detail)}</small>` : "");
		this.$ks.find(".ks-c").html(`<div class="rp-card"><div class="rp-card-h"><h3>${__("Saudi requirements checklist")}</h3>
			<div class="acts"><span class="ks-prog"><span class="ks-bar"><i style="width:${pct}%"></i></span>${__("{0} of {1} done", [done, list.length])}</span>
			<button class="rp-btn" data-ks="accounts">${icon("layers")} ${__("Set up Saudi chart of accounts")}</button>
			<button class="rp-btn ghost icon" data-ks="refresh" title="${__("Check again")}">${icon("refresh")}</button></div></div>
			<table class="rp-tbl ks-list"><tbody>${Object.entries(groups).map(([area, rows]) => `<tr class="ks-area"><td colspan="2">${esc(__(AREA[area] || area))}</td></tr>
				${rows.map((c) => { const [cls, ic, lab] = BADGE[c.state] || BADGE.todo;
					return `<tr><td>${esc(c.label)}${detail(c)}</td><td class="st"><span class="rp-badge ${cls}">${icon(ic)} ${__(lab)}</span></td></tr>`; }).join("")}`).join("")}
			</tbody></table></div>`);
		this.$ks.find(".ks-z").html(this.ks_zatca_html(z, s));
	},
	ks_zatca_html(z, s) {
		if (!z.installed) return `<div class="rp-card"><div class="rp-card-b">${__("Install the KSA Compliance app (ZATCA e-invoicing) on this site first.")}</div></div>`;
		const st = z.steps || {};
		const step = z.step || 1;
		const steps = [
			["details", __("Seller details"), __("VAT number, CR and national address")],
			["cli", __("ZATCA tool"), __("Signing tool, installed once per server")],
			["compliance_csid", __("Compliance CSID"), __("OTP from the Fatoora portal")],
			["compliance_check", __("Compliance checks"), __("Test invoices, credit and debit notes")],
			["production_csid", __("Production CSID"), __("OTP again")],
			["enabled", __("Go live"), __("Sign, report (B2C) and clear (B2B)")],
		];
		const a = z.address || {};
		const server = z.server || "Sandbox";
		const otp_hint = server === "Sandbox" ? __("Sandbox: the OTP is 123345.") : __("Fatoora portal ({0}) > Onboard new solution unit / device > Generate OTP. It is valid for one hour.", [server]);
		const cr = z.compliance_result;
		const form = `<div class="rp-grid3">
				<div class="rp-field"><label>${__("Seller name (as registered)")}</label><input class="kz" data-k="seller_name" value="${esc(z.seller_name || s.company)}"></div>
				<div class="rp-field"><label>${__("VAT number (15 digits)")}</label><input class="kz" data-k="vat" inputmode="numeric" maxlength="15" value="${esc(z.vat || "")}"></div>
				<div class="rp-field"><label>${__("Commercial Registration (CR)")}</label><input class="kz" data-k="cr" value="${esc(z.cr || "")}"></div>
				<div class="rp-field"><label>${__("Building number (4 digits)")}</label><input class="kz" data-k="building" maxlength="4" value="${esc(a.building || "")}"></div>
				<div class="rp-field"><label>${__("Street")}</label><input class="kz" data-k="street" value="${esc(a.street || "")}"></div>
				<div class="rp-field"><label>${__("District")}</label><input class="kz" data-k="district" value="${esc(a.district || "")}"></div>
				<div class="rp-field"><label>${__("City")}</label><input class="kz" data-k="city" value="${esc(a.city || "")}"></div>
				<div class="rp-field"><label>${__("Postal code (5 digits)")}</label><input class="kz" data-k="postal" maxlength="5" value="${esc(a.postal || "")}"></div>
				<div class="rp-field"><label>${__("Additional number")}</label><input class="kz" data-k="additional" value="${esc(a.additional || "")}"></div>
				<div class="rp-field"><label>${__("Unit (branch / device) name")}</label><input class="kz" data-k="unit" value="${esc(z.unit || s.outlet)}"></div>
				<div class="rp-field"><label>${__("ZATCA server")}</label><select class="kz" data-k="server">${["Sandbox", "Simulation", "Production"].map((v) => `<option ${v === server ? "selected" : ""}>${v}</option>`).join("")}</select></div>
				<div class="rp-field"><label>${__("Invoices")}</label><select class="kz" data-k="mode">${[["Let the system decide (both)", __("B2C simplified and B2B standard")], ["Simplified Tax Invoices", __("Only B2C (simplified)")], ["Standard Tax Invoices", __("Only B2B (standard)")]].map(([v, l]) => `<option value="${v}" ${v === (z.mode || "Let the system decide (both)") ? "selected" : ""}>${l}</option>`).join("")}</select></div>
			</div><button class="rp-btn primary" data-ks="details">${__("Save seller details")}</button>`;
		const action = {
			1: form,
			2: `<p>${__("Downloads ZATCA's signing tool and a Java runtime into the bench (about 100 MB, once per server).")}</p><div class="acts"><button class="rp-btn primary" data-ks="cli">${__("Install ZATCA tool")}</button><button class="rp-btn" data-ks="refresh">${icon("refresh")} ${__("Check again")}</button></div>`,
			3: `<p class="rp-muted">${otp_hint}</p><div class="rp-toolbar"><input class="kz-otp rp-input" placeholder="OTP" inputmode="numeric" style="max-width:160px"><button class="rp-btn primary" data-ks="onboard">${__("Get compliance CSID")}</button></div>`,
			4: `<p>${__("Sends a simplified and a standard invoice, credit note and debit note to ZATCA's compliance API. Takes about a minute; nothing stays in the accounts.")}</p>
				<div class="ks-alert">${icon("alert")}<span><b>${__("Run this when the restaurant is closed.")}</b> ${__("While ZATCA answers, other users' bills and purchases can wait. If ZATCA is busy (rate limit), a check fails; just run it again a few minutes later.")}</span></div>
				<div class="acts"><button class="rp-btn primary" data-ks="compliance">${icon("send")} ${__("Run compliance checks")}</button><button class="rp-btn" data-ks="refresh">${icon("refresh")} ${__("Check again")}</button></div>`,
			5: `<p class="rp-muted">${otp_hint}</p><div class="rp-toolbar"><input class="kz-otp rp-input" placeholder="OTP" inputmode="numeric" style="max-width:160px"><button class="rp-btn primary" data-ks="production">${__("Get production CSID")}</button></div>`,
			6: `<p>${__("From now on every bill is signed when it is paid; simplified (B2C) invoices are reported and standard (B2B) invoices are cleared by ZATCA. Paid invoices can no longer be cancelled: refunds make credit notes.")}</p><button class="rp-btn green big" data-ks="enable">${icon("check")} ${__("Enable e-invoicing")}</button>`,
			7: `<p>${icon("check")} ${__("E-invoicing is live on {0}.", [esc(server)])}</p><button class="rp-btn danger" data-ks="disable">${__("Pause e-invoicing")}</button>`,
		}[step];
		const counts = Object.entries(z.invoices || {});
		return `<div class="rp-card"><div class="rp-card-h"><h3>${__("ZATCA e-invoicing (Fatoora, Phase 2)")}</h3><div class="acts">${z.server ? `<span class="rp-badge info">${esc(z.server)}</span>` : ""}</div></div><div class="rp-card-b">
			<div class="ks-steps">${steps.map(([k, t, d], i) => {
				const n = i + 1;
				const cls = st[k] ? "done" : n === step ? "cur" : "";
				const lab = st[k] ? __("Done") : n === step ? __("Current step") : __("Pending");
				return `<div class="ks-step ${cls}"><span class="ks-dot">${st[k] ? icon("check") : n}</span><span class="t">${t}</span><span class="d">${d}</span><span class="s">${lab}</span></div>`;
			}).join("")}</div>
			<div class="ks-now">${step <= 6 ? `<h4>${__("Step {0}: {1}", [step, steps[step - 1][1]])}</h4>` : ""}${action}</div>
			${cr ? `<div style="margin-top:12px"><b>${__("Last compliance check")}</b> <small class="rp-muted">${esc(cr.at || "")} ${esc(cr.server || "")}</small>
				${cr.error ? `<p class="rp-muted">${icon("alert")} ${esc(cr.error)}</p>` : ""}
				<table class="rp-tbl"><tbody>${Object.entries(cr.results || {}).map(([t, r]) => `<tr><td><b>${esc(t)}</b></td><td>${__("Invoice")}: ${esc(r.invoice)}</td><td>${__("Credit note")}: ${esc(r.credit_note)}</td><td>${__("Debit note")}: ${esc(r.debit_note)}</td></tr>`).join("")}</tbody></table></div>` : ""}
			${step > 1 && step < 7 && !st.production_csid ? `<details class="ks-more"><summary>${__("Seller details (VAT, CR, address)")}</summary>${form}</details>` : ""}
			${counts.length ? `<div style="margin-top:12px"><b>${__("E-invoices")}</b> ${counts.map(([k, n]) => `<span class="rp-badge ${/Accepted|Cleared|Reported/.test(k) ? "ok" : /Reject/.test(k) ? "bad" : "info"}">${esc(k)}: ${n}</span>`).join(" ")}
				${z.late_24h ? `<span class="rp-badge bad">${icon("alert")} ${__("{0} older than 24 hours, not reported", [z.late_24h])}</span>` : ""}</div>` : ""}
		</div></div>`;
	},
	async ks_refresh() {
		this._ks = await this.call(Z + "get_state", {}, false);
		this.ks_draw();
	},
	async ks_accounts() {
		const r = await this.call(Z + "run_setup_accounts", {});
		this._ks.checklist = r.checklist;
		this.ks_draw();
		frappe.msgprint({ title: __("Saudi chart of accounts"), indicator: "green",
			message: r.log.length ? `<ul>${r.log.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : __("Everything was already in place.") });
	},
	async ks_zatca(action, extra = {}) {
		const r = await this.call(Z + "zatca_action", Object.assign({ action }, extra));
		this._ks.zatca = r.zatca;
		await this.ks_refresh();
		return r;
	},
	async ks_details() {
		const data = { address: {} };
		this.$ks.find(".kz").each((i, el) => {
			const k = el.dataset.k;
			if (["building", "street", "district", "city", "postal", "additional"].includes(k)) data.address[k] = el.value;
			else data[k] = el.value;
		});
		await this.ks_zatca("details", { data });
		this.toast(__("Seller details saved"));
	},
	async ks_cli() {
		await this.ks_zatca("cli");
		this.toast(__("Installing the ZATCA tool in the background. Check again in a few minutes."));
	},
	async ks_onboard() {
		await this.ks_zatca("onboard", { otp: this.$ks.find(".kz-otp").val() });
	},
	async ks_compliance() {
		await this.ks_zatca("compliance");
		this.toast(__("Compliance checks are running. Check again in a minute."));
	},
	async ks_production() {
		await this.ks_zatca("production", { otp: this.$ks.find(".kz-otp").val() });
	},
	async ks_enable() {
		if (!(await this.confirm(__("Enable ZATCA e-invoicing? Paid invoices can then no longer be cancelled, only refunded with a credit note.")))) return;
		await this.ks_zatca("enable");
	},
	async ks_disable() {
		if (!(await this.confirm(__("Pause e-invoicing? Bills will not be signed or reported to ZATCA until it is enabled again.")))) return;
		await this.ks_zatca("disable");
	},

	// ================================================================== Month-end
	async master_monthend($b, month) {
		const s = await this.call(P + "month_end_state", month ? { month } : {}, false);
		if (this._mkey !== "monthend" || !$b.closest("body").length) return;
		const pr = s.payroll;
		const ym = s.month.slice(0, 7);
		const opts = (list) => list.map((m) => `<option>${esc(m)}</option>`).join("");
		$b.html(`<div class="rp-scroll rp-pad" style="flex:1">
			<div class="rp-card"><div class="rp-card-h"><h3>${__("GOSI and end-of-service accrual")}</h3><div class="acts"><input type="month" class="rp-input me-month" value="${ym}" style="width:auto"></div></div>
				<table class="rp-tbl"><thead><tr><th>${__("Staff")}</th><th class="r">${__("Monthly wage")}</th><th class="r">${__("Years")}</th><th class="r">${__("GOSI (employer)")}</th><th class="r">${__("End of service")}</th></tr></thead><tbody>
				${pr.lines.map((l) => `<tr><td>${esc(l.name)}</td><td class="r">${this.fmt(l.wage)}</td><td class="r">${l.years}</td><td class="r">${this.fmt(l.gosi)}</td><td class="r">${this.fmt(l.eosb)}</td></tr>`).join("")
					|| `<tr><td colspan="5" class="rp-empty">${__("No staff with a monthly wage. Set wages on Management > Users & staff.")}</td></tr>`}
				<tr class="pl-t"><td colspan="3">${__("Total")}</td><td class="r">${this.fmt(pr.gosi)}</td><td class="r">${this.fmt(pr.eosb)}</td></tr></tbody></table>
				<div class="rp-card-b">${pr.posted ? `<span class="rp-badge ok">${icon("check")} ${__("Posted")} ${esc(pr.posted)}</span>`
					: `<button class="rp-btn primary" data-me="payroll" ${pr.lines.length ? "" : "disabled"}>${__("Post accrual for {0}", [ym])}</button>`}
				<small class="rp-muted"> ${__("GOSI at the rates in Settings; end of service per Labor Law art. 84 (half a month per year for 5 years, a full month after).")}</small></div></div>

			<div class="rp-card" style="margin-top:16px"><div class="rp-card-h"><h3>${__("Close a VAT period")}</h3></div><div class="rp-card-b">
				<p class="rp-muted">${__("After filing the VAT return (Reports > VAT return), move the period's output and input VAT into VAT Payable to ZATCA. Pay ZATCA from that account.")}
				${s.last_vat ? `<br>${__("Last closed")}: ${esc(s.last_vat.user_remark || "")}` : ""}</p>
				<div class="rp-toolbar"><input type="date" class="rp-input me-vf" style="width:auto"> - <input type="date" class="rp-input me-vt" style="width:auto">
				<button class="rp-btn primary" data-me="vat">${__("Close VAT period")}</button></div></div></div>

			<div class="rp-card" style="margin-top:16px"><div class="rp-card-h"><h3>${__("Zakat provision")}</h3></div><div class="rp-card-b">
				<p class="rp-muted">${__("At year end: Zakat expense / Zakat payable, for the amount of the Zakat report (leave the amount empty) or the amount your accountant gives.")}</p>
				<div class="rp-toolbar"><input type="date" class="rp-input me-zf" style="width:auto"> - <input type="date" class="rp-input me-zt" style="width:auto">
				<input type="number" class="rp-input me-za" placeholder="${__("Amount (optional)")}" style="max-width:180px"><button class="rp-btn primary" data-me="zakat">${__("Book Zakat provision")}</button></div></div></div>

			<div class="rp-card" style="margin-top:16px"><div class="rp-card-h"><h3>${__("Delivery platform payouts")}</h3></div>
				<table class="rp-tbl"><thead><tr><th>${__("Platform")}</th><th class="r">${__("Commission %")}</th><th class="r">${__("Owes you")}</th><th></th></tr></thead><tbody>
				${s.platforms.map((p) => `<tr><td><b>${esc(p.name)}</b></td><td class="r">${p.commission_percent}</td><td class="r">${this.fmt(p.due)}</td>
					<td class="r"><button class="rp-btn sm" data-pp="${esc(p.customer)}">${__("Record payout")}</button></td></tr>`).join("") || `<tr><td colspan="4" class="rp-empty">${__("No delivery platforms on this outlet")}</td></tr>`}</tbody></table></div>

			<div class="rp-card" style="margin-top:16px"><div class="rp-card-h"><h3>${__("Supplier payments")}</h3></div>
				<table class="rp-tbl"><thead><tr><th>${__("Supplier")}</th><th class="r">${__("Open invoices")}</th><th class="r">${__("Due")}</th><th></th></tr></thead><tbody>
				${s.suppliers.map((p) => `<tr><td><b>${esc(p.supplier_name || p.supplier)}</b></td><td class="r">${p.invoices}</td><td class="r">${this.fmt(p.due)}</td>
					<td class="r"><button class="rp-btn sm" data-sp="${esc(p.supplier)}" data-due="${p.due}">${__("Pay")}</button></td></tr>`).join("") || `<tr><td colspan="4" class="rp-empty">${__("Nothing owed to suppliers")}</td></tr>`}</tbody></table></div>
		</div>`);
		$b.on("change", ".me-month", (e) => this.master_monthend($b.off(), e.target.value + "-01"));
		$b.on("click", "[data-me=payroll]", async () => {
			const r = await this.call(P + "accrue_payroll", { month: s.month });
			this.toast(__("Accrual posted: {0}", [r.journal_entry]));
			this.master_monthend($b.off(), s.month);
		});
		$b.on("click", "[data-me=vat]", async () => {
			const f = $b.find(".me-vf").val(), t = $b.find(".me-vt").val();
			if (!f || !t) return this.toast(__("Choose the VAT period"));
			if (!(await this.confirm(__("Close VAT from {0} to {1}?", [this.d(f), this.d(t)])))) return;
			const r = await this.call(P + "close_vat", { from_date: f, to_date: t });
			frappe.msgprint({ title: __("VAT period closed"), message: __("Output {0}, input {1}, net {2} ({3})", [this.fmt(r.output), this.fmt(r.input), this.fmt(r.net), r.journal_entry]) });
		});
		$b.on("click", "[data-me=zakat]", async () => {
			const f = $b.find(".me-zf").val(), t = $b.find(".me-zt").val();
			if (!f || !t) return this.toast(__("Choose the Zakat year"));
			const r = await this.call(P + "provide_zakat", { from_date: f, to_date: t, amount: $b.find(".me-za").val() });
			frappe.msgprint({ title: __("Zakat provision"), message: __("{0} booked ({1})", [this.fmt(r.amount), r.journal_entry]) });
		});
		$b.on("click", "[data-pp]", (e) => {
			const p = s.platforms.find((x) => x.customer === e.currentTarget.dataset.pp);
			const m = this.modal({
				title: __("Payout from {0}", [p.name]),
				body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Amount received in the bank")}</label><input type="number" class="pp-r" step="any"></div>
					<div class="rp-field"><label>${__("Commission kept (before VAT)")}</label><input type="number" class="pp-c" step="any"></div>
					<div class="rp-field"><label>${__("Received into")}</label><select class="pp-m">${opts(s.bank_modes.length ? s.bank_modes : s.modes)}</select></div>
					<div class="rp-field"><label>${__("Statement / reference")}</label><input class="pp-ref"></div></div>
					<label><input type="checkbox" class="pp-v" checked> ${__("The platform charged 15% VAT on its commission (claimable input VAT)")}</label>`,
				footer: `<button class="rp-btn primary" data-ok>${__("Post payout")}</button>`,
			});
			m.$.on("click", "[data-ok]", async () => {
				const je = await this.call(P + "settle_platform", { customer: p.customer, received: m.$.find(".pp-r").val() || 0, commission: m.$.find(".pp-c").val() || 0,
					mode_of_payment: m.$.find(".pp-m").val(), vat_on_commission: m.$.find(".pp-v").is(":checked") ? 1 : 0, reference: m.$.find(".pp-ref").val() });
				m.close(true);
				this.toast(__("Payout posted: {0}", [je]));
				this.master_monthend($b.off(), s.month);
			});
		});
		$b.on("click", "[data-sp]", (e) => {
			const sup = e.currentTarget.dataset.sp;
			const m = this.modal({
				title: __("Pay {0}", [sup]),
				body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Amount")}</label><input type="number" class="sp-a" step="any" value="${esc(e.currentTarget.dataset.due)}"></div>
					<div class="rp-field"><label>${__("Paid from")}</label><select class="sp-m">${opts([...new Set([...s.modes, ...s.bank_modes])])}</select></div>
					<div class="rp-field"><label>${__("Reference")}</label><input class="sp-ref"></div></div>
					<p class="rp-muted">${__("Allocated to the oldest open invoices first.")}</p>`,
				footer: `<button class="rp-btn primary" data-ok>${__("Post payment")}</button>`,
			});
			m.$.on("click", "[data-ok]", async () => {
				const pe = await this.call(P + "pay_supplier", { supplier: sup, amount: m.$.find(".sp-a").val(), mode_of_payment: m.$.find(".sp-m").val(), reference: m.$.find(".sp-ref").val() });
				m.close(true);
				this.toast(__("Payment posted: {0}", [pe]));
				this.master_monthend($b.off(), s.month);
			});
		});
	},

	// ================================================================== Wastage
	async master_wastage($b) {
		const [mats, rows] = await Promise.all([this.call("purchasing.list_materials", {}, false), this.call(P + "wastage_list", {}, false)]);
		if (this._mkey !== "wastage" || !$b.closest("body").length) return;
		const list = (mats.materials || mats || []).filter((m) => !m.disabled);
		const reasons = [__("Expired"), __("Spoiled"), __("Dropped / damaged"), __("Over-production"), __("Quality check failed")];
		const line = () => `<div class="rp-toolbar wl"><select class="rp-input w-i" style="max-width:320px"><option value="">${__("Material")}</option>${list.map((m) => `<option value="${esc(m.item || m.name)}">${esc(m.item_name)} (${esc(m.uom || "")})</option>`).join("")}</select>
			<input type="number" class="rp-input w-q" min="0" step="any" placeholder="${__("Qty")}" style="max-width:120px"><button class="rp-btn ghost sm" data-wdel>${icon("x")}</button></div>`;
		$b.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-card"><div class="rp-card-h"><h3>${__("Record wastage")}</h3></div><div class="rp-card-b">
			<p class="rp-muted">${__("Takes the stock out of the outlet's store at its value and books it to the Food Wastage expense. Dishes voided after the kitchen got them are recorded automatically from their recipe.")}</p>
			<div class="w-lines">${line()}</div><button class="rp-btn ghost" data-wadd>${icon("plus")} ${__("Add line")}</button>
			<div class="rp-grid2" style="margin-top:10px"><div class="rp-field"><label>${__("Reason")}</label><select class="w-r">${reasons.map((r) => `<option>${esc(r)}</option>`).join("")}</select></div>
			<div class="rp-field"><label>${__("Note")}</label><input class="w-n"></div></div>
			<button class="rp-btn primary" data-wpost>${icon("trash")} ${__("Post wastage")}</button></div></div>
			<div class="rp-card" style="margin-top:16px"><div class="rp-card-h"><h3>${__("Recent wastage")}</h3></div>
			<table class="rp-tbl"><thead><tr><th>${__("Date")}</th><th>${__("Entry")}</th><th>${__("Items")}</th><th>${__("Reason")}</th><th class="r">${__("Value")}</th></tr></thead><tbody>
			${rows.map((r) => `<tr><td>${esc(this.d(r.posting_date))}</td><td>${esc(r.name)}</td><td>${esc(r.items || "")}</td><td class="rp-muted">${esc((r.remarks || "").slice(0, 80))}</td><td class="r">${this.fmt(r.value)}</td></tr>`).join("")
				|| `<tr><td colspan="5" class="rp-empty">${__("No wastage recorded")}</td></tr>`}</tbody></table></div></div>`);
		$b.on("click", "[data-wadd]", () => $b.find(".w-lines").append(line()));
		$b.on("click", "[data-wdel]", (e) => $(e.currentTarget).closest(".wl").remove());
		$b.on("click", "[data-wpost]", async () => {
			const items = $b.find(".wl").toArray().map((el) => ({ item_code: $(el).find(".w-i").val(), qty: $(el).find(".w-q").val() })).filter((x) => x.item_code && Number(x.qty) > 0);
			if (!items.length) return this.toast(__("Choose a material and quantity"));
			const r = await this.call(P + "log_wastage", { items, reason: $b.find(".w-r").val(), note: $b.find(".w-n").val() });
			this.toast(__("Wastage posted: {0} ({1})", [r.stock_entry, this.fmt(r.value)]));
			this.master_wastage($b.off());
		});
	},

	// ================================================================== Refund (credit note)
	async refund_dialog(bill, done) {
		const info = await this.call(P + "refund_info", { token: this.tok(), bill });
		const left = info.lines.filter((l) => l.left > 0);
		if (!left.length) return this.toast(__("This bill is already fully refunded"));
		const modes = [...new Set([...(info.modes || []), ...(info.outlet_modes || [])])];
		const m = this.modal({
			title: __("Refund {0}", [bill]),
			wide: true,
			body: `<p class="rp-muted">${__("Makes a credit note against invoice {0} (ZATCA: إشعار دائن) and pays the money back.", [esc(info.invoice)])}
				${info.refunded ? __("Already refunded: {0}", [this.fmt(info.refunded)]) : ""}</p>
				<table class="rp-tbl"><thead><tr><th>${__("Line")}</th><th class="r">${__("Rate")}</th><th class="r">${__("Can refund")}</th><th class="r">${__("Refund qty")}</th></tr></thead><tbody>
				${left.map((l) => `<tr><td>${esc(l.item_name)}</td><td class="r">${this.fmt(l.rate)}</td><td class="r">${l.left}</td>
					<td class="r"><input type="number" min="0" max="${l.left}" step="any" data-rf="${esc(l.row)}" value="${l.left}" style="max-width:90px"></td></tr>`).join("")}</tbody></table>
				<div class="rp-grid2" style="margin-top:10px"><div class="rp-field"><label>${__("Pay back by")}</label>
					${info.on_credit ? `<input disabled value="${__("Reduces the customer's balance (bill on credit)")}">` : `<select class="rf-m">${modes.map((x) => `<option>${esc(x)}</option>`).join("")}</select>`}</div>
				<div class="rp-field"><label>${__("Reason")}</label><input class="rf-r" list="rf-reasons"><datalist id="rf-reasons">${[__("Food quality"), __("Wrong order"), __("Guest left before eating"), __("Charged twice"), __("Void after payment")].map((r) => `<option>${esc(r)}</option>`).join("")}</datalist></div></div>`,
			footer: `<button class="rp-btn danger big" data-ok>${__("Refund")}</button>`,
		});
		m.$.on("click", "[data-ok]", async () => {
			const reason = (m.$.find(".rf-r").val() || "").trim();
			if (!reason) return this.toast(__("Please enter a reason"));
			const rows = m.$.find("[data-rf]").toArray().map((el) => ({ row: el.dataset.rf, qty: Number(el.value) || 0 })).filter((r) => r.qty > 0);
			if (!rows.length) return this.toast(__("Choose what to refund"));
			const all = rows.length === left.length && rows.every((r) => r.qty === left.find((l) => l.row === r.row).left);
			let pin = "";
			try {
				pin = await this.manager_pin(__("refund"));
			} catch (e) {
				return;
			}
			const b = await this.call(P + "refund_bill", { token: this.tok(), bill, reason, rows: all ? [] : rows,
				mode_of_payment: m.$.find(".rf-m").val() || null, manager_pin: pin });
			m.close(true);
			const cn = ((b.ksa || {}).credit_notes || []).slice(-1)[0];
			this.toast(__("Refunded: credit note {0}", [cn ? cn.invoice : ""]));
			if (cn) this.print_html(`<div class="rc">${this.credit_note_html(b, cn)}</div>`, window.RP_RECEIPT_CSS || "");
			done && done(b);
		});
	},
};
})();
