// Restaurant POS portal: Shift drawer count, variance approval, card terminals and payment links. Mixed into the RPOS class (see page/rpos/rpos.js).
// Server side: restaurant_pos/shifts.py (shift close), restaurant_pos/terminals (card terminals, batch matching),
// restaurant_pos/moyasar/links.py (sending payment links).
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const r2 = (v) => Math.round((Number(v) || 0) * 100) / 100;
const TERMINALS = ["Geidea", "Network International", "Mada (other bank)", "Other"];

// small styles of this file only (rpos.css is shared); logical properties so Arabic (RTL) mirrors correctly
function style_once() {
	if (document.getElementById("rp-cash-css")) return;
	const st = document.createElement("style");
	st.id = "rp-cash-css";
	st.textContent = `
		.rp-cc-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; margin: 8px 0 12px; }
		.rp-cc-grid label { display: flex; align-items: center; gap: 6px; padding: 6px 8px; border: 1px solid var(--rp-line, #ddd); border-radius: 8px; }
		.rp-cc-grid label b { min-inline-size: 48px; text-align: end; }
		.rp-cc-grid input { inline-size: 64px; }
		.rp-cc-row { display: flex; align-items: center; gap: 10px; padding: 8px 0; border-block-end: 1px solid var(--rp-line, #eee); }
		.rp-cc-row .nm { flex: 1; font-weight: 600; }
		.rp-cc-row .ex { min-inline-size: 150px; }
		.rp-cc-row input { inline-size: 140px; }
		.rp-cc-tot { text-align: end; font-weight: 600; margin-block-start: 4px; }
		.rp-term { display: flex; gap: 6px; flex-wrap: wrap; }
		.rp-term input { inline-size: 120px; }
		.rp-recon .cp-tools { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 12px; margin-block-end: 12px; }
		.rp-recon .cp-tools .rp-field { margin: 0; }
		.rp-recon .cp-tools select { min-inline-size: 180px; }
		.rp-recon .cp-pick { cursor: pointer; max-inline-size: 260px; }
		.rp-recon .cp-fname { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.rp-recon .cp-go { margin-inline-start: auto; }
		.rp-recon textarea { display: block; inline-size: 100%; box-sizing: border-box; min-block-size: 140px; font-family: monospace; resize: vertical; }
		.rp-recon .ok { color: #0e7a3c; } .rp-recon .bad { color: #b42318; }
	`;
	document.head.appendChild(st);
}

window.RPOSCash = {
	// ------------------------------------------------------------ shift open / close (replaces the class version)
	async a_shift() {
		style_once();
		if (!this.boot.shift) {
			const v = await this.number_prompt(__("Open shift: cash in drawer"), 0);
			if (v == null) return;
			this.boot.shift = await this.call("open_shift", { token: this.tok(), opening_cash: v });
			this.toast(__("Shift opened"));
			return this.screen === "order" ? this.render_order() : this.screen === "bills" ? this.go_bills() : this.go_tables();
		}
		const s = await this.call("shift_summary");
		this.shift_close_modal(s);
	},

	shift_close_modal(s) {
		const counted = s.expected.filter((e) => e.count);
		const auto = s.expected.filter((e) => !e.count);
		const cash = counted.find((e) => e.kind === "cash");
		const denoms = s.denominations || [];
		const pieces = {}; // denomination -> pieces (cash drawer)
		const exp = (e) => (s.blind ? `<span class="ex rp-muted">${__("Blind count")}</span>`
			: `<span class="ex rp-muted">${__("Expected")} ${this.fmt(e.expected_amount)}</span>`);
		const cash_total = () => r2(Object.entries(pieces).reduce((t, [d, q]) => t + Number(d) * (Number(q) || 0), 0));
		const m = this.modal({
			title: __("Close shift {0}", [s.name]),
			wide: true,
			body: `<div class="rp-kpis"><div class="rp-kpi"><small>${__("Opened")}</small><b style="font-size:15px">${this.d_dt(s.opening_time)}</b></div>
				<div class="rp-kpi"><small>${__("Bills")}</small><b>${s.bill_count}</b></div>
				${s.blind ? "" : `<div class="rp-kpi"><small>${__("Sales")}</small><b>${this.fmt(s.total_sales)}</b></div>
				<div class="rp-kpi"><small>${__("Refunds paid out")}</small><b>${this.fmt(s.refunds)}</b></div>
				${Number(s.cash_movements) ? `<div class="rp-kpi"><small>${__("Petty cash (net)")}</small><b>${this.fmt(s.cash_movements)}</b></div>` : ""}`}
				<div class="rp-kpi"><small>${__("Opening cash")}</small><b>${this.fmt(s.opening_cash)}</b></div>
				${s.cash_in || s.cash_out ? `<div class="rp-kpi"><small>${__("Cash in")} / ${__("Cash out")}</small><b>${this.fmt(s.cash_in)} / ${this.fmt(s.cash_out)}</b></div>` : ""}</div>
				<p class="rp-muted">${s.blind ? __("Count the money for each payment method. The expected amounts are shown after the shift is closed.")
					: __("Count the money for each payment method and enter it below.")}</p>
				${cash && denoms.length ? `<div class="rp-label">${__("Cash drawer: count notes and coins")} · ${esc(cash.mode_of_payment)}</div>
					<div class="rp-cc-grid">${denoms.map((d) => `<label><b>${format_number(d, null, d % 1 ? 2 : 0)}</b> ×
						<input type="number" inputmode="numeric" min="0" step="1" data-den="${d}" placeholder="0"></label>`).join("")}</div>` : ""}
				${counted.map((e) => `<div class="rp-cc-row"><span class="nm">${esc(e.mode_of_payment)}</span>${exp(e)}
					<input class="rp-input" type="number" inputmode="decimal" step="0.01" min="0" data-c="${esc(e.mode_of_payment)}"
						placeholder="${e.kind === "card" ? __("Terminal total") : __("Counted")}"></div>`).join("")}
				${auto.length ? `<p class="rp-muted" style="margin-block-start:10px">${__("Not counted (taken as recorded): {0}",
					[auto.map((e) => esc(e.mode_of_payment) + (s.blind ? "" : ` ${this.fmt(e.expected_amount)}`)).join(", ")])}</p>` : ""}
				<input class="rp-notes" placeholder="${__("Notes (optional)")}">`,
			footer: `${this.cash_move_form ? `<button class="rp-btn" data-petty="Expense">${icon("receipt")} ${__("Expense")}</button>
				<button class="rp-btn" data-petty="Pay In">${icon("plus")} ${__("Pay in")}</button><button class="rp-btn" data-petty="Pay Out">${icon("send")} ${__("Pay out")}</button>
				<button class="rp-btn" data-petty="Bank Deposit">${icon("home")} ${__("Deposit")}</button>` : ""}
				<button class="rp-btn primary big" data-close>${__("Close shift")}</button>`,
		});
		// petty cash from the drawer (rpos_fin.js): the expected cash is worked out again afterwards
		m.$.on("click", "[data-petty]", (e) => {
			const type = e.currentTarget.dataset.petty;
			m.close(true);
			this.cash_move_form(type, () => this.a_shift());
		});
		// the denominations fill the cash line; typing the cash line by hand clears the note count
		m.$.on("input", "[data-den]", (e) => {
			pieces[e.target.dataset.den] = e.target.value;
			if (cash) m.$.find(`[data-c="${CSS.escape(cash.mode_of_payment)}"]`).val(cash_total() || "");
		});
		if (cash) m.$.on("input", `[data-c="${CSS.escape(cash.mode_of_payment)}"]`, () => {
			m.$.find("[data-den]").val("");
			Object.keys(pieces).forEach((k) => delete pieces[k]);
		});
		const send = async (manager_pin) => {
			const counts = {};
			let missing = [];
			m.$.find("[data-c]").each((i, el) => {
				if (el.value === "") missing.push(el.dataset.c);
				else counts[el.dataset.c] = Number(el.value);
			});
			if (missing.length) return this.toast(__("Count every payment method: {0}", [missing.join(", ")]));
			const cash_count = {};
			if (cash && Object.values(pieces).some((q) => Number(q))) {
				cash_count[cash.mode_of_payment] = Object.fromEntries(Object.entries(pieces).filter(([, q]) => Number(q)));
			}
			const res = await this.call("close_shift", { token: this.tok(), counts, cash_count, notes: m.$.find(".rp-notes").val(),
				manager_pin: manager_pin || undefined });
			if (res.needs_approval) {
				const why = res.variance == null ? __("cash count differs from the expected amount")
					: __("cash difference {0} (limit {1})", [this.fmt(res.variance), this.fmt(res.limit)]);
				let pin;
				try {
					pin = await this.manager_pin(why);
				} catch (e) {
					return;
				}
				return send(pin || "");
			}
			m.close(true);
			this.boot.shift = null;
			this.print_html(this.shift_html(res));
			frappe.msgprint({ title: __("Shift closed"), message: __("Difference: {0}", [this.fmt(res.total_difference)]),
				indicator: Math.abs(res.total_difference) >= 0.01 ? "orange" : "green" });
			this.home();
		};
		m.$.on("click", "[data-close]", () => send());
	},

	shift_html(s) {
		let count = {};
		try {
			count = s.cash_count ? JSON.parse(s.cash_count) : {};
		} catch (e) {
			count = {};
		}
		const fmt = (v) => format_number(v, null, 2);
		return `<h1>${__("Shift report")}</h1><div class="c">${esc(this.boot.outlet.outlet_name)}</div><hr>
			<table><tr><td>${__("Shift")}</td><td class="r">${esc(s.name)}</td></tr><tr><td>${__("Opened")}</td><td class="r">${esc(s.opening_time)}</td></tr>
			<tr><td>${__("Closed")}</td><td class="r">${esc(s.closing_time)}</td></tr><tr><td>${__("Bills")}</td><td class="r">${s.bill_count}</td></tr>
			<tr><td>${__("Opening cash")}</td><td class="r">${fmt(s.opening_cash)}</td></tr>
			${Number(s.cash_in) ? `<tr><td>${__("Cash in")}</td><td class="r">${fmt(s.cash_in)}</td></tr>` : ""}
			${Number(s.cash_out) ? `<tr><td>${__("Cash out")}</td><td class="r">${fmt(s.cash_out)}</td></tr>` : ""}
			${Number(s.cash_refunds) ? `<tr><td>${__("Cash refunds")}</td><td class="r">${fmt(s.cash_refunds)}</td></tr>` : ""}
			<tr class="big"><td>${__("Sales")}</td><td class="r">${fmt(s.total_sales)}</td></tr></table><hr>
			<table><tr><td></td><td class="r">${__("Exp")}</td><td class="r">${__("Count")}</td><td class="r">${__("Diff")}</td></tr>
			${s.payments.map((p) => `<tr><td>${esc(p.mode_of_payment)}</td><td class="r">${fmt(p.expected_amount)}</td><td class="r">${fmt(p.counted_amount)}</td><td class="r">${fmt(p.difference)}</td></tr>`).join("")}</table>
			${Object.entries(count).map(([mode, bd]) => `<hr><div>${esc(mode)}</div><table>${Object.entries(bd).map(([d, q]) =>
				`<tr><td>${esc(d)} × ${q}</td><td class="r">${fmt(Number(d) * q)}</td></tr>`).join("")}</table>`).join("")}
			<hr><table><tr class="big"><td>${__("Difference")}</td><td class="r">${fmt(s.total_difference)}</td></tr>
			${s.variance_approved_by ? `<tr><td>${__("Approved by")}</td><td class="r">${esc(s.variance_approved_by)}</td></tr>` : ""}</table>
			${s.closing_notes ? `<hr><div>${esc(s.closing_notes)}</div>` : ""}`;
	},

	// ------------------------------------------------------------ payment modal: card terminal fields
	// used by payment_modal (rpos.js): a method tied to a card terminal asks for the approval code from the slip
	terminal_inputs(p, vals) {
		if (!p.terminal_provider) return "";
		return `<span class="rp-term"><input class="rp-input" data-apr="${esc(p.mode)}" value="${esc(vals.apr[p.mode] || "")}"
				placeholder="${__("Approval code")}" autocomplete="off" maxlength="12">
			<input class="rp-input" data-l4="${esc(p.mode)}" value="${esc(vals.l4[p.mode] || "")}" placeholder="${__("Last 4")}"
				inputmode="numeric" maxlength="4" autocomplete="off"></span>`;
	},
	terminal_missing(modes, paid, vals) {
		return modes.filter((p) => p.terminal_provider && Number(paid[p.mode]) > 0 && !(vals.apr[p.mode] || "").trim()).map((p) => p.mode);
	},

	// ------------------------------------------------------------ masters: payment methods (card terminal per method)
	master_payments($b) {
		style_once();
		const modes = this.boot.outlet.payment_modes || [];
		const admin = this.is_admin();
		this.m_wrap($b, `<span class="rp-muted">${__("Payment methods are linked to accounts. Ask your accountant to add a new method; it then appears here. A card method tied to a terminal needs the approval code from the slip.")}</span>`,
			modes.map((p) => `<div class="rp-list-row">${icon(p.is_cash ? "package" : "card")}<span class="grow"><b>${esc(p.mode)}</b>
				${p.terminal_provider ? `<small class="rp-muted"> · ${esc(__(p.terminal_provider))}${p.terminal_id ? ` (${esc(p.terminal_id)})` : ""}</small>` : ""}</span>
				${p.is_cash ? `<span class="rp-badge ok">${__("Cash")}</span>` : p.is_credit ? `<span class="rp-badge warn">${__("Credit")}</span>` : `<span class="rp-badge info">${__("Card / bank")}</span>`}
				${admin && !p.is_cash && !p.is_credit ? `<button class="rp-btn sm" data-term="${esc(p.mode)}">${icon("edit")} ${__("Terminal")}</button>` : ""}</div>`).join(""));
		$b.on("click", "[data-term]", (e) => {
			const p = modes.find((x) => x.mode === e.currentTarget.dataset.term);
			const m = this.modal({
				title: __("Card terminal · {0}", [p.mode]),
				body: `<div class="rp-field"><label>${__("Terminal")}</label><select class="rp-input t-prov"><option value="">${__("None (no approval code)")}</option>
					${TERMINALS.map((t) => `<option value="${esc(t)}" ${p.terminal_provider === t ? "selected" : ""}>${esc(__(t))}</option>`).join("")}</select></div>
					<div class="rp-field"><label>${__("Terminal ID (TID, optional)")}</label><input class="rp-input t-id" value="${esc(p.terminal_id || "")}"></div>
					<p class="rp-muted">${__("The cashier keys the amount into the terminal and types the approval code from the slip. A direct link to the terminal needs the vendor's integration kit.")}</p>`,
				footer: `<button class="rp-btn primary" data-ok>${__("Save")}</button>`,
			});
			m.$.on("click", "[data-ok]", async () => {
				const r = await this.call("terminals.save_payment_mode", { mode_of_payment: p.mode,
					terminal_provider: m.$.find(".t-prov").val(), terminal_id: m.$.find(".t-id").val() });
				Object.assign(p, { terminal_provider: r.terminal_provider, terminal_id: r.terminal_id });
				m.close(true);
				this.open_master("payments");
			});
		});
	},

	// ------------------------------------------------------------ masters: card payments (terminal batch, payment links)
	async master_cardpay($b) {
		style_once();
		const day = this.today();
		$b.html(`<div class="rp-scroll rp-pad rp-recon" style="flex:1">
			<p class="rp-muted" style="margin:0 0 14px">${__("Check the card terminal's end-of-day batch against the POS, and follow up payment links.")}</p>
			<div class="rp-card"><div class="rp-card-h"><h3>${__("Terminal batch")}</h3></div><div class="rp-card-b">
				<div class="cp-tools">
					<div class="rp-field"><label>${__("Date")}</label>${this.date_in("cp-day", day)}</div>
					<div class="rp-field"><label>${__("Terminal")}</label><select class="rp-input cp-prov"><option value="">${__("All terminals")}</option>${TERMINALS.map((t) => `<option>${esc(t)}</option>`).join("")}</select></div>
					<div class="rp-field"><label>${__("Batch file (CSV)")}</label>
						<button type="button" class="rp-btn cp-pick" data-pick>${icon("upload")} <span class="cp-fname">${__("Choose file")}</span></button>
						<input type="file" class="cp-file" accept=".csv,text/csv,text/plain" hidden></div>
					<button class="rp-btn primary cp-go" data-recon>${icon("check")} ${__("Match")}</button>
				</div>
				<textarea class="rp-input cp-batch" placeholder="${esc(__("…or paste the batch: date, amount, approval code, card last 4 (one payment per line, with or without a heading row)"))}"></textarea>
				<div class="cp-res"></div>
			</div></div>
			<div class="rp-card" style="margin-block-start:16px"><div class="rp-card-h"><h3>${__("Payment links")}</h3></div>
				<div class="rp-card-b cp-links rp-muted">${__("Loading")}…</div></div>
		</div>`);
		$b.on("click", "[data-pick]", () => $b.find(".cp-file").trigger("click"));
		$b.on("change", ".cp-file", async (e) => {
			const f = e.target.files[0];
			if (!f) return;
			$b.find(".cp-fname").text(f.name);
			$b.find(".cp-batch").val(await f.text());
		});
		$b.on("click", "[data-recon]", async () => {
			const res = await this.call("terminals.reconcile", { date: $b.find(".cp-day").val(), batch: $b.find(".cp-batch").val(),
				provider: $b.find(".cp-prov").val() || undefined });
			$b.find(".cp-res").html(this.recon_html(res));
		});
		this.load_links($b.find(".cp-links"));
	},
	recon_html(res) {
		const line = (p, extra = "") => `<tr><td>${esc(p.bill || p.date || "")}</td><td>${esc(p.approval_code || "")}</td><td>${esc(p.card_last4 || "")}</td>
			<td class="r">${this.fmt(p.amount)}</td><td>${extra}</td></tr>`;
		const tbl = (title, rows, fn) => (rows.length ? `<h4 style="margin:14px 0 6px">${title} (${rows.length})</h4><table class="rp-tbl"><thead><tr>
			<th>${__("Bill / date")}</th><th>${__("Approval")}</th><th>${__("Card")}</th><th class="r">${__("Amount")}</th><th></th></tr></thead>
			<tbody>${rows.map(fn).join("")}</tbody></table>` : "");
		const ok = Math.abs(res.difference) < 0.01 && !res.missing_in_pos.length && !res.missing_on_terminal.length;
		return `<div class="rp-kpis" style="margin-block-start:12px">
				<div class="rp-kpi"><small>${__("POS card payments")}</small><b>${this.fmt(res.pos_total)}</b></div>
				<div class="rp-kpi"><small>${__("Terminal batch")}</small><b>${this.fmt(res.terminal_total)}</b></div>
				<div class="rp-kpi"><small>${__("Difference")}</small><b class="${ok ? "ok" : "bad"}">${this.fmt(res.difference)}</b></div>
				<div class="rp-kpi"><small>${__("Matched")}</small><b>${res.matched.length}</b></div></div>
			${res.totals.map((t) => `<span class="rp-badge info">${esc(__(t.provider))}: ${t.count} · ${this.fmt(t.pos)}</span>`).join(" ")}
			${tbl(__("On the terminal, not in the POS"), res.missing_in_pos, (t) => line(t, `<span class="bad">${__("Not recorded in the POS")}</span>`))}
			${tbl(__("In the POS, not on the terminal"), res.missing_on_terminal, (p) => line(p, p.terminal_amount != null
				? `<span class="bad">${__("Terminal shows {0}", [this.fmt(p.terminal_amount)])}</span>` : `<span class="bad">${__("Not on the terminal")}</span>`))}
			${tbl(__("Matched"), res.matched, (x) => line(x.pos, `<span class="ok">${icon("check")}</span>`))}
			${ok ? `<p class="ok">${icon("check")} ${__("The terminal batch matches the POS.")}</p>` : ""}`;
	},
	async load_links($el) {
		let rows = [];
		try {
			rows = await this.call("moyasar.links.recent_links", { limit: 50 }, false);
		} catch (e) {
			return $el.text(__("Payment links are not available."));
		}
		if (!rows.length) return $el.text(__("No payment links yet."));
		const badge = { Paid: "ok", Captured: "ok", Initiated: "warn", Pending: "warn", Failed: "bad", Expired: "", Cancelled: "", Refunded: "info" };
		$el.removeClass("rp-muted").html(`<table class="rp-tbl"><thead><tr><th>${__("Created")}</th><th>${__("Bill")}</th><th>${__("By")}</th>
			<th class="r">${__("Amount")}</th><th>${__("Status")}</th></tr></thead><tbody>
			${rows.map((r) => `<tr><td>${this.d_dt(r.creation)}</td><td>${esc(r.reference_name)}</td><td>${esc(r.staff_name || "")}</td>
				<td class="r">${this.fmt(r.amount)}</td><td><span class="rp-badge ${badge[r.status] || ""}">${esc(__(r.status))}</span>
				${r.needs_attention ? `<span class="rp-badge bad" title="${esc(r.error_message || "")}">${__("Check")}</span>` : ""}</td></tr>`).join("")}</tbody></table>`);
	},

	// ------------------------------------------------------------ send a Moyasar payment link (from the QR dialog)
	async paylink_send(cfg) {
		const c = await this.call("moyasar.links.link_contact", { moyasar_payment_name: cfg.name }, false);
		const m = this.modal({
			title: __("Send payment link"),
			body: `<div class="rp-field"><label>${__("Mobile")}</label><input class="rp-input pl-mob" inputmode="tel" value="${esc(c.mobile || "")}" placeholder="05xxxxxxxx"></div>
				<div class="rp-field"><label>${__("E-mail")}</label><input class="rp-input pl-mail" type="email" value="${esc(c.email || "")}"></div>
				${c.customer_name ? `<p class="rp-muted">${esc(c.customer_name)}</p>` : ""}
				${c.sms ? "" : `<p class="rp-muted">${__("SMS is not set up on this site, so the link can go by WhatsApp or e-mail.")}</p>`}`,
			footer: `<button class="rp-btn" data-ch="whatsapp">${icon("send")} WhatsApp</button>
				${c.sms ? `<button class="rp-btn" data-ch="sms">${icon("send")} SMS</button>` : ""}
				<button class="rp-btn" data-ch="email">${icon("send")} ${__("E-mail")}</button>`,
		});
		m.$.on("click", "[data-ch]", async (e) => {
			const channel = e.currentTarget.dataset.ch;
			const to = channel === "email" ? m.$.find(".pl-mail").val() : m.$.find(".pl-mob").val();
			const r = await this.call("moyasar.links.send_link", { moyasar_payment_name: cfg.name, channel, to });
			if (r.url) window.open(r.url, "_blank", "noopener");
			else this.toast(__("Payment link sent to {0}", [r.to]));
			m.close(true);
		});
	},
};
})();
