// Restaurant POS portal: offline billing and sync (blueprint 3.3 / 10).
// When the internet drops, the till keeps selling on the "offline till": the menu and tables it saved last time,
// dine-in or takeaway, kitchen tickets and a provisional receipt through the browser print dialog, and payment
// in the modes the manager allows offline (cash only unless listed). Every sale is kept on this till as a ticket
// and sent to the server when the connection is back (offline.sync), where it becomes a normal order, kitchen
// ticket, bill and tax invoice. Server: offline.py, offline_core.py. Service worker: /rpos-sw.js (rpos_sw.js).
// Masters > Offline billing lists what came in and what a manager should look at.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const SITE = (frappe.boot && frappe.boot.sitename) || location.host;
const K = (k) => `rpos_off_${SITE}_${k}`;
const LS = {
	get(k, d) {
		try {
			const v = localStorage.getItem(K(k));
			return v == null ? d : JSON.parse(v);
		} catch (e) {
			return d;
		}
	},
	set(k, v) {
		try {
			localStorage.setItem(K(k), JSON.stringify(v));
			return true;
		} catch (e) {
			return false; // storage full
		}
	},
	del(k) {
		localStorage.removeItem(K(k));
	},
};
const uid = () => (window.crypto && crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2, 12));
const r2 = (v) => Math.round((+v || 0) * 100 + 1e-6) / 100;
const line_total = (l) => r2((+l.qty || 0) * ((+l.price || 0) + (+l.modifier_amount || 0)));
const tk_total = (t) => r2((t.lines || []).reduce((a, l) => a + line_total(l), 0));
const tk_paid = (t) => r2((t.payments || []).reduce((a, p) => a + (+p.amount || 0), 0));
const now_str = () => moment().format("YYYY-MM-DD HH:mm:ss");

function device() {
	let d = LS.get("device");
	if (!d) {
		d = "T" + Math.random().toString(36).slice(2, 6).toUpperCase();
		LS.set("device", d);
	}
	return d;
}
function next_no() {
	const n = (LS.get("seq", 0) || 0) + 1;
	LS.set("seq", n);
	return `OFF-${device()}-${String(n).padStart(4, "0")}`;
}

function style_once() {
	if (document.getElementById("rp-off-css")) return;
	const st = document.createElement("style");
	st.id = "rp-off-css";
	st.textContent = `
		.rpos.rp-offbar { position: fixed; inset: 0 0 auto; z-index: 1100; display: flex; gap: 10px; align-items: center; justify-content: center; padding: 6px 12px; font-weight: 600; font-size: 13px; color: var(--text-on-red); background: var(--danger); }
		.rpos.rp-offbar.sync { background: var(--tbl-billed); } .rp-offbar .rp-btn { padding: 3px 10px; min-height: 0; }
		.rpos.rp-offtill { position: fixed; inset: 0; z-index: 1050; background: var(--rp-bg); display: grid; grid-template-columns: 1fr; grid-template-rows: auto 1fr; font-size: 14px; }
		.rp-offtill .ot-h { display: flex; gap: 10px; align-items: center; padding: 34px 14px 10px; background: var(--rp-card); border-bottom: 1px solid var(--rp-line); flex-wrap: wrap; }
		.rp-offtill .ot-h h2 { margin: 0; font-size: 18px; } .rp-offtill .ot-h .sp { flex: 1; }
		.rp-offtill .ot-b { display: grid; grid-template-columns: 1fr 380px; min-height: 0; }
		.rp-offtill .ot-menu { display: flex; flex-direction: column; min-height: 0; padding: 10px; gap: 8px; }
		.rp-offtill .ot-cats { display: flex; gap: 6px; flex-wrap: wrap; }
		.rp-offtill .ot-cats button { border: 1px solid var(--rp-line); background: var(--surface); border-radius: var(--radius-md); padding: 4px 12px; cursor: pointer; }
		.rp-offtill .ot-cats button.on { background: var(--rp-ink); color: var(--text-on-red); }
		.rp-offtill .ot-grid { flex: 1; overflow: auto; display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 8px; align-content: start; }
		.rp-offtill .ot-it { background: var(--surface); border: 1px solid var(--rp-line); border-radius: var(--radius-sm); padding: 10px; text-align: start; cursor: pointer; min-height: 72px; }
		.rp-offtill .ot-it b { display: block; } .rp-offtill .ot-it small { color: var(--rp-muted); }
		.rp-offtill .ot-cart { background: var(--surface); border-inline-start: 1px solid var(--rp-line); display: flex; flex-direction: column; min-height: 0; }
		.rp-offtill .ot-ctop { padding: 10px; border-bottom: 1px solid var(--rp-line); display: grid; gap: 6px; }
		.rp-offtill .ot-lines { flex: 1; overflow: auto; padding: 6px 10px; }
		.rp-offtill .ot-l { display: grid; grid-template-columns: 1fr auto auto; gap: 6px; align-items: center; padding: 6px 0; border-bottom: 1px dashed var(--rp-line); }
		.rp-offtill .ot-l.sent { opacity: .65; } .rp-offtill .ot-l small { display: block; color: var(--rp-muted); }
		.rp-offtill .ot-q { display: flex; gap: 4px; align-items: center; } .rp-offtill .ot-q button { width: 28px; height: 28px; border-radius: 50%; border: 1px solid var(--rp-line); background: var(--surface); cursor: pointer; }
		.rp-offtill .ot-foot { padding: 10px; border-top: 1px solid var(--rp-line); display: grid; gap: 8px; }
		.rp-offtill .ot-tot { display: flex; justify-content: space-between; font-size: 18px; font-weight: 700; }
		.rp-offtill .ot-acts { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
		@media (max-width: 820px) { .rp-offtill .ot-b { grid-template-columns: 1fr; grid-template-rows: 1fr 46%; } .rp-offtill .ot-cart { border-inline-start: 0; border-top: 1px solid var(--rp-line); } }
	`;
	document.head.appendChild(st);
}
style_once();

window.RP_MASTERS = window.RP_MASTERS || [];
window.RP_MASTERS.push({
	group: __("Offline billing"),
	before: __("Head office"),
	items: [["offline", "refresh", __("Offline tickets"), __("Sales made while the till was offline")]],
});

window.RP_SETTINGS = window.RP_SETTINGS || [];
window.RP_SETTINGS.push({
	key: "offline_billing", title: __("Offline billing"), icon: "refresh",
	html: (st, inp, chk) => `${chk("s-ob", st.offline_billing ?? 1, __("Keep billing on the till when the internet is down"))}
		<div class="rp-field"><label>${__("Payment modes allowed offline (one per line; empty = cash only)")}</label><textarea class="rp-input s-opm" rows="3">${esc(st.offline_pay_modes || "")}</textarea></div>
		<div class="rp-grid2">${inp("s-omh", st.offline_max_hours ?? 12, __("Stop offline billing after (hours without a connection, 0 = no limit)"), "number", 'min="0"')}
		${inp("s-opt", st.offline_price_tolerance || 0, __("Accept a price difference up to (no manager review)"), "number", 'min="0" step="0.01"')}</div>
		<p class="rp-muted">${__("Card payments taken offline need a terminal that works on its own; the approval code from the slip is asked for. Receipts printed offline are provisional: the tax invoice is made when the ticket reaches the server.")}</p>`,
	read: (c, v) => ({ offline_billing: c(".s-ob"), offline_pay_modes: v(".s-opm"), offline_max_hours: v(".s-omh"), offline_price_tolerance: v(".s-opt") }),
});

window.RPOSOffline = {
	// ------------------------------------------------------------ saved menu, connection, banner
	offline_saved() {
		// called after every successful get_boot: keep what the till needs to sell without the server
		this._offline_ok();
		LS.set("boot", { boot: this.boot, saved_at: Date.now() });
		this.call("offline.config", {}, false).then((c) => {
			LS.set("config", c || {});
			if (c && c.enabled) this.offline_sw();
		}).catch(() => {});
		if (this.can("order")) this.call("get_tables", {}, false).then((t) => LS.set("tables", t || [])).catch(() => {});
		this.offline_watch();
		this.offline_bar();
		this.offline_sync();
	},
	offline_watch() {
		if (this._off_watch) return;
		this._off_watch = true;
		window.addEventListener("offline", () => this.offline_net_error());
		window.addEventListener("online", () => this.offline_probe());
	},
	offline_sw() {
		if (this._off_sw || !("serviceWorker" in navigator)) return;
		this._off_sw = true;
		navigator.serviceWorker.register("/rpos-sw.js", { scope: "/app/rpos" }).catch(() => {});
	},
	offline_forget() {
		LS.del("boot");
		LS.del("tables");
		if (window.caches) caches.keys().then((ks) => ks.filter((k) => k.startsWith("rpos-offline-")).forEach((k) => caches.delete(k)));
	},
	offline_cfg() {
		return LS.get("config", {}) || {};
	},
	offline_tickets() {
		return LS.get("tickets", []) || [];
	},
	offline_store(list) {
		if (!LS.set("tickets", list)) frappe.msgprint(__("This till's storage is full: the ticket could not be kept. Reconnect to send the waiting tickets."));
		this.offline_bar();
	},
	offline_net_error() {
		if (this._offline) return;
		this._offline = true;
		if (!LS.get("since")) LS.set("since", Date.now());
		clearInterval(this._off_probe);
		this._off_probe = setInterval(() => this.offline_probe(), 10000);
		this.offline_bar();
		if (this._ot_open) this.ot_head();
	},
	_offline_ok() {
		this._offline = false;
		clearInterval(this._off_probe);
		LS.del("since");
	},
	async offline_probe() {
		try {
			const r = await fetch("/api/method/ping", { cache: "no-store", credentials: "same-origin" });
			if (!r.ok) return;
		} catch (e) {
			return;
		}
		this._offline_ok();
		this.offline_bar();
		if (this._ot_open) this.ot_head();
		await this.offline_sync();
	},
	offline_bar() {
		$(".rp-offbar").remove();
		const waiting = this.offline_tickets().filter((t) => t.status !== "open").length;
		let html = "";
		if (this._offline) {
			const can_till = !this._ot_open && this.offline_cfg().enabled && LS.get("boot");
			html = `<div class="rpos rp-offbar">${icon("alert")} <span>${__("No connection to the server")}${waiting ? " · " + __("{0} offline ticket(s) on this till", [waiting]) : ""}</span>
				${can_till ? `<button class="rp-btn sm" data-offtill>${__("Open offline till")}</button>` : ""}</div>`;
		} else if (this._off_syncing || (waiting && !this._ot_open)) {
			html = `<div class="rpos rp-offbar sync">${icon("refresh")} <span>${this._off_syncing ? __("Sending {0} offline ticket(s)...", [waiting]) : __("{0} offline ticket(s) waiting to be sent", [waiting])}</span>
				${this._off_syncing ? "" : `<button class="rp-btn sm" data-offsync>${__("Send now")}</button>`}</div>`;
		}
		if (!html) return;
		const $b = $(html).appendTo(document.body);
		$b.find("[data-offtill]").on("click", () => this.go_offline_till());
		$b.find("[data-offsync]").on("click", () => this.offline_sync(true));
	},
	offline_start(e) {
		// get_boot failed: only a missing connection (no HTTP status) opens the offline till
		if (e && e.status) return false;
		const saved = LS.get("boot");
		if (!saved || !saved.boot || !this.offline_cfg().enabled) return false;
		this.boot = saved.boot;
		this.session = Object.assign({ token: "user" }, this.boot.me);
		this.offline_watch();
		this.offline_net_error();
		this.go_offline_till();
		return true;
	},

	// ------------------------------------------------------------ sync
	async offline_sync(loud) {
		if (this._off_syncing || this._offline) return;
		const ready = this.offline_tickets().filter((t) => t.status !== "open");
		if (!ready.length) return;
		this._off_syncing = true;
		this.offline_bar();
		try {
			const res = (await this.call("offline.sync", { tickets: JSON.stringify(ready), device: device() }, false)) || [];
			const done = new Set(res.map((r) => r.client_id));
			this.offline_store(this.offline_tickets().filter((t) => !done.has(t.client_id)));
			const look = res.filter((r) => r.status !== "Synced");
			LS.set("last_sync", { at: Date.now(), sent: res.length, look: look.length });
			this.toast(look.length ? __("{0} offline ticket(s) sent; {1} need a manager's look (Masters > Offline tickets)", [res.length, look.length])
				: __("{0} offline ticket(s) sent to the server", [res.length]));
			if (this._ot && done.has(this._ot.client_id)) this.ot_new();
			if (this._ot_open) this.ot_render();
		} catch (e) {
			if (loud) frappe.msgprint(__("The offline tickets could not be sent yet. They stay on this till."));
		} finally {
			this._off_syncing = false;
			this.offline_bar();
		}
	},

	// ------------------------------------------------------------ offline till screen
	go_offline_till() {
		const cfg = this.offline_cfg();
		if (!cfg.enabled) return frappe.msgprint(__("Offline billing is switched off in Settings."));
		if (!this.can("order")) return frappe.msgprint(__("Only staff who take orders can use the offline till."));
		this._ot_open = true;
		this._ot_cat = "";
		this._ot_q = "";
		$(".rp-offtill").remove();
		this.$ot = $(`<div class="rpos rp-offtill"><div class="ot-h"></div><div class="ot-b"><div class="ot-menu"></div><div class="ot-cart"></div></div></div>`).appendTo(document.body);
		if (!this._ot) this.ot_new();
		this.ot_bind();
		this.ot_render();
		this.offline_bar();
	},
	ot_close() {
		this._ot_open = false;
		if (this.$ot) this.$ot.remove();
		this.$ot = null;
		this.offline_bar();
		if (!this._offline) this.load_boot();
	},
	ot_new(type) {
		const last = this._ot || {};
		this._ot = { client_id: uid(), offline_no: "", order_type: type || last.order_type || "Takeaway", table: null, table_name: "", guests: 1,
			lines: [], payments: [], status: "open", sold_at: now_str(), staff: (this.boot.me || {}).staff, device: device() };
	},
	ot_limit() {
		const since = LS.get("since");
		const h = +this.offline_cfg().max_hours || 0;
		if (h && since && Date.now() - since > h * 3600000) return __("The till has been offline for more than {0} hours: offline billing has stopped. Reconnect to continue.", [h]);
		return "";
	},
	ot_save() {
		const t = this._ot;
		if (!t.offline_no) t.offline_no = next_no();
		const list = this.offline_tickets().filter((x) => x.client_id !== t.client_id);
		list.push(JSON.parse(JSON.stringify(t)));
		this.offline_store(list);
	},
	ot_head() {
		if (!this.$ot) return;
		const since = LS.get("since");
		const n = this.offline_tickets().length;
		this.$ot.find(".ot-h").html(`<h2>${icon("receipt")} ${__("Offline till")}</h2>
			<span class="rp-badge ${this._offline ? "bad" : "ok"}">${this._offline ? (since ? __("Offline since {0}", [moment(since).format("HH:mm")]) : __("Offline")) : __("Connected again")}</span>
			<span class="rp-muted">${esc(this.boot.outlet.outlet_name)} · ${__("Till")} ${esc(device())}</span><span class="sp"></span>
			<button class="rp-btn" data-ot="list">${icon("list")} ${__("Tickets on this till")} (${n})</button>
			${this._offline ? "" : `<button class="rp-btn primary" data-ot="close">${icon("back")} ${__("Back to the POS")}</button>`}`);
	},
	ot_price(it, variant) {
		if (variant) {
			const v = (it.variants || []).find((x) => x.name === variant);
			if (v) return +v.rate || 0;
		}
		const cp = (it.channel_prices || []).find((c) => c.channel === this._ot.order_type);
		if (cp && +cp.rate) return +cp.rate;
		if (cp && +cp.markup_percent) return r2((+it.price || 0) * (1 + cp.markup_percent / 100));
		return +it.price || 0;
	},
	ot_render() {
		if (!this.$ot) return;
		this.ot_head();
		const b = this.boot;
		const cats = (b.categories || []).filter((c) => (b.items || []).some((i) => i.category === c.name && i.available));
		const q = (this._ot_q || "").toLowerCase();
		const items = (b.items || []).filter((i) => i.available && (!this._ot_cat || i.category === this._ot_cat)
			&& (!q || (i.item_name || "").toLowerCase().includes(q) || (i.item_name_ar || "").includes(q)));
		this.$ot.find(".ot-menu").html(`<input class="rp-input ot-q" placeholder="${__("Search dishes")}" value="${esc(this._ot_q || "")}">
			<div class="ot-cats"><button class="${this._ot_cat ? "" : "on"}" data-oc="">${__("All")}</button>${cats.map((c) => `<button class="${this._ot_cat === c.name ? "on" : ""}" data-oc="${esc(c.name)}">${esc(c.category_name)}</button>`).join("")}</div>
			<div class="ot-grid">${items.map((i) => `<button class="ot-it" data-oi="${esc(i.name)}"><b>${esc(i.item_name)}</b><small>${this.fmt(this.ot_price(i))}${(i.variants || []).length ? " · " + __("portions") : ""}</small></button>`).join("") || `<p class="rp-muted">${__("No dishes")}</p>`}</div>`);
		this.ot_render_cart();
	},
	ot_render_cart() {
		const t = this._ot;
		const tables = LS.get("tables", []) || [];
		const busy = new Set(this.offline_tickets().filter((x) => x.table && x.client_id !== t.client_id && x.status !== "paid").map((x) => x.table));
		const total = tk_total(t);
		const unsent = t.lines.some((l) => !l.sent);
		const pays = this.offline_cfg().modes || [];
		this.$ot.find(".ot-cart").html(`<div class="ot-ctop">
				<div class="rp-grid2"><select class="rp-input ot-type" ${t.lines.some((l) => l.sent) ? "disabled" : ""}>${["Takeaway", "Dine-in"].map((x) => `<option value="${x}" ${t.order_type === x ? "selected" : ""}>${__(x)}</option>`).join("")}</select>
				${t.order_type === "Dine-in" ? `<select class="rp-input ot-table" ${t.lines.some((l) => l.sent) ? "disabled" : ""}><option value="">${__("Table")}...</option>${tables.map((x) => `<option value="${esc(x.name)}" ${t.table === x.name ? "selected" : ""}>${esc(x.table_name)}${busy.has(x.name) ? " · " + __("offline ticket open") : x.current_order ? " · " + __("had an order") : ""}</option>`).join("")}</select>` : `<span class="rp-muted" style="align-self:center">${t.offline_no ? esc(t.offline_no) : __("New ticket")}</span>`}</div>
				${t.order_type === "Dine-in" ? `<div class="rp-grid2"><label class="rp-muted" style="align-self:center">${__("Guests")}</label><input class="rp-input ot-guests" type="number" min="1" value="${t.guests || 1}"></div>` : ""}
			</div>
			<div class="ot-lines">${t.lines.map((l, i) => `<div class="ot-l ${l.sent ? "sent" : ""}"><div><b>${esc(l.item_name)}</b>${l.variant ? ` (${esc(l.variant)})` : ""}
					${l.modifier_names ? `<small>+ ${esc(l.modifier_names)}</small>` : ""}${l.notes ? `<small>** ${esc(l.notes)}</small>` : ""}${l.sent ? `<small>${__("in the kitchen")}</small>` : ""}</div>
				<div class="ot-q">${l.sent ? `<b>${l.qty}</b>` : `<button data-ol="${i}" data-d="-1">-</button><b>${l.qty}</b><button data-ol="${i}" data-d="1">+</button>`}</div>
				<div class="r">${this.fmt(line_total(l))}${l.sent ? "" : `<br><a href="#" data-on="${i}" class="rp-muted">${__("note")}</a>`}</div></div>`).join("") || `<p class="rp-muted">${__("Tap a dish to add it.")}</p>`}</div>
			<div class="ot-foot"><div class="ot-tot"><span>${__("Total")}</span><span>${this.fmt(total)}</span></div>
				<p class="rp-muted" style="margin:0">${__("Provisional: the tax invoice is made when this till is back online. Service charge is not added offline.")}</p>
				<div class="ot-acts"><button class="rp-btn" data-ot="kot" ${unsent ? "" : "disabled"}>${icon("printer")} ${__("Send to kitchen")}</button>
				<button class="rp-btn green" data-ot="pay" ${t.lines.length && this.can("pay") && pays.length ? "" : "disabled"}>${icon("card")} ${__("Pay")}</button></div>
				<button class="rp-btn ghost" data-ot="new">${icon("plus")} ${__("New ticket")}</button></div>`);
	},
	ot_bind() {
		const $o = this.$ot;
		$o.on("click", "[data-ot]", (e) => {
			const a = e.currentTarget.dataset.ot;
			if (a === "close") return this.ot_close();
			if (a === "list") return this.ot_list();
			if (a === "kot") return this.ot_kot();
			if (a === "pay") return this.ot_pay();
			if (a === "new") return this.ot_keep_and_new();
		});
		$o.on("click", "[data-oc]", (e) => {
			this._ot_cat = e.currentTarget.dataset.oc;
			this.ot_render();
		});
		$o.on("input", ".ot-q", frappe.utils.debounce((e) => {
			this._ot_q = e.target.value;
			this.ot_render();
			const $q = this.$ot.find(".ot-q");
			$q.focus();
			$q[0].setSelectionRange($q.val().length, $q.val().length);
		}, 250));
		$o.on("click", "[data-oi]", (e) => this.ot_add(e.currentTarget.dataset.oi));
		$o.on("click", "[data-ol]", (e) => {
			const l = this._ot.lines[+e.currentTarget.dataset.ol];
			l.qty = Math.max(0, l.qty + +e.currentTarget.dataset.d);
			if (!l.qty) this._ot.lines.splice(+e.currentTarget.dataset.ol, 1);
			this.ot_render_cart();
		});
		$o.on("click", "[data-on]", (e) => {
			e.preventDefault();
			const l = this._ot.lines[+e.currentTarget.dataset.on];
			const n = prompt(__("Note for the kitchen"), l.notes || "");
			if (n !== null) {
				l.notes = n.slice(0, 140);
				this.ot_render_cart();
			}
		});
		$o.on("change", ".ot-type", (e) => {
			this._ot.order_type = e.target.value;
			if (this._ot.order_type !== "Dine-in") this._ot.table = null;
			this._ot.lines.forEach((l) => {
				const it = (this.boot.items || []).find((i) => i.name === l.menu_item);
				if (it) l.price = this.ot_price(it, l.variant);
			});
			this.ot_render_cart();
		});
		$o.on("change", ".ot-table", (e) => {
			const tb = (LS.get("tables", []) || []).find((x) => x.name === e.target.value);
			const open = this.offline_tickets().find((x) => x.table && x.table === e.target.value && x.status !== "paid" && x.client_id !== this._ot.client_id);
			if (open && !this._ot.lines.length) {
				this._ot = JSON.parse(JSON.stringify(open)); // the table already has an offline ticket: carry on with it
				this.toast(__("Opened the table's offline ticket {0}", [open.offline_no]));
				return this.ot_render_cart();
			}
			this._ot.table = tb ? tb.name : null;
			this._ot.table_name = tb ? tb.table_name : "";
			if (tb && tb.current_order) this.toast(__("This table had an order on the server: the dishes will be added to it when the till reconnects."));
		});
		$o.on("change", ".ot-guests", (e) => (this._ot.guests = Math.max(1, +e.target.value || 1)));
	},
	ot_add(name) {
		const why = this.ot_limit();
		if (why) return frappe.msgprint(why);
		const it = (this.boot.items || []).find((i) => i.name === name);
		if (!it) return;
		const groups = (it.modifier_groups || []).map((g) => (this.boot.modifier_groups || {})[g]).filter(Boolean);
		const push = (variant, mods) => {
			const t = this._ot;
			const ids = mods.map((m) => m.id);
			const same = t.lines.find((l) => !l.sent && l.menu_item === name && (l.variant || "") === (variant || "") && JSON.stringify(l.modifiers) === JSON.stringify(ids) && !l.notes);
			if (same) same.qty += 1;
			else t.lines.push({ menu_item: name, item_name: it.item_name, variant: variant || "", price: this.ot_price(it, variant), modifiers: ids,
				modifier_names: mods.map((m) => m.name).join(", "), modifier_amount: r2(mods.reduce((a, m) => a + (+m.price || 0), 0)), qty: 1, notes: "", station: it.station || "" });
			this.ot_render_cart();
		};
		if (!(it.variants || []).length && !groups.length) return push("", []);
		const m = this.modal({
			title: it.item_name,
			body: `${(it.variants || []).length ? `<div class="rp-field"><label>${__("Portion")}</label>${it.variants.map((v, i) => `<label class="rp-check"><input type="radio" name="otv" value="${esc(v.name)}" ${i ? "" : "checked"}> ${esc(v.name)} · ${this.fmt(v.rate)}</label>`).join("")}</div>` : ""}
				${groups.map((g) => `<div class="rp-field" data-g="${esc(g.name)}" data-min="${g.min || 0}" data-max="${g.max || 0}"><label>${esc(g.name)}${g.min ? ` (${__("choose at least {0}", [g.min])})` : ""}${g.max ? ` (${__("up to {0}", [g.max])})` : ""}</label>
					${g.options.map((o) => `<label class="rp-check"><input type="checkbox" value="${esc(o.id)}"> ${esc(o.name)}${+o.price ? " · " + this.fmt(o.price) : ""}</label>`).join("")}</div>`).join("")}`,
			footer: `<button class="rp-btn primary" data-ok>${__("Add")}</button>`,
		});
		m.$.find("[data-ok]").on("click", () => {
			const mods = [];
			for (const el of m.$.find("[data-g]").toArray()) {
				const g = groups.find((x) => x.name === el.dataset.g);
				const picked = $(el).find("input:checked").toArray().map((x) => g.options.find((o) => o.id === x.value));
				if (picked.length < +el.dataset.min) return frappe.msgprint(__("Choose at least {0} in {1}", [el.dataset.min, g.name]));
				if (+el.dataset.max && picked.length > +el.dataset.max) return frappe.msgprint(__("Choose up to {0} in {1}", [el.dataset.max, g.name]));
				mods.push(...picked);
			}
			push(m.$.find("input[name=otv]:checked").val() || "", mods);
			m.close();
		});
	},
	ot_check() {
		const t = this._ot;
		if (!t.lines.length) return __("Add a dish first");
		if (t.order_type === "Dine-in" && !t.table) return __("Choose the table");
		return this.ot_limit();
	},
	ot_kot() {
		const why = this.ot_check();
		if (why) return frappe.msgprint(why);
		const t = this._ot;
		const fresh = t.lines.filter((l) => !l.sent);
		if (!fresh.length) return;
		if (!t.offline_no) t.offline_no = next_no();
		t.round = (t.round || 0) + 1;
		this.ot_print_kot(t, fresh);
		fresh.forEach((l) => (l.sent = 1));
		if (t.status === "open") t.status = "sent";
		this.ot_save();
		this.toast(__("Kitchen ticket printed · {0}", [t.offline_no]));
		if (t.order_type === "Dine-in") this.ot_new("Dine-in"); // the table's ticket stays on the till for more rounds and payment
		this.ot_render();
	},
	ot_keep_and_new() {
		const t = this._ot;
		if (t.lines.some((l) => !l.sent) && !confirm(__("Dishes not sent to the kitchen will be dropped. Start a new ticket?"))) return;
		t.lines = t.lines.filter((l) => l.sent);
		if (t.lines.length) this.ot_save();
		this.ot_new();
		this.ot_render();
	},
	ot_pay() {
		const why = this.ot_check();
		if (why) return frappe.msgprint(why);
		const t = this._ot;
		const total = tk_total(t);
		const modes = this.offline_cfg().modes || [];
		const m = this.modal({
			title: __("Payment · {0}", [this.fmt(total)]),
			body: `${modes.map((p, i) => `<div class="rp-grid2" data-pm="${esc(p.mode)}"><div class="rp-field"><label>${esc(p.mode)}</label><input class="rp-input pm-amt" type="number" step="0.01" min="0" value="${i ? "" : total}"></div>
				${p.terminal_provider ? `<div class="rp-field"><label>${__("Approval code from the slip")}</label><input class="rp-input pm-code" maxlength="12"></div>` : "<div></div>"}</div>`).join("")}
				<div class="ot-tot"><span>${__("Change")}</span><span class="pm-chg">${this.fmt(0)}</span></div>
				<p class="rp-muted">${__("Only the payment modes allowed offline are shown. A card needs a terminal that works without this till.")}</p>`,
			footer: `<button class="rp-btn green" data-ok>${icon("check")} ${__("Paid · print receipt")}</button>`,
		});
		const read = () => m.$.find("[data-pm]").toArray().map((el) => {
			const mode = modes.find((p) => p.mode === el.dataset.pm);
			return { mode: mode.mode, is_cash: mode.is_cash, terminal: mode.terminal_provider, amount: r2($(el).find(".pm-amt").val()), approval_code: ($(el).find(".pm-code").val() || "").trim() };
		}).filter((p) => p.amount > 0);
		const upd = () => {
			const ps = read();
			const got = r2(ps.reduce((a, p) => a + p.amount, 0));
			m.$.find(".pm-chg").text(this.fmt(Math.max(0, r2(got - total))));
		};
		m.$.on("input", ".pm-amt", upd);
		m.$.find("[data-ok]").on("click", () => {
			const ps = read();
			const got = r2(ps.reduce((a, p) => a + p.amount, 0));
			if (got + 0.005 < total) return frappe.msgprint(__("Payment is short by {0}", [this.fmt(total - got)]));
			const non_cash = r2(ps.filter((p) => !p.is_cash).reduce((a, p) => a + p.amount, 0));
			if (non_cash > total + 0.005) return frappe.msgprint(__("Only cash can be more than the bill"));
			const nocode = ps.find((p) => p.terminal && !/^[A-Za-z0-9]{2,12}$/.test(p.approval_code));
			if (nocode) return frappe.msgprint(__("Enter the approval code from the {0} slip", [nocode.mode]));
			const change = r2(got - total);
			// the change goes back from the cash, so the ticket carries exactly what stayed in the drawer
			let left = change;
			for (const p of ps.slice().reverse()) {
				if (left <= 0 || !p.is_cash) continue;
				const cut = Math.min(left, p.amount);
				p.amount = r2(p.amount - cut);
				left = r2(left - cut);
			}
			t.payments = ps.filter((p) => p.amount > 0).map((p) => ({ mode: p.mode, amount: p.amount, approval_code: p.approval_code || undefined }));
			t.change = change;
			if (!t.offline_no) t.offline_no = next_no();
			const fresh = t.lines.filter((l) => !l.sent);
			if (fresh.length) {
				t.round = (t.round || 0) + 1;
				this.ot_print_kot(t, fresh);
				fresh.forEach((l) => (l.sent = 1));
			}
			t.status = "paid";
			t.paid_at = now_str();
			this.ot_save();
			m.close();
			this.ot_print_receipt(t);
			this.toast(change > 0 ? __("Paid · give {0} change", [this.fmt(change)]) : __("Paid"));
			this.ot_new();
			this.ot_render();
			this.offline_sync();
		});
	},
	ot_list() {
		const list = this.offline_tickets().slice().reverse();
		const last = LS.get("last_sync");
		const m = this.modal({
			title: __("Tickets on this till"), wide: true,
			body: `${last ? `<p class="rp-muted">${__("Last sent {0}: {1} ticket(s), {2} for a manager to look at", [moment(last.at).format("DD MMM HH:mm"), last.sent, last.look])}</p>` : ""}
				${list.length ? `<table class="rp-tbl"><thead><tr><th>${__("Ticket")}</th><th>${__("Order")}</th><th>${__("Status")}</th><th class="r">${__("Total")}</th><th></th></tr></thead><tbody>
				${list.map((t) => `<tr><td><b>${esc(t.offline_no || __("draft"))}</b><br><small>${esc(String(t.sold_at || "").slice(11, 16))}</small></td><td>${esc(__(t.order_type))} ${esc(t.table_name || "")}</td>
					<td><span class="rp-badge ${t.status === "paid" ? "ok" : "warn"}">${t.status === "paid" ? __("Paid") : t.status === "sent" ? __("In the kitchen, not paid") : __("Open")}</span></td><td class="r">${this.fmt(tk_total(t))}</td>
					<td class="r">${t.status !== "paid" ? `<button class="rp-btn sm" data-open="${esc(t.client_id)}">${__("Open")}</button>` : `<button class="rp-btn sm" data-rp="${esc(t.client_id)}">${icon("printer")}</button>`}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No tickets waiting on this till.")}</p>`}`,
			footer: this._offline ? "" : `<button class="rp-btn primary" data-sync>${icon("refresh")} ${__("Send now")}</button>`,
		});
		m.$.find("[data-open]").on("click", (e) => {
			const t = this.offline_tickets().find((x) => x.client_id === e.currentTarget.dataset.open);
			if (!t) return;
			this._ot = JSON.parse(JSON.stringify(t));
			m.close();
			this.ot_render();
		});
		m.$.find("[data-rp]").on("click", (e) => {
			const t = this.offline_tickets().find((x) => x.client_id === e.currentTarget.dataset.rp);
			if (t) this.ot_print_receipt(t, true);
		});
		m.$.find("[data-sync]").on("click", async () => {
			m.close();
			await this.offline_sync(true);
		});
	},

	// ------------------------------------------------------------ paper (browser print dialog: no server needed)
	ot_print_kot(t, lines) {
		this.print_html_dialog(`<div class="c big">${__("KITCHEN ORDER")}</div><div class="c">${__("Offline")} · ${__("Not a bill")}</div><hr>
			<table><tr><td class="big">${esc(t.table_name || __(t.order_type))}</td><td class="r">${esc(t.offline_no)}</td></tr>
			<tr><td>${__("Round")} ${t.round || 1} · ${esc((this.boot.me || {}).staff_name || "")}</td><td class="r">${moment().format("HH:mm")}</td></tr></table><hr>
			<table>${lines.map((l) => `<tr><td class="kq">${l.qty}</td><td><span class="kn">${esc(l.item_name)}${l.variant ? " (" + esc(l.variant) + ")" : ""}</span>
				${l.modifier_names ? `<br>+ ${esc(l.modifier_names)}` : ""}${l.notes ? `<br>** ${esc(l.notes)}` : ""}</td></tr>`).join("")}</table><hr>`);
	},
	ot_print_receipt(t, copy) {
		const o = this.boot.outlet;
		this.print_html_dialog(`<h1>${esc(o.outlet_name)}</h1>${o.outlet_name_ar ? `<div class="c ar">${esc(o.outlet_name_ar)}</div>` : ""}
			${o.address ? `<div class="c">${esc(o.address)}</div>` : ""}${o.vat_number ? `<div class="c">${__("VAT No.")} ${esc(o.vat_number)}</div>` : ""}<hr>
			<div class="c big">${__("PROVISIONAL RECEIPT")}${copy ? " (" + __("COPY") + ")" : ""}</div>
			<div class="c">${__("Not a tax invoice. Your tax invoice is issued when the till is back online.")}</div>
			<div class="c ar">${"إيصال مؤقت - ليست فاتورة ضريبية"}</div><hr>
			<table><tr><td>${esc(t.offline_no)}</td><td class="r">${esc(String(t.paid_at || t.sold_at).slice(0, 16))}</td></tr>
			<tr><td>${esc(__(t.order_type))} ${esc(t.table_name || "")}</td><td class="r">${esc((this.boot.me || {}).staff_name || "")}</td></tr></table><hr>
			<table>${t.lines.map((l) => `<tr><td>${l.qty} x ${esc(l.item_name)}${l.variant ? " (" + esc(l.variant) + ")" : ""}${l.modifier_names ? `<br><small>+ ${esc(l.modifier_names)}</small>` : ""}</td><td class="r">${this.fmt(line_total(l))}</td></tr>`).join("")}</table><hr>
			<table><tr><td class="big">${__("Total")}</td><td class="r big">${this.fmt(tk_total(t))}</td></tr>
			${(t.payments || []).map((p) => `<tr><td>${esc(p.mode)}</td><td class="r">${this.fmt(p.amount)}</td></tr>`).join("")}
			${+t.change ? `<tr><td>${__("Change")}</td><td class="r">${this.fmt(t.change)}</td></tr>` : ""}</table><hr>
			${o.bill_footer ? `<div class="c">${esc(o.bill_footer)}</div>` : ""}`);
	},

	// ------------------------------------------------------------ Masters > Offline tickets (manager review)
	async master_offline($b) {
		const key = this._mkey;
		const st = this._off_filter || "";
		const rows = await this.call("offline.tickets", { status: st }, false);
		if (this._mkey !== key) return;
		const badge = { Synced: "ok", "Needs review": "warn", Failed: "bad", Resolved: "" };
		this.m_wrap($b, `<select class="rp-input" data-of style="width:auto">${["", "Needs review", "Failed", "Synced", "Resolved"].map((x) => `<option value="${x}" ${x === st ? "selected" : ""}>${x ? __(x) : __("All")}</option>`).join("")}</select>`,
			`<p class="rp-muted">${__("Sales made while a till was offline, as the server replayed them: the order, kitchen ticket, bill and invoice are normal documents. A ticket needs a look when the server's prices differed from the till's by more than the allowed amount, or the table had another order. A failed ticket can be sent again after fixing the cause.")}</p>
			${rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Ticket")}</th><th>${__("Sold")}</th><th>${__("Order")}</th><th class="r">${__("Till")}</th><th class="r">${__("Collected")}</th><th class="r">${__("Difference")}</th><th>${__("Status")}</th><th></th></tr></thead><tbody>
			${rows.map((r) => `<tr><td><b>${esc(r.offline_no || r.name)}</b><br><small>${esc(r.device || "")}</small></td><td>${esc(this.d_dt ? this.d_dt(r.sold_at) : String(r.sold_at || "").slice(0, 16))}</td>
				<td>${esc(__(r.order_type || ""))}${r.order ? `<br><small>${esc(r.order)}${r.sales_invoice ? " · " + esc(r.sales_invoice) : ""}</small>` : ""}</td>
				<td class="r">${this.fmt(r.offline_total)}</td><td class="r">${this.fmt(r.paid_amount)}</td><td class="r">${+r.difference ? this.fmt(r.difference) : ""}</td>
				<td><span class="rp-badge ${badge[r.status] || ""}">${esc(__(r.status))}</span>${r.problem ? `<br><small>${esc(r.problem)}</small>` : ""}${r.resolution ? `<br><small>${__("Resolved")}: ${esc(r.resolution)}</small>` : ""}</td>
				<td class="r">${r.status === "Failed" ? `<button class="rp-btn sm" data-retry="${esc(r.name)}">${icon("refresh")} ${__("Send again")}</button>` : ""}
				${["Failed", "Needs review"].includes(r.status) ? `<button class="rp-btn sm" data-res="${esc(r.name)}">${icon("check")} ${__("Resolved")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No offline tickets.")}</p>`}`);
		const reload = () => this.master_offline($b.off());
		$b.find("[data-of]").on("change", (e) => {
			this._off_filter = e.target.value;
			reload();
		});
		$b.find("[data-retry]").on("click", async (e) => {
			const r = await this.call("offline.retry", { name: e.currentTarget.dataset.retry });
			this.toast(r && r.status === "Failed" ? __("Still failing: {0}", [r.problem || ""]) : __("Sent"));
			reload();
		});
		$b.find("[data-res]").on("click", (e) => {
			const name = e.currentTarget.dataset.res;
			this.text_prompt(__("What was done?"), __("refund, cash counted, entered by hand")).then(async (txt) => {
				if (!txt) return;
				await this.call("offline.resolve", { name, resolution: txt });
				reload();
			});
		});
	},
};
})();
