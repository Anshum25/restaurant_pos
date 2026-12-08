// Restaurant POS portal: Masters > Opening balance (Admins), mixed into the RPOS class (see page/rpos/rpos.js).
// Cash and bank balances on the day the business starts. Server side: restaurant_pos/opening.py.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const API = "opening.";

window.RPOSOpening = {
	async master_opening($b) {
		const s = await this.call(API + "get_opening", {}, false);
		if (this._mkey !== "opening" || !$b.closest("body").length) return; // another list was opened meanwhile
		this.$ob = $b;
		$b.html(`<div class="rp-scroll rp-pad rp-ob" style="flex:1"></div>`);
		$b.on("input", "[data-acc]", (e) => {
			this._ob.balances[e.target.dataset.acc] = e.target.value;
			this.ob_total();
		});
		$b.on("change", ".ob-date", (e) => (this._ob.date = e.target.value));
		$b.on("click", "[data-ob]", (e) => this["ob_" + e.currentTarget.dataset.ob]());
		this.ob_show(s);
	},
	ob_show(s) {
		this._ob = s;
		const posted = s.status === "Posted";
		const dis = posted ? "disabled" : "";
		const badge = { New: "", Draft: `<span class="rp-badge warn">${__("Draft, not in the accounts yet")}</span>`, Posted: `<span class="rp-badge ok">${icon("check")} ${__("Posted")} ${esc(s.name || "")}</span>` }[s.status];
		this.$ob.find(".rp-ob").html(`
			<div class="rp-toolbar"><label class="rp-label" style="margin:0">${__("Balances as of")}</label><input type="date" class="rp-input ob-date" style="width:auto" value="${esc(s.date)}" max="${frappe.datetime.get_today()}" ${dis}>
				${badge}<span class="grow"></span>${posted ? `<button class="rp-btn" data-ob="correct">${icon("edit")} ${__("Correct")}</button>`
					: `<button class="rp-btn" data-ob="save">${__("Save draft")}</button><button class="rp-btn primary" data-ob="post">${icon("check")} ${__("Post to accounts")}</button>`}</div>
			<p class="rp-muted">${__("The money {0} has on the day you start using the POS.", [`<b>${esc(s.company)}</b>`])}
				${s.branches.length > 1 ? __("It counts for all its branches together: {0}.", [esc(s.branches.join(", "))]) : ""}</p>
			<div class="rp-card"><table class="rp-tbl"><thead><tr><th>${__("Account")}</th><th class="r">${__("Opening balance")}</th></tr></thead><tbody>
				${s.accounts.map((a) => `<tr><td><b>${esc(a.label)}</b></td><td class="r"><input type="number" min="0" step="any" inputmode="decimal" data-acc="${esc(a.name)}" aria-label="${esc(a.label)}" value="${esc(s.balances[a.name] || "")}" placeholder="0" ${dis}></td></tr>`).join("")
					|| `<tr><td colspan="2" class="rp-empty">${__("No cash or bank accounts yet")}</td></tr>`}
				<tr class="pl-t"><td>${__("Total")}</td><td class="r ob-total"></td></tr></tbody></table></div>`);
		this.ob_total();
	},
	ob_total() {
		const sum = Object.values(this._ob.balances).reduce((t, v) => t + (Number(v) || 0), 0);
		this.$ob.find(".ob-total").text(format_currency(sum, this._ob.currency));
	},
	ob_args() {
		const { company, name, modified, date, balances } = this._ob;
		return { company, name, modified, date, balances };
	},
	async ob_save() {
		this.ob_show(await this.call(API + "save_opening", { data: this.ob_args() }));
		this.toast(__("Draft saved"));
	},
	async ob_post() {
		if (!(await this.confirm(__("Post the opening balance as of {0} to the accounts?", [frappe.datetime.str_to_user(this._ob.date)])))) return;
		this.ob_show(await this.call(API + "save_opening", { data: this.ob_args(), post: 1 }));
		this.toast(__("Opening balance posted"));
	},
	ob_correct() {
		const m = this.modal({
			title: __("Correct the opening balance"),
			body: `<p class="rp-muted">${__("The posted entry is cancelled and its amounts come back as a draft. Change them and post again.")}</p>
				<div class="rp-field"><label>${__("Reason")}</label><input class="ob-reason"></div>`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Correct")}</button>`,
		});
		m.$.on("click", "[data-ok]", async () => {
			const s = await this.call(API + "correct_opening", { data: this.ob_args(), reason: m.$.find(".ob-reason").val() });
			m.close(true);
			this.ob_show(s);
		});
	},
};
})();
