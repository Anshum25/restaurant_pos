// Restaurant POS portal: cash in / out (petty cash, pay-ins, pay-outs, bank deposits), bank statement reconciliation,
// outlet budgets and the day-end close. Mixed into the RPOS class (page/rpos/rpos.js).
// Server: finance.py, finance_core.py, finance_reports.py. Workflows: docs/MODULE_WORKFLOWS.md (M5).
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
const NOT_READY = () => `<p class="rp-muted">${__("Run bench migrate to finish installing cash, bank and day-end features.")}</p>`;
const MV_CLS = { Posted: "ok", "Pending Approval": "warn", Failed: "bad", Rejected: "" };
const RES_CLS = { OK: "ok", Warning: "warn", Exception: "bad" };
const TYPES = {
	Expense: [__("Expense"), "receipt", __("Petty cash spent from the drawer")],
	"Pay Out": [__("Pay out"), "send", __("Cash taken out (owner, advance)")],
	"Pay In": [__("Pay in"), "plus", __("Cash put into the drawer (change float)")],
	"Bank Deposit": [__("Bank deposit"), "home", __("Cash taken to the bank")],
};

window.RP_MASTERS = window.RP_MASTERS || [];
window.RP_MASTERS.push({
	group: __("Cash & day end"),
	before: __("Accounts"),
	items: (ctx) => [
		["pettycash", "receipt", __("Petty cash"), __("Expenses, pay in / out, deposits")],
		["dayclose", "lock", __("Day-end close"), __("Check everything, close the day")],
		ctx.is_admin() ? ["bank", "home", __("Bank reconciliation"), __("Statement, matching, unmatched")] : null,
		["obudgets", "chart", __("Budgets"), __("Sales and cost budget per month")],
	],
});

window.RP_SETTINGS = window.RP_SETTINGS || [];
window.RP_SETTINGS.push({
	key: "day_close_recipients", title: __("Cash, bank & day end"), icon: "lock",
	html: (st, inp, chk) => `<div class="rp-grid2">${inp("s-pcpin", st.petty_cash_pin_above, __("A cashier's expense or pay-out above this needs a manager (0 = never)"), "number", 'min="0" step="any"')}
		${inp("s-bmd", st.bank_match_days ?? 3, __("Bank match window (days)"), "number", 'min="0" step="1"')}</div>
		${inp("s-bft", st.bank_fee_tolerance ?? 3, __("Card settlement fee tolerance %"), "number", 'min="0" max="20" step="any"')}
		${chk("s-dcmo", st.day_close_manager_override, __("A Manager may close a day with exceptions, with a reason"))}
		${chk("s-dcrp", st.day_close_require_previous, __("A day cannot be closed before the day before it"))}
		<div class="rp-field"><label>${__("Send the day-end summary to (emails, one per line)")}</label><textarea class="rp-input s-dcr" rows="2">${esc(st.day_close_recipients || "")}</textarea></div>`,
	read: (c, v) => ({ petty_cash_pin_above: v(".s-pcpin"), bank_match_days: v(".s-bmd"), bank_fee_tolerance: v(".s-bft"),
		day_close_manager_override: c(".s-dcmo"), day_close_require_previous: c(".s-dcrp"), day_close_recipients: v(".s-dcr") }),
});

window.RPOSFin = {
	// ================================================================== cash in / out
	async cash_move_form(type, done) {
		let f;
		try {
			f = await this.call("finance.cash_form", {}, false);
		} catch (e) {
			return this.toast(err_text(e));
		}
		if (!f.shift && type !== "Bank Deposit") return frappe.msgprint(__("Open a shift first: cash in and out belongs to the drawer of a shift."));
		const t = TYPES[type];
		const m = this.modal({
			title: t[0],
			body: `<p class="rp-muted">${esc(t[2])}${f.shift ? ` · ${__("Shift")} ${esc(f.shift)}` : ""}${f.drawer_cash != null ? ` · ${__("Drawer should hold")} <b>${this.fmt(f.drawer_cash)}</b>` : ""}</p>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Amount")}</label><input class="f-amt" type="number" min="0" step="0.01" inputmode="decimal" style="font-size:20px"></div>
				${type === "Expense" ? `<div class="rp-field"><label>${__("VAT included (from the tax invoice)")}</label><input class="f-tax" type="number" min="0" step="0.01" value="0"></div>` : "<div></div>"}</div>
				${type === "Expense" ? `<div class="rp-field"><label>${__("Category")}</label><select class="f-cat">${f.categories.map((c) => `<option>${esc(c)}</option>`).join("")}</select></div>` : ""}
				${type === "Bank Deposit" ? `<div class="rp-field"><label>${__("Bank account")}</label><select class="f-bank">${f.banks.map((b) => `<option value="${esc(b.name)}">${esc(b.account_name)}</option>`).join("")}</select></div>` : ""}
				<div class="rp-field"><label>${type === "Bank Deposit" ? __("Note") : __("What for")}</label><input class="f-desc"></div>
				<div class="rp-grid2"><div class="rp-field"><label>${type === "Pay In" ? __("Received from") : type === "Bank Deposit" ? __("Taken by") : __("Paid to")}</label><input class="f-party"></div>
				<div class="rp-field"><label>${type === "Bank Deposit" ? __("Deposit slip no") : __("Receipt no")}</label><input class="f-ref"></div></div>
				${f.pin_above && ["Expense", "Pay Out"].includes(type) && !this.is_manager() ? `<p class="rp-muted">${__("Above {0} a manager approves.", [this.fmt(f.pin_above)])}</p>` : ""}`,
			footer: `<button class="rp-btn primary big" data-save>${icon("check")} ${__("Record")}</button>`,
		});
		m.$.find(".f-amt").trigger("focus");
		const send = async (manager_pin) => {
			const args = {
				movement_type: type, amount: Number(m.$.find(".f-amt").val()) || 0, tax_amount: Number(m.$.find(".f-tax").val()) || 0,
				category: m.$.find(".f-cat").val() || null, description: m.$.find(".f-desc").val(), party: m.$.find(".f-party").val(),
				reference: m.$.find(".f-ref").val(), bank_account: m.$.find(".f-bank").val() || null, manager_pin: manager_pin || undefined,
			};
			if (!(args.amount > 0)) return this.toast(__("Enter the amount"));
			let r;
			try {
				r = await this.call("finance.record_movement", args);
			} catch (e) {
				return;
			}
			if (r.needs_approval) {
				let pin;
				try {
					pin = await this.manager_pin(__("cash out above {0}", [this.fmt(r.limit)]));
				} catch (e) {
					return;
				}
				return send(pin);
			}
			m.close(true);
			this.toast(r.status === "Posted" ? __("Recorded") : __("Recorded, posting failed"));
			this.print_html && this.print_html(this.cash_slip_html(r));
			done && done();
		};
		m.$.on("click", "[data-save]", () => send());
	},

	cash_slip_html(r) {
		const t = TYPES[r.movement_type] || [r.movement_type];
		return `<h1>${esc(t[0])}</h1><div class="c">${esc(this.boot.outlet.outlet_name)}</div><hr>
			<table><tr><td>${__("No")}</td><td class="r">${esc(r.name)}</td></tr><tr><td>${__("Date")}</td><td class="r">${esc(r.posting_date)}</td></tr>
			${r.category ? `<tr><td>${__("Category")}</td><td class="r">${esc(r.category)}</td></tr>` : ""}
			${r.party ? `<tr><td>${__("To / from")}</td><td class="r">${esc(r.party)}</td></tr>` : ""}
			${r.reference ? `<tr><td>${__("Receipt")}</td><td class="r">${esc(r.reference)}</td></tr>` : ""}
			<tr class="big"><td>${__("Amount")}</td><td class="r">${format_number(r.amount, null, 2)}</td></tr></table>
			${r.description ? `<hr><div>${esc(r.description)}</div>` : ""}<hr><div>${__("Signature")}: ____________________</div>`;
	},

	async master_pettycash($b) {
		const key = this._mkey;
		let rows;
		try {
			rows = await this.call("finance.list_movements", { limit: 200 }, false);
		} catch (e) {
			return this.m_wrap($b, "", NOT_READY());
		}
		if (this._mkey !== key) return;
		const tot = (t) => rows.filter((r) => r.movement_type === t && r.status === "Posted").reduce((s, r) => s + Number(r.amount), 0);
		this.m_wrap($b, Object.entries(TYPES).map(([k, v]) => `<button class="rp-btn ${k === "Expense" ? "primary" : ""}" data-mv="${esc(k)}">${icon(v[1])} ${v[0]}</button>`).join(""),
			`<div class="rp-kpis">${Object.entries(TYPES).map(([k, v]) => `<div class="rp-kpi"><small>${v[0]}</small><b>${this.fmt(tot(k))}</b></div>`).join("")}</div>
			<p class="rp-muted">${__("Every entry is posted to the accounts at once and changes what the shift's drawer should hold at closing. A cashier records them from the shift screen too.")}</p>
			${rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Entry")}</th><th>${__("Type")}</th><th>${__("What for")}</th><th class="r">${__("Amount")}</th><th>${__("Status")}</th><th></th></tr></thead><tbody>
				${rows.map((r) => `<tr><td><b>${esc(r.name)}</b><br><small class="rp-muted">${esc(this.d(r.posting_date))} · ${esc(r.staff || "")}</small></td>
					<td>${esc((TYPES[r.movement_type] || [r.movement_type])[0])}${r.category ? `<br><small class="rp-muted">${esc(r.category)}</small>` : ""}</td>
					<td>${esc(r.description || "")}${r.party ? `<br><small class="rp-muted">${esc(r.party)}</small>` : ""}${r.reference ? ` <small class="rp-muted">#${esc(r.reference)}</small>` : ""}</td>
					<td class="r"><b>${this.fmt(r.amount)}</b>${Number(r.tax_amount) ? `<br><small class="rp-muted">${__("VAT")} ${this.fmt(r.tax_amount)}</small>` : ""}</td>
					<td><span class="rp-badge ${MV_CLS[r.status] || ""}">${esc(__(r.status))}</span>${r.error ? `<br><small>${esc(r.error)}</small>` : ""}${r.bank_line ? `<br><small class="rp-muted">${__("In the bank")} ${esc(r.bank_line)}</small>` : ""}</td>
					<td class="r">${r.status === "Failed" && this.is_manager() ? `<button class="rp-btn sm" data-retry="${esc(r.name)}">${icon("refresh")} ${__("Post again")}</button>` : ""}
						${["Posted", "Failed"].includes(r.status) && this.is_admin() && !r.bank_line ? `<button class="rp-btn sm ghost" data-rev="${esc(r.name)}">${icon("x")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("Nothing recorded yet.")}</p>`}`);
		const reload = () => this.master_pettycash($b.off());
		$b.on("click", "[data-mv]", (e) => this.cash_move_form(e.currentTarget.dataset.mv, reload));
		$b.on("click", "[data-retry]", async (e) => {
			await this.call("finance.retry_movement", { name: e.currentTarget.dataset.retry });
			reload();
		});
		$b.on("click", "[data-rev]", async (e) => {
			const reason = await this.text_prompt(__("Why reverse this entry?"), "");
			if (!reason) return;
			await this.call("finance.reverse_movement", { name: e.currentTarget.dataset.rev, reason });
			this.toast(__("Reversed"));
			reload();
		});
	},

	// ================================================================== bank reconciliation
	async master_bank($b, bank_account, show_all) {
		const key = this._mkey;
		const d = await this.call("finance.bank_queue", { bank_account: bank_account || null, show_all: show_all ? 1 : 0 }, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		if (!d.bank_account) return this.m_wrap($b, "", `<p class="rp-muted">${__("The company has no bank account yet: add one in Masters > Saudi setup.")}</p>`);
		const ST = { Matched: "ok", Unmatched: "warn", Ignored: "" };
		this.m_wrap($b, `<select class="rp-input bk-acc" style="max-width:260px">${d.banks.map((x) => `<option value="${esc(x.name)}" ${x.name === d.bank_account ? "selected" : ""}>${esc(x.account_name)}</option>`).join("")}</select>
			<label class="rp-btn primary">${icon("upload")} ${__("Import statement")}<input type="file" class="bk-file" accept=".csv,.txt,text/csv" hidden></label>
			<button class="rp-btn" data-paste>${icon("clipboard")} ${__("Paste lines")}</button>
			<label class="rp-chk" style="margin-inline-start:8px"><input type="checkbox" class="bk-all" ${show_all ? "checked" : ""}> ${__("Show matched lines")}</label>`,
			`<div class="rp-kpis"><div class="rp-kpi"><small>${__("Unmatched lines")}</small><b>${d.lines.filter((x) => x.status === "Unmatched").length}</b></div>
				<div class="rp-kpi"><small>${__("Unmatched value")}</small><b>${this.fmt(d.unmatched_total)}</b></div>
				<div class="rp-kpi"><small>${__("In the books, not at the bank")}</small><b>${d.unbanked.length}</b></div></div>
			<p class="rp-muted">${__("Import the bank's statement (CSV with Date, Description and Amount, or Debit and Credit). Lines are matched to deposits, platform payouts, supplier payments and the card takings of each day; a card settlement a little below the takings is booked with the gap as Bank Charges. What is left needs a decision.")}</p>
			<div class="rp-card"><h4>${show_all ? __("Bank lines") : __("Unmatched queue")}</h4>
			${d.lines.length ? `<table class="rp-tbl"><thead><tr><th>${__("Date")}</th><th>${__("Description")}</th><th class="r">${__("Amount")}</th><th>${__("Could be")}</th><th></th></tr></thead><tbody>
				${d.lines.map((x) => `<tr><td>${esc(this.d(x.line_date))}</td><td>${esc(x.description || "")}${x.reference ? `<br><small class="rp-muted">${esc(x.reference)}</small>` : ""}</td>
					<td class="r"><b style="${Number(x.amount) < 0 ? "color:var(--rp-red)" : ""}">${this.fmt(x.amount)}</b></td>
					<td>${x.status === "Unmatched" ? ((x.options || []).map((c) => `<button class="rp-btn sm" data-match="${esc(x.name)}" data-key="${esc(c.key)}">${icon("check")} ${esc(c.label)} · ${this.fmt(c.amount)}</button>`).join(" ") || `<small class="rp-muted">${__("Nothing in the books fits")}</small>`)
						: `<span class="rp-badge ${ST[x.status] || ""}">${esc(__(x.status))}</span> <small>${esc(x.match_kind || x.note || "")}${Number(x.fee_amount) ? ` · ${__("fee")} ${this.fmt(x.fee_amount)}` : ""}</small>`}</td>
					<td class="r">${x.status === "Unmatched" ? `${this.is_admin() ? `<button class="rp-btn sm" data-book="${esc(x.name)}">${icon("edit")} ${__("Book")}</button>` : ""} <button class="rp-btn sm ghost" data-ign="${esc(x.name)}">${__("Ignore")}</button>`
						: x.status === "Matched" && this.is_admin() ? `<button class="rp-btn sm ghost" data-unm="${esc(x.name)}">${__("Unmatch")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("Nothing waiting. Import a statement to start.")}</p>`}</div>
			<div class="rp-card" style="margin-top:14px"><h4>${__("In the books, not seen at the bank yet")}</h4>
			${d.unbanked.length ? `<table class="rp-tbl"><thead><tr><th>${__("Date")}</th><th>${__("Entry")}</th><th class="r">${__("Amount")}</th></tr></thead><tbody>
				${d.unbanked.map((c) => `<tr><td>${esc(this.d(c.date))}</td><td>${esc(c.label)}</td><td class="r">${this.fmt(c.amount)}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("Everything in the books has reached the bank.")}</p>`}</div>`);
		const acc = () => $b.find(".bk-acc").val();
		const reload = () => this.master_bank($b.off(), acc(), $b.find(".bk-all").is(":checked"));
		const send = async (text) => {
			const r = await this.call("finance.import_statement", { text, bank_account: acc() });
			frappe.msgprint(__("{0} new lines, {1} already imported, {2} matched automatically.", [r.added, r.duplicates, r.matched]));
			reload();
		};
		$b.on("change", ".bk-acc, .bk-all", reload);
		$b.on("change", ".bk-file", (e) => {
			const file = e.target.files && e.target.files[0];
			if (!file) return;
			const rd = new FileReader();
			rd.onload = () => send(rd.result).catch(() => null);
			rd.readAsText(file);
		});
		$b.on("click", "[data-paste]", () => {
			const m = this.modal({ title: __("Paste bank lines"), wide: true,
				body: `<p class="rp-muted">${__("First line: the column names (Date, Description, Reference, Amount).")}</p><textarea class="bk-text" rows="10" style="width:100%;font-family:monospace"></textarea>`,
				footer: `<button class="rp-btn primary" data-go>${__("Import")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				const v = m.$.find(".bk-text").val();
				if (!v.trim()) return;
				m.close(true);
				await send(v).catch(() => null);
			});
		});
		$b.on("click", "[data-match]", async (e) => {
			await this.call("finance.match_line", { name: e.currentTarget.dataset.match, key: e.currentTarget.dataset.key });
			this.toast(__("Matched"));
			reload();
		});
		$b.on("click", "[data-ign]", async (e) => {
			const note = await this.text_prompt(__("Why is this line ignored?"), "");
			if (!note) return;
			await this.call("finance.ignore_line", { name: e.currentTarget.dataset.ign, note });
			reload();
		});
		$b.on("click", "[data-unm]", async (e) => {
			if (!(await this.confirm(__("Undo this match? A card settlement or booked entry is cancelled.")))) return;
			await this.call("finance.unmatch_line", { name: e.currentTarget.dataset.unm });
			reload();
		});
		$b.on("click", "[data-book]", async (e) => {
			const name = e.currentTarget.dataset.book;
			const m = this.modal({ title: __("Book this bank line"),
				body: `<p class="rp-muted">${__("For a line the books do not have yet: a bank charge, interest, a transfer. Type the account (e.g. Bank Charges).")}</p>
					<div class="rp-field"><label>${__("Account")}</label><input class="bk-accname" placeholder="${__("Account name")}"></div>
					<div class="rp-field"><label>${__("Note")}</label><input class="bk-note"></div>`,
				footer: `<button class="rp-btn primary" data-go>${__("Book")}</button>` });
			const $a = m.$.find(".bk-accname");
			m.$.on("click", "[data-go]", async () => {
				const q = ($a.val() || "").trim();
				if (!q) return;
				const hits = await this.call("finance.find_accounts", { q }, false);
				if (hits.length !== 1) return this.toast(hits.length ? __("More than one account fits: type more of the name") : __("No account with that name"));
				m.close(true);
				await this.call("finance.book_line", { name, account: hits[0].name, note: m.$.find(".bk-note").val() });
				reload();
			});
		});
	},

	// ================================================================== outlet budgets
	async master_obudgets($b) {
		const key = this._mkey;
		const d = await this.call("finance.list_budgets", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		const L = { net_sales: __("Net sales"), food_cost: __("Food cost"), labor_cost: __("Labour"), other_expenses: __("Other expenses"), petty_cash: __("Petty cash") };
		const admin = this.is_admin();
		const cur = d.current;
		this.m_wrap($b, admin ? `<button class="rp-btn primary" data-new>${icon("plus")} ${__("Month budget")}</button>` : "",
			`${cur ? `<div class="rp-card"><h4>${__("This month so far")} (${cur.elapsed}% ${__("of the month")})</h4><table class="rp-tbl"><thead><tr><th>${__("Line")}</th><th class="r">${__("Budget")}</th><th class="r">${__("Budget to date")}</th><th class="r">${__("Actual")}</th><th class="r">${__("Difference")}</th><th></th></tr></thead><tbody>
				${Object.entries(L).map(([k, lab]) => { const x = cur[k]; return `<tr><td>${lab}</td><td class="r">${this.fmt(x.budget)}</td><td class="r">${this.fmt(x.pace)}</td><td class="r"><b>${this.fmt(x.actual)}</b></td>
					<td class="r">${this.fmt(x.diff)}${x.pct != null ? ` <small class="rp-muted">(${x.pct}%)</small>` : ""}</td><td><span class="rp-badge ${x.status === "Behind" ? "bad" : x.status === "On track" ? "ok" : ""}">${esc(__(x.status))}</span></td></tr>`; }).join("")}</tbody></table></div>`
				: `<p class="rp-muted">${__("No budget for this month.")}</p>`}
			<div class="rp-card" style="margin-top:14px"><h4>${__("Budgets")}</h4>
			${d.rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Month")}</th>${Object.values(L).map((l) => `<th class="r">${l}</th>`).join("")}<th></th></tr></thead><tbody>
				${d.rows.map((r) => `<tr><td>${esc(String(r.month).slice(0, 7))}</td>${Object.keys(L).map((k) => `<td class="r">${this.fmt(r[k])}</td>`).join("")}
					<td class="r">${admin ? `<button class="rp-btn sm" data-ed="${esc(r.name)}">${icon("edit")}</button> <button class="rp-btn sm ghost" data-del="${esc(r.name)}">${icon("trash")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No budgets yet.")}</p>`}</div>
			<p class="rp-muted">${__("Purchase budgets per material category are in Approvals & budgets. The full comparison is the Budget vs actual report.")}</p>`);
		const reload = () => this.master_obudgets($b.off());
		const form = (r = {}) => {
			const m = this.modal({ title: r.name ? __("Edit budget") : __("Month budget"),
				body: `<div class="rp-field"><label>${__("Month")}</label><input type="month" class="f-m" value="${esc(String(r.month || d.month).slice(0, 7))}"></div>
					<div class="rp-grid2">${Object.entries(L).map(([k, lab]) => `<div class="rp-field"><label>${lab}</label><input type="number" min="0" step="any" data-k="${k}" value="${esc(r[k] || "")}"></div>`).join("")}</div>
					<div class="rp-field"><label>${__("Notes")}</label><input class="f-n" value="${esc(r.notes || "")}"></div>`,
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				const values = {};
				m.$.find("[data-k]").each((i, el) => { values[el.dataset.k] = Number(el.value) || 0; });
				await this.call("finance.save_outlet_budget", { month: `${m.$.find(".f-m").val()}-01`, values, notes: m.$.find(".f-n").val(), name: r.name || null });
				m.close(true);
				reload();
			});
		};
		$b.on("click", "[data-new]", () => form());
		$b.on("click", "[data-ed]", (e) => form(d.rows.find((x) => x.name === e.currentTarget.dataset.ed)));
		$b.on("click", "[data-del]", async (e) => {
			if (!(await this.confirm(__("Delete this budget?")))) return;
			await this.call("finance.delete_outlet_budget", { name: e.currentTarget.dataset.del });
			reload();
		});
	},

	// ================================================================== day-end close
	async master_dayclose($b, day) {
		const key = this._mkey;
		let d;
		try {
			d = await this.call("finance.day_status", { day: day || null }, false);
		} catch (e) {
			return this.m_wrap($b, "", NOT_READY());
		}
		if (this._mkey !== key) return;
		const tools = `<input type="date" class="rp-input dc-day" value="${esc(String(d.day))}" style="max-width:180px"><button class="rp-btn" data-load>${icon("refresh")} ${__("Check again")}</button>`;
		const recent = (rows) => rows && rows.length ? `<div class="rp-card" style="margin-top:14px"><h4>${__("Recent days")}</h4><table class="rp-tbl"><thead><tr><th>${__("Date")}</th><th>${__("Status")}</th><th class="r">${__("Net sales")}</th><th class="r">${__("Exceptions")}</th><th>${__("Closed by")}</th><th></th></tr></thead><tbody>
			${rows.map((r) => `<tr><td>${esc(this.d(r.business_date))}</td><td><span class="rp-badge ${r.status === "Closed" ? "ok" : r.status === "Closed with Override" ? "warn" : ""}">${esc(__(r.status))}</span></td>
				<td class="r">${this.fmt(r.net_sales)}</td><td class="r">${r.exceptions || 0}</td><td>${esc(r.closed_by || "")}${r.override_by ? ` · ${__("override")}` : ""}</td>
				<td class="r"><button class="rp-btn sm ghost" data-open="${esc(String(r.business_date))}">${icon("chevron")}</button></td></tr>`).join("")}</tbody></table></div>` : "";
		const reload = (dd) => this.master_dayclose($b.off(), dd || $b.find(".dc-day").val());
		const bind_common = () => {
			$b.on("click", "[data-load]", () => reload());
			$b.on("change", ".dc-day", () => reload());
			$b.on("click", "[data-open]", (e) => reload(e.currentTarget.dataset.open));
		};
		if (d.closed) {
			const doc = d.doc;
			this.m_wrap($b, tools, `<p><span class="rp-badge ${doc.status === "Closed" ? "ok" : "warn"}">${esc(__(doc.status))}</span>
				${__("by {0} at {1}", [esc(doc.closed_by || ""), esc(this.d_dt(doc.closed_at))])}</p>
				${doc.override_reason ? `<p><b>${__("Override")}</b>: ${esc(doc.override_reason)}</p>` : ""}
				<div class="rp-kpis"><div class="rp-kpi"><small>${__("Bills")}</small><b>${doc.bills}</b></div><div class="rp-kpi"><small>${__("Net sales")}</small><b>${this.fmt(doc.net_sales)}</b></div>
				<div class="rp-kpi"><small>${__("Cash variance")}</small><b>${this.fmt(doc.cash_variance)}</b></div><div class="rp-kpi"><small>${__("Exceptions")}</small><b>${doc.exceptions}</b></div></div>
				${this.dc_checks_html(doc.checks, false)}
				${doc.sent_to ? `<p class="rp-muted">${__("Summary sent to")} ${esc(doc.sent_to)}</p>` : ""}
				${this.is_admin() ? `<button class="rp-btn ghost" data-reopen>${icon("lock")} ${__("Reopen the day")}</button>` : ""}`);
			bind_common();
			$b.on("click", "[data-reopen]", async () => {
				const reason = await this.text_prompt(__("Why reopen this day?"), "");
				if (!reason) return;
				await this.call("finance.reopen_day", { day: d.day, reason });
				reload();
			});
			return;
		}
		const f = d.figures;
		this.m_wrap($b, tools,
			`<div class="rp-kpis"><div class="rp-kpi"><small>${__("Bills")}</small><b>${f.bills}</b></div><div class="rp-kpi"><small>${__("Net sales")}</small><b>${this.fmt(f.net_sales)}</b></div>
				<div class="rp-kpi"><small>${__("VAT")}</small><b>${this.fmt(f.tax_amount)}</b></div><div class="rp-kpi"><small>${__("Discounts")}</small><b>${this.fmt(f.discounts)}</b></div>
				<div class="rp-kpi"><small>${__("Voids")}</small><b>${this.fmt(f.voids)}</b></div><div class="rp-kpi"><small>${__("Refunds")}</small><b>${this.fmt(f.refunds)}</b></div>
				<div class="rp-kpi"><small>${__("Cash variance")}</small><b>${this.fmt(f.cash_variance)}</b></div></div>
			${d.previous_open ? `<p class="rp-badge bad">${__("The day before ({0}) is not closed yet.", [esc(d.previous_open)])}</p>` : ""}
			<p class="rp-muted">${d.exceptions ? __("{0} exception(s) and {1} warning(s). Exceptions must be resolved, or the day is closed with a written reason by someone allowed to.", [d.exceptions, d.warnings])
				: d.warnings ? __("No exceptions, {0} warning(s): explain them below if you can, then close.", [d.warnings]) : __("Everything checks out.")}</p>
			${this.dc_checks_html(d.checks, true)}
			${d.exceptions ? (d.can_override ? `<div class="rp-field"><label>${__("Why close the day with open exceptions? (logged with your name)")}</label><textarea class="dc-reason" rows="2" style="width:100%"></textarea></div>`
				: `<p class="rp-badge warn">${__("Resolve the exceptions, or ask an Admin to close the day.")}</p>`) : ""}
			<button class="rp-btn primary big" data-close ${d.exceptions && !d.can_override ? "disabled" : ""}>${icon("lock")} ${__("Close {0}", [esc(this.d(d.day))])}</button>
			${recent(d.recent)}`);
		bind_common();
		$b.on("click", "[data-close]", async () => {
			const explanations = {};
			$b.find("[data-expl]").each((i, el) => { if (el.value.trim()) explanations[el.dataset.expl] = el.value.trim(); });
			try {
				await this.call("finance.close_day", { day: d.day, reason: $b.find(".dc-reason").val() || null, explanations });
			} catch (e) {
				return;
			}
			this.toast(__("Day closed"));
			reload(d.day);
		});
	},

	dc_checks_html(checks, editable) {
		const areas = [...new Set((checks || []).map((c) => c.area))];
		return areas.map((a) => `<div class="rp-card" style="margin-top:10px"><h4>${esc(__(a))}</h4><table class="rp-tbl"><tbody>
			${checks.filter((c) => c.area === a).map((c) => `<tr><td style="width:34%"><b>${esc(__(c.check_name))}</b></td>
				<td style="width:110px"><span class="rp-badge ${RES_CLS[c.result] || ""}">${esc(__(c.result))}</span></td>
				<td>${esc(c.detail || "")}${editable && c.result !== "OK" ? `<br><input class="rp-input" data-expl="${esc(c.check_name)}" placeholder="${__("Explanation (optional)")}" style="margin-top:4px">`
					: c.explanation ? `<br><small class="rp-muted">${esc(c.explanation)}</small>` : ""}</td></tr>`).join("")}</tbody></table></div>`).join("");
	},
};
})();
