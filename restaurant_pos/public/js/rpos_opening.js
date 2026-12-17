// Restaurant POS portal: Masters > Opening balance (Admins), mixed into the RPOS class (see page/rpos/rpos.js).
// Like the accounting rows of an ERPNext Journal Entry: pick an account, type a debit or a credit. Every "Post"
// makes its own opening entry, so balances can be entered in several goes; earlier entries are never touched.
// What does not balance goes to Opening Balance Equity. Server side: restaurant_pos/opening.py.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const API = "opening.";
const BLANK = () => ({ account: "", party: "", debit: "", credit: "" });

function style_once() {
	if (document.getElementById("rp-ob-css")) return;
	const st = document.createElement("style");
	st.id = "rp-ob-css";
	st.textContent = `
		.rp-ob { max-inline-size: 1000px; position: relative; }
		.rp-ob .ob-head { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 12px; margin-block-end: 12px; }
		.rp-ob .ob-head .rp-field { margin: 0; }
		.rp-ob .ob-grid { inline-size: 100%; border-collapse: collapse; }
		.rp-ob .ob-grid th { font-weight: 500; color: var(--rp-muted); font-size: 13px; text-align: start; padding: 8px; border-block-end: 1px solid var(--rp-line); }
		.rp-ob .ob-grid td { padding: 4px; border-block-end: 1px solid var(--rp-line); vertical-align: middle; }
		.rp-ob .ob-grid .no { inline-size: 36px; text-align: center; color: var(--rp-muted); }
		.rp-ob .ob-grid .amt { inline-size: 150px; }
		.rp-ob .ob-grid .amt input { text-align: end; }
		.rp-ob .ob-grid .x { inline-size: 40px; text-align: center; }
		.rp-ob .ob-grid input { inline-size: 100%; box-sizing: border-box; border: 1px solid transparent; background: transparent; padding: 8px; border-radius: 6px; font: inherit; }
		.rp-ob .ob-grid input:hover { border-color: var(--rp-line); }
		.rp-ob .ob-grid input:focus { border-color: var(--rp-primary, #0e5a4a); background: var(--rp-surface, #fff); outline: none; }
		.rp-ob .ob-grid input.bad { border-color: #d92d20; }
		.rp-ob .ob-grid input:disabled { opacity: .45; }
		.rp-ob .ob-foot { display: flex; flex-wrap: wrap; gap: 24px; align-items: center; margin-block-start: 12px; }
		.rp-ob .ob-foot .tot { display: grid; grid-template-columns: auto auto; gap: 4px 16px; margin-inline-start: auto; }
		.rp-ob .ob-foot .tot b { text-align: end; }
		.rp-ob .ob-pick { position: absolute; z-index: 1050; max-block-size: 280px; overflow-y: auto; background: var(--rp-surface, #fff);
			border: 1px solid var(--rp-line); border-radius: 8px; box-shadow: 0 8px 24px rgba(0,0,0,.12); padding: 4px; }
		.rp-ob .ob-pick div { padding: 8px 10px; border-radius: 6px; cursor: pointer; font-weight: 500; white-space: nowrap; }
		.rp-ob .ob-pick div.on, .rp-ob .ob-pick div:hover { background: var(--rp-bg, #f3f3f1); }
		.rp-ob .ob-pick small { display: block; font-weight: 400; color: var(--rp-muted); }
		.rp-ob .ob-rows td, .ob-rows td { font-size: 13px; }
		.rp-ob .ob-list { overflow-x: auto; border-radius: 0 0 12px 12px; }
		.rp-ob .ob-entries { inline-size: 100%; }
		.rp-ob .ob-entries th, .rp-ob .ob-entries td { white-space: nowrap; vertical-align: middle; }
		.rp-ob .ob-entries td.note { white-space: normal; min-inline-size: 80px; max-inline-size: 220px; overflow-wrap: anywhere; }
		.rp-ob .ob-entries .acts { display: flex; gap: 4px; justify-content: flex-start; }
		.rp-ob .ob-entries .acts .rp-btn { min-inline-size: 64px; justify-content: center; }
		.rp-ob-meta { display: flex; flex-wrap: wrap; gap: 16px; align-items: center; }
	`;
	document.head.appendChild(st);
}

window.RPOSOpening = {
	async master_opening($b) {
		style_once();
		const s = await this.call(API + "get_opening", {}, false);
		if (this._mkey !== "opening" || !$b.closest("body").length) return; // another list was opened meanwhile
		this.$ob = $b;
		this._ob = s;
		this._obacc = Object.fromEntries(s.accounts.map((a) => [a.name, a]));
		this.ob_load_form();
		$b.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-ob">
			<p class="rp-muted" style="margin:0 0 14px">${__("Opening balances of {0} from the last balance sheet or trial balance: pick the account and enter the debit or credit. Each Post makes its own opening entry, so you can enter them in several goes. What does not balance goes to {1}. Stock is entered with a Stock Reconciliation, not here.",
				[`<b>${esc(s.company)}</b>`, `<b>${esc(s.equity_account || __("Opening Balance Equity"))}</b>`])}</p>
			<div class="rp-card"><div class="rp-card-h"><h3>${__("New opening entry")}</h3></div><div class="rp-card-b">
				<div class="ob-head">
					<div class="rp-field"><label>${__("Balances as of")}</label>${this.date_in("ob-date", this._obf.date)}</div>
					<div class="rp-field" style="flex:1;min-inline-size:220px"><label>${__("Note (optional)")}</label><input class="rp-input ob-note" value="${esc(this._obf.note)}" placeholder="${__("e.g. Bank and cash from the 2025 balance sheet")}"></div>
				</div>
				<table class="ob-grid"><thead><tr><th class="no">${__("No.")}</th><th>${__("Account")} <span style="color:#d92d20">*</span></th><th>${__("Party")}</th>
					<th class="amt" style="text-align:end">${__("Debit")}</th><th class="amt" style="text-align:end">${__("Credit")}</th><th class="x"></th></tr></thead><tbody class="ob-body"></tbody></table>
				<div class="ob-foot">
					<button class="rp-btn" data-ob="add">${icon("plus")} ${__("Add row")}</button>
					<button class="rp-btn ghost" data-ob="clear">${__("Clear")}</button>
					<div class="tot"><span>${__("Total debit")}</span><b class="ob-dr"></b><span>${__("Total credit")}</span><b class="ob-cr"></b>
						<span class="ob-dl">${__("Difference")}</span><b class="ob-diff"></b></div>
				</div>
				<div style="display:flex;justify-content:flex-end;margin-block-start:14px"><button class="rp-btn primary big" data-ob="post">${icon("check")} ${__("Post opening entry")}</button></div>
			</div></div>
			<div class="rp-card" style="margin-block-start:16px"><div class="rp-card-h"><h3>${__("Opening entries")}</h3></div><div class="ob-list"></div></div>
			<div class="ob-pick" hidden></div>
		</div></div>`);
		this.ob_rows();
		this.ob_list();
		const save = () => this.ob_save_form();
		$b.on("change", ".ob-date", (e) => ((this._obf.date = e.target.value), save()));
		$b.on("input", ".ob-note", (e) => ((this._obf.note = e.target.value), save()));
		$b.on("input", "[data-f]", (e) => {
			const i = Number(e.target.dataset.i), f = e.target.dataset.f, row = this._obf.rows[i];
			row[f] = e.target.value;
			if (f === "debit" && Number(e.target.value)) row.credit = "";
			if (f === "credit" && Number(e.target.value)) row.debit = "";
			if (f === "debit" || f === "credit") {
				$b.find(`[data-i="${i}"][data-f="${f === "debit" ? "credit" : "debit"}"]`).val(row[f === "debit" ? "credit" : "debit"]);
				this.ob_total();
			}
			if (f === "account" || f === "party") this.ob_pick_open(e.target);
			save();
		});
		$b.on("focus", "[data-f=account], [data-f=party]", (e) => this.ob_pick_open(e.target));
		$b.on("blur", "[data-f=account], [data-f=party]", (e) => setTimeout(() => this.ob_pick_close(e.target), 150));
		$b.on("keydown", "[data-f=account], [data-f=party]", (e) => this.ob_pick_key(e));
		$b.on("mousedown", ".ob-pick [data-v]", (e) => {
			e.preventDefault();
			this.ob_pick_choose(e.currentTarget.dataset.v);
		});
		$b.on("click", "[data-del]", (e) => {
			this._obf.rows.splice(Number(e.currentTarget.dataset.del), 1);
			if (!this._obf.rows.length) this._obf.rows.push(BLANK());
			this.ob_rows();
			save();
		});
		$b.on("click", "[data-ob]", (e) => this["ob_" + e.currentTarget.dataset.ob](e.currentTarget));
		$b.on("click", "[data-show]", (e) => this.ob_view(e.currentTarget.dataset.show));
		$b.on("click", "[data-cancel]", (e) => this.ob_cancel(e.currentTarget.dataset.cancel, e.currentTarget.dataset.st));
	},

	// ---------------------------------------------------------------- the form (kept in the browser until posted)
	ob_key() {
		return `rpos_opening_form_${this._ob.company}`;
	},
	ob_load_form() {
		let f = null;
		try {
			f = JSON.parse(localStorage.getItem(this.ob_key()) || "null");
		} catch (e) {
			f = null;
		}
		this._obf = f && Array.isArray(f.rows) ? f : { date: this._ob.today, note: "", rows: [BLANK(), BLANK(), BLANK()] };
		if (!this._obf.rows.length) this._obf.rows.push(BLANK());
	},
	ob_save_form() {
		try {
			localStorage.setItem(this.ob_key(), JSON.stringify(this._obf));
		} catch (e) {
			/* private mode: the form just isn't kept */
		}
	},
	ob_rows() {
		this.$ob.find(".ob-body").html(this._obf.rows.map((r, i) => {
			const pt = (this._obacc[r.account] || {}).party_type;
			return `<tr><td class="no">${i + 1}</td>
				<td><input data-i="${i}" data-f="account" value="${esc(r.account)}" placeholder="${__("Account")}" autocomplete="off"
					class="${r.account && !this._obacc[r.account] ? "bad" : ""}"></td>
				<td><input data-i="${i}" data-f="party" value="${esc(pt ? r.party : "")}" placeholder="${pt ? __(pt) : ""}" autocomplete="off" ${pt ? "" : "disabled"}></td>
				<td class="amt"><input data-i="${i}" data-f="debit" type="number" min="0" step="any" inputmode="decimal" value="${esc(r.debit)}" placeholder="${__("Debit")}"></td>
				<td class="amt"><input data-i="${i}" data-f="credit" type="number" min="0" step="any" inputmode="decimal" value="${esc(r.credit)}" placeholder="${__("Credit")}"></td>
				<td class="x"><button class="rp-btn ghost sm" data-del="${i}" title="${__("Remove row")}">${icon("x")}</button></td></tr>`;
		}).join(""));
		this.ob_total();
	},
	ob_total() {
		const f = (v) => format_currency(v, this._ob.currency);
		const dr = this._obf.rows.reduce((t, r) => t + (Number(r.debit) || 0), 0);
		const cr = this._obf.rows.reduce((t, r) => t + (Number(r.credit) || 0), 0);
		const diff = Math.round((dr - cr) * 100) / 100;
		this.$ob.find(".ob-dr").text(f(dr));
		this.$ob.find(".ob-cr").text(f(cr));
		this.$ob.find(".ob-dl").text(diff ? __("Difference to {0}", [this._ob.equity_account || __("Opening Balance Equity")]) : __("Difference"));
		this.$ob.find(".ob-diff").text(diff ? `${f(Math.abs(diff))} ${diff > 0 ? __("credit") : __("debit")}` : f(0));
	},
	ob_add() {
		this._obf.rows.push(BLANK());
		this.ob_rows();
		this.ob_save_form();
		this.$ob.find(`[data-i="${this._obf.rows.length - 1}"][data-f=account]`).trigger("focus");
	},
	async ob_clear() {
		if (!(await this.confirm(__("Clear the rows of the new entry?")))) return;
		this._obf = { date: this._ob.today, note: "", rows: [BLANK(), BLANK(), BLANK()] };
		this.ob_save_form();
		this.master_opening(this.$ob.off());
	},
	async ob_post(btn) {
		const rows = this._obf.rows.filter((r) => r.account || Number(r.debit) || Number(r.credit));
		if (!rows.length) return this.toast(__("Enter at least one row"));
		const bad = rows.findIndex((r) => !this._obacc[r.account]);
		if (bad >= 0) return this.toast(__("Row {0}: choose an account from the list", [this._obf.rows.indexOf(rows[bad]) + 1]));
		if (!(await this.confirm(__("Post this opening entry as of {0}?", [this.d(this._obf.date)])))) return;
		btn.disabled = true;
		try {
			const s = await this.call(API + "post_opening", { data: { company: this._ob.company, date: this._obf.date, note: this._obf.note, rows } });
			this._obf = { date: this._obf.date, note: "", rows: [BLANK(), BLANK(), BLANK()] };
			this.ob_save_form();
			this.toast(__("Opening entry {0} posted", [s.posted]));
			this.master_opening(this.$ob.off());
		} finally {
			btn.disabled = false;
		}
	},

	// ---------------------------------------------------------------- account / party picker (like ERPNext's link field)
	ob_pick_open(inp) {
		const f = inp.dataset.f, i = Number(inp.dataset.i);
		let list;
		if (f === "account") list = this._ob.accounts.map((a) => ({ v: a.name, s: a.party_type ? __(a.party_type) : __(a.root) }));
		else {
			const pt = (this._obacc[this._obf.rows[i].account] || {}).party_type;
			list = (pt === "Supplier" ? this._ob.suppliers : this._ob.customers).map((v) => ({ v, s: "" }));
		}
		const q = inp.value.trim().toLowerCase();
		const hits = list.filter((x) => !q || x.v.toLowerCase().includes(q)).slice(0, 60);
		const $p = this.$ob.find(".ob-pick");
		this._obpick = { inp, hits, at: 0 };
		if (!hits.length) return $p.prop("hidden", true);
		const box = inp.getBoundingClientRect(), host = this.$ob.find(".rp-ob")[0].getBoundingClientRect();
		$p.html(hits.map((x, k) => `<div data-v="${esc(x.v)}" class="${k ? "" : "on"}">${esc(x.v)}${x.s ? `<small>${esc(x.s)}</small>` : ""}</div>`).join(""))
			.css(Object.assign({ top: box.bottom - host.top + 2, minWidth: Math.max(box.width, 260) },
				getComputedStyle(inp).direction === "rtl" ? { right: host.right - box.right, left: "auto" } : { left: box.left - host.left, right: "auto" }))
			.prop("hidden", false);
	},
	ob_pick_close(inp) {
		if (this._obpick && this._obpick.inp === inp) this.$ob.find(".ob-pick").prop("hidden", true);
		if (inp.dataset.f === "account" && document.activeElement !== inp) {
			const a = this._obacc[inp.value];
			$(inp).toggleClass("bad", !!inp.value && !a);
			// an account typed in full (not picked) that needs a customer / supplier: enable its party field
			const $party = this.$ob.find(`[data-i="${inp.dataset.i}"][data-f=party]`);
			if (a && !!a.party_type === $party.prop("disabled")) this.ob_rows();
		}
	},
	ob_pick_key(e) {
		const p = this._obpick, $p = this.$ob.find(".ob-pick");
		if (!p || $p.prop("hidden")) return;
		if (e.key === "ArrowDown" || e.key === "ArrowUp") {
			e.preventDefault();
			p.at = Math.max(0, Math.min(p.hits.length - 1, p.at + (e.key === "ArrowDown" ? 1 : -1)));
			$p.children().removeClass("on").eq(p.at).addClass("on")[0].scrollIntoView({ block: "nearest" });
		} else if (e.key === "Enter" || e.key === "Tab") {
			if (p.hits[p.at] && (e.key === "Enter" || p.inp.value)) {
				if (e.key === "Enter") e.preventDefault();
				this.ob_pick_choose(p.hits[p.at].v);
			}
		} else if (e.key === "Escape") $p.prop("hidden", true);
	},
	ob_pick_choose(v) {
		const inp = this._obpick.inp, i = Number(inp.dataset.i), f = inp.dataset.f, row = this._obf.rows[i];
		row[f] = v;
		if (f === "account" && !(this._obacc[v] || {}).party_type) row.party = "";
		this.$ob.find(".ob-pick").prop("hidden", true);
		this.ob_save_form();
		if (f === "account") {
			this.ob_rows();
			const pt = this._obacc[v].party_type;
			this.$ob.find(`[data-i="${i}"][data-f="${pt ? "party" : "debit"}"]`).trigger("focus");
		} else {
			inp.value = v;
			this.$ob.find(`[data-i="${i}"][data-f=debit]`).trigger("focus");
		}
	},

	// ---------------------------------------------------------------- posted entries
	ob_list() {
		const st = { Posted: "ok", Draft: "warn", Cancelled: "bad" };
		const f = (v) => format_currency(v, this._ob.currency);
		const rows = this._ob.entries;
		this.$ob.find(".ob-list").html(rows.length ? `<table class="rp-tbl ob-entries"><thead><tr><th>${__("Date")}</th><th>${__("Entry")}</th><th>${__("Note")}</th><th>${__("By")}</th>
			<th class="r">${__("Total")}</th><th>${__("Status")}</th><th></th></tr></thead><tbody>
			${rows.map((e) => `<tr><td>${esc(e.date_label)}</td><td>${esc(e.name)}</td>
				<td class="rp-muted note">${esc(e.note)}</td><td class="rp-muted">${esc(e.by)}</td><td class="r">${f(e.total)}</td>
				<td><span class="rp-badge ${st[e.status]}">${esc(__(e.status))}</span></td>
				<td><div class="acts"><button class="rp-btn sm" data-show="${esc(e.name)}">${__("View")}</button>
					${e.status === "Cancelled" ? "" : `<button class="rp-btn sm danger" data-cancel="${esc(e.name)}" data-st="${e.status}">${e.status === "Draft" ? __("Delete") : __("Cancel")}</button>`}</div></td></tr>`).join("")}
			</tbody></table>` : `<div class="rp-card-b rp-muted">${__("No opening entries yet")}</div>`);
	},
	ob_view(name) {
		const e = (this._ob.entries || []).find((x) => x.name === name);
		if (!e) return;
		const st = { Posted: "ok", Draft: "warn", Cancelled: "bad" };
		const f = (v) => format_currency(v, this._ob.currency);
		const dr = e.rows.reduce((a, r) => a + (r.debit || 0), 0);
		const cr = e.rows.reduce((a, r) => a + (r.credit || 0), 0);
		const m = this.modal({
			title: __("Opening entry {0}", [e.name]),
			wide: true,
			body: `<div class="rp-ob-meta"><span>${__("Date")}: <b>${esc(e.date_label)}</b></span><span>${__("By")}: <b>${esc(e.by)}</b></span>
					<span class="rp-badge ${st[e.status]}">${esc(__(e.status))}</span></div>
				${e.note ? `<p class="rp-muted" style="margin:6px 0 10px">${esc(e.note)}</p>` : ""}
				<table class="rp-tbl ob-rows"><thead><tr><th>${__("No.")}</th><th>${__("Account")}</th><th>${__("Party")}</th><th class="r">${__("Debit")}</th><th class="r">${__("Credit")}</th></tr></thead><tbody>
					${e.rows.map((r, i) => `<tr><td>${i + 1}</td><td>${esc(r.account)}</td><td class="rp-muted">${esc(r.party || "")}</td>
						<td class="r">${r.debit ? f(r.debit) : ""}</td><td class="r">${r.credit ? f(r.credit) : ""}</td></tr>`).join("")}
					<tr><td></td><td colspan="2"><b>${__("Total")}</b></td><td class="r"><b>${f(dr)}</b></td><td class="r"><b>${f(cr)}</b></td></tr></tbody></table>`,
			footer: e.status === "Cancelled" ? "" : `<button class="rp-btn danger" data-c>${e.status === "Draft" ? __("Delete") : __("Cancel entry")}</button>`,
		});
		m.$.on("click", "[data-c]", () => {
			m.close(true);
			this.ob_cancel(e.name, e.status);
		});
	},
	ob_cancel(name, status) {
		const m = this.modal({
			title: status === "Draft" ? __("Delete draft {0}", [name]) : __("Cancel opening entry {0}", [name]),
			body: `<p class="rp-muted">${__("Only this entry is reversed; the other opening entries stay as they are. Enter the correct amounts again as a new entry.")}</p>
				<div class="rp-field"><label>${__("Reason")}</label><input class="rp-input ob-reason"></div>`,
			footer: `<button class="rp-btn danger big" data-ok>${status === "Draft" ? __("Delete") : __("Cancel entry")}</button>`,
		});
		m.$.on("click", "[data-ok]", async () => {
			const s = await this.call(API + "cancel_opening", { name, reason: m.$.find(".ob-reason").val() });
			m.close(true);
			this._ob = s;
			this.ob_list();
			this.toast(__("{0} cancelled", [name]));
		});
	},
};
})();
