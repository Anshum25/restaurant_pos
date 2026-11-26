// Restaurant POS – main touch screen (/app/rpos). Vanilla JS, no build step required.
frappe.pages["rpos"].on_page_load = function (wrapper) {
	frappe.require("/assets/restaurant_pos/css/rpos.css", () => {
		wrapper.rpos = new RPOS(wrapper);
	});
};
frappe.pages["rpos"].on_page_show = function (wrapper) {
	if (wrapper.rpos) wrapper.rpos.on_show();
};

const RP_COLORS = ["#e8590c", "#1c7ed6", "#2f9e44", "#ae3ec9", "#f08c00", "#0c8599", "#d6336c", "#5c7cfa"];
const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));

class RPOS {
	constructor(wrapper) {
		this.wrapper = wrapper;
		this.$root = $(`<div class="rpos"></div>`).appendTo($(wrapper).empty());
		this.cart = [];
		this.dirty = false;
		this.floor = null;
		this.cat = null;
		this.search = "";
		this.session = null; // set from the ERPNext login in load_boot()
		this.bind_events();
		this.bind_realtime();
		this.load_boot();
	}

	// ------------------------------------------------------------ infra
	call(method, args = {}, freeze = true) {
		return new Promise((resolve, reject) => {
			frappe.call({
				method: "restaurant_pos.api." + method,
				args,
				freeze,
				callback: (r) => resolve(r.message),
				error: (r) => {
					const type = r && r.exc_type;
					if (type === "RPOSStale" && this.order) this.load_order(this.order.name);
					reject(r);
				},
			});
		});
	}
	fmt(v) {
		return format_currency(v || 0, (this.boot && this.boot.outlet.currency) || frappe.defaults.get_default("currency"));
	}
	toast(msg) {
		const $t = $(`<div class="rp-toast">${esc(msg)}</div>`).appendTo(this.$root);
		setTimeout(() => $t.fadeOut(300, () => $t.remove()), 2200);
	}
	tok() {
		return this.session && this.session.token;
	}
	// role-based access (the server checks the same rules on every call)
	role() {
		return (this.session && this.session.role_type) || "";
	}
	is_manager() {
		return this.role() === "Manager";
	}
	can(what) {
		const r = this.role();
		const rules = {
			order: ["Waiter", "Cashier", "Manager"], // tables, orders, send to kitchen, pre-bill
			pay: ["Cashier", "Manager"], // payment, bills, shift
			kitchen: ["Kitchen", "Manager"], // kitchen screen, sold-out items
			staff: ["Manager"],
		};
		return (rules[what] || []).includes(r);
	}
	home() {
		return this.can("order") ? this.go_tables() : this.go_kitchen();
	}
	on_show() {
		if (this.screen === "tables") this.load_tables();
		if (this.screen === "kitchen") this.load_kitchen();
	}

	bind_events() {
		// every clickable element uses data-a="action" and optional data-* args
		this.$root.on("click", "[data-a]", (e) => {
			const el = e.currentTarget;
			const fn = this["a_" + el.dataset.a];
			if (fn) fn.call(this, el.dataset, el, e);
		});
		this.$root.on("input", ".rp-search-in", (e) => {
			this.search = e.target.value;
			this.render_items();
		});
	}

	bind_realtime() {
		frappe.realtime.on("rpos_update", (d) => {
			if (!this.boot || !this.boot.outlet || d.outlet !== this.boot.outlet.name) return;
			const mine = this.session && d.by === this.session.staff;
			if (d.event === "menu") return this.load_boot(true);
			if (this.screen === "tables") {
				clearTimeout(this._tt);
				this._tt = setTimeout(() => this.load_tables(), 300);
			}
			if (this.screen === "order" && this.order && d.order === this.order.name && !mine) {
				if (this.dirty) this.toast(__("This order was updated on another device"));
				else this.load_order(this.order.name, false);
			}
			if (this.screen === "kitchen" && (d.event === "kot" || d.event === "tables")) {
				clearTimeout(this._kt);
				this._kt = setTimeout(() => this.load_kitchen(true), 300);
			}
			if (d.event === "kot" && d.status === "Ready" && this.can("order")) {
				frappe.utils.play_sound && frappe.utils.play_sound("alert");
				this.toast(__("Food ready for {0}", [d.table || ""]));
			}
		});
	}

	// ------------------------------------------------------------ boot / login
	async load_boot(silent) {
		this.boot = await this.call("get_boot", {}, !silent);
		if (this.boot.needs_setup) return this.render_setup();
		this.session = Object.assign({ token: "user" }, this.boot.me);
		if (silent && this.screen === "order") return this.render_order();
		if (silent && this.screen) return;
		this.home();
	}

	render_setup() {
		this.screen = "setup";
		const b = this.boot;
		if (!b.is_manager) {
			this.$root.html(`<div class="rp-center"><h2>${__("Restaurant POS is not set up yet")}</h2>
				<p>${__("Ask your manager or System Manager to open this screen once to finish setup.")}</p>
				<button class="rp-btn" data-a="exit">${__("Back to Desk")}</button></div>`);
			return;
		}
		this.$root.html(`<div class="rpos-scroll" style="flex:1"><div class="rp-center" style="max-width:520px;text-align:left">
			<h2 style="text-align:center">${__("Welcome! Let's set up your restaurant")}</h2>
			<p style="text-align:center">${__("Takes 30 seconds. You can change everything later in Restaurant POS settings.")}</p>
			<div class="rp-field"><label>${__("Company")}</label><select id="rs-company">${b.companies.map((c) => `<option>${esc(c)}</option>`).join("")}</select></div>
			<div class="rp-field"><label>${__("Restaurant / Outlet name")}</label><input id="rs-name" value="${esc(__("Main Restaurant"))}"></div>
			<div class="rp-field"><label>${__("Number of tables")}</label><input id="rs-tables" type="number" value="10" min="0"></div>
			<div class="rp-field"><label><input type="checkbox" id="rs-import" checked style="width:auto;min-height:0"> ${__("Import my existing sellable Items as the menu")}</label></div>
			<div class="rp-field"><label>${__("Only from Item Group (optional)")}</label><select id="rs-group"><option value="">${__("All item groups")}</option>${b.item_groups.map((g) => `<option>${esc(g)}</option>`).join("")}</select></div>
			<button class="rp-btn primary big block" data-a="do_setup">${__("Finish setup")}</button>
			<p style="margin-top:14px;font-size:13px">${__("Taxes, service charge and payment modes are picked from your company defaults. Review them later in RPOS Outlet.")}</p>
		</div></div>`);
	}
	async a_do_setup() {
		await this.call("quick_setup", {
			company: $("#rs-company").val(),
			outlet_name: $("#rs-name").val() || __("Main Restaurant"),
			tables: $("#rs-tables").val(),
			import_items: $("#rs-import").is(":checked") ? 1 : 0,
			item_group: $("#rs-group").val(),
		});
		this.toast(__("Setup complete"));
		this.load_boot();
	}

	a_logout() {
		frappe.confirm(__("Log out of the POS?"), () => {
			frappe.call({ method: "logout", callback: () => (window.location.href = "/login") });
		});
	}
	a_exit() {
		frappe.set_route("Workspaces", "Restaurant POS");
	}
	a_home() {
		this.home();
	}
	a_open_kds() {
		this.go_kitchen();
	}
	a_reports() {
		const m = this.modal({
			title: __("Reports"),
			body: [["RPOS Day End", __("Day End")], ["RPOS Sales Analysis", __("Sales Analysis")]]
				.map(([r, l]) => `<button class="rp-btn block big" style="margin-bottom:8px" data-r="${esc(r)}">📊 ${l}</button>`)
				.join(""),
		});
		m.$.on("click", "[data-r]", (e) => {
			m.close(true);
			window.open(`/app/query-report/${encodeURIComponent(e.currentTarget.dataset.r)}`, "_blank");
		});
	}

	// pin pad modal → Promise<string|null>. Exactly 4 digits; submits by itself on the 4th digit.
	pinpad(title) {
		const LEN = (this.boot && this.boot.pin_length) || 4;
		return new Promise((resolve) => {
			let pin = "";
			const m = this.modal({
				title,
				body: `<div class="rp-pin-dots">${"<span></span>".repeat(LEN)}</div>
					<div class="rp-pad">${[1, 2, 3, 4, 5, 6, 7, 8, 9, "C", 0, "⌫"]
						.map((k) => `<button data-k="${k}">${k}</button>`)
						.join("")}</div>`,
				on_close: () => resolve(null),
			});
			const draw = () => {
				m.$.find(".rp-pin-dots span").each((i, el) => el.classList.toggle("on", i < pin.length));
				if (pin.length === LEN) {
					setTimeout(() => {
						m.close(true);
						resolve(pin);
					}, 120);
				}
			};
			const press = (k) => {
				if (k === "C") pin = "";
				else if (k === "⌫") pin = pin.slice(0, -1);
				else if (/^\d$/.test(k) && pin.length < LEN) pin += k;
				else return;
				draw();
			};
			m.$.on("click", ".rp-pad button", (e) => press(e.currentTarget.dataset.k));
			$(document).on("keydown.rppin", (e) => press(e.key === "Backspace" ? "⌫" : e.key));
		});
	}

	// generic modal. returns {$, close}
	modal({ title, body, footer = "", wide = false, on_close }) {
		const $bg = $(`<div class="rp-modal-bg"><div class="rp-modal ${wide ? "wide" : ""}">
			<div class="rp-modal-h"><h3>${esc(title)}</h3><button class="rp-x" data-x>×</button></div>
			<div class="rp-modal-b">${body}</div>${footer ? `<div class="rp-modal-f">${footer}</div>` : ""}</div></div>`).appendTo(this.$root);
		const api = {
			$: $bg,
			close: (silent) => {
				$(document).off("keydown.rppin");
				$bg.remove();
				if (!silent && on_close) on_close();
			},
		};
		$bg.on("click", "[data-x]", () => api.close());
		$bg.on("click", (e) => {
			if (e.target === $bg[0]) api.close();
		});
		return api;
	}

	ask_reason(title, extra_reasons = []) {
		return new Promise((resolve) => {
			const presets = extra_reasons.length ? extra_reasons : [__("Customer changed mind"), __("Wrong item entered"), __("Item not available"), __("Quality issue")];
			const m = this.modal({
				title,
				body: `<div class="rp-opts">${presets.map((r) => `<button class="rp-opt" data-r="${esc(r)}">${esc(r)}</button>`).join("")}</div>
					<input class="rp-reason" placeholder="${__("Or type a reason")}">`,
				footer: `<button class="rp-btn primary" data-ok>${__("Continue")}</button>`,
				on_close: () => resolve(null),
			});
			m.$.on("click", ".rp-opt", (e) => m.$.find(".rp-reason").val(e.currentTarget.dataset.r));
			m.$.on("click", "[data-ok]", () => {
				const v = (m.$.find(".rp-reason").val() || "").trim();
				if (!v) return frappe.show_alert(__("Please enter a reason"));
				m.close(true);
				resolve(v);
			});
		});
	}

	// manager approval: managers approve themselves; others enter a manager PIN
	async manager_pin(why) {
		if (this.is_manager()) return "";
		const pwd = await new Promise((resolve) => {
			const m = this.modal({
				title: __("Manager approval: {0}", [why]),
				body: `<p>${__("A manager enters their login password to approve.")}</p>
					<input class="rp-mp" type="password" autocomplete="off" placeholder="${__("Manager password")}">`,
				footer: `<button class="rp-btn primary" data-ok>${__("Approve")}</button>`,
				on_close: () => resolve(null),
			});
			m.$.find(".rp-mp").trigger("focus");
			const ok = () => {
				const v = m.$.find(".rp-mp").val();
				if (!v) return;
				m.close(true);
				resolve(v);
			};
			m.$.on("click", "[data-ok]", ok);
			m.$.on("keydown", ".rp-mp", (e) => e.key === "Enter" && ok());
		});
		if (pwd == null) throw new Error("cancelled");
		return pwd;
	}

	topbar(extra = "") {
		const shift = this.boot.shift
			? `<span class="rp-chip ok">${__("Shift open")}</span>`
			: `<span class="rp-chip warn">${__("No shift")}</span>`;
		const s = this.screen;
		return `<div class="rpos-top">
			<div class="rpos-brand">🍽️ ${esc(this.boot.outlet.outlet_name)} <small>· ${esc(this.session.staff_name)} (${__(this.role())})</small></div>
			${extra}
			${this.can("order") && this.can("kitchen") && s === "kitchen" ? `<button class="rp-btn" data-a="home">🪑 ${__("Tables")}</button>` : ""}
			${this.can("kitchen") && this.can("order") && s !== "kitchen" ? `<button class="rp-btn" data-a="open_kds">👨‍🍳 ${__("Kitchen")}</button>` : ""}
			${this.can("pay") ? `<button class="rp-btn" data-a="shift">${shift}</button>` : ""}
			${this.can("pay") ? `<button class="rp-btn" data-a="bills">${__("Bills")}</button>` : ""}
			${this.can("kitchen") ? `<button class="rp-btn" data-a="availability">${__("Sold out")}</button>` : ""}
			${this.can("staff") ? `<button class="rp-btn" data-a="staff">👥 ${__("Staff")}</button>` : ""}
			${this.can("staff") ? `<button class="rp-btn" data-a="reports">📊 ${__("Reports")}</button>` : ""}
			<button class="rp-btn" data-a="logout">🔒 ${__("Log out")}</button>
		</div>`;
	}

	// ------------------------------------------------------------ kitchen screen (Kitchen + Manager)
	go_kitchen() {
		if (!this.can("kitchen")) return this.go_tables();
		this.screen = "kitchen";
		this.order = null;
		this.cart = [];
		this.dirty = false;
		try {
			this.station = localStorage.getItem("rpos_kds_station") || "";
		} catch (e) {
			this.station = "";
		}
		this.$root.html(`${this.topbar(`<div class="rp-tabs rp-st" style="padding:0"></div>`)}
			<div class="rpos-body rpos-scroll" style="display:block"><div class="rp-kds"></div></div>`);
		this.$root.off("click.kds").on("click.kds", "[data-st]", (e) => {
			this.station = e.currentTarget.dataset.st;
			try {
				localStorage.setItem("rpos_kds_station", this.station);
			} catch (err) {
				/* ignore */
			}
			this.load_kitchen();
		});
		this.$root.off("click.kdsk").on("click.kdsk", "[data-k]", async (e) => {
			const d = e.currentTarget.dataset;
			await this.call("set_kot_status", { token: this.tok(), kot: d.k, status: d.next });
			this.load_kitchen();
		});
		clearInterval(this._kint);
		clearInterval(this._ktick);
		this._kint = setInterval(() => this.screen === "kitchen" && this.load_kitchen(true), 30000);
		this._ktick = setInterval(() => this.kitchen_tick(), 15000);
		this.load_kitchen();
	}
	async load_kitchen(from_event) {
		if (this.screen !== "kitchen") return;
		const data = await this.call("get_kds", { token: this.tok(), station: this.station || null }, false);
		this.k_delay = data.delay;
		this.k_offset = moment(data.server_time).diff(moment());
		const before = new Set((this.kots || []).map((k) => k.name));
		this.kots = data.kots;
		if (from_event && this.kots.some((k) => !before.has(k.name) && k.status === "New")) {
			frappe.utils.play_sound && frappe.utils.play_sound("incoming-call");
		}
		const stations = (this.boot.stations || []).map((s) => s.name);
		this.$root.find(".rp-st").html(
			["", ...stations].map((s) => `<button class="rp-tab ${this.station === s ? "on" : ""}" data-st="${esc(s)}">${esc(s || __("All stations"))}</button>`).join("")
		);
		const next = { New: ["Preparing", __("Start cooking")], Preparing: ["Ready", __("Mark ready")], Ready: ["Served", __("Served")] };
		this.$root.find(".rp-kds").html(
			this.kots.length
				? this.kots
						.map((k) => {
							const [n, label] = next[k.status];
							return `<div class="rp-kot ${k.status}" data-created="${esc(k.creation)}">
							<div class="rp-kot-h"><div><b>${esc(k.table_name || k.order_type)}</b><br><small>${esc(k.name)} · ${__("Round")} ${k.round_no} · ${esc(k.waiter_name || "")}</small></div>
							<div style="text-align:right"><span class="timer"></span><br><span class="rp-chip">${esc(k.station || "")}</span></div></div>
							${k.items
								.map(
									(i) => `<div class="rp-kot-i ${i.voided ? "v" : ""}"><span class="q">${i.qty}×</span><b>${esc(i.item_name)}</b>${i.variant ? ` (${esc(i.variant)})` : ""}
								${i.modifiers ? `<div class="s">+ ${esc(i.modifiers)}</div>` : ""}${i.notes ? `<div class="nt">⚠ ${esc(i.notes)}</div>` : ""}</div>`
								)
								.join("")}
							<div class="rp-kot-f"><button class="rp-btn ${k.status === "Preparing" ? "green" : "primary"} big block" data-k="${esc(k.name)}" data-next="${n}">${label}</button></div></div>`;
						})
						.join("")
				: `<div class="rp-empty" style="grid-column:1/-1;font-size:20px">✅ ${__("All caught up – no pending orders")}</div>`
		);
		this.kitchen_tick();
	}
	kitchen_tick() {
		if (this.screen !== "kitchen") return;
		const now = moment().add(this.k_offset || 0, "ms");
		this.$root.find(".rp-kot").each((i, el) => {
			const mins = Math.floor(now.diff(moment(el.dataset.created), "seconds") / 60);
			$(el).find(".timer").text(`⏱ ${mins} ${__("min")}`);
			el.classList.toggle("late", mins >= (this.k_delay || 15) && !el.classList.contains("Ready"));
		});
	}

	// ------------------------------------------------------------ staff (Manager)
	async a_staff() {
		const rows = await this.call("list_staff", { token: this.tok() });
		const m = this.modal({
			title: __("Staff users"),
			wide: true,
			body: `${rows
				.map(
					(r) => `<button class="rp-list-row" data-s="${esc(r.name)}"><span class="grow"><b>${esc(r.staff_name)}</b><br><small>${esc(r.user || __("no login user"))}</small></span>
					<span class="rp-chip">${__(r.role_type)}</span>${r.enabled ? "" : `<span class="rp-chip bad">${__("Disabled")}</span>`}</button>`
				)
				.join("")}`,
			footer: `<button class="rp-btn primary" data-new>+ ${__("Add user")}</button>`,
		});
		m.$.on("click", "[data-new]", () => {
			m.close(true);
			this.staff_form({ enabled: 1, role_type: "Waiter" });
		});
		m.$.on("click", "[data-s]", (e) => {
			m.close(true);
			this.staff_form(rows.find((r) => r.name === e.currentTarget.dataset.s));
		});
	}
	staff_form(s) {
		const roles = [
			["Waiter", __("Tables, orders, send to kitchen, print pre-bill")],
			["Cashier", __("Everything a waiter does + payments, bills, shift")],
			["Kitchen", __("Kitchen screen and sold-out items only")],
			["Manager", __("Everything + users, tables, approvals, reports")],
		];
		let role = s.role_type;
		const m = this.modal({
			title: s.name ? __("Edit {0}", [s.staff_name]) : __("New user"),
			body: `<div class="rp-field"><label>${__("Full name")}</label><input class="rp-sn" value="${esc(s.staff_name || "")}"></div>
				<div class="rp-field"><label>${__("Login email")}</label><input class="rp-su" type="email" autocomplete="off"
					value="${esc(s.user || "")}" ${s.user ? "disabled" : ""} placeholder="name@restaurant.com"></div>
				<div class="rp-field"><label>${s.user ? __("New password (leave blank to keep)") : __("Password (min 6 characters)")}</label>
					<input class="rp-sp" type="password" autocomplete="new-password"></div>
				<div class="rp-label">${__("Role")}</div>
				<div class="rp-roles">${roles.map(([r, d]) => `<button class="rp-list-row rp-role" data-r="${r}"><span class="grow"><b>${__(r)}</b><br><small>${d}</small></span></button>`).join("")}</div>
				${s.name ? `<label><input type="checkbox" class="rp-se" ${s.enabled ? "checked" : ""} style="width:auto;min-height:0"> ${__("Active (can log in)")}</label>` : ""}`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Save")}</button>`,
		});
		const mark = () => m.$.find("[data-r]").each((i, el) => el.classList.toggle("on", el.dataset.r === role));
		mark();
		m.$.on("click", "[data-r]", (e) => ((role = e.currentTarget.dataset.r), mark()));
		m.$.on("click", "[data-ok]", async () => {
			const password = m.$.find(".rp-sp").val();
			if (!s.user && password.length < 6) return this.toast(__("Password must be at least 6 characters"));
			if (password && password.length < 6) return this.toast(__("Password must be at least 6 characters"));
			await this.call("save_staff", {
				token: this.tok(),
				name: s.name || null,
				staff_name: m.$.find(".rp-sn").val(),
				email: m.$.find(".rp-su").val(),
				password,
				role_type: role,
				enabled: s.name ? (m.$.find(".rp-se").is(":checked") ? 1 : 0) : 1,
			});
			m.close(true);
			this.toast(__("Saved. They can now log in at {0}", [window.location.origin + "/login"]));
			this.a_staff();
		});
	}

	// ------------------------------------------------------------ tables
	async go_tables() {
		if (!this.can("order")) return this.go_kitchen();
		this.screen = "tables";
		this.order = null;
		this.cart = [];
		this.dirty = false;
		this.$root.html(`${this.topbar(`
			<button class="rp-btn primary" data-a="new_takeaway" data-t="Takeaway">🥡 ${__("Takeaway")}</button>
			<button class="rp-btn primary" data-a="new_takeaway" data-t="Delivery">🛵 ${__("Delivery")}</button>
			<button class="rp-btn" data-a="active_orders">${__("Open orders")}</button>
			<button class="rp-btn" data-a="merge_tables">🔗 ${__("Merge tables")}</button>
			${this.can("staff") ? `<button class="rp-btn" data-a="add_table">➕ ${__("Add table")}</button>` : ""}`)}
			<div class="rpos-body" style="flex-direction:column"><div class="rp-tabs rp-floor-tabs"></div>
			<div class="rp-legend">
				<span><i style="background:var(--rp-green)"></i>${__("Free")}</span><span><i style="background:var(--rp-red)"></i>${__("Occupied")}</span>
				<span><i style="background:var(--rp-amber)"></i>${__("Bill printed")}</span><span><i style="background:var(--rp-blue)"></i>${__("Reserved")}</span>
				<span><i style="background:var(--rp-grey)"></i>${__("Cleaning")}</span></div>
			<div class="rpos-scroll" style="flex:1"><div class="rp-table-grid"></div></div></div>`);
		await this.load_tables();
	}
	async load_tables() {
		if (this.screen !== "tables") return;
		this.tables = await this.call("get_tables", {}, false);
		const floors = this.boot.floors;
		this.$root.find(".rp-floor-tabs").html(
			[{ name: null, floor_name: __("All") }, ...floors]
				.map((f) => `<button class="rp-tab ${this.floor === f.name ? "on" : ""}" data-a="floor" data-f="${esc(f.name || "")}">${esc(f.floor_name)}</button>`)
				.join("")
		);
		const list = this.tables.filter((t) => !this.floor || t.floor === this.floor);
		const now = frappe.datetime.now_datetime();
		this.$root.find(".rp-table-grid").html(
			list.length
				? list
						.map((t) => {
							const st = t.status === "Occupied" && t.order_status === "Billed" ? "Billed" : t.status;
							const mins = t.order_since ? Math.round(frappe.datetime.get_minute_diff(now, t.order_since)) : null;
							return `<button class="rp-table ${st}" data-a="table" data-t="${esc(t.name)}">
							<b>${esc(t.table_name)}</b>
							<span class="meta">${t.current_order ? `👥 ${t.guests || 1} · ⏱ ${mins}m${t.waiter_name ? " · " + esc(t.waiter_name) : ""}` : `${t.capacity} ${__("seats")} · ${__(st)}`}</span>
							<span class="amt">${t.current_order ? this.fmt(t.order_total) : ""}</span></button>`;
						})
						.join("")
				: `<div class="rp-empty">${this.can("staff") ? __("No tables yet. Tap “Add table”.") : __("No tables yet. Ask a manager to add tables.")}</div>`
		);
	}
	a_add_table() {
		const floors = this.boot.floors || [];
		const m = this.modal({
			title: __("Add table"),
			body: `<div class="rp-field"><label>${__("Table name / number")}</label><input class="rp-tn" placeholder="T11"></div>
				<div class="rp-field"><label>${__("Seats")}</label><input class="rp-tc" type="number" min="1" value="4" inputmode="numeric"></div>
				<div class="rp-field"><label>${__("Floor / area")}</label><select class="rp-tf">
					${floors.map((f) => `<option value="${esc(f.name)}" ${this.floor === f.name ? "selected" : ""}>${esc(f.floor_name)}</option>`).join("")}
					<option value="__new">+ ${__("New floor / area")}</option></select></div>
				<div class="rp-field rp-tnf" style="display:${floors.length ? "none" : "block"}"><label>${__("New floor name")}</label><input class="rp-tfn" placeholder="${__("Terrace")}"></div>`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Add table")}</button>`,
		});
		if (!floors.length) m.$.find(".rp-tf").val("__new");
		m.$.find(".rp-tn").trigger("focus");
		m.$.on("change", ".rp-tf", (e) => m.$.find(".rp-tnf").toggle(e.target.value === "__new"));
		m.$.on("click", "[data-ok]", async () => {
			const floor = m.$.find(".rp-tf").val();
			const name = m.$.find(".rp-tn").val().trim();
			if (!name) return this.toast(__("Enter a table name"));
			this.boot.floors = await this.call("add_table", {
				token: this.tok(),
				table_name: name,
				capacity: m.$.find(".rp-tc").val(),
				floor: floor === "__new" ? null : floor,
				new_floor: floor === "__new" ? m.$.find(".rp-tfn").val() : null,
			});
			m.close(true);
			this.toast(__("Table {0} added", [name]));
			this.load_tables();
		});
	}
	async a_merge_tables() {
		const busy = (t) => !!t.current_order;
		const target = await this.pick_table(__("Merge: choose the table that KEEPS the order"), busy);
		if (!target) return;
		const source = await this.pick_table(__("Which table joins {0}?", [target.table_name]), (t) => busy(t) && t.current_order !== target.current_order);
		if (!source) return;
		frappe.confirm(__("Move all items of {0} into {1}? Both tables will share one bill.", [source.table_name, target.table_name]), async () => {
			await this.call("merge_orders", { token: this.tok(), target_order: target.current_order, source_order: source.current_order });
			this.toast(__("Merged {0} into {1}", [source.table_name, target.table_name]));
			this.load_tables();
		});
	}
	a_floor(d) {
		this.floor = d.f || null;
		this.load_tables();
	}
	async a_table(d) {
		const t = this.tables.find((x) => x.name === d.t);
		if (t.status === "Cleaning" || t.status === "Reserved") {
			const m = this.modal({
				title: t.table_name,
				body: `<p>${__("This table is {0}.", [__(t.status)])}</p>`,
				footer: `<button class="rp-btn" data-s="Available">${__("Mark Free")}</button>
					${t.status === "Reserved" ? `<button class="rp-btn primary" data-open>${__("Seat guests")}</button>` : ""}`,
			});
			m.$.on("click", "[data-s]", async () => {
				await this.call("set_table_status", { token: this.tok(), table: t.name, status: "Available" });
				m.close(true);
				this.load_tables();
			});
			m.$.on("click", "[data-open]", () => {
				m.close(true);
				this.start_dine_in(t);
			});
			return;
		}
		if (t.current_order) return this.load_order(t.current_order);
		this.start_dine_in(t);
	}
	start_dine_in(t) {
		const m = this.modal({
			title: __("Table {0} – how many guests?", [t.table_name]),
			body: `<div class="rp-opts">${[1, 2, 3, 4, 5, 6, 7, 8, 10, 12]
				.map((n) => `<button class="rp-opt" data-g="${n}" style="min-width:64px">${n}</button>`)
				.join("")}</div>
				<button class="rp-btn block" data-res>${__("Mark as Reserved instead")}</button>`,
		});
		m.$.on("click", "[data-g]", async (e) => {
			m.close(true);
			const o = await this.call("open_order", { token: this.tok(), order_type: "Dine-in", table: t.name, guests: e.currentTarget.dataset.g });
			this.show_order(o);
		});
		m.$.on("click", "[data-res]", async () => {
			m.close(true);
			await this.call("set_table_status", { token: this.tok(), table: t.name, status: "Reserved" });
			this.load_tables();
		});
	}
	async a_new_takeaway(d) {
		let customer = null;
		if (d.t === "Delivery") {
			customer = await this.pick_customer(true);
			if (!customer) return;
		}
		const o = await this.call("open_order", { token: this.tok(), order_type: d.t, customer });
		this.show_order(o);
	}
	async a_active_orders() {
		const rows = await this.call("get_active_orders");
		const m = this.modal({
			title: __("Open orders"),
			wide: true,
			body: rows.length
				? rows
						.map(
							(r) => `<button class="rp-list-row" data-o="${esc(r.name)}"><span class="grow"><b>${esc(r.table_name || __(r.order_type))}</b>
							· ${esc(r.name)}<br><small>${frappe.datetime.prettyDate(r.creation)}</small></span>
							<span class="rp-chip ${r.status === "On Hold" ? "warn" : ""}">${__(r.status)}</span><b>${this.fmt(r.net_total)}</b></button>`
						)
						.join("")
				: `<div class="rp-empty">${__("No open orders")}</div>`,
		});
		m.$.on("click", "[data-o]", (e) => {
			m.close(true);
			this.load_order(e.currentTarget.dataset.o);
		});
	}

	// ------------------------------------------------------------ order screen
	async load_order(name, freeze = true) {
		const o = await this.call("get_order", { order: name }, freeze);
		this.show_order(o);
	}
	show_order(o) {
		this.order = o;
		// unsent lines become the editable cart
		this.cart = o.items
			.filter((r) => r.kot_status === "Pending" && !r.voided)
			.map((r) => ({
				menu_item: r.menu_item,
				item_name: r.item_name,
				variant: r.variant,
				modifiers: this.modifier_ids_from_names(r.menu_item, r.modifiers),
				mod_names: r.modifiers,
				qty: r.qty,
				notes: r.notes,
				rate: r.rate,
			}));
		this.dirty = false;
		if (this.screen !== "order") {
			this.screen = "order";
			this.render_order();
		} else this.render_cart();
	}
	modifier_ids_from_names(menu_item, names) {
		if (!names) return [];
		const mi = this.boot.items.find((i) => i.name === menu_item);
		if (!mi) return [];
		const wanted = names.split(", ");
		const ids = [];
		mi.modifier_groups.forEach((g) => (this.boot.modifier_groups[g]?.options || []).forEach((o) => wanted.includes(o.name) && ids.push(o.id)));
		return ids;
	}
	render_order() {
		const cats = this.boot.categories;
		if (!this.cat && cats.length) this.cat = "__all";
		this.$root.html(`${this.topbar(`<button class="rp-btn" data-a="back">← ${__("Tables")}</button>`)}
			<div class="rpos-body order">
				<div class="rp-cats rpos-scroll">
					<button class="rp-cat ${this.cat === "__all" ? "on" : ""}" data-a="cat" data-c="__all">${__("All")}</button>
					${cats.map((c) => `<button class="rp-cat ${this.cat === c.name ? "on" : ""}" style="--c:${esc(c.color || "")}" data-a="cat" data-c="${esc(c.name)}">${esc(c.category_name)}</button>`).join("")}
				</div>
				<div class="rp-menu">
					<div class="rp-search"><input class="rp-search-in" placeholder="🔍 ${__("Search menu…")}" value="${esc(this.search)}"></div>
					<div class="rpos-scroll" style="flex:1"><div class="rp-items"></div></div>
				</div>
				<div class="rp-cart"></div>
			</div>`);
		this.render_items();
		this.render_cart();
	}
	a_cat(d) {
		this.cat = d.c;
		this.$root.find(".rp-cat").removeClass("on");
		this.$root.find(`.rp-cat[data-c="${CSS.escape(d.c)}"]`).addClass("on");
		this.render_items();
	}
	render_items() {
		const q = (this.search || "").toLowerCase().trim();
		const counts = {};
		this.cart.forEach((l) => (counts[l.menu_item] = (counts[l.menu_item] || 0) + l.qty));
		const list = this.boot.items.filter(
			(i) => (q ? (i.item_name || "").toLowerCase().includes(q) || (i.item || "").toLowerCase().includes(q) : this.cat === "__all" || i.category === this.cat)
		);
		const dot = (t) => (t === "Veg" ? `<span class="rp-dot"></span>` : t === "Non-Veg" ? `<span class="rp-dot nv"></span>` : t === "Egg" ? `<span class="rp-dot egg"></span>` : "");
		this.$root.find(".rp-items").html(
			list.length
				? list
						.map(
							(i) => `<button class="rp-item ${i.available ? "" : "na"}" data-a="add" data-i="${esc(i.name)}">
						${i.image ? `<img src="${esc(i.image)}" loading="lazy" alt="">` : ""}
						${counts[i.name] ? `<span class="qtyb">${counts[i.name]}</span>` : ""}
						<span class="nm">${dot(i.food_type)}${esc(i.item_name)}</span>
						<span class="pr">${i.available ? (i.variants.length ? __("from") + " " + this.fmt(Math.min(...i.variants.map((v) => v.rate))) : this.fmt(i.price)) : __("Not available")}</span></button>`
						)
						.join("")
				: `<div class="rp-empty">${__("No items. Add menu items in RPOS Menu Item.")}</div>`
		);
	}
	a_add(d) {
		const it = this.boot.items.find((i) => i.name === d.i);
		if (!it.available) return this.toast(__("{0} is not available", [it.item_name]));
		if (!it.variants.length && !it.modifier_groups.length) {
			const same = this.cart.find((l) => l.menu_item === it.name && !l.variant && !l.modifiers.length && !l.notes);
			if (same) same.qty += 1;
			else this.cart.push({ menu_item: it.name, item_name: it.item_name, variant: null, modifiers: [], mod_names: "", qty: 1, notes: "", rate: it.price });
			this.dirty = true;
			this.render_cart();
			this.render_items();
			return;
		}
		this.item_options(it);
	}
	item_options(it, line) {
		const groups = it.modifier_groups.map((g) => this.boot.modifier_groups[g]).filter(Boolean);
		let variant = line ? line.variant : it.variants[0] && it.variants[0].name;
		let mods = new Set(line ? line.modifiers : []);
		let qty = line ? line.qty : 1;
		const body = () => `
			${it.variants.length ? `<div class="rp-label">${__("Portion")}</div><div class="rp-opts">${it.variants.map((v) => `<button class="rp-opt ${variant === v.name ? "on" : ""}" data-v="${esc(v.name)}">${esc(v.name)}<small>${this.fmt(v.rate)}</small></button>`).join("")}</div>` : ""}
			${groups
				.map(
					(g) => `<div class="rp-label">${esc(g.name)} <small>${g.min ? __("required") : __("optional")}${g.max ? " · " + __("max {0}", [g.max]) : ""}</small></div>
				<div class="rp-opts">${g.options.map((o) => `<button class="rp-opt ${mods.has(o.id) ? "on" : ""}" data-m="${esc(o.id)}" data-g="${esc(g.name)}">${esc(o.name)}${o.price ? `<small>+${this.fmt(o.price)}</small>` : ""}</button>`).join("")}</div>`
				)
				.join("")}
			<div class="rp-label">${__("Note for kitchen")}</div><input class="rp-note" value="${esc(line ? line.notes : "")}" placeholder="${__("e.g. less oil, no onion")}">
			<div class="rp-label" style="margin-top:12px">${__("Quantity")}</div><div class="rp-qty"><button data-q="-1">−</button><span class="rp-q">${qty}</span><button data-q="1">+</button></div>`;
		const m = this.modal({ title: it.item_name, body: body(), footer: `<button class="rp-btn primary big" data-ok>${line ? __("Update") : __("Add to order")}</button>` });
		const redraw = () => {
			const note = m.$.find(".rp-note").val();
			m.$.find(".rp-modal-b").html(body());
			m.$.find(".rp-note").val(note);
		};
		m.$.on("click", "[data-v]", (e) => {
			variant = e.currentTarget.dataset.v;
			redraw();
		});
		m.$.on("click", "[data-m]", (e) => {
			const id = e.currentTarget.dataset.m;
			const g = groups.find((x) => x.name === e.currentTarget.dataset.g);
			if (mods.has(id)) mods.delete(id);
			else {
				const in_group = g.options.filter((o) => mods.has(o.id));
				if (g.max === 1) in_group.forEach((o) => mods.delete(o.id));
				else if (g.max && in_group.length >= g.max) return this.toast(__("Maximum {0} choices", [g.max]));
				mods.add(id);
			}
			redraw();
		});
		m.$.on("click", "[data-q]", (e) => {
			qty = Math.max(1, qty + Number(e.currentTarget.dataset.q));
			m.$.find(".rp-q").text(qty);
		});
		m.$.on("click", "[data-ok]", () => {
			for (const g of groups) {
				const n = g.options.filter((o) => mods.has(o.id)).length;
				if (g.min && n < g.min) return this.toast(__("Please choose {0}", [g.name]));
			}
			const opts = groups.flatMap((g) => g.options).filter((o) => mods.has(o.id));
			const base = variant ? it.variants.find((v) => v.name === variant).rate : it.price;
			const data = {
				menu_item: it.name,
				item_name: it.item_name,
				variant,
				modifiers: opts.map((o) => o.id),
				mod_names: opts.map((o) => o.name).join(", "),
				qty,
				notes: m.$.find(".rp-note").val(),
				rate: base + opts.reduce((s, o) => s + (o.price || 0), 0),
			};
			if (line) Object.assign(line, data);
			else this.cart.push(data);
			this.dirty = true;
			m.close(true);
			this.render_cart();
			this.render_items();
		});
	}

	render_cart() {
		const o = this.order;
		if (!o) return;
		const sent = o.items.filter((r) => r.kot_status !== "Pending" || r.voided);
		const sent_total = sent.reduce((s, r) => s + (r.voided ? 0 : r.qty * r.rate), 0);
		const cart_total = this.cart.reduce((s, l) => s + l.qty * l.rate, 0);
		const title = o.table_name ? __("Table {0}", [o.table_name]) : __(o.order_type);
		const st_chip = { Sent: "", Preparing: "warn", Ready: "ok", Served: "ok" };
		const drafts = (o.bills || []).filter((b) => b.status === "Draft");
		const paid = (o.bills || []).filter((b) => b.status === "Paid");
		this.$root.find(".rp-cart").html(`
			<div class="rp-cart-head"><h3>${esc(title)}</h3>
				<span class="rp-chip">${esc(o.name)}</span>
				<button class="rp-btn" data-a="guests">👥 ${o.guests}</button>
				<button class="rp-btn" data-a="more">⋯ ${__("More")}</button></div>
			<div class="rp-lines rpos-scroll">
				${o.customer && o.customer !== this.boot.outlet.customer ? `<div class="rp-sec">👤 ${esc(o.customer)}</div>` : ""}
				${this.cart.length ? `<div class="rp-sec">${__("New items (not sent)")}</div>` : ""}
				${this.cart
					.map(
						(l, i) => `<div class="rp-line"><div class="info" data-a="edit_line" data-i="${i}"><div class="n">${esc(l.item_name)}${l.variant ? ` (${esc(l.variant)})` : ""}</div>
						<div class="s">${esc(l.mod_names || "")}${l.notes ? " · 📝 " + esc(l.notes) : ""}</div></div>
						<div class="rp-qty"><button data-a="qty" data-i="${i}" data-d="-1">−</button><span>${l.qty}</span><button data-a="qty" data-i="${i}" data-d="1">+</button></div>
						<div class="amt">${this.fmt(l.qty * l.rate)}</div></div>`
					)
					.join("")}
				${sent.length ? `<div class="rp-sec">${__("Sent to kitchen")}</div>` : ""}
				${sent
					.map(
						(r) => `<div class="rp-line ${r.voided ? "void" : ""}" ${r.voided ? "" : `data-a="sent_line" data-r="${esc(r.name)}"`}>
						<div class="info"><div class="n">${r.qty || r.void_qty} × ${esc(r.item_name)}${r.variant ? ` (${esc(r.variant)})` : ""}</div>
						<div class="s">${esc(r.modifiers || "")}${r.notes ? " · 📝 " + esc(r.notes) : ""}${r.void_qty ? ` · <span style="color:var(--rp-red)">${__("voided {0}", [r.void_qty])}</span>` : ""}</div></div>
						<span class="rp-chip ${st_chip[r.kot_status] || ""}">${r.voided ? __("Void") : __(r.kot_status)}</span>
						<div class="amt">${this.fmt(r.voided ? 0 : r.qty * r.rate)}</div></div>`
					)
					.join("")}
				${!sent.length && !this.cart.length ? `<div class="rp-empty">${__("Tap menu items to add them")}</div>` : ""}
				${paid.length ? `<div class="rp-sec">${__("Paid bills")}: ${paid.map((b) => esc(b.name) + " " + this.fmt(b.payable_amount)).join(", ")}</div>` : ""}
			</div>
			<div class="rp-cart-foot">
				<div class="rp-total"><span>${__("Total")}</span><span>${this.fmt(sent_total + cart_total)}</span></div>
				<button class="rp-btn primary big block" data-a="send_kot" ${this.cart.length ? "" : "disabled"}>🔥 ${__("Send to Kitchen")} ${this.cart.length ? `(${this.cart.reduce((s, l) => s + l.qty, 0)})` : ""}</button>
				<div class="${this.can("pay") ? "rp-row2" : ""}">
					<button class="rp-btn big ${this.can("pay") ? "" : "block"}" data-a="prebill" ${sent.length ? "" : "disabled"}>🧾 ${__("Print Pre-bill")}</button>
					${this.can("pay") ? `<button class="rp-btn green big" data-a="pay" ${sent.length || this.cart.length ? "" : "disabled"}>💳 ${__("Pay")}${drafts.length > 1 ? ` (${drafts.length})` : ""}</button>` : ""}
				</div>
			</div>`);
	}
	a_qty(d) {
		const l = this.cart[d.i];
		l.qty += Number(d.d);
		if (l.qty <= 0) this.cart.splice(d.i, 1);
		this.dirty = true;
		this.render_cart();
		this.render_items();
	}
	a_edit_line(d) {
		const l = this.cart[d.i];
		const it = this.boot.items.find((i) => i.name === l.menu_item);
		if (it) this.item_options(it, l);
	}
	async save(send_kot) {
		const o = await this.call("save_order", {
			token: this.tok(),
			order: this.order.name,
			version: this.order.version,
			lines: this.cart.map((l) => ({ menu_item: l.menu_item, variant: l.variant, modifiers: l.modifiers, qty: l.qty, notes: l.notes })),
			send_kot: send_kot ? 1 : 0,
		});
		this.show_order(o);
		if (o.new_kots && o.new_kots.length) {
			this.toast(__("Sent {0} KOT(s) to kitchen", [o.new_kots.length]));
			if (this.boot.outlet.auto_print_kot) o.new_kots.forEach((k) => this.print_kot(k));
		}
		return o;
	}
	async a_send_kot() {
		await this.save(true);
	}
	async a_back() {
		if (this.dirty && this.cart.length) await this.save(false);
		this.go_tables();
	}
	async a_guests() {
		const g = await this.number_prompt(__("Number of guests"), this.order.guests);
		if (g == null) return;
		const o = await this.call("save_order", { token: this.tok(), order: this.order.name, version: this.order.version, lines: this.cart_payload(), guests: g });
		this.show_order(o);
	}
	cart_payload() {
		return this.cart.map((l) => ({ menu_item: l.menu_item, variant: l.variant, modifiers: l.modifiers, qty: l.qty, notes: l.notes }));
	}
	number_prompt(title, value) {
		return new Promise((resolve) => {
			const m = this.modal({
				title,
				body: `<input type="number" class="rp-num" value="${esc(value || "")}" inputmode="decimal" style="font-size:22px">`,
				footer: `<button class="rp-btn primary" data-ok>${__("OK")}</button>`,
				on_close: () => resolve(null),
			});
			m.$.find(".rp-num").trigger("focus");
			m.$.on("click", "[data-ok]", () => {
				const v = Number(m.$.find(".rp-num").val());
				m.close(true);
				resolve(isNaN(v) ? null : v);
			});
		});
	}

	async a_sent_line(d) {
		const r = this.order.items.find((x) => x.name === d.r);
		const billed = (this.order.billed_qty || {})[r.name] || 0;
		const m = this.modal({
			title: `${r.item_name}${r.variant ? " (" + r.variant + ")" : ""}`,
			body: `<p>${__("Already sent to the kitchen")} · ${__(r.kot_status)}${billed ? " · " + __("{0} billed", [billed]) : ""}</p>
				<div class="rp-label">${__("Quantity to void")}</div>
				<div class="rp-opts">${Array.from({ length: Math.max(0, r.qty - billed) }, (_, i) => `<button class="rp-opt" data-q="${i + 1}">${i + 1}</button>`).join("")}</div>`,
			footer: `<button class="rp-btn" data-reprint>${__("Reprint KOT")}</button>`,
		});
		m.$.on("click", "[data-reprint]", () => {
			m.close(true);
			if (r.kot) this.call("get_kot", { kot: r.kot }).then((k) => this.print_kot(k, true));
		});
		m.$.on("click", "[data-q]", async (e) => {
			const qty = e.currentTarget.dataset.q;
			m.close(true);
			const reason = await this.ask_reason(__("Why void {0} × {1}?", [qty, r.item_name]));
			if (!reason) return;
			let pin = "";
			if (this.boot.settings.void_needs_manager_pin) {
				try {
					pin = await this.manager_pin(__("void item"));
				} catch (e) {
					return;
				}
			}
			const o = await this.call("void_item", { token: this.tok(), order: this.order.name, version: this.order.version, row: r.name, qty, reason, manager_pin: pin });
			this.show_order(o);
			this.toast(__("Item voided"));
		});
	}

	a_more() {
		const o = this.order;
		const acts = [
			["customer", "👤 " + __("Customer")],
			o.order_type === "Dine-in" ? ["transfer", "↔️ " + __("Move to another table")] : null,
			o.order_type === "Dine-in" ? ["merge", "🔗 " + __("Merge another table into this")] : null,
			this.can("pay") ? ["split", "✂️ " + __("Split bill by items")] : null,
			o.order_type !== "Dine-in" && o.status === "Open" ? ["hold", "⏸ " + __("Hold order")] : null,
			["reprint_kots", "🖨 " + __("Reprint all KOTs")],
			["cancel_order", "🗑 " + __("Cancel order")],
		].filter(Boolean);
		const m = this.modal({ title: __("Order options"), body: acts.map(([a, l]) => `<button class="rp-btn block big" style="margin-bottom:8px;justify-content:flex-start" data-m="${a}">${l}</button>`).join("") });
		m.$.on("click", "[data-m]", (e) => {
			m.close(true);
			this["m_" + e.currentTarget.dataset.m]();
		});
	}
	async m_customer() {
		const c = await this.pick_customer(false);
		if (!c) return;
		const o = await this.call("save_order", { token: this.tok(), order: this.order.name, version: this.order.version, lines: this.cart_payload(), customer: c });
		this.show_order(o);
	}
	pick_customer(required) {
		return new Promise((resolve) => {
			const m = this.modal({
				title: required ? __("Delivery customer") : __("Customer"),
				body: `<input class="rp-cs" placeholder="${__("Search by name or mobile")}"><div class="rp-cs-res" style="margin:10px 0"></div>
					<div class="rp-label">${__("New customer")}</div>
					<div class="rp-row2"><input class="rp-cn" placeholder="${__("Name")}"><input class="rp-cm" placeholder="${__("Mobile")}" inputmode="tel"></div>`,
				footer: `<button class="rp-btn primary" data-new>${__("Create & use")}</button>`,
				on_close: () => resolve(null),
			});
			let timer;
			m.$.on("input", ".rp-cs", (e) => {
				clearTimeout(timer);
				timer = setTimeout(async () => {
					const rows = await this.call("search_customers", { txt: e.target.value }, false);
					m.$.find(".rp-cs-res").html(rows.map((r) => `<button class="rp-list-row" data-c="${esc(r.name)}"><span class="grow"><b>${esc(r.customer_name)}</b> ${esc(r.mobile_no || "")}</span></button>`).join("") || `<small>${__("No match")}</small>`);
				}, 250);
			});
			m.$.on("click", "[data-c]", (e) => {
				m.close(true);
				resolve(e.currentTarget.dataset.c);
			});
			m.$.on("click", "[data-new]", async () => {
				const name = m.$.find(".rp-cn").val().trim();
				if (!name) return this.toast(__("Enter a name"));
				const c = await this.call("create_customer", { customer_name: name, mobile_no: m.$.find(".rp-cm").val().trim() });
				m.close(true);
				resolve(c);
			});
		});
	}
	async pick_table(title, filter) {
		const tables = (await this.call("get_tables")).filter(filter);
		return new Promise((resolve) => {
			const m = this.modal({
				title,
				wide: true,
				body: tables.length
					? `<div class="rp-table-grid" style="padding:0">${tables.map((t) => `<button class="rp-table ${t.status}" data-t="${esc(t.name)}"><b>${esc(t.table_name)}</b><span class="amt">${t.current_order ? this.fmt(t.order_total) : ""}</span></button>`).join("")}</div>`
					: `<div class="rp-empty">${__("No suitable tables")}</div>`,
				on_close: () => resolve(null),
			});
			m.$.on("click", "[data-t]", (e) => {
				m.close(true);
				resolve(tables.find((t) => t.name === e.currentTarget.dataset.t));
			});
		});
	}
	async m_transfer() {
		const t = await this.pick_table(__("Move to which table?"), (t) => !t.current_order && t.status !== "Cleaning");
		if (!t) return;
		if (this.dirty && this.cart.length) await this.save(false);
		const o = await this.call("transfer_table", { token: this.tok(), order: this.order.name, version: this.order.version, to_table: t.name });
		this.show_order(o);
		this.toast(__("Moved to {0}", [t.table_name]));
	}
	async m_merge() {
		const t = await this.pick_table(__("Which table's order should join this one?"), (t) => t.current_order && t.current_order !== this.order.name);
		if (!t) return;
		if (this.dirty && this.cart.length) await this.save(false);
		const o = await this.call("merge_orders", { token: this.tok(), target_order: this.order.name, source_order: t.current_order });
		this.show_order(o);
		this.toast(__("Merged table {0}", [t.table_name]));
	}
	async m_hold() {
		if (this.dirty && this.cart.length) await this.save(false);
		await this.call("hold_order", { token: this.tok(), order: this.order.name, version: this.order.version });
		this.toast(__("Order on hold"));
		this.go_tables();
	}
	async m_reprint_kots() {
		const kots = [...new Set(this.order.items.filter((r) => r.kot).map((r) => r.kot))];
		for (const k of kots) this.print_kot(await this.call("get_kot", { kot: k }), true);
	}
	async m_cancel_order() {
		const reason = await this.ask_reason(__("Why cancel this order?"), [__("Guest left"), __("Duplicate order"), __("Wrong table"), __("Test order")]);
		if (!reason) return;
		let pin = "";
		if (this.order.items.some((r) => r.kot_status !== "Pending" && !r.voided)) {
			try {
				pin = await this.manager_pin(__("cancel order"));
			} catch (e) {
				return;
			}
		}
		await this.call("cancel_order", { token: this.tok(), order: this.order.name, version: this.order.version, reason, manager_pin: pin });
		this.toast(__("Order cancelled"));
		this.go_tables();
	}

	// ------------------------------------------------------------ billing
	async ensure_sent() {
		if (!this.cart.length) return true;
		const ok = await new Promise((res) => frappe.confirm(__("Send the new items to the kitchen first?"), () => res(true), () => res(false)));
		if (!ok) return false;
		await this.save(true);
		return true;
	}
	// Pre-bill = a printout for the guest. It does NOT create a bill or invoice; that only happens on Pay.
	async a_prebill() {
		if (!(await this.ensure_sent())) return;
		const preview = await this.call("preview_bill", { token: this.tok(), order: this.order.name });
		this.print_bill(preview);
	}
	async get_or_make_bill(opts = {}) {
		const drafts = (this.order.bills || []).filter((b) => b.status === "Draft");
		if (drafts.length > 1 && !opts.bill) {
			const pick = await new Promise((resolve) => {
				const m = this.modal({
					title: __("Which bill?"),
					body: drafts.map((b) => `<button class="rp-list-row" data-b="${esc(b.name)}"><span class="grow">${esc(b.name)}</span><b>${this.fmt(b.payable_amount)}</b></button>`).join(""),
					on_close: () => resolve(null),
				});
				m.$.on("click", "[data-b]", (e) => {
					m.close(true);
					resolve(e.currentTarget.dataset.b);
				});
			});
			if (!pick) return null;
			opts.bill = pick;
		}
		const args = Object.assign({ token: this.tok(), order: this.order.name }, opts);
		if (!args.bill && drafts.length === 1) args.bill = drafts[0].name;
		if (args.bill) {
			// refresh an open split bill, keeping its items and discount
			const b = await this.call("get_bill", { bill: args.bill });
			Object.assign(args, {
				rows: b.items.map((i) => ({ row: i.order_item, qty: i.qty })),
				discount_type: b.discount_type, discount_value: b.discount_value, discount_reason: b.discount_reason,
				tip_amount: b.tip_amount, apply_service_charge: b.apply_service_charge,
			});
		}
		return this.call("make_bill", args);
	}
	async a_pay() {
		if (this.boot.settings.require_shift && !this.boot.shift) {
			this.toast(__("Open a shift first"));
			return this.a_shift();
		}
		if (!(await this.ensure_sent())) return;
		const bill = await this.get_or_make_bill();
		if (bill) this.payment_modal(bill);
	}
	async m_split() {
		if (!(await this.ensure_sent())) return;
		const billed = this.order.billed_qty || {};
		const rows = this.order.items.filter((r) => !r.voided && r.qty - (billed[r.name] || 0) > 0);
		if (!rows.length) return this.toast(__("Everything is already billed"));
		const pick = {};
		const body = () =>
			rows
				.map((r) => {
					const free = r.qty - (billed[r.name] || 0);
					return `<div class="rp-line"><div class="info"><div class="n">${esc(r.item_name)}${r.variant ? ` (${esc(r.variant)})` : ""}</div><div class="s">${__("{0} available", [free])} · ${this.fmt(r.rate)}</div></div>
					<div class="rp-qty"><button data-r="${esc(r.name)}" data-d="-1">−</button><span>${pick[r.name] || 0}</span><button data-r="${esc(r.name)}" data-d="1" data-max="${free}">+</button></div></div>`;
				})
				.join("");
		const m = this.modal({ title: __("Choose items for this bill"), wide: true, body: body(), footer: `<button class="rp-btn primary big" data-ok>${__("Create bill")}</button>` });
		m.$.on("click", "[data-r]", (e) => {
			const d = e.currentTarget.dataset;
			const r = rows.find((x) => x.name === d.r);
			const free = r.qty - (billed[r.name] || 0);
			pick[d.r] = Math.min(free, Math.max(0, (pick[d.r] || 0) + Number(d.d)));
			m.$.find(".rp-modal-b").html(body());
		});
		m.$.on("click", "[data-ok]", async () => {
			const sel = Object.entries(pick).filter(([, q]) => q > 0).map(([row, qty]) => ({ row, qty }));
			if (!sel.length) return this.toast(__("Pick at least one item"));
			m.close(true);
			const bill = await this.call("make_bill", { token: this.tok(), order: this.order.name, rows: sel });
			await this.load_order(this.order.name, false);
			this.payment_modal(bill);
		});
	}

	payment_modal(bill) {
		const modes = this.boot.outlet.payment_modes;
		const key = frappe.utils.get_random(16);
		const paid = {};
		const refs = {};
		let split_n = 0;
		const cash = modes.find((p) => p.is_cash);
		const sum_html = (b) => `
			<div class="rp-sum">
				${b.items.map((i) => `<div><span>${i.qty} × ${esc(i.item_name)}</span><span>${this.fmt(i.amount)}</span></div>`).join("")}
				<div style="border-top:1px solid var(--rp-line);margin-top:6px"><span>${__("Items total")}</span><span>${this.fmt(b.net_total)}</span></div>
				${b.discount_amount ? `<div style="color:var(--rp-green)"><span>${__("Discount")} (${esc(b.discount_reason || "")})</span><span>−${this.fmt(b.discount_amount)}</span></div>` : ""}
				${(b.taxes || []).map((t) => `<div><span>${esc(t.description)}</span><span>${this.fmt(t.tax_amount)}</span></div>`).join("")}
				${b.rounding_adjustment ? `<div><span>${__("Round off")}</span><span>${this.fmt(b.rounding_adjustment)}</span></div>` : ""}
				<div class="gt"><span>${__("To pay")}</span><span>${this.fmt(b.payable_amount)}</span></div>
			</div>
			<div class="rp-row3" style="margin-top:12px">
				<button class="rp-btn" data-disc>🏷 ${__("Discount")}</button>
				${this.boot.outlet.has_tip_account ? `<button class="rp-btn" data-tip>💝 ${__("Tip")}</button>` : `<span></span>`}
				${b.order_type === "Dine-in" && this.boot.outlet.service_charge_percent ? `<button class="rp-btn" data-svc>${b.apply_service_charge ? "✓" : "✗"} ${__("Service")}</button>` : `<span></span>`}
			</div>
			<button class="rp-btn block" style="margin-top:8px" data-print>🧾 ${__("Print bill")}</button>`;
		const pay_html = (b) => {
			const total = Object.values(paid).reduce((s, v) => s + (Number(v) || 0), 0);
			const bal = Math.round((b.payable_amount - total) * 100) / 100;
			const quick = cash ? [b.payable_amount, ...[100, 200, 500, 1000, 2000].filter((x) => x > b.payable_amount).slice(0, 3)] : [];
			return `
				${modes.map((p) => `<div class="rp-paymode"><button class="rp-btn lbl" data-fill="${esc(p.mode)}">${esc(p.mode)}</button>
					<input type="number" inputmode="decimal" data-amt="${esc(p.mode)}" value="${paid[p.mode] || ""}" placeholder="0">
					${!p.is_cash && !p.is_credit ? `<input data-ref="${esc(p.mode)}" value="${esc(refs[p.mode] || "")}" placeholder="${__("Ref")}" style="width:90px">` : ""}</div>`).join("")}
				${cash ? `<div class="rp-quick">${quick.map((q) => `<button class="rp-btn" data-cash="${q}">${this.fmt(q)}</button>`).join("")}</div>` : ""}
				<div class="rp-quick"><span style="align-self:center;font-weight:600">${__("Split equally:")}</span>${[2, 3, 4, 5, 6].map((n) => `<button class="rp-btn ${split_n === n ? "primary" : ""}" data-split="${n}">${n}</button>`).join("")}</div>
				${split_n ? `<p style="text-align:center"><b>${__("{0} per person", [this.fmt(b.payable_amount / split_n)])}</b></p>` : ""}
				<div class="rp-balance ${bal > 0 ? "bad" : "ok"}">${bal > 0 ? __("Balance {0}", [this.fmt(bal)]) : bal < 0 ? __("Return change {0}", [this.fmt(-bal)]) : __("Fully paid ✓")}</div>`;
		};
		let b = bill;
		const m = this.modal({
			title: __("Bill {0}", [b.name]) + (b.table_name ? " · " + b.table_name : ""),
			wide: true,
			body: `<div class="rp-pay"><div class="rp-p-sum">${sum_html(b)}</div><div class="rp-p-pay">${pay_html(b)}</div></div>`,
			footer: `<button class="rp-btn" data-x>${__("Cancel")}</button><button class="rp-btn green big" data-settle style="min-width:220px">✓ ${__("Complete payment")}</button>`,
			// closed without paying: throw the draft away so no bill is left behind
			on_close: () => {
				this.call("cancel_draft_bill", { token: this.tok(), bill: b.name }, false)
					.then((o) => this.order && this.order.name === o.name && this.show_order(o))
					.catch(() => {});
			},
		});
		const redraw = () => {
			m.$.find(".rp-p-sum").html(sum_html(b));
			m.$.find(".rp-p-pay").html(pay_html(b));
		};
		const refresh = async (extra) => {
			b = await this.call("make_bill", Object.assign({
				token: this.tok(), order: b.order, bill: b.name, discount_type: b.discount_type, discount_value: b.discount_value,
				discount_reason: b.discount_reason, tip_amount: b.tip_amount, apply_service_charge: b.apply_service_charge,
				rows: b.items.map((i) => ({ row: i.order_item, qty: i.qty })),
			}, extra));
			redraw();
		};
		m.$.on("input", "[data-amt]", (e) => {
			paid[e.target.dataset.amt] = e.target.value;
			m.$.find(".rp-balance").replaceWith($(pay_html(b)).filter(".rp-balance"));
		});
		m.$.on("input", "[data-ref]", (e) => (refs[e.target.dataset.ref] = e.target.value));
		m.$.on("click", "[data-fill]", (e) => {
			const mode = e.currentTarget.dataset.fill;
			const other = Object.entries(paid).filter(([k]) => k !== mode).reduce((s, [, v]) => s + (Number(v) || 0), 0);
			paid[mode] = Math.max(0, Math.round((b.payable_amount - other) * 100) / 100);
			redraw();
		});
		m.$.on("click", "[data-cash]", (e) => {
			Object.keys(paid).forEach((k) => delete paid[k]);
			paid[cash.mode] = Number(e.currentTarget.dataset.cash);
			redraw();
		});
		m.$.on("click", "[data-split]", (e) => {
			split_n = Number(e.currentTarget.dataset.split);
			redraw();
		});
		m.$.on("click", "[data-print]", () => {
			this.print_bill(b);
			this.call("bill_printed", { token: this.tok(), bill: b.name }, false);
		});
		m.$.on("click", "[data-svc]", () => refresh({ apply_service_charge: b.apply_service_charge ? 0 : 1 }));
		m.$.on("click", "[data-tip]", async () => {
			const t = await this.number_prompt(__("Tip amount"), b.tip_amount);
			if (t != null) refresh({ tip_amount: t });
		});
		m.$.on("click", "[data-disc]", () => this.discount_modal(b, (vals) => refresh(vals)));
		m.$.on("click", "[data-settle]", async () => {
			const payments = modes
				.filter((p) => Number(paid[p.mode]) > 0)
				.map((p) => ({ mode_of_payment: p.mode, amount: Number(paid[p.mode]), reference: refs[p.mode] || "" }));
			if (!payments.length) return this.toast(__("Enter the amount received"));
			const res = await this.call("settle_bill", { token: this.tok(), bill: b.name, payments, idempotency_key: key });
			m.close(true);
			this.print_bill(res.bill);
			this.call("bill_printed", { token: this.tok(), bill: res.bill.name }, false);
			if (res.change) frappe.msgprint({ title: __("Give change"), message: `<h2 style="text-align:center">${this.fmt(res.change)}</h2>`, indicator: "green" });
			else this.toast(__("Payment complete"));
			if (res.order.status === "Paid") this.go_tables();
			else this.show_order(res.order);
		});
	}
	discount_modal(b, apply) {
		let type = b.discount_type || "Percent";
		let reason = b.discount_reason || this.boot.discount_reasons[0];
		const m = this.modal({
			title: __("Discount"),
			body: `<div class="rp-opts"><button class="rp-opt" data-t="Percent">%</button><button class="rp-opt" data-t="Amount">${__("Flat amount")}</button></div>
				<div class="rp-opts">${[5, 10, 15, 20, 25, 50].map((v) => `<button class="rp-opt" data-v="${v}">${v}</button>`).join("")}</div>
				<input type="number" class="rp-dv" value="${b.discount_value || ""}" inputmode="decimal" placeholder="${__("Value")}">
				<div class="rp-label" style="margin-top:12px">${__("Reason")}</div>
				<div class="rp-opts">${this.boot.discount_reasons.map((r) => `<button class="rp-opt" data-r="${esc(r)}">${esc(r)}</button>`).join("")}</div>
				<p style="color:var(--rp-muted);font-size:13px">${__("Discounts above {0}% need a manager PIN.", [this.boot.settings.max_discount_without_pin || 0])}</p>`,
			footer: `<button class="rp-btn" data-clear>${__("Remove discount")}</button><button class="rp-btn primary" data-ok>${__("Apply")}</button>`,
		});
		const mark = () => {
			m.$.find("[data-t]").each((i, el) => el.classList.toggle("on", el.dataset.t === type));
			m.$.find("[data-r]").each((i, el) => el.classList.toggle("on", el.dataset.r === reason));
		};
		mark();
		m.$.on("click", "[data-t]", (e) => ((type = e.currentTarget.dataset.t), mark()));
		m.$.on("click", "[data-r]", (e) => ((reason = e.currentTarget.dataset.r), mark()));
		m.$.on("click", "[data-v]", (e) => m.$.find(".rp-dv").val(e.currentTarget.dataset.v));
		m.$.on("click", "[data-clear]", () => {
			m.close(true);
			apply({ discount_type: "", discount_value: 0, discount_reason: "" });
		});
		m.$.on("click", "[data-ok]", async () => {
			const value = Number(m.$.find(".rp-dv").val());
			if (!value) return this.toast(__("Enter a value"));
			const pct = type === "Percent" ? value : (value / b.net_total) * 100;
			let pin = "";
			if (pct > (this.boot.settings.max_discount_without_pin || 0)) {
				try {
					pin = await this.manager_pin(__("discount"));
				} catch (e) {
					return;
				}
			}
			m.close(true);
			apply({ discount_type: type, discount_value: value, discount_reason: reason, manager_pin: pin });
		});
	}

	async a_bills() {
		const rows = await this.call("recent_bills");
		const m = this.modal({
			title: __("Recent bills"),
			wide: true,
			body: rows.length
				? rows.map((r) => `<button class="rp-list-row" data-b="${esc(r.name)}"><span class="grow"><b>${esc(r.name)}</b> · ${esc(r.table_name || "")}<br><small>${esc(r.posting_date)} ${esc((r.posting_time || "").slice(0, 5))} · ${esc(r.sales_invoice || "")}</small></span><b>${this.fmt(r.payable_amount)}</b> 🖨</button>`).join("")
				: `<div class="rp-empty">${__("No bills yet")}</div>`,
		});
		m.$.on("click", "[data-b]", async (e) => {
			const name = e.currentTarget.dataset.b;
			let pin = "";
			if (this.boot.settings.reprint_needs_manager_pin) {
				try {
					pin = await this.manager_pin(__("reprint bill"));
				} catch (err) {
					return;
				}
			}
			await this.call("bill_printed", { token: this.tok(), bill: name, reprint: 1, manager_pin: pin });
			this.print_bill(await this.call("get_bill", { bill: name }), true);
		});
	}

	// ------------------------------------------------------------ shift
	async a_shift() {
		if (!this.boot.shift) {
			const v = await this.number_prompt(__("Open shift – cash in drawer"), 0);
			if (v == null) return;
			this.boot.shift = await this.call("open_shift", { token: this.tok(), opening_cash: v });
			this.toast(__("Shift opened"));
			return this.screen === "order" ? this.render_order() : this.go_tables();
		}
		const s = await this.call("shift_summary");
		const m = this.modal({
			title: __("Close shift {0}", [s.name]),
			wide: true,
			body: `<p>${__("Opened")} ${frappe.datetime.str_to_user(s.opening_time)} · ${__("Bills")}: <b>${s.bill_count}</b> · ${__("Sales")}: <b>${this.fmt(s.total_sales)}</b> · ${__("Opening cash")}: ${this.fmt(s.opening_cash)}</p>
				<p style="color:var(--rp-muted)">${__("Count the money for each payment mode and enter it below.")}</p>
				${s.expected.map((e) => `<div class="rp-paymode"><span class="lbl">${esc(e.mode_of_payment)}</span><span style="width:140px">${__("Expected")} ${this.fmt(e.expected_amount)}</span><input type="number" inputmode="decimal" data-c="${esc(e.mode_of_payment)}" placeholder="${__("Counted")}"></div>`).join("")}
				<input class="rp-notes" placeholder="${__("Notes (optional)")}">`,
			footer: `<button class="rp-btn primary big" data-close>${__("Close shift")}</button>`,
		});
		m.$.on("click", "[data-close]", async () => {
			const counts = {};
			m.$.find("[data-c]").each((i, el) => {
				if (el.value !== "") counts[el.dataset.c] = Number(el.value);
			});
			const res = await this.call("close_shift", { token: this.tok(), counts, notes: m.$.find(".rp-notes").val() });
			m.close(true);
			this.boot.shift = null;
			this.print_html(this.shift_html(res));
			frappe.msgprint({ title: __("Shift closed"), message: __("Difference: {0}", [this.fmt(res.total_difference)]), indicator: res.total_difference ? "orange" : "green" });
			this.go_tables();
		});
	}

	async a_availability() {
		const items = this.boot.items;
		const m = this.modal({
			title: __("Menu availability"),
			wide: true,
			body: `<input class="rp-af" placeholder="🔍 ${__("Search")}" style="margin-bottom:10px"><div class="rp-al"></div>`,
		});
		const draw = (q = "") =>
			m.$.find(".rp-al").html(
				items
					.filter((i) => i.item_name.toLowerCase().includes(q.toLowerCase()))
					.map((i) => `<button class="rp-list-row" data-i="${esc(i.name)}"><span class="grow">${esc(i.item_name)}</span><span class="rp-chip ${i.available ? "ok" : "bad"}">${i.available ? __("Available") : __("Sold out")}</span></button>`)
					.join("")
			);
		draw();
		m.$.on("input", ".rp-af", (e) => draw(e.target.value));
		m.$.on("click", "[data-i]", async (e) => {
			const it = items.find((i) => i.name === e.currentTarget.dataset.i);
			await this.call("toggle_item_availability", { token: this.tok(), menu_item: it.name, available: it.available ? 0 : 1 }, false);
			it.available = it.available ? 0 : 1;
			draw(m.$.find(".rp-af").val());
		});
	}

	// ------------------------------------------------------------ printing (browser print – works with any thermal printer driver)
	print_html(html) {
		const w = this.boot.outlet.print_width === "58mm" ? "58mm" : "80mm";
		const frame = document.createElement("iframe");
		frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0";
		document.body.appendChild(frame);
		const doc = frame.contentWindow.document;
		doc.open();
		doc.write(`<html><head><style>
			@page { size: ${w} auto; margin: 0; }
			body { width: ${w}; margin: 0; padding: 3mm; box-sizing: border-box; font: 12px/1.35 "Courier New", monospace; color: #000; }
			h1 { font-size: 16px; margin: 0 0 2px; text-align: center; } .c { text-align: center; } .r { text-align: right; }
			table { width: 100%; border-collapse: collapse; } td { vertical-align: top; padding: 1px 0; }
			hr { border: 0; border-top: 1px dashed #000; margin: 4px 0; } .big { font-size: 15px; font-weight: bold; }
			.kq { font-size: 16px; font-weight: bold; width: 28px; } .kn { font-size: 15px; font-weight: bold; }
		</style></head><body>${html}</body></html>`);
		doc.close();
		setTimeout(() => {
			frame.contentWindow.focus();
			frame.contentWindow.print();
			setTimeout(() => frame.remove(), 1500);
		}, 250);
	}
	print_bill(b, reprint) {
		const o = this.boot.outlet;
		const paid = b.status === "Paid";
		this.print_html(`
			<h1>${esc(o.outlet_name)}</h1>
			${o.address ? `<div class="c">${esc(o.address).replace(/\n/g, "<br>")}</div>` : ""}
			${o.phone ? `<div class="c">${__("Ph")}: ${esc(o.phone)}</div>` : ""}${o.gstin ? `<div class="c">GSTIN: ${esc(o.gstin)}</div>` : ""}
			<hr><div class="c big">${paid ? __("TAX INVOICE") : __("PRE-BILL (not paid)")}${reprint ? " – " + __("DUPLICATE") : ""}</div>
			<table><tr><td>${paid ? __("Bill") : __("Order")}: ${esc(paid ? b.sales_invoice || b.name : b.order || b.name)}</td><td class="r">${esc(frappe.datetime.str_to_user(b.posting_date))} ${esc((b.posting_time || "").slice(0, 5))}</td></tr>
			<tr><td>${esc(b.table_name || b.order_type)}</td><td class="r">${b.waiter_name ? esc(b.waiter_name) : ""}</td></tr>
			${b.customer_name && b.customer !== o.customer ? `<tr><td colspan="2">${__("Customer")}: ${esc(b.customer_name)}</td></tr>` : ""}</table><hr>
			<table>${b.items.map((i) => `<tr><td colspan="3">${esc(i.item_name)}</td></tr><tr><td>${i.qty} × ${format_number(i.rate, null, 2)}</td><td></td><td class="r">${format_number(i.amount, null, 2)}</td></tr>`).join("")}</table><hr>
			<table><tr><td>${__("Sub total")}</td><td class="r">${format_number(b.net_total, null, 2)}</td></tr>
			${b.discount_amount ? `<tr><td>${__("Discount")}</td><td class="r">-${format_number(b.discount_amount, null, 2)}</td></tr>` : ""}
			${(b.taxes || []).map((t) => `<tr><td>${esc(t.description)}</td><td class="r">${format_number(t.tax_amount, null, 2)}</td></tr>`).join("")}
			${b.rounding_adjustment ? `<tr><td>${__("Round off")}</td><td class="r">${format_number(b.rounding_adjustment, null, 2)}</td></tr>` : ""}
			<tr class="big"><td>${__("TOTAL")}</td><td class="r">${this.fmt(b.payable_amount)}</td></tr></table>
			${paid ? `<hr><table>${(b.payments || []).map((p) => `<tr><td>${esc(p.mode_of_payment)}</td><td class="r">${format_number(p.amount, null, 2)}</td></tr>`).join("")}
				${b.change_amount ? `<tr><td>${__("Change")}</td><td class="r">${format_number(b.change_amount, null, 2)}</td></tr>` : ""}</table>` : ""}
			<hr><div class="c">${esc(o.bill_footer || "")}</div>`);
	}
	print_kot(k, reprint) {
		this.print_html(`
			<div class="c big">${__("KITCHEN ORDER")} ${reprint ? "(" + __("REPRINT") + ")" : ""}</div>
			<div class="c">${__("Not a bill")}</div>
			<div class="c big">${esc(k.station || "")}</div><hr>
			<table><tr><td class="big">${esc(k.table_name || k.order_type)}</td><td class="r">#${esc(k.name)}</td></tr>
			<tr><td>${__("Round")} ${k.round_no} · ${esc(k.waiter_name || "")}</td><td class="r">${esc(String(k.creation || "").slice(11, 16))}</td></tr></table><hr>
			<table>${k.items.map((i) => `<tr><td class="kq">${i.voided ? "X" : i.qty}</td><td><span class="kn">${i.voided ? "<s>" : ""}${esc(i.item_name)}${i.variant ? " (" + esc(i.variant) + ")" : ""}${i.voided ? "</s> " + __("CANCEL") : ""}</span>
				${i.modifiers ? `<br>+ ${esc(i.modifiers)}` : ""}${i.notes ? `<br>** ${esc(i.notes)}` : ""}</td></tr>`).join("")}</table><hr>`);
		this.call("kot_printed", { token: this.tok(), kot: k.name, reprint: reprint ? 1 : 0 }, false).catch(() => {});
	}
	shift_html(s) {
		return `<h1>${__("Shift Report")}</h1><div class="c">${esc(this.boot.outlet.outlet_name)}</div><hr>
			<table><tr><td>${__("Shift")}</td><td class="r">${esc(s.name)}</td></tr><tr><td>${__("Opened")}</td><td class="r">${esc(s.opening_time)}</td></tr>
			<tr><td>${__("Closed")}</td><td class="r">${esc(s.closing_time)}</td></tr><tr><td>${__("Bills")}</td><td class="r">${s.bill_count}</td></tr>
			<tr class="big"><td>${__("Sales")}</td><td class="r">${format_number(s.total_sales, null, 2)}</td></tr></table><hr>
			<table><tr><td></td><td class="r">${__("Exp")}</td><td class="r">${__("Count")}</td><td class="r">${__("Diff")}</td></tr>
			${s.payments.map((p) => `<tr><td>${esc(p.mode_of_payment)}</td><td class="r">${format_number(p.expected_amount, null, 2)}</td><td class="r">${format_number(p.counted_amount, null, 2)}</td><td class="r">${format_number(p.difference, null, 2)}</td></tr>`).join("")}</table>`;
	}
}
