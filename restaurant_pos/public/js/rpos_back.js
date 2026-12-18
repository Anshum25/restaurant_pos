// Restaurant POS portal: back-office screens, mixed into the RPOS class (see page/rpos/rpos.js).
// Floor editor, users, menu, material requests, purchasing, reports, settings.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
// Chart colours come from the theme (--series-1..7 in rpos-theme/tokens.css). The server still names some series
// with the previous theme's hexes: show each as its own series slot, so no two series in a chart share a colour.
const RP_SERIES = [1, 2, 3, 4, 5, 6, 7].map((n) => `var(--series-${n})`);
const RP_RECOLOR = { "#1b2320": RP_SERIES[0], "#7d4f27": RP_SERIES[1], "#0e5a4a": RP_SERIES[2], "#d9961a": RP_SERIES[3], "#c8962e": RP_SERIES[3],
	"#a3241c": RP_SERIES[4], "#6a3d7a": RP_SERIES[5], "#2f4a86": RP_SERIES[6], "#9aa39e": "var(--esp-400)", "#66716c": "var(--esp-400)" };
const rp_col = (c) => RP_RECOLOR[String(c || "").toLowerCase()] || c;
window.RPOSBack = {
	// ================================================================== helpers
	date_in(cls, val) {
		return `<input type="date" class="rp-input ${cls}" value="${esc(val || "")}" style="width:auto">`;
	},
	badge_for(status) {
		const map = { Pending: "warn", Approved: "info", Ordered: "info", "Partly Received": "warn", Received: "ok", Rejected: "bad", Cancelled: "", Draft: "", Paid: "ok", Open: "warn", Closed: "" };
		return `<span class="rp-badge ${map[status] || ""}">${esc(__(status))}</span>`;
	},
	seg_html(options, cur, attr) {
		return `<div class="rp-seg">${options.map(([v, l]) => `<button class="${cur === v ? "on" : ""}" ${attr}="${esc(v)}">${l}</button>`).join("")}</div>`;
	},
	// A search box that works like a dropdown: clicking it (or focusing it) lists the choices at once, an empty search
	// lists everything, typing narrows the list. `run(q)` resolves to the list's HTML; only the newest search draws, so
	// a slow answer to an older search never replaces the newer one. Esc closes the list (not the dialog). Returns the
	// search function, to run it again (e.g. when another field changes what can be picked).
	live_search($scope, input, res, run) {
		let timer;
		let seq = 0;
		const search = async (q) => {
			const n = ++seq;
			clearTimeout(timer);
			try {
				const html = await run(String(q || "").trim());
				if (n === seq) $scope.find(res).html(html);
			} catch (e) {
				if (n === seq) $scope.find(res).html(`<small class="rp-muted">${__("Could not load the list. Try again.")}</small>`);
			}
		};
		$scope.on("input", input, (e) => {
			clearTimeout(timer);
			timer = setTimeout(() => search(e.target.value), 250);
		});
		$scope.on("focus click", input, (e) => {
			if (!$scope.find(res).children().length) search(e.target.value);
		});
		$scope.on("keydown", input, (e) => {
			if (e.key !== "Escape" || !$scope.find(res).children().length) return;
			e.stopPropagation();
			seq++;
			clearTimeout(timer);
			$scope.find(res).html("");
		});
		const $in = $scope.find(input);
		if ($in.length && $in.is(document.activeElement)) search($in.val()); // the dialog already focused it
		return () => search($scope.find(input).val());
	},
	// "showing 50 of 120: type to narrow" under a long list
	more_hint(shown, total) {
		return total > shown ? `<small class="rp-muted" style="display:block;padding:6px 4px">${__("Showing {0} of {1}. Type to narrow the list.", [shown, total])}</small>` : "";
	},
	async upload_image(file) {
		if (!file) return null;
		if (!/^image\//.test(file.type)) throw new Error(__("Choose an image file"));
		if (file.size > 6 * 1024 * 1024) throw new Error(__("The photo must be smaller than 6 MB"));
		const fd = new FormData();
		fd.append("file", file, file.name);
		fd.append("is_private", 0);
		fd.append("folder", "Home");
		const r = await fetch("/api/method/upload_file", { method: "POST", body: fd, headers: { "X-Frappe-CSRF-Token": frappe.csrf_token } });
		const j = await r.json().catch(() => ({}));
		if (!r.ok || !j.message) throw new Error(__("Upload failed"));
		return j.message.file_url;
	},
	csv_download(name, rows) {
		const cell = (v) => {
			const s = v == null ? "" : String(v);
			return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
		};
		const blob = new Blob(["﻿" + rows.map((r) => r.map(cell).join(",")).join("\n")], { type: "text/csv;charset=utf-8" });
		const a = document.createElement("a");
		a.href = URL.createObjectURL(blob);
		a.download = name;
		document.body.appendChild(a);
		a.click();
		setTimeout(() => (URL.revokeObjectURL(a.href), a.remove()), 500);
	},

	// ================================================================== floor editor (Manager, Admin)
	a_edit_layout() {
		const floors = this.boot.floors || [];
		if (!floors.length) return this.floor_form(null, true);
		if (!this.floor) this.floor = floors[0].name;
		this.editing = true;
		const f = floors.find((x) => x.name === this.floor);
		this.$root.find(".rp-floorbar").html(`
			<span class="rp-badge warn">${icon("move")} ${__("Editing")}: ${esc(f ? f.floor_name : "")}</span>
			<span class="rp-muted" style="font-size:12px">${__("Drag tables to move them. Drag the corner to resize. Tap a table to edit it.")}</span>
			<div class="rp-stats" style="gap:8px">
				<button class="rp-btn" data-ed="add">${icon("plus")} ${__("Add table")}</button>
				<button class="rp-btn" data-ed="floor">${icon("edit")} ${__("Floor details")}</button>
				<button class="rp-btn" data-ed="newfloor">${icon("layers")} ${__("New floor")}</button>
				<button class="rp-btn" data-ed="cancel">${__("Cancel")}</button>
				<button class="rp-btn primary" data-ed="save">${icon("check")} ${__("Save layout")}</button>
			</div>`);
		const list = this.floor_tables(this.floor);
		const $v = this.$root.find(".rp-floor-view");
		$v.html(`<div class="rp-plan-wrap"><div class="rp-plan editing">${this.plan_tables_html(list, true)}</div></div>`);
		this._edit_pos = JSON.parse(JSON.stringify(this._plan_pos || {}));
		this.bind_plan_editor($v.find(".rp-plan"));
		const $bar = this.$root.find(".rp-floorbar");
		$bar.off("click.ed").on("click.ed", "[data-ed]", async (e) => {
			const a = e.currentTarget.dataset.ed;
			if (a === "cancel") {
				this.editing = false;
				return this.go_tables();
			}
			if (a === "save") {
				await this.save_layout();
				this.toast(__("Floor plan saved"));
				this.editing = false;
				return this.go_tables();
			}
			if (a === "add") return this.table_form(null);
			if (a === "floor") return this.floor_form(f);
			if (a === "newfloor") return this.floor_form(null);
		});
	},
	async save_layout() {
		const tables = Object.entries(this._edit_pos || {}).map(([name, p]) => ({ name, x: p.x, y: p.y, w: p.w, h: p.h }));
		if (tables.length) await this.call("save_floor_plan", { token: this.tok(), floor: this.floor, tables });
	},
	bind_plan_editor($plan) {
		const plan = $plan[0];
		let drag = null;
		const snap = (v) => Math.round(v / 10) * 10;
		$plan.on("pointerdown", ".rp-pt", (e) => {
			const el = e.currentTarget;
			const name = el.dataset.pt;
			const p = this._edit_pos[name];
			if (!p) return;
			e.preventDefault();
			el.setPointerCapture(e.pointerId);
			this.$root.find(".rp-pt.sel").removeClass("sel");
			el.classList.add("sel");
			drag = { el, name, sx: e.clientX, sy: e.clientY, p0: { ...p }, resize: !!e.target.dataset.h, moved: false, rect: plan.getBoundingClientRect() };
		});
		$plan.on("pointermove", ".rp-pt", (e) => {
			if (!drag || drag.el !== e.currentTarget) return;
			const dx = ((e.clientX - drag.sx) / drag.rect.width) * 1000;
			const dy = ((e.clientY - drag.sy) / drag.rect.height) * 600;
			if (Math.abs(e.clientX - drag.sx) + Math.abs(e.clientY - drag.sy) > 4) drag.moved = true;
			const p = this._edit_pos[drag.name];
			if (drag.resize) {
				p.w = Math.max(40, Math.min(1000 - p.x, snap(drag.p0.w + dx)));
				p.h = Math.max(40, Math.min(600 - p.y, snap(drag.p0.h + dy)));
			} else {
				p.x = Math.max(0, Math.min(1000 - p.w, snap(drag.p0.x + dx)));
				p.y = Math.max(0, Math.min(600 - p.h, snap(drag.p0.y + dy)));
			}
			Object.assign(drag.el.style, { left: p.x / 10 + "%", top: p.y / 6 + "%", width: p.w / 10 + "%", height: p.h / 6 + "%" });
		});
		$plan.on("pointerup pointercancel", ".rp-pt", (e) => {
			if (!drag || drag.el !== e.currentTarget) return;
			const d = drag;
			drag = null;
			if (!d.moved && !d.resize) this.table_form(this.tables.find((t) => t.name === d.name));
		});
	},
	table_form(t) {
		const floors = this.boot.floors || [];
		const shapes = [["Square", __("Square")], ["Round", __("Round")], ["Rectangle", __("Rectangle")], ["Booth", __("Booth")], ["Majlis", __("Majlis")]];
		let shape = (t && t.shape) || "Square";
		const p = t && this._edit_pos ? this._edit_pos[t.name] : null;
		const next = () => {
			const names = (this.tables || []).map((x) => x.table_name);
			let i = (this.tables || []).length + 1;
			while (names.includes(`T${i}`)) i++;
			return `T${i}`;
		};
		const m = this.modal({
			title: t ? __("Table {0}", [t.table_name]) : __("Add table"),
			body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Table name / number")}</label><input class="f-name" value="${esc(t ? t.table_name : next())}"></div>
				<div class="rp-field"><label>${__("Seats")}</label><input class="f-seats" type="number" min="1" value="${esc(t ? t.capacity : 4)}"></div></div>
				<div class="rp-label">${__("Shape")}</div><div class="rp-opts f-shapes">${shapes.map(([v, l]) => `<button class="rp-opt ${shape === v ? "on" : ""}" data-sh="${v}">${l}</button>`).join("")}</div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Width (plan units, 1000 = full width)")}</label><input class="f-w" type="number" min="40" max="600" value="${esc(p ? p.w : t ? t.width || 100 : 100)}"></div>
				<div class="rp-field"><label>${__("Depth (plan units, 600 = full depth)")}</label><input class="f-h" type="number" min="40" max="500" value="${esc(p ? p.h : t ? t.height || 100 : 100)}"></div></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Zone (optional)")}</label><input class="f-zone" value="${esc((t && t.zone) || "")}" placeholder="${__("Window, Terrace...")}"></div>
				<div class="rp-field"><label>${__("Floor")}</label><select class="f-floor">${floors.map((f) => `<option value="${esc(f.name)}" ${(t ? t.floor : this.floor) === f.name ? "selected" : ""}>${esc(f.floor_name)}</option>`).join("")}</select></div></div>`,
			footer: `${t ? `<button class="rp-btn danger" data-del>${icon("trash")} ${__("Remove")}</button><span class="grow"></span>` : ""}<button class="rp-btn primary" data-ok>${t ? __("Save") : __("Add table")}</button>`,
		});
		m.$.on("click", "[data-sh]", (e) => {
			shape = e.currentTarget.dataset.sh;
			m.$.find("[data-sh]").each((i, el) => { el.classList.toggle("on", el.dataset.sh === shape); });
			if (!t && ["Rectangle", "Booth", "Majlis"].includes(shape) && Number(m.$.find(".f-w").val()) <= 100) m.$.find(".f-w").val(shape === "Majlis" ? 200 : 160);
		});
		m.$.on("click", "[data-del]", async () => {
			if (!(await this.confirm(__("Remove table {0}? Old bills keep their history.", [t.table_name])))) return;
			await this.save_layout();
			await this.call("remove_table", { token: this.tok(), table: t.name });
			m.close(true);
			await this.reload_editor();
		});
		m.$.on("click", "[data-ok]", async () => {
			const vals = {
				token: this.tok(),
				table_name: m.$.find(".f-name").val().trim(),
				capacity: m.$.find(".f-seats").val(),
				shape,
				zone: m.$.find(".f-zone").val(),
				width: m.$.find(".f-w").val(),
				height: m.$.find(".f-h").val(),
				floor: m.$.find(".f-floor").val(),
			};
			if (!vals.table_name) return this.toast(__("Enter a table name"));
			await this.save_layout();
			if (t) await this.call("save_table", Object.assign(vals, { table: t.name }));
			else {
				const r = await this.call("add_table", vals);
				this.boot.floors = r.floors;
			}
			m.close(true);
			this.toast(t ? __("Table saved") : __("Table {0} added", [vals.table_name]));
			await this.reload_editor();
		});
	},
	floor_form(f, first) {
		const m = this.modal({
			title: f ? __("Floor details") : __("New floor"),
			body: `${first ? `<p class="rp-muted">${__("Create your first floor, then add tables to it.")}</p>` : ""}
				<div class="rp-field"><label>${__("Floor name")}</label><input class="f-n" value="${esc(f ? f.floor_name : "")}" placeholder="${__("Ground Floor")}"></div>
				<div class="rp-field"><label>${__("Arabic name (optional)")}</label><input class="f-ar ar" value="${esc((f && f.floor_name_ar) || "")}"></div>
				<div class="rp-field"><label>${__("Section / description")}</label><input class="f-s" value="${esc((f && f.section) || "")}" placeholder="${__("Main hall, family booths...")}"></div>`,
			footer: `${f ? `<button class="rp-btn danger" data-del>${icon("trash")} ${__("Delete floor")}</button><span class="grow"></span>` : ""}<button class="rp-btn primary" data-ok>${__("Save")}</button>`,
		});
		m.$.on("click", "[data-del]", async () => {
			if (!(await this.confirm(__("Delete floor {0}?", [f.floor_name])))) return;
			this.boot.floors = await this.call("delete_floor", { token: this.tok(), floor: f.name });
			m.close(true);
			this.floor = this.boot.floors.length ? this.boot.floors[0].name : "";
			this.editing = false;
			this.go_tables();
		});
		m.$.on("click", "[data-ok]", async () => {
			const name = m.$.find(".f-n").val().trim();
			if (!name) return this.toast(__("Enter a floor name"));
			if (this.editing) await this.save_layout();
			this.boot.floors = await this.call("save_floor", { token: this.tok(), floor: f ? f.name : null, floor_name: name, floor_name_ar: m.$.find(".f-ar").val(), section: m.$.find(".f-s").val() });
			m.close(true);
			if (!f) this.floor = (this.boot.floors.find((x) => x.floor_name === name) || {}).name || this.floor;
			await this.reload_editor();
		});
	},
	async reload_editor() {
		this.editing = false;
		this.tables = await this.call("get_tables", {}, false);
		this.render_floor();
		this.a_edit_layout();
	},

	// ================================================================== users (Manager: staff only, Admin: everyone)
	async go_users($target) {
		const acts = `<button class="rp-btn primary" data-u="new">${icon("plus")} ${__("Add user")}</button>`;
		const $c = $target || this.shell("users", __("Users"), __("Admin, Manager and Staff logins for this POS"), acts);
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1">${$target ? `<div class="rp-toolbar"><span class="grow"></span>${acts}</div>` : ""}<div class="rp-users"></div></div>`);
		this.$root.find("[data-u=new]").on("click", () => this.user_form({ enabled: 1, role_type: "Waiter" }));
		const rows = await this.call("list_staff", { token: this.tok() }, false);
		this._users = rows;
		const groups = [
			["Admin", __("Admins"), __("Owner and back office: all users, menu, purchasing, approvals, settings")],
			["Manager", __("Managers"), __("Run the floor: staff users, floor plan, reports, material requests")],
			["Staff", __("Staff"), __("Cashier, waiter and kitchen logins")],
		];
		$c.find(".rp-users").html(groups
			.map(([type, title, desc]) => {
				const list = rows.filter((r) => r.user_type === type);
				return `<div class="rp-floor-h">${title} <span class="rp-muted" style="text-transform:none;letter-spacing:0;font-weight:400">· ${desc}</span></div>
				${list.length ? `<div class="rp-ulist">${list.map((r) => {
					const ini = (r.staff_name || "?").split(" ").map((x) => x[0] || "").join("").slice(0, 2).toUpperCase();
					return `<button class="rp-ucard ${r.enabled ? "" : "off"}" data-s="${esc(r.name)}" ${r.can_edit ? "" : "disabled"}>
						<span class="av ${type}">${esc(ini)}</span><span class="grow"><b>${esc(r.staff_name)}</b><small>${esc(r.user || __("no login"))}</small>
						<small>${r.last_login ? __("Last login {0}", [frappe.datetime.prettyDate(r.last_login)]) : __("Never logged in")}</small></span>
						<span>${type === "Staff" ? `<span class="rp-badge">${__(r.role_type)}</span>` : ""}${r.enabled ? "" : ` <span class="rp-badge bad">${__("Disabled")}</span>`}</span></button>`;
				}).join("")}</div>` : `<p class="rp-muted">${__("None yet")}</p>`}`;
			})
			.join(""));
		$c.on("click", "[data-s]", (e) => this.user_form(rows.find((r) => r.name === e.currentTarget.dataset.s)));
	},
	user_form(s) {
		const admin = this.is_admin();
		let type = s.role_type === "Admin" ? "Admin" : s.role_type === "Manager" ? "Manager" : "Staff";
		let duty = ["Cashier", "Waiter", "Kitchen"].includes(s.role_type) ? s.role_type : "Waiter";
		const duties = [["Waiter", __("Waiter"), __("Tables, orders, send to kitchen, pre-bill")], ["Cashier", __("Cashier"), __("Waiter work plus payments, bills and shift")], ["Kitchen", __("Kitchen"), __("Kitchen display and sold-out items")]];
		const types = [["Admin", __("Admin"), __("Everything, incl. purchasing approvals and settings")], ["Manager", __("Manager"), __("Floor, staff users, reports, material requests")], ["Staff", __("Staff"), __("Cashier, waiter or kitchen")]];
		const outlets = this.boot.outlets || [];
		const m = this.modal({
			title: s.name ? __("Edit {0}", [s.staff_name]) : __("New user"),
			wide: true,
			body: `<div class="rp-label">${__("User type")}</div>
				<div class="rp-types">${types.map(([v, l, d]) => `<button class="rp-type" data-t="${v}" ${!admin && v !== "Staff" ? "disabled" : ""}><b>${l}</b><small>${d}</small></button>`).join("")}</div>
				<div class="f-duty"><div class="rp-label">${__("Staff duty")}</div><div class="rp-types">${duties.map(([v, l, d]) => `<button class="rp-type" data-d="${v}"><b>${l}</b><small>${d}</small></button>`).join("")}</div>
				${(this.boot.floors || []).length ? `<div class="rp-label">${__("Floors this person works on")} <small>${__("none ticked = all floors")}</small></div>
				<div class="rp-opts">${this.boot.floors.map((f) => `<label class="rp-opt" style="flex-direction:row;gap:6px"><input type="checkbox" class="f-floor" value="${esc(f.name)}" ${(s.floors || "").split("\n").includes(f.name) ? "checked" : ""}> ${esc(f.floor_name)}</label>`).join("")}</div>` : ""}</div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Full name")}</label><input class="f-name" value="${esc(s.staff_name || "")}"></div>
				<div class="rp-field"><label>${__("Login email")}</label><input class="f-email" type="email" autocomplete="off" value="${esc(s.user || "")}" ${s.user ? "disabled" : ""} placeholder="name@restaurant.com"></div></div>
				<div class="rp-grid2"><div class="rp-field"><label>${s.user ? __("New password (leave blank to keep)") : __("Password (min 6 characters)")}</label><input class="f-pass" type="password" autocomplete="new-password"></div>
				${admin && outlets.length > 1 ? `<div class="rp-field"><label>${__("Outlet")}</label><select class="f-outlet">${outlets.map((o) => `<option value="${esc(o.name)}" ${(s.outlet || this.boot.outlet.name) === o.name ? "selected" : ""}>${esc(o.outlet_name)}</option>`).join("")}</select></div>` : "<div></div>"}</div>
				${s.name ? `<label class="rp-check"><input type="checkbox" class="f-en" ${s.enabled ? "checked" : ""}> ${__("Active (can log in)")}</label>` : ""}
				${admin ? `<div class="rp-label" style="margin-top:14px">${__("Payroll & Saudization (Admins only)")}</div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Job title")}</label><input class="f-job" value="${esc(s.job_title || "")}" placeholder="${__("e.g. Head chef")}"></div>
				<div class="rp-field"><label>${__("Monthly gross wage")}</label><input class="f-wage" type="number" min="0" step="any" value="${esc(s.monthly_wage || "")}"></div></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("GOSI registered wage (empty = gross)")}</label><input class="f-gosi" type="number" min="0" step="any" value="${esc(s.gosi_wage || "")}"></div>
				<div><label class="rp-check"><input type="checkbox" class="f-saudi" ${s.is_saudi ? "checked" : ""}> ${__("Saudi national")}</label>
				<label class="rp-check"><input type="checkbox" class="f-qiwa" ${s.qiwa_documented ? "checked" : ""}> ${__("Contract documented in Qiwa")}</label></div></div>` : ""}`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Save user")}</button>`,
		});
		const mark = () => {
			m.$.find("[data-t]").each((i, el) => { el.classList.toggle("on", el.dataset.t === type); });
			m.$.find("[data-d]").each((i, el) => { el.classList.toggle("on", el.dataset.d === duty); });
			m.$.find(".f-duty").toggle(type === "Staff");
		};
		mark();
		m.$.on("click", "[data-t]", (e) => ((type = e.currentTarget.dataset.t), mark()));
		m.$.on("click", "[data-d]", (e) => ((duty = e.currentTarget.dataset.d), mark()));
		m.$.on("click", "[data-ok]", async () => {
			const password = m.$.find(".f-pass").val();
			if (!s.user && password.length < 6) return this.toast(__("Password must be at least 6 characters"));
			if (password && password.length < 6) return this.toast(__("Password must be at least 6 characters"));
			await this.call("save_staff", {
				token: this.tok(),
				name: s.name || null,
				staff_name: m.$.find(".f-name").val(),
				email: m.$.find(".f-email").val(),
				password,
				role_type: type === "Staff" ? duty : type,
				enabled: s.name ? (m.$.find(".f-en").is(":checked") ? 1 : 0) : 1,
				outlet: m.$.find(".f-outlet").val() || null,
				floors: m.$.find(".f-floor:checked").map((i, el) => el.value).get(),
				...(admin ? {
					job_title: m.$.find(".f-job").val(), monthly_wage: m.$.find(".f-wage").val(), gosi_wage: m.$.find(".f-gosi").val(),
					is_saudi: m.$.find(".f-saudi").is(":checked") ? 1 : 0, qiwa_documented: m.$.find(".f-qiwa").is(":checked") ? 1 : 0,
				} : {}),
			});
			m.close(true);
			this.toast(__("Saved. They can log in at {0}", [window.location.origin + "/login"]));
			this.back_to("users", () => this.go_users());
		});
	},

	// ================================================================== menu (Admin edits, Manager toggles availability)
	async go_menu() {
		const admin = this.is_admin();
		const acts = admin ? `${this.import_button("dishes")}<button class="rp-btn" data-mn="cats">${icon("layers")} ${__("Categories")}</button><button class="rp-btn primary" data-mn="new">${icon("plus")} ${__("Add dish")}</button>` : "";
		const $c = this.shell("menu", __("Menu"), __("{0} dishes", [this.boot.items.length]), acts);
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1">
			<div class="rp-toolbar"><div class="rp-searchbox" style="width:280px">${icon("search")}<input class="rp-input rp-mq" placeholder="${__("Search dishes")}"></div>
			<div class="rp-pills rp-mcats" style="flex:1"></div></div>
			<div class="rp-card"><div class="rp-mlist"></div></div></div>`);
		const data = await this.call("backoffice.get_menu_admin", {}, false);
		this._menu = data;
		let cat = "";
		let q = "";
		const catname = (n) => (data.categories.find((c) => c.name === n) || {}).category_name || n || "";
		const draw = () => {
			$c.find(".rp-mcats").html([{ name: "", category_name: __("All") }, ...data.categories]
				.map((c) => `<button class="rp-pill ${cat === c.name ? "on" : ""}" data-mc="${esc(c.name)}">${esc(c.category_name)}</button>`).join(""));
			const list = data.items.filter((i) => (!cat || i.category === cat) && (!q || `${i.item_name} ${i.item_name_ar || ""} ${i.item}`.toLowerCase().includes(q.toLowerCase())));
			const costs = data.vat_included != null; // Admins get each dish's recipe and the VAT in menu prices
			$c.find(".rp-mlist").html(list.length
				? `<table class="rp-tbl"><thead><tr><th></th><th>${__("Dish")}</th><th>${__("Category")}</th><th>${__("Station")}</th><th class="r">${__("kcal")}</th><th class="r">${__("Price")}</th>${costs ? `<th class="r">${__("Recipe cost")}</th>` : ""}<th>${__("Status")}</th></tr></thead><tbody>
					${list.map((i) => `<tr class="${admin ? "click" : ""}" data-mi="${esc(i.name)}">
						<td>${i.image ? `<img class="thumb" src="${esc(i.image)}" loading="lazy" alt="">` : `<span class="thumb"></span>`}</td>
						<td><b>${esc(i.item_name)}</b>${i.is_signature ? ` <span class="rp-badge warn">${__("Signature")}</span>` : ""}${i.item_name_ar ? `<div class="ar rp-muted rp-al">${esc(i.item_name_ar)}</div>` : ""}</td>
						<td>${esc(catname(i.category))}</td><td class="rp-muted">${esc(i.station || "")}</td><td class="r">${i.calories || ""}</td>
						<td class="r"><b>${this.fmt(i.rate)}</b></td>${costs ? `<td class="r">${this.recipe_cost_cell(i, data.vat_included)}</td>` : ""}
						<td>${i.disabled ? `<span class="rp-badge">${__("Hidden")}</span>` : `<button class="rp-btn sm" data-av="${esc(i.name)}">${i.available ? `<span class="rp-badge ok">${__("Available")}</span>` : `<span class="rp-badge bad">${__("Sold out")}</span>`}</button>`}</td></tr>`).join("")}</tbody></table>`
				: `<div class="rp-empty">${icon("book")}${__("No dishes found")}${!data.items.length && admin ? `<p>${__("Create the 26 Sufra dishes with photos, Arabic names and calories.")}</p><button class="rp-btn primary" data-mn="sufra">${icon("download")} ${__("Create Sufra dishes")}</button>` : ""}</div>`);
		};
		draw();
		$c.on("input", ".rp-mq", (e) => ((q = e.target.value), draw()));
		$c.on("click", "[data-mc]", (e) => ((cat = e.currentTarget.dataset.mc), draw()));
		$c.on("click", "[data-av]", async (e) => {
			e.stopPropagation();
			const it = data.items.find((i) => i.name === e.currentTarget.dataset.av);
			await this.call("toggle_item_availability", { token: this.tok(), menu_item: it.name, available: it.available ? 0 : 1 }, false);
			it.available = it.available ? 0 : 1;
			draw();
		});
		if (admin) {
			$c.on("click", "tr[data-mi]", (e) => this.dish_form(data.items.find((i) => i.name === e.currentTarget.dataset.mi)));
			this.$root.find("[data-mn=new]").on("click", () => this.dish_form({ available: 1, category: cat || (data.categories[0] || {}).name }));
			this.$root.find("[data-mn=cats]").on("click", () => this.categories_form());
			$c.on("click", "[data-mn=sufra]", async () => {
				const res = await this.call("backoffice.create_sufra_dishes", {});
				await this.load_boot(true);
				frappe.msgprint({ title: __("Sufra dishes"), message: esc(res || ""), indicator: /failed/.test(res || "") ? "orange" : "green" });
				this.go_menu();
			});
		}
	},
	dish_form(d) {
		const data = this._menu;
		let image = d.image || "";
		// recipe = raw materials for one plate (Admins; saved as the dish's ERPNext BOM)
		const with_recipe = data.vat_included != null;
		const recipe = (d.recipe || []).map((r) => ({ ...r }));
		const m = this.modal({
			title: d.name ? __("Edit dish") : __("Add dish"),
			wide: true,
			body: `<div class="rp-photo" style="margin-bottom:14px"><span class="f-ph">${image ? `<img src="${esc(image)}" alt="">` : `<span class="none">${icon("image")}</span>`}</span>
					<div><label class="rp-btn">${icon("upload")} ${__("Upload photo")}<input type="file" accept="image/*" class="f-file" style="display:none"></label>
					${image ? `<button class="rp-btn ghost f-rmph">${__("Remove")}</button>` : ""}
					<p class="rp-muted" style="font-size:12px;margin:8px 0 0">${__("Landscape photo, at least 640 x 480. Shown on the POS and bills.")}</p></div></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Name (English)")}</label><input class="f-name" value="${esc(d.item_name || "")}"></div>
				<div class="rp-field"><label>${__("Name (Arabic)")}</label><input class="f-ar ar" value="${esc(d.item_name_ar || "")}"></div></div>
				<div class="rp-grid3"><div class="rp-field"><label>${__("Category")}</label><select class="f-cat">${data.categories.map((c) => `<option value="${esc(c.name)}" ${d.category === c.name ? "selected" : ""}>${esc(c.category_name)}</option>`).join("")}</select></div>
				<div class="rp-field"><label>${__("Price (incl. VAT)")}</label><input class="f-rate" type="number" min="0" step="0.01" value="${esc(d.rate || "")}"></div>
				<div class="rp-field"><label>${__("Calories (kcal)")}</label><input class="f-kcal" type="number" min="0" value="${esc(d.calories || "")}"></div></div>
				<div class="rp-grid3"><div class="rp-field"><label>${__("Kitchen station")}</label><select class="f-st"><option value="">${__("From category")}</option>${data.stations.map((s) => `<option ${d.station === s ? "selected" : ""}>${esc(s)}</option>`).join("")}</select></div>
				<div class="rp-field"><label>${__("Course")}</label><select class="f-course">${data.courses.map((c) => `<option value="${esc(c)}" ${(d.course || "") === c ? "selected" : ""}>${esc(c || "-")}</option>`).join("")}</select></div>
				<div class="rp-field"><label>${__("Prep time (min)")}</label><input class="f-prep" type="number" min="0" value="${esc(d.prep_time || "")}"></div></div>
				<div class="rp-field"><label>${__("Description")}</label><textarea class="f-desc" rows="2">${esc(d.description || "")}</textarea></div>
				<label class="rp-check"><input type="checkbox" class="f-sig" ${d.is_signature ? "checked" : ""}> ${__("Signature dish (shown first, with a badge)")}</label>
				<label class="rp-check"><input type="checkbox" class="f-av" ${d.available ? "checked" : ""}> ${__("Available now")}</label>
				${d.name ? `<label class="rp-check"><input type="checkbox" class="f-dis" ${d.disabled ? "checked" : ""}> ${__("Hide from the POS menu")}</label>` : ""}
				${(this.boot.outlets || []).length > 1 ? `<label class="rp-check"><input type="checkbox" class="f-all" ${d.name && !d.outlet ? "checked" : ""}> ${__("Sell in all branches (otherwise only this branch)")}</label>` : ""}
				${(data.modifier_groups || []).length ? `<div class="rp-label">${__("Options the guest can choose")}</div>
				<div class="rp-opts">${data.modifier_groups.map((g) => `<label class="rp-opt" style="flex-direction:row;gap:6px"><input type="checkbox" class="f-mod" value="${esc(g)}" ${(d.modifier_groups || []).includes(g) ? "checked" : ""}> ${esc(g)}</label>`).join("")}</div>` : ""}
				${data.menu_rules ? this.dish_rules_html(d, data) : ""}
				${with_recipe ? `<div class="f-recipe-wrap" ${d.is_combo ? 'style="display:none"' : ""}>${this.recipe_section_html(recipe)}</div>` : ""}`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Save dish")}</button>`,
		});
		if (with_recipe) this.bind_recipe(m, recipe, data.vat_included);
		if (data.menu_rules) this.bind_dish_rules(m, d, data);
		const show = () => m.$.find(".f-ph").html(image ? `<img src="${esc(image)}" alt="">` : `<span class="none">${icon("image")}</span>`);
		m.$.on("change", ".f-file", async (e) => {
			try {
				image = await this.upload_image(e.target.files[0]);
				show();
			} catch (err) {
				this.toast(err.message);
			}
		});
		m.$.on("click", ".f-rmph", () => ((image = ""), show()));
		m.$.on("click", "[data-ok]", async () => {
			await this.call("backoffice.save_menu_item", {
				data: {
					name: d.name || null,
					item_name: m.$.find(".f-name").val(),
					item_name_ar: m.$.find(".f-ar").val(),
					category: m.$.find(".f-cat").val(),
					rate: m.$.find(".f-rate").val(),
					calories: m.$.find(".f-kcal").val(),
					station: m.$.find(".f-st").val(),
					course: m.$.find(".f-course").val(),
					prep_time: m.$.find(".f-prep").val(),
					description: m.$.find(".f-desc").val(),
					is_signature: m.$.find(".f-sig").is(":checked") ? 1 : 0,
					available: m.$.find(".f-av").is(":checked") ? 1 : 0,
					disabled: m.$.find(".f-dis").is(":checked") ? 1 : 0,
					image,
					food_type: d.food_type || "None",
					modifier_groups: m.$.find(".f-mod:checked").map((i, el) => el.value).get(),
					...(m.$.find(".f-all").length ? { all_outlets: m.$.find(".f-all").is(":checked") ? 1 : 0 } : {}),
					...(data.menu_rules ? this.dish_rules_values(m) : {}),
					...(with_recipe && !m.$.find(".f-combo").is(":checked") ? { recipe: recipe.filter((r) => Number(r.qty) > 0).map((r) => ({ item: r.item, qty: r.qty })) } : {}),
				},
			});
			m.close(true);
			this.toast(__("Dish saved"));
			await this.load_boot(true);
			this.go_menu();
		});
	},
	// ---- recipe: raw materials for one plate of a dish, with cost and margin (recipes.py)
	recipe_cost(rows) {
		return rows.reduce((s, r) => s + this.recipe_row_cost(r), 0);
	},
	// cost of one recipe row: the net amount on the plate grossed up by the material's usable yield (menu_core.gross_qty)
	recipe_row_cost(r) {
		const y = Number(r.yield_percent) > 0 && Number(r.yield_percent) < 100 ? Number(r.yield_percent) : 100;
		return ((Number(r.qty) || 0) * 100 / y) * (Number(r.cost) || 0);
	},
	// menu list cell: cost per plate and food cost % of the price without VAT, or "No recipe"
	recipe_cost_cell(i, vat) {
		if (!(i.recipe || []).length) return `<span class="rp-muted">${__("No recipe")}</span>`;
		const cost = this.recipe_cost(i.recipe);
		const net = (Number(i.rate) || 0) / (1 + (Number(vat) || 0) / 100);
		return `${this.fmt(cost)}${net ? ` <small class="rp-muted">${this.num((cost / net) * 100, 0)}%</small>` : ""}`;
	},
	recipe_section_html(rows, opts = {}) {
		return `<div class="rp-label" style="margin-top:14px">${opts.title || __("Recipe: raw materials for one plate")}</div>
			<p class="rp-muted" style="font-size:12px;margin:0 0 8px">${opts.help || __("Enter each quantity in the material's own unit, e.g. 0.25 for 250 g when the unit is Kg. Used for food cost, margins and the Recipe cost & profit report.")}
				${__("Enter what reaches the plate: a material with a usable yield below 100% is taken from stock in a larger amount.")}</p>
			<div class="rp-searchbox" style="margin-bottom:8px">${icon("search")}<input class="rc-q" placeholder="${__("Search raw materials to add")}"></div>
			<div class="rc-res" style="max-height:170px;overflow:auto;margin-bottom:8px"></div>
			<table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th class="r">${__("Qty per plate")}</th><th>${__("Unit")}</th><th class="r">${__("Cost per unit")}</th><th class="r">${__("Cost")}</th><th></th></tr></thead>
			<tbody class="rc-rows">${this.recipe_rows_html(rows)}</tbody></table>
			<div class="rp-sum rc-sum" style="margin-top:10px"></div>`;
	},
	recipe_rows_html(rows) {
		if (!rows.length) return `<tr><td colspan="6" class="rp-muted" style="text-align:center;padding:18px">${__("No recipe yet. Search above to add the raw materials that go into one plate.")}</td></tr>`;
		return rows.map((r, i) => `<tr><td><b>${esc(r.item_name)}</b></td>
			<td class="r"><input type="number" min="0" step="any" data-rq="${i}" value="${esc(r.qty)}"></td>
			<td class="rp-muted">${esc(r.uom || "")}${Number(r.yield_percent) > 0 && Number(r.yield_percent) < 100 ? `<br><small>${__("{0}% usable", [this.num(r.yield_percent, 0)])}</small>` : ""}</td><td class="r">${this.fmt(r.cost)}</td>
			<td class="r rc-cost">${this.fmt(this.recipe_row_cost(r))}</td>
			<td class="r"><button class="rp-btn sm ghost" data-rdel="${i}" title="${__("Remove")}">${icon("x")}</button></td></tr>`).join("");
	},
	bind_recipe(m, rows, vat, opts = {}) {
		const sum = () => {
			const cost = this.recipe_cost(rows);
			const net = opts.no_price ? 0 : (Number(m.$.find(".f-rate").val()) || 0) / (1 + (Number(vat) || 0) / 100);
			const profit = net - cost;
			m.$.find(".rc-sum").html(rows.length ? `<div><span>${opts.cost_label || __("Ingredient cost per plate")}</span><span>${this.fmt(cost)}</span></div>
				${net ? `<div><span>${__("Selling price without VAT")}</span><span>${this.fmt(net)}</span></div>
				<div class="gt"><span>${__("Profit per plate")}</span><span class="${profit < 0 ? "neg" : ""}">${this.fmt(profit)} (${this.num((profit / net) * 100, 1)}%)</span></div>` : ""}` : "");
		};
		const redraw = () => {
			m.$.find(".rc-rows").html(this.recipe_rows_html(rows));
			sum();
		};
		sum();
		if (!opts.no_price) m.$.on("input", ".f-rate", sum);
		this.live_search(m.$, ".rc-q", ".rc-res", async (q) => {
			const list = await this.call("purchasing.list_materials", { txt: q }, false);
			m._rc_list = list.concat(m._rc_list || []);
			return list.slice(0, 50).map((x) => `<button class="rp-list-row" data-radd="${esc(x.item)}"><span class="grow"><b>${esc(x.item_name)}</b> ${x.item_name_ar ? `<span class="ar rp-muted">${esc(x.item_name_ar)}</span>` : ""}<br>
				<small>${esc(x.category || "")} · ${esc(x.uom || "")}</small></span><span class="rp-muted">${this.fmt(x.cost || x.last_rate)} / ${esc(x.uom || "")}</span></button>`).join("")
				+ this.more_hint(50, list.length) || `<small class="rp-muted">${q ? __("No match") : __("No raw materials yet")}</small>`;
		});
		m.$.on("click", "[data-radd]", (e) => {
			const x = (m._rc_list || []).find((r) => r.item === e.currentTarget.dataset.radd);
			if (!x) return;
			if (!rows.some((r) => r.item === x.item)) rows.push({ item: x.item, item_name: x.item_name, uom: x.uom, qty: "", cost: x.cost || x.last_rate || 0, yield_percent: x.yield_percent });
			m.$.find(".rc-q").val("");
			m.$.find(".rc-res").html("");
			redraw();
			m.$.find(`[data-rq="${rows.findIndex((r) => r.item === x.item)}"]`).trigger("focus");
		});
		m.$.on("input", "[data-rq]", (e) => {
			const r = rows[e.target.dataset.rq];
			r.qty = e.target.value;
			$(e.target).closest("tr").find(".rc-cost").text(this.fmt(this.recipe_row_cost(r)));
			sum();
		});
		m.$.on("click", "[data-rdel]", (e) => {
			rows.splice(Number(e.currentTarget.dataset.rdel), 1);
			redraw();
		});
	},
	// ---- combo / meal deal, schedule and channel prices of a dish (menu_rules.py)
	sched_html(d, cls = "f") {
		const days = String(d.available_days || "").split(",").filter(Boolean);
		const DAYS = (window.RPMenu && RPMenu.DAYS) || ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
		return `<div class="rp-opts" style="margin-bottom:6px">${DAYS.map((x) => `<label class="rp-opt" style="flex-direction:row;gap:6px"><input type="checkbox" class="${cls}-day" value="${x}" ${days.includes(x) ? "checked" : ""}> ${__(x)}</label>`).join("")}</div>
			<div class="rp-grid2"><div class="rp-field"><label>${__("Served from")}</label><input type="time" class="${cls}-from" value="${esc(d.available_from || "")}"></div>
			<div class="rp-field"><label>${__("Served until")}</label><input type="time" class="${cls}-to" value="${esc(d.available_to || "")}"></div></div>
			<p class="rp-muted" style="font-size:12px;margin:0">${__("No day ticked = every day. Until earlier than from (22:00 to 02:00) runs past midnight.")}</p>`;
	},
	sched_values($m, cls = "f") {
		return {
			available_days: $m.find(`.${cls}-day:checked`).map((i, el) => el.value).get().join(","),
			available_from: $m.find(`.${cls}-from`).val() || "",
			available_to: $m.find(`.${cls}-to`).val() || "",
		};
	},
	combo_row_html(data, d, row = {}) {
		const dishes = data.items.filter((i) => !i.is_combo && i.name !== d.name && !i.disabled);
		return `<tr><td><select class="cb-mi">${dishes.map((i) => `<option value="${esc(i.name)}" ${row.menu_item === i.name ? "selected" : ""}>${esc(i.item_name)}</option>`).join("")}</select></td>
			<td class="r"><input type="number" class="cb-q" min="1" step="1" value="${esc(row.qty || 1)}" style="width:70px"></td>
			<td class="r"><button class="rp-btn sm ghost" data-cbdel title="${__("Remove")}">${icon("x")}</button></td></tr>`;
	},
	dish_rules_html(d, data) {
		const ch = (c) => (d.channel_prices || []).find((r) => r.channel === c) || {};
		const ch_label = { "Dine-in": __("Dine-in"), Takeaway: __("Takeaway"), Delivery: __("Delivery (POS)"), QR: __("Table QR"), Online: __("Delivery platforms") };
		return `<div class="rp-label" style="margin-top:14px">${__("Combo / meal deal")}</div>
			<label class="rp-check"><input type="checkbox" class="f-combo" ${d.is_combo ? "checked" : ""}> ${__("This is a combo: sold at its own price, the kitchen gets the dishes in it, and their recipes are used for stock and cost")}</label>
			<div class="f-combo-box" ${d.is_combo ? "" : 'style="display:none"'}><table class="rp-tbl"><thead><tr><th>${__("Dish")}</th><th class="r">${__("Qty")}</th><th></th></tr></thead>
				<tbody class="f-combo-rows">${(d.combo_items || []).map((r) => this.combo_row_html(data, d, r)).join("")}</tbody></table>
				<button class="rp-btn sm" data-cbadd style="margin-top:6px">${icon("plus")} ${__("Add dish")}</button>
				<p class="rp-muted" style="font-size:12px">${__("For a choice (any soft drink), add a modifier group to the combo instead.")}</p></div>
			<div class="rp-label" style="margin-top:14px">${__("When it is served")}</div>${this.sched_html(d)}
			<div class="rp-label" style="margin-top:14px">${__("Price and availability per channel")}</div>
			<table class="rp-tbl"><thead><tr><th>${__("Channel")}</th><th class="r">${__("Fixed price")}</th><th class="r">${__("Markup %")}</th><th>${__("Not sold")}</th></tr></thead><tbody>
			${(data.channels || []).map((c) => `<tr data-ch="${esc(c)}"><td>${esc(ch_label[c] || c)}</td>
				<td class="r"><input type="number" class="ch-rate" min="0" step="0.01" value="${esc(ch(c).rate || "")}" placeholder="${__("normal")}" style="width:90px"></td>
				<td class="r"><input type="number" class="ch-mk" step="any" value="${esc(ch(c).markup_percent || "")}" placeholder="0" style="width:70px"></td>
				<td><input type="checkbox" class="ch-off" ${ch(c).unavailable ? "checked" : ""}></td></tr>`).join("")}</tbody></table>
			<p class="rp-muted" style="font-size:12px">${__("A fixed price replaces the dish's price on that channel; a markup applies to the dish or portion price. Delivery platforms get these in the menu sent to them.")}</p>`;
	},
	bind_dish_rules(m, d, data) {
		m.$.on("change", ".f-combo", (e) => {
			m.$.find(".f-combo-box").toggle(e.target.checked);
			m.$.find(".f-recipe-wrap").toggle(!e.target.checked);
			if (e.target.checked && !m.$.find(".f-combo-rows tr").length) m.$.find(".f-combo-rows").append(this.combo_row_html(data, d));
		});
		m.$.on("click", "[data-cbadd]", () => m.$.find(".f-combo-rows").append(this.combo_row_html(data, d)));
		m.$.on("click", "[data-cbdel]", (e) => $(e.currentTarget).closest("tr").remove());
	},
	dish_rules_values(m) {
		const combo = m.$.find(".f-combo").is(":checked");
		return {
			is_combo: combo ? 1 : 0,
			combo_items: combo ? m.$.find(".f-combo-rows tr").toArray().map((tr) => ({ menu_item: $(tr).find(".cb-mi").val(), qty: $(tr).find(".cb-q").val() })) : [],
			...this.sched_values(m.$),
			channel_prices: m.$.find("tr[data-ch]").toArray().map((tr) => ({
				channel: tr.dataset.ch, rate: $(tr).find(".ch-rate").val(), markup_percent: $(tr).find(".ch-mk").val(), unavailable: $(tr).find(".ch-off").is(":checked") ? 1 : 0,
			})),
		};
	},
	categories_form() {
		const data = this._menu;
		const m = this.modal({
			title: __("Menu categories"),
			wide: true,
			body: `<table class="rp-tbl"><thead><tr><th>${__("Order")}</th><th>${__("Name")}</th><th>${__("Arabic")}</th>${data.menu_rules ? `<th>${__("Inside")}</th>` : ""}<th>${__("Station")}</th><th>${__("Colour")}</th>${data.menu_rules ? `<th>${__("Served")}</th>` : ""}<th></th></tr></thead><tbody>
				${data.categories.map((c) => `<tr data-c="${esc(c.name)}"><td><input class="c-ord" type="number" value="${esc(c.sort_order || 0)}" style="width:64px"></td><td><b>${esc(c.category_name)}</b></td>
					<td><input class="c-ar ar" value="${esc(c.category_name_ar || "")}" style="width:150px;text-align:right"></td>
					${data.menu_rules ? `<td>${this.cat_parent_select(data, c)}</td>` : ""}
					<td><select class="c-st">${["", ...data.stations].map((s) => `<option value="${esc(s)}" ${c.default_station === s ? "selected" : ""}>${esc(s || "-")}</option>`).join("")}</select></td>
					<td><input class="c-col" type="color" value="${esc(c.color || "#0e5a4a")}" style="width:48px;padding:2px"></td>
					${data.menu_rules ? `<td>${this.cat_sched_cell(c)}</td>` : ""}
					<td><button class="rp-btn sm" data-save="${esc(c.name)}">${__("Save")}</button></td></tr>`).join("")}</tbody></table>
				<div class="rp-toolbar" style="margin-top:14px"><input class="rp-input c-new" placeholder="${__("New category name")}" style="max-width:260px">
				<input class="rp-input c-new-ar ar" placeholder="${__("Arabic name")}" style="max-width:200px"><button class="rp-btn primary" data-add>${icon("plus")} ${__("Add")}</button></div>`,
		});
		m.$.on("click", "[data-save]", async (e) => {
			const $r = $(e.currentTarget).closest("tr");
			const c = data.categories.find((x) => x.name === e.currentTarget.dataset.save);
			await this.call("backoffice.save_category", { data: { name: c.name, category_name: c.category_name, category_name_ar: $r.find(".c-ar").val(), sort_order: $r.find(".c-ord").val(), default_station: $r.find(".c-st").val(), color: $r.find(".c-col").val(), ...this.cat_rule_values($r, data) } });
			this.toast(__("Saved"));
		});
		m.$.on("click", "[data-add]", async () => {
			const name = m.$.find(".c-new").val().trim();
			if (!name) return;
			await this.call("backoffice.save_category", { data: { category_name: name, category_name_ar: m.$.find(".c-new-ar").val(), sort_order: data.categories.length + 1 } });
			m.close(true);
			this.go_menu();
		});
	},

	// category: which category it sits inside, and when it is served (breakfast, late night)
	cat_parent_select(data, c, disabled = false) {
		const own = window.RPMenu ? RPMenu.descendants(Object.fromEntries(data.categories.map((x) => [x.name, x.parent_category || null])), c.name) : new Set([c.name]);
		return `<select class="c-par" ${disabled ? "disabled" : ""}><option value="">${__("Top level")}</option>${data.categories.filter((x) => !own.has(x.name))
			.map((x) => `<option value="${esc(x.name)}" ${c.parent_category === x.name ? "selected" : ""}>${esc(x.category_name)}</option>`).join("")}</select>`;
	},
	cat_sched_cell(c, disabled = false) {
		const dis = disabled ? "disabled" : "";
		return `<input class="c-days" value="${esc(c.available_days || "")}" placeholder="${__("Every day")}" title="${__("Mon,Tue,Wed,Thu,Fri,Sat,Sun")}" style="width:110px" ${dis}>
			<input type="time" class="c-from" value="${esc(c.available_from || "")}" style="width:96px" ${dis}><input type="time" class="c-to" value="${esc(c.available_to || "")}" style="width:96px" ${dis}>`;
	},
	cat_rule_values($r, data) {
		if (!data.menu_rules) return {};
		return { parent_category: $r.find(".c-par").val() || "", available_days: $r.find(".c-days").val() || "", available_from: $r.find(".c-from").val() || "", available_to: $r.find(".c-to").val() || "" };
	},

	// ================================================================== material requests (Manager raises, Admin approves)
	on_purchasing_event(d, mine) {
		if (d.request) {
			if (d.status === "Pending" && !mine) {
				this.boot.pending_requests = (this.boot.pending_requests || 0) + 1;
				if (this.is_admin()) {
					frappe.utils.play_sound && frappe.utils.play_sound("alert");
					this.toast(__("New material request {0} from {1}", [d.request, d.who || ""]));
				}
			} else if (["Approved", "Rejected", "Cancelled"].includes(d.status)) {
				this.boot.pending_requests = Math.max(0, (this.boot.pending_requests || 0) - 1);
				if (!mine && !this.is_admin()) this.toast(__("Request {0} was {1}", [d.request, __(d.status).toLowerCase()]));
			}
			this.render_side();
		}
		if (this.screen === "requests" && this.load_requests) this.load_requests();
		if (this.screen === "purchasing" && this.load_purchasing) this.load_purchasing();
	},
	async go_requests() {
		this._mr_status = this._mr_status || (this.is_admin() ? "Pending" : "");
		const $c = this.shell("requests", __("Material requests"), this.is_admin() ? __("Approve what the managers need") : __("Ask the Admin for kitchen materials"));
		// the create buttons sit at the end of the status row, under the top bar (like every Buying & stock screen)
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-toolbar"><div class="rp-mrseg"></div><span class="grow"></span>
			<button class="rp-btn" data-mr="low">${icon("alert")} ${__("Low stock")}</button><button class="rp-btn primary" data-mr="new">${icon("plus")} ${__("New request")}</button></div>
			<div class="rp-card"><div class="rp-mrlist"></div></div><div class="rp-mrmore" style="text-align:center;margin-top:12px"></div></div>`);
		this.$root.find("[data-mr=new]").on("click", () => this.request_form([]));
		this.$root.find("[data-mr=low]").on("click", () => this.request_from_low_stock());
		$c.on("click", "[data-mrs]", (e) => ((this._mr_status = e.currentTarget.dataset.mrs), this.load_requests()));
		$c.on("click", "tr[data-mr]", (e) => this.request_detail(e.currentTarget.dataset.mr));
		$c.on("click", "[data-more]", () => this.load_requests(true));
		await this.load_requests();
	},
	async load_requests(more) {
		if (this.screen !== "requests") return;
		const seq = (this._mr_seq = (this._mr_seq || 0) + 1); // only the newest of overlapping loads draws (see load_purchasing)
		const base = more ? this._mr_rows || [] : [];
		const res = await this.call("purchasing.list_material_requests", { status: this._mr_status, start: base.length }, false);
		if (seq !== this._mr_seq || this.screen !== "requests") return;
		const seen = new Set(base.map((r) => r.name));
		this._mr_rows = base.concat(res.rows.filter((r) => !seen.has(r.name)));
		this.boot.pending_requests = res.summary.Pending || 0;
		this.render_side();
		const sts = ["Pending", "Approved", "Ordered", "Received", "Rejected", ""];
		this.$root.find(".rp-mrseg").html(this.seg_html(sts.map((s) => [s, `${s ? __(s) : __("All")}${s && res.summary[s] ? ` (${res.summary[s]})` : ""}`]), this._mr_status, "data-mrs"));
		this.$root.find(".rp-mrlist").html(this._mr_rows.length
			? `<table class="rp-tbl"><thead><tr><th>${__("Request")}</th><th>${__("Raised")}</th><th>${__("By")}</th><th>${__("Priority")}</th><th>${__("Needed by")}</th><th class="r">${__("Items")}</th><th class="r">${__("Est. value")}</th><th>${__("Status")}</th></tr></thead><tbody>
				${this._mr_rows.map((r) => `<tr class="click" data-mr="${esc(r.name)}"><td><b>${esc(r.name)}</b></td><td>${frappe.datetime.prettyDate(r.creation)}</td><td>${esc(r.requested_by_name || "")}</td>
					<td>${r.priority === "Urgent" ? `<span class="rp-badge bad">${__("Urgent")}</span>` : __("Normal")}</td><td>${r.required_by ? esc(this.d(r.required_by)) : "-"}</td>
					<td class="r">${r.item_count}</td><td class="r">${this.fmt(r.total_estimate)}</td><td>${this.badge_for(r.status)}</td></tr>`).join("")}</tbody></table>`
			: `<div class="rp-empty">${icon("clipboard")}${__("No requests here")}</div>`);
		this.$root.find(".rp-mrmore").html(res.more ? `<button class="rp-btn" data-more>${__("Load more")}</button>` : "");
	},
	// Material picker shared by requests and purchases. rows: [{item, item_name, uom, qty, rate, on_hand}]
	material_picker_html(rows, with_rate) {
		return `<div class="rp-searchbox" style="margin-bottom:8px">${icon("search")}<input class="mp-q" placeholder="${__("Search materials to add (name, Arabic, code)")}"></div>
			<div class="mp-res" style="max-height:180px;overflow:auto;margin-bottom:10px"></div>
			<table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th class="r">${__("On hand")}</th><th class="r">${__("Qty")}</th>${with_rate ? `<th class="r">${__("Rate")}</th><th class="r">${__("Amount")}</th>` : ""}<th></th></tr></thead>
			<tbody class="mp-rows">${this.material_rows_html(rows, with_rate)}</tbody></table>`;
	},
	material_rows_html(rows, with_rate) {
		if (!rows.length) return `<tr><td colspan="6" class="rp-muted" style="text-align:center;padding:18px">${__("No items yet. Search above to add materials.")}</td></tr>`;
		return rows.map((r, i) => `<tr><td><b>${esc(r.item_name)}</b> <small class="rp-muted">${esc(r.uom || "")}</small></td><td class="r">${r.on_hand != null ? this.num(r.on_hand, 2) : ""}</td>
			<td class="r"><input type="number" min="0" step="any" data-mq="${i}" value="${esc(r.qty)}"></td>
			${with_rate ? `<td class="r"><input type="number" min="0" step="any" data-mrate="${i}" value="${esc(r.rate)}"></td><td class="r">${this.fmt((Number(r.qty) || 0) * (Number(r.rate) || 0))}</td>` : ""}
			<td class="r"><button class="rp-btn sm ghost" data-mdel="${i}">${icon("x")}</button></td></tr>`).join("");
	},
	bind_material_picker(m, rows, with_rate, on_change) {
		const redraw = () => {
			m.$.find(".mp-rows").html(this.material_rows_html(rows, with_rate));
			on_change && on_change();
		};
		this.live_search(m.$, ".mp-q", ".mp-res", async (q) => {
				const list = await this.call("purchasing.list_materials", { txt: q }, false);
				const admin = this.is_admin();
				m._mp_list = list.concat(m._mp_list || []); // every row seen: a pick finds its row whichever search drew it
				return list.slice(0, 50).map((x) => {
					const info = `<span class="grow"><b>${esc(x.item_name)}</b> ${x.item_name_ar ? `<span class="ar rp-muted">${esc(x.item_name_ar)}</span>` : ""}<br>
						<small>${esc(x.category || "")} · ${x.blocked ? __("Sold as a dish, not kept in stock") : `${__("On hand")} ${this.num(x.on_hand, 2)} ${esc(x.uom || "")}${x.par_level ? ` · ${__("Par")} ${this.num(x.par_level, 2)}` : ""}`}</small></span>`;
					if (!x.blocked) {
						return `<button class="rp-list-row" data-madd="${esc(x.item)}">${info}${x.low ? `<span class="rp-badge bad">${__("Low")}</span>` : ""}<span class="rp-muted">${this.fmt(x.last_rate)}</span></button>`;
					}
					// a menu item that is not kept in stock: an Admin can mark it as bought ready-made (water, laban...)
					return `<div class="rp-list-row" style="cursor:default">${info}
						${admin ? `<button class="rp-btn sm" data-mstock="${esc(x.item)}" title="${esc(__("You buy it from a supplier and sell it as it is: keep it in stock"))}">${icon("package")} ${__("Bought ready-made")}</button>`
							: `<span class="rp-badge warn">${__("Ask the Admin to set it up for buying")}</span>`}</div>`;
				}).join("") + this.more_hint(50, list.length) || `<small class="rp-muted">${q ? __("No match") : __("No raw materials yet")}</small>`;
		});
		m.$.on("click", "[data-mstock]", async (e) => {
			const x = (m._mp_list || []).find((r) => r.item === e.currentTarget.dataset.mstock);
			if (!x || !(await this.confirm(__("{0} is sold as a menu item. Do you buy it ready-made from a supplier (like bottled water or laban)? It becomes a stock item: bought into the store and taken out of stock when it is sold.", [x.item_name])))) return;
			await this.call("purchasing.make_stock_item", { item: x.item });
			x.blocked = null;
			this.toast(__("{0} can now be bought and is kept in stock", [x.item_name]));
			m._mp_list = [x];
			m.$.find(".mp-res").html(`<button class="rp-list-row" data-madd="${esc(x.item)}"></button>`).find("[data-madd]").trigger("click");
		});
		m.$.on("click", "[data-madd]", (e) => {
			const x = (m._mp_list || []).find((r) => r.item === e.currentTarget.dataset.madd);
			if (!x) return;
			const have = rows.find((r) => r.item === x.item);
			if (have) have.qty = (Number(have.qty) || 0) + 1;
			else rows.push({ item: x.item, item_name: x.item_name, uom: x.uom, qty: x.suggest || 1, rate: x.last_rate || 0, on_hand: x.on_hand, default_supplier: x.default_supplier });
			m.$.find(".mp-q").val("");
			m.$.find(".mp-res").html("");
			redraw();
		});
		m.$.on("input", "[data-mq]", (e) => {
			rows[e.target.dataset.mq].qty = e.target.value;
			if (with_rate) {
				const r = rows[e.target.dataset.mq];
				$(e.target).closest("tr").find("td:nth-child(5)").text(this.fmt((Number(r.qty) || 0) * (Number(r.rate) || 0)));
				on_change && on_change();
			}
		});
		m.$.on("input", "[data-mrate]", (e) => {
			const r = rows[e.target.dataset.mrate];
			r.rate = e.target.value;
			$(e.target).closest("tr").find("td:nth-child(5)").text(this.fmt((Number(r.qty) || 0) * (Number(r.rate) || 0)));
			on_change && on_change();
		});
		m.$.on("click", "[data-mdel]", (e) => {
			rows.splice(Number(e.currentTarget.dataset.mdel), 1);
			redraw();
		});
	},
	async request_from_low_stock() {
		const low = await this.call("purchasing.list_materials", { low_only: 1 });
		if (!low.length) return this.toast(__("Nothing is below its par level"));
		this.request_form(low.map((x) => ({ item: x.item, item_name: x.item_name, uom: x.uom, qty: Math.ceil(x.suggest * 100) / 100, rate: x.last_rate, on_hand: x.on_hand })));
	},
	request_form(rows) {
		let priority = "Normal";
		const m = this.modal({
			title: __("New material request"),
			xwide: true,
			body: `<div class="rp-grid3"><div class="rp-field"><label>${__("Priority")}</label>${this.seg_html([["Normal", __("Normal")], ["Urgent", __("Urgent")]], priority, "data-pr")}</div>
				<div class="rp-field"><label>${__("Needed by")}</label>${this.date_in("f-req", frappe.datetime.add_days(this.today(), 1))}</div><div></div></div>
				${this.material_picker_html(rows, false)}
				<div class="rp-field" style="margin-top:12px"><label>${__("Note for the Admin")}</label><textarea class="f-notes" rows="2" placeholder="${__("Why it is needed, preferred supplier...")}"></textarea></div>`,
			footer: `<span class="rp-muted grow">${__("The Admin is notified and approves or rejects the request.")}</span><button class="rp-btn primary big" data-ok>${icon("send")} ${__("Send request")}</button>`,
		});
		this.bind_material_picker(m, rows, false);
		m.$.on("click", "[data-pr]", (e) => {
			priority = e.currentTarget.dataset.pr;
			m.$.find("[data-pr]").each((i, el) => { el.classList.toggle("on", el.dataset.pr === priority); });
		});
		m.$.on("click", "[data-ok]", async () => {
			const items = rows.filter((r) => Number(r.qty) > 0).map((r) => ({ item: r.item, qty: r.qty, rate: r.rate }));
			if (!items.length) return this.toast(__("Add at least one item with a quantity"));
			const doc = await this.call("purchasing.create_material_request", { items, priority, required_by: m.$.find(".f-req").val(), notes: m.$.find(".f-notes").val() });
			m.close(true);
			this.toast(__("Request {0} sent to the Admin", [doc.name]));
			this.erp_warn(doc.erp_note);
			if (this.screen === "requests") this.load_requests();
			else this.go_requests();
		});
	},
	// a POS purchasing document was saved, but its ERPNext copy could not be made: say so, the POS record stands
	erp_warn(note) {
		if (note) frappe.msgprint({ title: __("Saved in the POS"), message: esc(note), indicator: "orange" });
	},
	async request_detail(name) {
		const d = await this.call("purchasing.get_material_request", { name });
		const admin = this.is_admin();
		const pending = d.status === "Pending";
		const editable = pending && (admin || d.can_decide);
		const can_order = d.status === "Approved" && (admin || d.can_order);
		const steps = ["Pending", "Approved", "Ordered", "Received"];
		const idx = steps.indexOf(d.status);
		const m = this.modal({
			title: `${d.name} · ${__(d.status)}`,
			xwide: true,
			body: `<div class="rp-steps">${steps.map((s, i) => `<span class="${d.status === "Rejected" || d.status === "Cancelled" ? (i === 0 ? "bad" : "") : i <= idx ? "done" : ""}">${i === 0 ? __("Requested") : __(s)}</span>`).join("")}</div>
				<div class="rp-grid3" style="margin-bottom:12px"><div><div class="rp-label">${__("Requested by")}</div>${esc(d.requested_by_name || "")}<br><small class="rp-muted">${this.d_dt(d.creation)}</small></div>
				<div><div class="rp-label">${__("Priority / needed by")}</div>${d.priority === "Urgent" ? `<span class="rp-badge bad">${__("Urgent")}</span>` : __("Normal")} · ${d.required_by ? esc(this.d(d.required_by)) : "-"}</div>
				<div><div class="rp-label">${__("Decision")}</div>${d.approved_by_name ? `${esc(d.approved_by_name)}<br><small class="rp-muted">${this.d_dt(d.approved_on)}</small>` : "-"}</div></div>
				${d.notes ? `<p><b>${__("Note")}:</b> ${esc(d.notes)}</p>` : ""}${d.decision_note ? `<p><b>${__("Admin note")}:</b> ${esc(d.decision_note)}</p>` : ""}
				<table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th class="r">${__("On hand")}</th><th class="r">${__("Requested")}</th><th class="r">${__("Approved")}</th><th class="r">${__("Est. rate")}</th><th class="r">${__("Est. amount")}</th></tr></thead><tbody>
				${d.items.map((i) => `<tr><td><b>${esc(i.item_name)}</b> <small class="rp-muted">${esc(i.uom || "")}</small></td><td class="r">${this.num(i.on_hand, 2)}</td><td class="r">${this.num(i.qty, 2)}</td>
					<td class="r">${editable ? `<input type="number" min="0" step="any" data-aq="${esc(i.name)}" value="${esc(i.approved_qty != null ? i.approved_qty : i.qty)}">` : this.num(i.approved_qty, 2)}</td>
					<td class="r">${this.fmt(i.rate)}</td><td class="r">${this.fmt(i.amount)}</td></tr>`).join("")}</tbody></table>
				<p style="text-align:end;margin-top:10px"><b>${__("Estimated total")}: ${this.fmt(d.total_estimate)}</b></p>
				${pending && !editable && d.approve_problem && this.is_manager() ? `<p class="rp-muted">${icon("alert")} ${esc(d.approve_problem)}</p>` : ""}
				${editable ? `<div class="rp-field"><label>${__("Admin note (required to reject)")}</label><input class="f-note"></div>` : ""}
				${d.purchase ? `<p>${__("Purchase order")}: <b>${esc(d.purchase)}</b></p>` : ""}`,
			footer: `${pending && (admin || d.requested_by === this.session.staff) ? `<button class="rp-btn" data-cancel>${__("Cancel request")}</button>` : ""}<span class="grow"></span>
				${editable ? `<button class="rp-btn danger" data-reject>${icon("x")} ${__("Reject")}</button><button class="rp-btn green big" data-approve>${icon("check")} ${__("Approve")}</button>` : ""}
				${can_order && this.rfq_new ? `<button class="rp-btn" data-rfq>${icon("send")} ${__("Ask for quotes")}</button>` : ""}
				${can_order ? `<button class="rp-btn primary big" data-po>${icon("truck")} ${__("Create purchase order")}</button>` : ""}`,
		});
		const decide = async (action) => {
			const items = [];
			m.$.find("[data-aq]").each((i, el) => items.push({ name: el.dataset.aq, approved_qty: el.value }));
			const res = await this.call("purchasing.decide_material_request", { name, action, items, note: m.$.find(".f-note").val() });
			m.close(true);
			this.toast(action === "approve" ? __("Approved") : __("Rejected"));
			this.erp_warn(res.erp_note);
			this.load_requests && this.load_requests();
			if (action === "approve" && (await this.confirm(__("Create the purchase order for {0} now?", [res.name])))) this.purchase_from_request(res);
		};
		m.$.on("click", "[data-approve]", () => decide("approve"));
		m.$.on("click", "[data-reject]", () => decide("reject"));
		m.$.on("click", "[data-cancel]", async () => {
			if (!(await this.confirm(__("Cancel request {0}?", [name])))) return;
			await this.call("purchasing.cancel_material_request", { name });
			m.close(true);
			this.load_requests && this.load_requests();
		});
		m.$.on("click", "[data-po]", () => {
			m.close(true);
			this.purchase_from_request(d);
		});
		m.$.on("click", "[data-rfq]", () => {
			m.close(true);
			this.rfq_new(d.items.filter((i) => Number(i.approved_qty) > 0).map((i) => ({ item: i.item, item_name: i.item_name, uom: i.uom, qty: i.approved_qty })), d.name);
		});
	},
	async purchase_from_request(d) {
		const mats = await this.call("purchasing.list_materials", {}, false);
		const rows = d.items
			.filter((i) => Number(i.approved_qty) > 0)
			.map((i) => {
				const mt = mats.find((x) => x.item === i.item) || {};
				return { item: i.item, item_name: i.item_name, uom: i.uom, qty: i.approved_qty, rate: i.rate || mt.last_rate || 0, on_hand: mt.on_hand, default_supplier: mt.default_supplier };
			});
		this.purchase_form(rows, d.name);
	},

	// ================================================================== purchasing
	async go_purchasing(tab) {
		this._pur_tab = tab || this._pur_tab || "orders";
		this._pur_status = this._pur_status === undefined ? "" : this._pur_status;
		const admin = this.is_admin();
		const $c = this.shell("purchasing", __("Purchasing"), __("Purchase orders, stock and suppliers"));
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-toolbar">${this.seg_html([["orders", __("Purchase orders")], ["stock", __("Materials & stock")], ["suppliers", __("Suppliers")]], this._pur_tab, "data-pt")}
			<span class="grow"></span><span class="rp-putools"></span>
			${admin || this.is_manager() ? `<button class="rp-btn primary" data-pu="new">${icon("plus")} ${__("New purchase order")}</button>` : ""}</div><div class="rp-pubody"></div></div>`);
		this.$root.find("[data-pu=new]").on("click", () => this.purchase_form([]));
		$c.on("click", "[data-pt]", (e) => {
			this._flow = null; // another tab: the step bar no longer describes it
			this.go_purchasing(e.currentTarget.dataset.pt);
		});
		await this.load_purchasing();
	},
	async load_purchasing(more) {
		if (this.screen !== "purchasing") return;
		const tab = this._pur_tab;
		const $b = this.$root.find(".rp-pubody");
		const $t = this.$root.find(".rp-putools");
		const admin = this.is_admin();
		// a save and the realtime update can both reload the list at once: only the newest load draws, and each
		// load builds its own rows (sharing them made every order show twice until a refresh)
		const seq = (this._pu_seq = (this._pu_seq || 0) + 1);
		if (tab === "orders") {
			const base = more ? this._pu_rows || [] : [];
			const res = await this.call("purchasing.list_purchases", { status: this._pur_status, start: base.length }, false);
			if (seq !== this._pu_seq || this.screen !== "purchasing") return;
			const seen = new Set(base.map((r) => r.name));
			this._pu_rows = base.concat(res.rows.filter((r) => !seen.has(r.name)));
			$t.html(this.seg_html(["", "Ordered", "Partly Received", "Received", "Cancelled"].map((s) => [s, `${s ? __(s) : __("All")}${s && res.summary[s] ? ` (${res.summary[s]})` : ""}`]), this._pur_status, "data-pus"));
			$b.html(`<div class="rp-card">${this._pu_rows.length
				? `<table class="rp-tbl"><thead><tr><th>${__("Order")}</th><th>${__("Supplier")}</th><th>${__("Ordered")}</th><th>${__("Expected")}</th><th>${__("From request")}</th><th class="r">${__("Total")}</th><th>${__("Status")}</th></tr></thead><tbody>
					${this._pu_rows.map((r) => `<tr class="click" data-po="${esc(r.name)}"><td><b>${esc(r.name)}</b></td><td>${esc(r.supplier_name || r.supplier)}</td><td>${esc(this.d(r.order_date))}</td>
						<td>${r.expected_date ? esc(this.d(r.expected_date)) : "-"}</td><td class="rp-muted">${esc(r.material_request || "")}</td><td class="r"><b>${this.fmt(r.grand_total)}</b></td><td>${this.badge_for(r.status)}</td></tr>`).join("")}</tbody></table>`
				: `<div class="rp-empty">${icon("truck")}${__("No purchase orders")}</div>`}</div>
				${res.more ? `<div style="text-align:center;margin-top:12px"><button class="rp-btn" data-pmore>${__("Load more")}</button></div>` : ""}`);
			$t.off("click").on("click", "[data-pus]", (e) => ((this._pur_status = e.currentTarget.dataset.pus), this.load_purchasing()));
			$b.off("click").on("click", "tr[data-po]", (e) => this.purchase_detail(e.currentTarget.dataset.po)).on("click", "[data-pmore]", () => this.load_purchasing(true));
		} else if (tab === "stock") {
			const rows = await this.call("purchasing.list_materials", {}, false);
			if (seq !== this._pu_seq || this.screen !== "purchasing") return;
			$t.html(`<div class="rp-searchbox" style="width:240px">${icon("search")}<input class="rp-input st-q" placeholder="${__("Filter materials")}"></div>
				<button class="rp-btn" data-st="req">${icon("clipboard")} ${__("Request low stock")}</button>${this.import_button("materials")}${admin ? `<button class="rp-btn" data-st="new">${icon("plus")} ${__("Add material")}</button>` : ""}`);
			const draw = (q = "") => {
				const f = rows.filter((r) => !q || `${r.item_name} ${r.item_name_ar || ""} ${r.category || ""}`.toLowerCase().includes(q.toLowerCase()));
				$b.html(`<div class="rp-card">${f.length
					? `<table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th>${__("Category")}</th><th>${__("Unit")}</th><th class="r">${__("On hand")}</th><th class="r">${__("Par level")}</th><th class="r">${__("To order")}</th><th class="r">${__("Last rate")}</th><th>${__("Supplier")}</th><th></th></tr></thead><tbody>
						${f.map((r) => `<tr class="${admin ? "click" : ""}" data-mat="${esc(r.name)}"><td><b>${esc(r.item_name)}</b>${r.item_name_ar ? ` <span class="ar rp-muted">${esc(r.item_name_ar)}</span>` : ""}${r.is_prepared ? ` <span class="rp-badge warn">${__("Prepared")}</span>` : ""}${Number(r.yield_percent) > 0 && Number(r.yield_percent) < 100 ? ` <small class="rp-muted">${__("{0}% usable", [this.num(r.yield_percent, 0)])}</small>` : ""}${r.blocked ? ` <span class="rp-badge bad" title="${esc(__("This cannot be received into the store: it cannot be ordered"))}">${esc(r.blocked)}</span>` : ""}</td><td>${esc(r.category || "")}</td><td>${esc(r.uom || "")}</td>
							<td class="r">${r.low ? `<span class="rp-badge bad">${this.num(r.on_hand, 2)}</span>` : this.num(r.on_hand, 2)}</td><td class="r">${this.num(r.par_level, 2)}</td>
							<td class="r">${r.suggest ? `<b>${this.num(r.suggest, 2)}</b>` : "-"}</td><td class="r">${this.fmt(r.last_rate)}</td><td class="rp-muted">${esc(r.supplier_name || "")}</td>
							<td class="r">${r.is_prepared ? `<button class="rp-btn sm" data-batch="${esc(r.name)}">${icon("plus")} ${__("Make batch")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
					: `<div class="rp-empty">${icon("package")}${__("No materials yet")}</div>`}</div>`);
			};
			draw();
			$t.off("input click").on("input", ".st-q", (e) => draw(e.target.value)).on("click", "[data-st=req]", () => this.request_from_low_stock()).on("click", "[data-st=new]", () => this.material_form({}));
			$b.off("click").on("click", "[data-batch]", (e) => {
				e.stopPropagation();
				this.make_batch(rows.find((r) => r.name === e.currentTarget.dataset.batch));
			}).on("click", "tr[data-mat]", (e) => admin && this.material_form(rows.find((r) => r.name === e.currentTarget.dataset.mat)));
		} else {
			const rows = await this.call("purchasing.list_suppliers", {}, false);
			if (seq !== this._pu_seq || this.screen !== "purchasing") return;
			$t.html(admin ? `${this.import_button("suppliers")}<button class="rp-btn" data-sup="new">${icon("plus")} ${__("Add supplier")}</button>` : "");
			$b.html(`<div class="rp-card">${rows.length
				? `<table class="rp-tbl"><thead><tr><th>${__("Supplier")}</th><th>${__("Group")}</th><th>${__("Mobile")}</th><th>${__("Email")}</th><th>${__("VAT number")}</th><th></th></tr></thead><tbody>
					${rows.map((r) => `<tr class="${admin ? "click" : ""}" data-sup="${esc(r.name)}"><td><b>${esc(r.supplier_name)}</b></td><td>${esc(r.supplier_group || "")}</td><td>${esc(r.mobile_no || "")}</td><td>${esc(r.email_id || "")}</td><td>${esc(r.tax_id || "")}</td>
						<td class="r" style="white-space:nowrap"><button class="rp-btn sm ghost" data-sstmt="${esc(r.name)}">${icon("receipt")} ${__("Statement")}</button>${admin ? ` <button class="rp-btn sm" data-spay="${esc(r.name)}">${icon("card")} ${__("Pay")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<div class="rp-empty">${icon("users")}${__("No suppliers yet")}</div>`}</div>`);
			$t.off("click").on("click", "[data-sup=new]", () => this.supplier_form({}));
			$b.off("click")
				.on("click", "[data-sstmt]", (e) => (e.stopPropagation(), this.supplier_statement(e.currentTarget.dataset.sstmt)))
				.on("click", "[data-spay]", (e) => (e.stopPropagation(), this.supplier_pay_dialog(rows.find((r) => r.name === e.currentTarget.dataset.spay))))
				.on("click", "tr[data-sup]", (e) => admin && this.supplier_form(rows.find((r) => r.name === e.currentTarget.dataset.sup)));
		}
	},
	// cook a batch of a prepared item: Manufacture Stock Entry (ingredients out, prepared item in), menu_rules.produce
	async make_batch(r) {
		const n = await this.text_prompt(__("How many batches of {0} were made? One batch = {1} {2}", [r.item_name, this.num(r.batch_qty, 3), r.uom || ""]), "1");
		if (!n || !(Number(n) > 0)) return;
		const res = await this.call("menu_rules.produce", { material: r.name, batches: Number(n) });
		this.toast(__("{0} {1} of {2} added to stock ({3})", [this.num(res.qty, 3), r.uom || "", r.item_name, res.stock_entry]));
		this.load_purchasing();
	},
	material_form(d) {
		const m = this.modal({
			title: d.name ? __("Edit material") : __("Add material"),
			wide: true,
			body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Name")}</label><input class="f-name" value="${esc(d.item_name || "")}"></div>
				<div class="rp-field"><label>${__("Arabic name")}</label><input class="f-ar ar" value="${esc(d.item_name_ar || "")}"></div></div>
				<div class="rp-grid3"><div class="rp-field"><label>${__("Category")}</label><input class="f-cat" value="${esc(d.category || "")}" placeholder="${__("Meat, Produce, Dairy...")}"></div>
				<div class="rp-field"><label>${__("Unit")}</label><select class="f-uom" ${d.name ? "disabled" : ""}>${["Kg", "Litre", "Nos", "Gram", "Box", "Pack"].map((u) => `<option ${d.uom === u ? "selected" : ""}>${u}</option>`).join("")}</select></div>
				<div class="rp-field"><label>${__("Par level (keep at least)")}</label><input class="f-par" type="number" min="0" step="any" value="${esc(d.par_level || "")}"></div></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Last purchase rate")}</label><input class="f-rate" type="number" min="0" step="any" value="${esc(d.last_rate || "")}"></div>
				<div class="rp-field"><label>${__("Default supplier")}</label><select class="f-sup"><option value="">-</option></select></div></div>
				${d.yield_percent !== undefined || !d.name ? `<div class="rp-grid2"><div class="rp-field"><label>${__("Usable yield %")}</label><input class="f-yield" type="number" min="1" max="100" step="any" value="${esc(d.yield_percent || 100)}">
					<small class="rp-muted">${__("Share that reaches the plate after peeling, trimming or cooking loss")}</small></div>
				<div class="rp-field"><label class="rp-check" style="margin-top:22px"><input type="checkbox" class="f-prep" ${d.is_prepared ? "checked" : ""}> ${__("Prepared in-house (sauce, dough, marinade)")}</label></div></div>
				<div class="f-prep-box" ${d.is_prepared ? "" : 'style="display:none"'}>
					<div class="rp-field"><label>${__("One batch makes (in the material's unit)")}</label><input class="f-batch" type="number" min="0" step="any" value="${esc(d.batch_qty || "")}"></div>
					<div class="f-prep-rec"><p class="rp-muted">${__("Loading recipe...")}</p></div></div>` : ""}
				${d.shelf_life_days !== undefined || !d.name ? `<div class="rp-label" style="margin-top:10px">${__("Expiry and receiving check")}</div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Shelf life (days)")}</label><input class="f-shelf" type="number" min="0" step="1" value="${esc(d.shelf_life_days || "")}">
					<small class="rp-muted">${__("Sets the expiry of a delivery or batch when none is entered")}</small></div>
				<div class="rp-field"><label>${__("Days of life required on arrival")}</label><input class="f-mind" type="number" min="0" step="1" value="${esc(d.min_days_on_receipt || "")}"></div></div>
				<div class="rp-grid2"><div class="rp-field"><label class="rp-check" style="margin-top:22px"><input type="checkbox" class="f-tchk" ${d.qc_temp_check ? "checked" : ""}> ${__("Check the temperature on arrival")}</label></div>
				<div class="rp-field f-tmax-w" ${d.qc_temp_check ? "" : 'style="display:none"'}><label>${__("Highest temperature allowed (°C)")}</label><input class="f-tmax" type="number" step="0.1" value="${esc(d.qc_temp_check ? d.qc_max_temp : "")}" placeholder="${__("5 chilled, -18 frozen")}"></div></div>` : ""}`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Save material")}</button>`,
		});
		// batch recipe of a prepared material: the raw materials of one batch (recipes.save_recipe with the batch size)
		const prep = [];
		const show_recipe = () => {
			m.$.find(".f-prep-rec").html(this.recipe_section_html(prep, { title: __("Batch recipe: raw materials for one batch"), help: __("Quantities for the whole batch, in each material's own unit.") }));
			this.bind_recipe(m, prep, 0, { no_price: true, cost_label: __("Ingredient cost per batch") });
		};
		if (d.name && d.yield_percent !== undefined) {
			this.call("menu_rules.prepared_recipe", { material: d.name }, false).then((r) => (prep.push(...(r.rows || [])), show_recipe())).catch(() => show_recipe());
		} else show_recipe();
		m.$.on("change", ".f-prep", (e) => m.$.find(".f-prep-box").toggle(e.target.checked));
		m.$.on("change", ".f-tchk", (e) => m.$.find(".f-tmax-w").toggle(e.target.checked));
		this.call("purchasing.list_suppliers", {}, false).then((rows) => m.$.find(".f-sup").append(rows.map((r) => `<option value="${esc(r.name)}" ${d.default_supplier === r.name ? "selected" : ""}>${esc(r.supplier_name)}</option>`).join("")));
		m.$.on("click", "[data-ok]", async () => {
			const is_prep = m.$.find(".f-prep").is(":checked");
			await this.call("purchasing.save_material", { data: { name: d.name || null, item_name: m.$.find(".f-name").val(), item_name_ar: m.$.find(".f-ar").val(), category: m.$.find(".f-cat").val(), uom: m.$.find(".f-uom").val(), par_level: m.$.find(".f-par").val(), last_rate: m.$.find(".f-rate").val(), default_supplier: m.$.find(".f-sup").val(),
				...(m.$.find(".f-yield").length ? { yield_percent: m.$.find(".f-yield").val() || 100, is_prepared: is_prep ? 1 : 0, batch_qty: m.$.find(".f-batch").val(),
					...(is_prep ? { recipe: prep.filter((r) => Number(r.qty) > 0).map((r) => ({ item: r.item, qty: r.qty })) } : {}) } : {}),
				...(m.$.find(".f-shelf").length ? { shelf_life_days: m.$.find(".f-shelf").val() || 0, min_days_on_receipt: m.$.find(".f-mind").val() || 0,
					qc_temp_check: m.$.find(".f-tchk").is(":checked") ? 1 : 0, qc_max_temp: m.$.find(".f-tmax").val() } : {}) } });
			m.close(true);
			this.toast(__("Material saved"));
			this.load_purchasing();
		});
	},
	supplier_form(d) {
		const m = this.modal({
			title: d.name ? __("Edit supplier") : __("Add supplier"),
			body: `<div class="rp-field"><label>${__("Supplier name")}</label><input class="f-name" value="${esc(d.supplier_name || "")}"></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Mobile")}</label><input class="f-mob" value="${esc(d.mobile_no || "")}" inputmode="tel"></div>
				<div class="rp-field"><label>${__("Email")}</label><input class="f-mail" value="${esc(d.email_id || "")}"></div></div>
				<div class="rp-field"><label>${__("VAT number")}</label><input class="f-vat" value="${esc(d.tax_id || "")}"></div>`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Save supplier")}</button>`,
		});
		m.$.on("click", "[data-ok]", async () => {
			await this.call("purchasing.save_supplier", { data: { name: d.name || null, supplier_name: m.$.find(".f-name").val(), mobile_no: m.$.find(".f-mob").val(), email_id: m.$.find(".f-mail").val(), tax_id: m.$.find(".f-vat").val(), supplier_group: d.supplier_group } });
			m.close(true);
			this.toast(__("Supplier saved"));
			this.load_purchasing();
		});
	},
	async purchase_form(rows, material_request) {
		const suppliers = await this.call("purchasing.list_suppliers", {}, false);
		const counts = {};
		rows.forEach((r) => r.default_supplier && (counts[r.default_supplier] = (counts[r.default_supplier] || 0) + 1));
		const guess = Object.entries(counts).sort((a, b) => b[1] - a[1])[0];
		const m = this.modal({
			title: material_request ? __("Purchase order for {0}", [material_request]) : __("New purchase order"),
			xwide: true,
			body: `<div class="rp-grid3"><div class="rp-field"><label>${__("Supplier")}</label><select class="f-sup"><option value="">${__("Choose supplier")}</option>${suppliers.map((s) => `<option value="${esc(s.name)}" ${guess && guess[0] === s.name ? "selected" : ""}>${esc(s.supplier_name)}</option>`).join("")}</select></div>
				<div class="rp-field"><label>${__("Expected delivery")}</label>${this.date_in("f-exp", frappe.datetime.add_days(this.today(), 1))}</div>
				<div class="rp-field"><label>${__("VAT %")}</label><input class="f-vat" type="number" min="0" step="any" value="15"></div></div>
				${this.material_picker_html(rows, true)}
				<div class="rp-grid2" style="margin-top:12px"><div class="rp-field"><label>${__("Notes for the supplier")}</label><textarea class="f-notes" rows="2"></textarea></div>
				<div class="rp-sum f-tot" style="align-self:end"></div></div>`,
			footer: `<button class="rp-btn primary big" data-ok>${icon("check")} ${__("Place order")}</button>`,
		});
		const totals = () => {
			const net = rows.reduce((s, r) => s + (Number(r.qty) || 0) * (Number(r.rate) || 0), 0);
			const vat = (net * (Number(m.$.find(".f-vat").val()) || 0)) / 100;
			m.$.find(".f-tot").html(`<div><span>${__("Net")}</span><span>${this.fmt(net)}</span></div><div><span>${__("VAT")}</span><span>${this.fmt(vat)}</span></div><div class="gt"><span>${__("Total")}</span><span>${this.fmt(net + vat)}</span></div>`);
		};
		totals();
		this.bind_material_picker(m, rows, true, totals);
		m.$.on("input", ".f-vat", totals);
		m.$.on("click", "[data-ok]", async () => {
			const supplier = m.$.find(".f-sup").val();
			if (!supplier) return this.toast(__("Choose a supplier"));
			const items = rows.filter((r) => Number(r.qty) > 0).map((r) => ({ item: r.item, qty: r.qty, rate: r.rate }));
			if (!items.length) return this.toast(__("Add at least one item"));
			// approval rules, month budget, prices far above the recent average (rpos_proc.js, procurement.py)
			const go = this.proc_preflight ? await this.proc_preflight(items, material_request) : {};
			if (!go) return;
			const doc = await this.call("purchasing.create_purchase", { supplier, items, expected_date: m.$.find(".f-exp").val(), notes: m.$.find(".f-notes").val(), material_request: material_request || null, tax_rate: m.$.find(".f-vat").val(), budget_override: go.budget_override || null });
			m.close(true);
			this.toast(__("Purchase order {0} placed", [doc.name]));
			this.erp_warn(doc.erp_note);
			this._pur_tab = "orders";
			this.go_purchasing("orders");
		});
	},
	async purchase_detail(name) {
		const d = await this.call("purchasing.get_purchase", { name });
		const open = d.status === "Ordered" || d.status === "Partly Received";
		const can_receive = open && this.is_manager();
		const left = (i) => Math.max(0, (Number(i.qty) || 0) - (Number(i.received_qty) || 0));
		const m = this.modal({
			title: `${d.name} · ${d.supplier_name || d.supplier}`,
			xwide: true,
			body: `<div class="rp-grid3" style="margin-bottom:12px"><div><div class="rp-label">${__("Status")}</div>${this.badge_for(d.status)}</div>
				<div><div class="rp-label">${__("Ordered / expected")}</div>${esc(this.d(d.order_date))} · ${d.expected_date ? esc(this.d(d.expected_date)) : "-"}</div>
				<div><div class="rp-label">${__("From request")}</div>${esc(d.material_request || "-")}</div></div>
				${d.notes ? `<p><b>${__("Notes")}:</b> ${esc(d.notes)}</p>` : ""}
				${d.price_alerts ? `<p>${icon("alert")} <b>${__("Price alerts")}:</b> ${esc(d.price_alerts).replace(/\n/g, "<br>")}</p>` : ""}${d.budget_note ? `<p>${icon("alert")} <b>${__("Over budget")}:</b> ${esc(d.budget_note)}</p>` : ""}
				<table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th class="r">${__("Ordered")}</th><th class="r">${__("Received")}</th>${can_receive ? `<th class="r">${__("Receiving now")}</th>` : ""}<th class="r">${__("Rate")}</th><th class="r">${__("Amount")}</th></tr></thead><tbody>
				${d.items.map((i) => `<tr><td><b>${esc(i.item_name)}</b> <small class="rp-muted">${esc(i.uom || "")}</small></td><td class="r">${this.num(i.qty, 2)}</td>
					<td class="r">${this.num(i.received_qty || 0, 2)}</td>
					${can_receive ? `<td class="r"><input type="number" min="0" step="any" data-rq="${esc(i.name)}" value="${esc(left(i))}"></td>` : ""}
					<td class="r">${can_receive ? `<input type="number" min="0" step="any" data-rr="${esc(i.name)}" value="${esc(i.rate)}">` : this.fmt(i.rate)}</td><td class="r">${this.fmt(i.amount)}</td></tr>`).join("")}</tbody></table>
				<div class="rp-sum" style="max-width:320px;margin-block-start:12px;margin-inline-start:auto"><div><span>${__("Net")}</span><span>${this.fmt(d.net_total)}</span></div><div><span>${__("VAT")} ${d.tax_rate || 0}%</span><span>${this.fmt(d.tax_amount)}</span></div><div class="gt"><span>${__("Total")}</span><span>${this.fmt(d.grand_total)}</span></div></div>
				${(d.deliveries || []).length ? this.purchase_deliveries_html(d) : d.stock_note ? `<p style="margin-top:12px" class="${d.purchase_receipt ? "" : "rp-muted"}">${icon(d.purchase_receipt ? "check" : "alert")} ${esc(d.stock_note)}</p>` : ""}
				${this.qc_html ? this.qc_html(d) : ""}
				${can_receive ? `<label class="rp-check" style="margin-top:12px"><input type="checkbox" class="rp-rclose"> ${__("Close the order with this delivery (nothing more is coming)")}</label>` : ""}
				${can_receive ? `<div class="rp-grid2" style="max-width:640px;margin-top:12px"><div class="rp-field"><label>${__("Supplier invoice no.")}</label><input class="rp-sinv" value="${(d.deliveries || []).length ? "" : esc(d.supplier_invoice_no || "")}" placeholder="${(d.deliveries || []).length && d.supplier_invoice_no ? esc(__("Last delivery: {0}", [d.supplier_invoice_no])) : ""}"></div>
					<div class="rp-field"><label>${__("Supplier invoice date")}</label>${this.date_in("rp-sinvd", "")}</div></div>
					<p class="rp-muted">${__("Both are required to post the Purchase Invoice and claim its VAT. No invoice yet? Leave both empty: the goods still go into stock, and you enter the invoice later under Supplier invoices.")}</p>` : d.purchase_invoice ? `<p class="rp-muted">${__("Purchase invoice")}: ${esc(d.purchase_invoice)}${d.supplier_invoice_no ? ` (${esc(d.supplier_invoice_no)})` : ""}</p>` : ""}`,
			footer: `${open && this.is_admin() ? `<button class="rp-btn danger" data-cancel>${__("Cancel order")}</button>` : ""}<span class="grow"></span>
				${this.template_from_purchase && "price_alerts" in d ? `<button class="rp-btn" data-tpl>${icon("clipboard")} ${__("Save as template")}</button>` : ""}
				<button class="rp-btn" data-print>${icon("printer")} ${__("Print")}</button>
				${can_receive ? `<button class="rp-btn green big" data-recv>${icon("package")} ${__("Receive goods")}</button>` : ""}`,
		});
		m.$.on("click", "[data-recv]", async () => {
			// received_qty = what the driver brought; a quality check can reject part of it (rpos_inv.js, inventory.py)
			const items = d.items.map((i) => Object.assign({ name: i.name, received_qty: Number(m.$.find(`[data-rq="${i.name}"]`).val()) || 0, rate: m.$.find(`[data-rr="${i.name}"]`).val() },
				this.qc_values ? this.qc_values(m, i) : {}));
			if (!items.some((i) => i.received_qty > 0)) return this.toast(__("Enter the received quantities"));
			const inv_no = (m.$.find(".rp-sinv").val() || "").trim(), inv_date = m.$.find(".rp-sinvd").val() || null;
			if (!!inv_no !== !!inv_date) return this.toast(inv_no ? __("Enter the date on the supplier's invoice") : __("Enter the supplier's invoice number"));
			const res = await this.call("purchasing.receive_purchase", { name, items, supplier_invoice_no: inv_no || null, supplier_invoice_date: inv_date, close: m.$.find(".rp-rclose").is(":checked") ? 1 : 0 });
			m.close(true);
			frappe.msgprint({ title: __("Goods received"), message: esc(res.stock_note || ""), indicator: res.purchase_receipt ? "green" : "orange" });
			this.load_purchasing();
		});
		if (this.qc_bind) this.qc_bind(m);
		m.$.on("click", "[data-tpl]", () => this.template_from_purchase(d));
		m.$.on("click", "[data-cancel]", async () => {
			const reason = await this.ask_reason(__("Why cancel {0}?", [name]), [__("Supplier cannot deliver"), __("Ordered by mistake"), __("Price changed")]);
			if (!reason) return;
			const posted = (d.deliveries || []).some((x) => x.purchase_receipt || x.purchase_invoice) || d.purchase_receipt;
			if (posted && !(await this.stock_confirm(__("This order was partly received. Cancelling it also cancels its Purchase Receipts and Purchase Invoices (the stock goes back out). Continue?")))) return;
			await this.call("purchasing.cancel_purchase", { name, reason, cancel_postings: posted ? 1 : 0 });
			m.close(true);
			this.load_purchasing();
		});
		m.$.on("click", "[data-print]", () => {
			const o = this.boot.outlet;
			this.print_html(`<h1>${__("PURCHASE ORDER")}</h1><div class="c">${esc(o.outlet_name)}</div>${o.vat_number ? `<div class="c">${__("VAT No")}: ${esc(o.vat_number)}</div>` : ""}<hr>
				<table><tr><td>${esc(d.name)}</td><td class="r">${esc(this.d(d.order_date))}</td></tr><tr><td colspan="2">${__("Supplier")}: ${esc(d.supplier_name || d.supplier)}</td></tr></table><hr>
				<table>${d.items.map((i) => `<tr><td colspan="3">${esc(i.item_name)}</td></tr><tr><td>${this.num(i.qty, 2)} ${esc(i.uom || "")} x ${format_number(i.rate, null, 2)}</td><td></td><td class="r">${format_number(i.amount, null, 2)}</td></tr>`).join("")}</table><hr>
				<table><tr><td>${__("Net")}</td><td class="r">${format_number(d.net_total, null, 2)}</td></tr><tr><td>${__("VAT")}</td><td class="r">${format_number(d.tax_amount, null, 2)}</td></tr>
				<tr class="big"><td>${__("TOTAL")}</td><td class="r">${this.fmt(d.grand_total)}</td></tr></table>`);
		});
	},

	// ================================================================== reports
	// Server-driven (reports.get_report). Insights go behind the header bell (report_drawer).
	// Blocks, in the order drawn: finding, kpis, scatter, heatmaps, columns, lines, charts, tables,
	// actions ("What to do"), note. Chart styles follow the Sufra RMS report screen. The list on the left
	// carries both the POS reports and ERPNext's own (reports.report_list + erpnext_reports).
	async go_reports() {
		const $c = this.shell("reports", __("Reports"), this.outlet_sub(),
			`<button class="rp-btn icon rp-rbell" data-rp="insights" title="${__("Insights")}" aria-label="${__("Insights")}">${icon("bell")}<span class="rp-belln"></span></button>
			<button class="rp-btn" data-rp="csv">${icon("download")} ${__("Export CSV")}</button><button class="rp-btn" data-rp="print">${icon("printer")} ${__("Print")}</button>`);
		this._rp = this._rp || { key: null, period: "7", from: null, to: null };
		this._rp.fv = this._rp.fv || {}; // chosen filter values per report key
		this._rp.open = this._rp.open || {}; // which departments are unfolded in the list
		this._rp.q = this._rp.q || "";
		this._rp.all_erp = this._rp.all_erp || 0;
		this.apply_report_list(await this.call("reports.report_list", { all_erp: this._rp.all_erp }, false), true);
		$c.html(`<div class="rp-reports" style="--rp-rail:${this.rail_width()}px">
			<aside class="rp-rail" role="navigation" aria-label="${__("Reports")}">
				<div class="rp-rsearch">${icon("search")}<input class="rp-rq" type="search" autocomplete="off" placeholder="${__("Search reports")}" aria-label="${__("Search reports")}" value="${esc(this._rp.q)}"><button class="rp-x" data-rp="clearq" style="display:${this._rp.q ? "grid" : "none"}" aria-label="${__("Clear")}">${icon("x")}</button></div>
				<div class="rp-rtree rp-scroll"></div>
				<div class="rp-rscan"></div>
				<div class="rp-railgrip" role="separator" aria-orientation="vertical" aria-label="${__("Resize the report list")}" tabindex="0" title="${__("Drag to resize. Double-click to reset.")}"></div></aside>
			<div class="rp-rail-bg" data-rp="rail"></div>
			<section class="rp-rmain">
				<div class="rp-rbar"><button class="rp-btn sm ghost icon rp-railopen" data-rp="rail" aria-label="${__("All reports")}">${icon("list")}</button>
					<div class="rp-hs"><button class="rp-hs-btn prev" data-hs="-1" aria-label="${__("Scroll left")}">${icon("chevron")}</button><span class="rp-perseg">${this.report_periods()}</span><button class="rp-hs-btn next" data-hs="1" aria-label="${__("Scroll right")}">${icon("chevron")}</button></div>
					<span class="rp-custom" style="display:${this._rp.period === "custom" ? "inline-flex" : "none"};gap:6px;align-items:center">${this.date_in("rp-from", this._rp.from || frappe.datetime.add_days(this.today(), -7))}<span>-</span>${this.date_in("rp-to", this._rp.to || this.today())}<button class="rp-btn sm" data-rp="go">${__("Show")}</button></span>
					<span class="rp-rfilters"></span></div>
				<div class="rp-scroll rp-pad rp-rscroll" style="flex:1"><div class="rp-rbody"></div></div></section></div>`);
		this.report_nav();
		this.report_filters();
		this.render_side(); // the asked-for report may not be open to this role: mark the one shown
		// pick a report
		$c.on("click", "[data-rk]", (e) => {
			const key = e.currentTarget.dataset.rk;
			this.$root.find(".rp-reports").removeClass("rail-open");
			if (key === this._rp.key) return;
			if (this.flow_end) this.flow_end();
			this._rp.key = key;
			const r = (this._rp_list || []).find((x) => x.key === key);
			if (r) this._rp.dept = r.group;
			this._rp.recent = [key, ...this._rp.recent.filter((k) => k !== key)].slice(0, 8);
			this.rp_pref("rpos_rrecent", this._rp.recent, true);
			this.render_side();
			this.report_nav();
			this.report_filters();
			this.load_report();
		});
		// star a report so it sits at the top of the list
		$c.on("click", "[data-rfav]", (e) => {
			e.stopPropagation();
			const key = e.currentTarget.dataset.rfav;
			this._rp.fav = this._rp.fav.includes(key) ? this._rp.fav.filter((k) => k !== key) : [key, ...this._rp.fav];
			this.rp_pref("rpos_rfav", this._rp.fav, true);
			this.report_nav();
		});
		$c.on("click", "[data-rg]", (e) => {
			const g = e.currentTarget.dataset.rg;
			this._rp.open[g] = !this.report_group_open(g);
			this.report_nav();
		});
		const search = () => {
			this._rp.q = $c.find(".rp-rq").val() || "";
			$c.find("[data-rp=clearq]").css("display", this._rp.q ? "grid" : "none");
			this.report_nav();
		};
		$c.on("input", ".rp-rq", search);
		$c.on("click", "[data-rp=clearq]", () => {
			$c.find(".rp-rq").val("").focus();
			search();
		});
		// on a phone the list slides in over the report
		this.$root.off("click.rprail").on("click.rprail", "[data-rp=rail]", () => this.$root.find(".rp-reports").toggleClass("rail-open"));
		// show every ERPNext report, including the ones with nothing to show, and back again
		$c.on("click", "[data-rp=allerp]", async (e) => {
			this._rp.all_erp = Number(e.currentTarget.dataset.v);
			this.apply_report_list(await this.call("reports.report_list", { all_erp: this._rp.all_erp }, false));
		});
		$c.on("click", "[data-rp=rescan]", async () => {
			await this.call("erpnext_reports.rescan", {}, false);
			this.apply_report_list(await this.call("reports.report_list", { all_erp: this._rp.all_erp }, false));
		});
		this.rail_drag($c);
		this.report_scan_tick();
		$c.on("keydown", "[data-rk]", (e) => {
			if (e.key === "Enter" || e.key === " ") {
				e.preventDefault();
				$(e.currentTarget).trigger("click");
			}
		});
		$c.on("click", "[data-hs]", (e) => {
			const el = $(e.currentTarget).siblings().not(".rp-hs-btn")[0];
			// data-hs is -1 (back, towards the start) or 1 (onwards); in Arabic the start is on the right
			const dir = el && getComputedStyle(el).direction === "rtl" ? -1 : 1;
			if (el) el.scrollBy({ left: dir * Number(e.currentTarget.dataset.hs) * Math.max(120, el.clientWidth * 0.7), behavior: "smooth" });
		});
		$c.on("change", "[data-rf]", (e) => {
			this._rp.fv[this._rp.key] = this._rp.fv[this._rp.key] || {};
			this._rp.fv[this._rp.key][e.currentTarget.dataset.rf] = e.currentTarget.value;
			this.load_report();
		});
		$c.on("click", "[data-per]", (e) => {
			e.preventDefault();
			this._rp.period = e.currentTarget.dataset.per;
			// redraw the whole button row from the one stored value, so exactly one button is marked
			$c.find(".rp-perseg").html(this.report_periods());
			this.report_hs();
			$c.find(".rp-custom").css("display", this._rp.period === "custom" ? "inline-flex" : "none");
			e.currentTarget.blur();
			this.load_report();
		});
		const custom = () => {
			this._rp.from = this.$root.find(".rp-from").val();
			this._rp.to = this.$root.find(".rp-to").val();
			this.load_report();
		};
		$c.on("click", "[data-rp=go]", custom);
		$c.on("change", ".rp-from, .rp-to", custom);
		// chart tooltips (columns, lines) and menu-engineering picks
		$c.on("mousemove", "[data-tip]", (e) => {
			const $w = $(e.currentTarget).closest(".rp-chartwrap");
			const box = $w[0].getBoundingClientRect();
			$w.find(".rp-tip").html(e.currentTarget.dataset.tip).css({ left: e.clientX - box.left + 12, top: e.clientY - box.top + 12 }).show();
		});
		$c.on("mouseleave", "[data-tip]", (e) => $(e.currentTarget).closest(".rp-chartwrap").find(".rp-tip").hide());
		$c.on("click", "[data-pick]", (e) => {
			const $w = $(e.currentTarget).closest(".rp-card");
			$w.find("[data-pick] circle").attr("r", 6.5);
			$(e.currentTarget).find("circle").attr("r", 9);
			$w.find(".rp-pick").html(e.currentTarget.dataset.pick).show();
		});
		this.$root.find("[data-rp=insights]").on("click", () => this.report_drawer(true));
		$c.on("click", "[data-rp=retry]", () => this.load_report());
		this.$root.find("[data-rp=csv]").on("click", () => this.export_report());
		this.$root.find("[data-rp=print]").on("click", () => this.print_report());
		// charts are drawn at the real width: redraw (without refetching) when the screen size changes
		if (!this._rp_resize) {
			let timer = null;
			this._rp_resize = () => {
				clearTimeout(timer);
				timer = setTimeout(() => {
					this.report_hs();
					const $b = this.$root.find(".rp-rbody");
					if ($b.length && $b.is(":visible") && this._report && this._report.report === this._rp.key) this.render_report(this._report);
				}, 250);
			};
			window.addEventListener("resize", this._rp_resize);
		}
		if (this._rp.key) this.load_report();
	},
	// Build the screen's state from a reports.report_list answer. Called on open, after a rescan, and
	// after every scan poll, so the list may grow while the screen is up.
	apply_report_list(res, first) {
		const list = (res && res.reports) || [];
		this._rp_list = list;
		this._rp_scan = (res && res.scan) || null;
		this._rp.fav = this.rp_pref("rpos_rfav", []).filter((k) => list.some((r) => r.key === k));
		this._rp.recent = this.rp_pref("rpos_rrecent", []).filter((k) => list.some((r) => r.key === k));
		if (!list.some((r) => r.key === this._rp.key)) this._rp.key = this._rp.recent[0] || (list[0] && list[0].key);
		const groups = [];
		list.forEach((r) => {
			let g = groups.find((x) => x.key === r.group);
			if (!g) groups.push((g = { key: r.group, title: r.group_title, items: [] }));
			g.items.push(r);
		});
		this._rp_groups = groups;
		const cur = list.find((r) => r.key === this._rp.key);
		if (cur) this._rp.dept = cur.group;
		else if (!this._rp.dept) this._rp.dept = groups[0] && groups[0].key;
		if (first) return;
		this.report_nav();
		this.report_filters();
		this.report_scan_tick();
	},
	// ERPNext ships far more reports than a restaurant can use, and most of them want a filter the POS
	// cannot guess. The server tries them a couple of seconds at a time; keep asking until it is through.
	report_scan_tick() {
		const s = this._rp_scan;
		this.$root.find(".rp-rscan").html(!s || !s.total ? ""
			: s.pending ? `<span class="rp-spin"></span>${__("Checking standard reports... {0} of {1}", [s.total - s.pending, s.total])}`
			: s.all ? `${__("Showing all {0} standard reports.", [s.total])} <button data-rp="allerp" data-v="0">${__("Only those with data")}</button>`
			: `${__("{0} of {1} standard reports have data here.", [s.shown, s.total])} <button data-rp="allerp" data-v="1">${__("Show all")}</button> · <button data-rp="rescan">${__("Check again")}</button>`);
		clearTimeout(this._rp_scan_t);
		if (!s || !s.pending) return;
		this._rp_scan_t = setTimeout(async () => {
			if (this.screen !== "reports") return;
			try {
				this.apply_report_list(await this.call("reports.report_list", { all_erp: this._rp.all_erp }, false));
			} catch (e) {
				this.$root.find(".rp-rscan").html("");
			}
		}, 300);
	},
	// How wide the report list is, in pixels: the user drags its right edge and the browser remembers.
	rail_width() {
		const v = Number(this.rp_pref("rpos_railw", [272])[0]);
		return Math.min(560, Math.max(200, v || 272));
	},
	rail_drag($c) {
		const $wrap = $c.find(".rp-reports");
		const set = (px) => {
			const w = Math.min(560, Math.max(200, Math.round(px)));
			$wrap[0].style.setProperty("--rp-rail", `${w}px`);
			return w;
		};
		let w = this.rail_width();
		const start = (ev) => {
			// the list sits at the start edge: the left in English, the right in Arabic
			const box = $wrap[0].getBoundingClientRect();
			const rtl = getComputedStyle($wrap[0]).direction === "rtl";
			const move = (e2) => {
				const q = e2.touches ? e2.touches[0] : e2;
				w = set(rtl ? box.right - q.clientX : q.clientX - box.left);
				e2.preventDefault();
			};
			const stop = () => {
				$(document).off(".rprailw");
				$("body").removeClass("rp-resizing");
				this.rp_pref("rpos_railw", [w], true);
				this.report_hs();
				if (this._report && this._report.report === this._rp.key) this.render_report(this._report);
			};
			$("body").addClass("rp-resizing");
			$(document).on("mousemove.rprailw touchmove.rprailw", move).on("mouseup.rprailw touchend.rprailw", stop);
			ev.preventDefault();
		};
		$c.on("mousedown touchstart", ".rp-railgrip", start);
		$c.on("dblclick", ".rp-railgrip", () => {
			w = set(272);
			this.rp_pref("rpos_railw", [w], true);
		});
		// keyboard: the grip is focusable, arrows nudge it
		$c.on("keydown", ".rp-railgrip", (e) => {
			const step = e.key === "ArrowLeft" ? -16 : e.key === "ArrowRight" ? 16 : 0;
			if (!step) return;
			e.preventDefault();
			w = set(w + step);
			this.rp_pref("rpos_railw", [w], true);
		});
	},
	// a small list kept in the browser (favourites, recently opened). Private mode just loses it.
	rp_pref(key, value, write) {
		try {
			if (write) {
				localStorage.setItem(key, JSON.stringify(value));
				return value;
			}
			const v = JSON.parse(localStorage.getItem(key) || "null");
			return Array.isArray(v) ? v : value;
		} catch (e) {
			return value;
		}
	},
	report_group_open(key) {
		const v = this._rp.open[key];
		return v === undefined ? key === this._rp.dept || key === "__fav" : v;
	},
	// the report list: search hits, or favourites, recent and every department, each one foldable
	report_nav() {
		const all = this._rp_list || [];
		const q = (this._rp.q || "").trim().toLowerCase();
		const fav = this._rp.fav || [];
		const item = (r, sub) => `<div class="rp-ritem ${r.key === this._rp.key ? "on" : ""}" data-rk="${esc(r.key)}" role="button" tabindex="0" title="${esc(r.desc || "")}">
			<span class="t"><b>${esc(r.title)}</b>${r.is_new ? `<i class="nw">${__("New")}</i>` : ""}${sub ? `<small>${esc(sub)}</small>` : ""}</span>
			<span class="st ${fav.includes(r.key) ? "on" : ""}" data-rfav="${esc(r.key)}" role="button" tabindex="-1" aria-label="${__("Favourite")}">${icon("star")}</span></div>`;
		const sect = (key, title, items) => {
			if (!items.length) return "";
			const open = this.report_group_open(key);
			return `<section class="rp-rgrp ${open ? "open" : ""}"><button class="h" data-rg="${esc(key)}" aria-expanded="${open}">${icon("chevron")}<span>${esc(title)}</span><i class="n">${items.length}</i></button>
				<div class="b">${items.map((r) => item(r)).join("")}</div></section>`;
		};
		let html;
		if (q) {
			const hits = all.filter((r) => `${r.title} ${r.group_title || ""} ${r.desc || ""}`.toLowerCase().includes(q));
			html = hits.length
				? `<section class="rp-rgrp open"><div class="h static">${__("{0} matching reports", [hits.length])}</div><div class="b">${hits.map((r) => item(r, r.group_title)).join("")}</div></section>`
				: `<p class="rp-rnone">${__("No report matches your search.")}</p>`;
		} else {
			const by = (k) => all.find((r) => r.key === k);
			html = sect("__fav", __("Favourites"), fav.map(by).filter(Boolean))
				+ sect("__recent", __("Recently opened"), (this._rp.recent || []).map(by).filter(Boolean).slice(0, 6))
				+ (this._rp_groups || []).map((g) => sect(g.key, g.title, g.items)).join("");
		}
		this.$root.find(".rp-rtree").html(html);
		const $on = this.$root.find(".rp-ritem.on").first();
		if ($on.length) $on[0].scrollIntoView({ block: "nearest" });
		this.report_hs();
	},
	// the period row scrolls sideways when it does not fit (mostly on phones): arrows show only when there
	// is more to see, and the chosen period is brought into view
	report_hs() {
		this.$root.find(".rp-hs").each((i, wrap) => {
			const el = $(wrap).children().not(".rp-hs-btn")[0];
			if (!el) return;
			const on = el.querySelector(".on");
			if (on && el.scrollWidth > el.clientWidth) {
				// measured on screen, so it works in both directions (scrollLeft grows to the right either way)
				const a = on.getBoundingClientRect();
				const b = el.getBoundingClientRect();
				if (a.left < b.left) el.scrollLeft -= b.left - a.left + 40;
				else if (a.right > b.right) el.scrollLeft += a.right - b.right + 40;
			}
			// can-l: more towards the start, can-r: more towards the end. In right-to-left rows scrollLeft
			// starts at 0 and goes negative.
			const rtl = getComputedStyle(el).direction === "rtl";
			const upd = () => {
				const pos = rtl ? -el.scrollLeft : el.scrollLeft;
				wrap.classList.toggle("can-l", pos > 2);
				wrap.classList.toggle("can-r", pos + el.clientWidth < el.scrollWidth - 2);
			};
			$(el).off("scroll.hs").on("scroll.hs", upd);
			upd();
		});
	},
	report_periods() {
		return this.seg_html([["0", __("Today")], ["1", __("Yesterday")], ["7", __("7 days")], ["30", __("30 days")], ["90", __("90 days")],
			["month", __("This month")], ["custom", __("Custom")]], this._rp.period, "data-per");
	},
	// dropdowns for the filters a report declares (reports.FILTERS); hidden for reports without any
	report_filters() {
		const $f = this.$root.find(".rp-rfilters");
		const spec = ((this._rp_list || []).find((x) => x.key === this._rp.key) || {}).filters || [];
		const cur = this._rp.fv[this._rp.key] || {};
		$f.html(spec.map((fl) => {
			const v = String(cur[fl.key] != null ? cur[fl.key] : fl.default);
			return `<label class="rp-rfilter"><span>${esc(fl.label)}</span><select class="rp-input" data-rf="${esc(fl.key)}">${fl.options.map(([ov, ol]) => `<option value="${esc(ov)}" ${String(ov) === v ? "selected" : ""}>${esc(ol)}</option>`).join("")}</select></label>`;
		}).join("")).css("display", spec.length ? "" : "none");
	},
	report_range() {
		const today = this.today();
		const p = this._rp.period;
		if (p === "custom") return [this.$root.find(".rp-from").val() || today, this.$root.find(".rp-to").val() || today];
		if (p === "month") return [moment(today).startOf("month").format("YYYY-MM-DD"), today];
		if (p === "1") {
			const y = frappe.datetime.add_days(today, -1);
			return [y, y];
		}
		return [frappe.datetime.add_days(today, -Math.max(0, Number(p) - 1)), today];
	},
	report_mins(v) {
		const m = Math.round(+v || 0);
		return m >= 60 ? `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m` : __("{0} min", [m]);
	},
	// full value, as shown in tables and KPIs
	report_fmt(v, t) {
		if (v == null || v === "") return "";
		if (t === "currency") return this.fmt(v);
		if (t === "int") return this.num(v);
		if (t === "float") return this.num(v, 2);
		if (t === "qty") return this.num(v, Number.isInteger(Math.round(+v * 1000) / 1000) ? 0 : 2);
		if (t === "measure") return this.num(v, ((+v).toFixed(4).replace(/\.?0+$/, "").split(".")[1] || "").length);
		if (t === "pct" || t === "sbar") return this.num(v, 1) + "%";
		if (t === "spct") return (v > 0 ? "+" : v < 0 ? "−" : "") + this.num(Math.abs(v), 1) + "%";
		if (t === "mins") return this.report_mins(v);
		if (t === "times") return this.num(v, 1) + "×";
		if (t === "datetime") return esc(this.d_dt(v));
		if (t === "date") return esc(this.d(v));
		return esc(v);
	},
	// round axis maximum: 1, 2, 2.5, 5 or 10 x a power of ten (same rule as the Sufra charts)
	report_nice(v) {
		if (v <= 0) return 1;
		const p = 10 ** Math.floor(Math.log10(v));
		const n = v / p;
		return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
	},
	// charts are drawn at the real pixel width of the report column, so text keeps its size
	report_width() {
		return Math.max(420, Math.round(this.$root.find(".rp-rbody").width() || 760) - 34);
	},
	// compact value for chart axes and heatmap cells
	report_short(v, t) {
		if (v == null) return "";
		if (v === 0) return t === "pct" ? "0%" : "0";
		const a = Math.abs(v);
		if (t === "pct") return Math.round(v) + "%";
		if (a >= 1000) return (v / 1000).toFixed(a >= 10000 ? 0 : 1) + "k";
		if (a >= 100 || t === "int") return String(Math.round(v));
		return v.toFixed(a >= 10 ? 0 : t === "float" ? 2 : 1);
	},
	// axis label: 2026-11-29 -> 29 Nov, 2026-09 -> Sep 26 (same order as the app's "08 Dec 2026")
	report_label(l) {
		const s = String(l);
		if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return this.fmt_moment(moment(s), "DD MMM"); // the app's date, without the year
		if (/^\d{4}-\d{2}$/.test(s)) return moment(`${s}-01`).format("MMM YY");
		return s;
	},
	report_card(title, sub, body, cls = "") {
		return `<div class="rp-card ${cls}" style="margin-bottom:16px"><div class="rp-card-h"><h3>${esc(title)}</h3>${sub ? `<span class="rp-muted">${esc(sub)}</span>` : ""}</div><div class="rp-card-b">${body}</div></div>`;
	},
	report_tip(title, lines) {
		return esc(`<b>${esc(title)}</b>${lines.map((l) => `<div>${l}</div>`).join("")}`);
	},
	report_heatmap(h) {
		const vals = h.rows.flatMap((r) => r.cells.filter((c) => c && c.v != null).map((c) => c.v));
		if (!vals.length) return "";
		const lo = h.min != null ? h.min : Math.min(...vals);
		const hi = h.max != null ? h.max : Math.max(...vals);
		const rgb = h.tone === "red" ? "163,36,28" : "14,90,74";
		const cell = (c) => {
			if (!c || c.v == null) return `<td class="nil"></td>`;
			const k = hi > lo ? Math.max(0, Math.min(1, (c.v - lo) / (hi - lo))) : 0.5;
			return `<td class="${c.o ? "o" : ""}" style="background:rgba(${rgb},${(0.08 + k * 0.85).toFixed(3)});color:${k > 0.55 ? "#fff" : "var(--rp-ink-2)"}" title="${this.report_fmt(c.v, h.type)}">${c.t != null ? esc(c.t) : this.report_short(c.v, h.type)}</td>`;
		};
		const legend = h.legend ? `<div class="rp-heat-legend"><i></i>${esc(h.legend)}</div>` : "";
		return this.report_card(h.title, h.sub, `<div style="overflow:auto"><table class="rp-heat"><thead><tr><th></th>${h.cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
			<tbody>${h.rows.map((r) => `<tr><th class="l">${esc(r.label)}</th>${r.cells.map(cell).join("")}</tr>`).join("")}</tbody></table></div>${legend}`);
	},
	report_columns(C) {
		const rows = C.rows || [];
		if (!rows.length) return "";
		const W = this.report_width(), H = C.height || 280, pl = 52, pr = 10, pt = 10, pb = 28;
		const totals = rows.map((r) => r.values.reduce((a, b) => a + Math.max(0, b || 0), 0));
		const max = this.report_nice(Math.max(...totals, 1));
		const bw = (W - pl - pr) / rows.length;
		const cw = Math.min(bw * 0.68, 120);
		const y = (v) => pt + (1 - v / max) * (H - pt - pb);
		const colors = C.colors && C.colors.length > 1 ? C.colors.map(rp_col) : ["var(--data-1)"];
		const every = Math.ceil(rows.length / Math.max(2, Math.floor((W - pl - pr) / 56)));
		let grid = "";
		[0, 0.5, 1].forEach((f) => (grid += `<line x1="${pl}" x2="${W - pr}" y1="${y(f * max)}" y2="${y(f * max)}" class="g"/><text x="${pl - 6}" y="${y(f * max) + 4}" text-anchor="end">${this.report_short(f * max, C.type)}</text>`));
		const bars = rows.map((r, i) => {
			let acc = 0;
			const segs = r.values.map((v, k) => {
				const y0 = y(acc);
				acc += Math.max(0, v || 0);
				return `<rect x="${pl + i * bw + (bw - cw) / 2}" width="${cw}" y="${y(acc)}" height="${Math.max(0, y0 - y(acc))}" rx="${k === r.values.length - 1 ? 3 : 0}" fill="${colors[k % colors.length]}"/>`;
			}).join("");
			const tip = this.report_tip(this.report_label(r.label), r.values.map((v, k) => `${C.names && C.names.length > 1 ? esc(C.names[k]) + ": " : ""}${this.report_fmt(v, C.type)}`));
			const lab = i % every === 0 ? `<text x="${pl + i * bw + bw / 2}" y="${H - 8}" text-anchor="middle">${esc(this.report_label(r.label))}</text>` : "";
			return `<g data-tip="${tip}"><rect x="${pl + i * bw}" y="${pt}" width="${bw}" height="${H - pt - pb}" fill="transparent"/>${segs}${lab}</g>`;
		}).join("");
		const legend = C.names && C.names.length > 1 ? `<div class="rp-chart-legend sq">${C.names.map((n, k) => `<span><i style="background:${colors[k % colors.length]}"></i>${esc(n)}</span>`).join("")}</div>` : "";
		return this.report_card(C.title, C.sub, `<div class="rp-chartwrap"><svg class="rp-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(C.title)}">${grid}${bars}</svg><div class="rp-tip"></div></div>${legend}`);
	},
	report_lines(L) {
		const all = L.series.flatMap((s) => s.values.filter((v) => v != null));
		const n = L.labels.length;
		if (!all.length || n < 2) return "";
		const W = this.report_width(), H = L.height || 260, pl = 52, pr = 14, pt = 12, pb = 28;
		let lo = Math.min(...all), hi = Math.max(...all);
		if (lo >= 0 && L.type !== "float") {
			lo = 0;
			const step = this.report_nice(hi / 4);
			hi = Math.ceil(hi / step) * step || 1;
		} else {
			if (hi === lo) hi = lo + 1;
			const pad = (hi - lo) * 0.08;
			hi += pad;
			lo -= pad;
		}
		const x = (i) => pl + (i * (W - pl - pr)) / (n - 1);
		const y = (v) => pt + (1 - (v - lo) / (hi - lo)) * (H - pt - pb);
		const color = (s, i) => (L.series.length === 1 ? "var(--data-1)" : rp_col(s.color) || RP_SERIES[i % RP_SERIES.length]);
		let grid = "";
		for (let k = 0; k <= 4; k++) {
			const v = lo + ((hi - lo) * k) / 4;
			grid += `<line x1="${pl}" x2="${W - pr}" y1="${y(v)}" y2="${y(v)}" class="g"/><text x="${pl - 6}" y="${y(v) + 4}" text-anchor="end">${this.report_short(v, L.type)}</text>`;
		}
		const step = Math.ceil(n / Math.max(2, Math.floor((W - pl - pr) / 70)));
		const anchor = (i) => (i === 0 ? "start" : i === n - 1 ? "end" : "middle");
		const xl = L.labels.map((l, i) => ((i % step === 0 && n - 1 - i >= step / 2) || i === n - 1 ? `<text x="${x(i)}" y="${H - 8}" text-anchor="${anchor(i)}">${esc(this.report_label(l))}</text>` : "")).join("");
		const paths = L.series.map((s, si) => {
			let d = "", pen = false;
			s.values.forEach((v, i) => {
				if (v == null) return (pen = false);
				d += `${pen ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)} `;
				pen = true;
			});
			return `<path d="${d}" fill="none" stroke="${color(s, si)}" stroke-width="${s.width || (si === 0 ? 2.6 : 2.2)}" stroke-linejoin="round" stroke-linecap="round"/>`;
		}).join("");
		// hover bands: one per x position, tooltip lists every series
		const bw = (W - pl - pr) / (n - 1);
		const bands = L.labels.map((l, i) => `<g data-tip="${this.report_tip(this.report_label(l), L.series.filter((s) => s.values[i] != null).map((s) => `${esc(s.name)}: ${this.report_fmt(s.values[i], L.type)}`))}" class="band"><rect x="${x(i) - bw / 2}" y="${pt}" width="${bw}" height="${H - pt - pb}" fill="transparent"/><line x1="${x(i)}" x2="${x(i)}" y1="${pt}" y2="${H - pb}"/>${L.series.map((s, si) => (s.values[i] == null ? "" : `<circle cx="${x(i)}" cy="${y(s.values[i])}" r="4" fill="#fff" stroke="${color(s, si)}" stroke-width="2"/>`)).join("")}</g>`).join("");
		const legend = L.series.map((s, si) => `<span><i style="background:${color(s, si)}"></i>${esc(s.name)}</span>`).join("");
		return this.report_card(L.title, L.sub, `<div class="rp-chartwrap"><svg class="rp-svg rp-lines" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(L.title)}">${grid}${xl}${paths}${bands}</svg><div class="rp-tip"></div></div><div class="rp-chart-legend">${legend}</div>`);
	},
	report_scatter(S) {
		if (!S.points.length) return "";
		const W = this.report_width(), H = 380, pl = 56, pr = 16, pt = 16, pb = 36;
		const xs = S.points.map((p) => p.x), ys = S.points.map((p) => p.y);
		const xMax = Math.max(...xs, S.x_split) * 1.1 || 1;
		const yMin = Math.min(0, ...ys);
		const yMax = Math.max(...ys, S.y_split) * 1.12 || 1;
		const X = (v) => pl + (v / xMax) * (W - pl - pr);
		const Y = (v) => pt + (1 - (v - yMin) / (yMax - yMin)) * (H - pt - pb);
		const box = { l: pl, r: W - pr, t: pt, b: H - pb };
		const tone = { ok: "#15803d", warn: "#d97706", info: "#2563eb", bad: "#b61f16" };
		const q = S.quads || [];
		const shade = `<rect x="${X(S.x_split)}" y="${pt}" width="${box.r - X(S.x_split)}" height="${Y(S.y_split) - pt}" fill="#ecfdf3"/>
			<rect x="${pl}" y="${Y(S.y_split)}" width="${X(S.x_split) - pl}" height="${box.b - Y(S.y_split)}" fill="#fff2ef" opacity="0.7"/>`;
		const splits = `<line x1="${X(S.x_split)}" x2="${X(S.x_split)}" y1="${pt}" y2="${box.b}" class="s"/><line x1="${pl}" x2="${box.r}" y1="${Y(S.y_split)}" y2="${Y(S.y_split)}" class="s"/>`;
		const quads = `<text x="${pl + 8}" y="${pt + 18}" class="q">${esc(q[0] || "")}</text><text x="${box.r - 8}" y="${pt + 18}" class="q" text-anchor="end">${esc(q[1] || "")}</text>
			<text x="${pl + 8}" y="${box.b - 10}" class="q">${esc(q[2] || "")}</text><text x="${box.r - 8}" y="${box.b - 10}" class="q" text-anchor="end">${esc(q[3] || "")}</text>`;
		const axes = `<text x="${(pl + box.r) / 2}" y="${H - 6}" text-anchor="middle">${esc(S.x_label)}</text>
			<text x="14" y="${(pt + box.b) / 2}" text-anchor="middle" transform="rotate(-90 14 ${(pt + box.b) / 2})">${esc(S.y_label)}</text>`;
		const pts = S.points.map((p) => `<g class="pt" data-pick="${esc(`<b>${esc(p.label)}</b> · ${this.num(p.x, 1)}% · ${this.report_fmt(p.y, S.y_type)} — ${esc(p.tip || "")}`)}"><title>${esc(p.label)}</title><circle cx="${X(p.x)}" cy="${Y(p.y)}" r="6.5" fill="${tone[p.tone] || "#43342f"}" stroke="#fff" stroke-width="2"/></g>`).join("");
		const labels = this.report_place_labels(S.points, X, Y, box).map((lb) => `<text x="${lb.x}" y="${lb.y}" text-anchor="${lb.anchor}" class="p">${esc(lb.text)}</text>`).join("");
		return this.report_card(S.title, S.sub, `<svg class="rp-svg rp-scatter" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(S.title)}">${shade}${splits}${quads}${axes}${pts}${labels}</svg>
			<div class="rp-pick">${esc(S.hint || "")}</div>`);
	},
	// greedy label placement (right, left, above, below), skipping labels that would collide
	report_place_labels(points, X, Y, box) {
		const placed = [
			{ x1: box.l, x2: box.l + 90, y1: box.t, y2: box.t + 26 }, { x1: box.r - 90, x2: box.r, y1: box.t, y2: box.t + 26 },
			{ x1: box.l, x2: box.l + 90, y1: box.b - 24, y2: box.b }, { x1: box.r - 110, x2: box.r, y1: box.b - 24, y2: box.b },
		];
		const hits = (r) => placed.some((q) => r.x1 < q.x2 && r.x2 > q.x1 && r.y1 < q.y2 && r.y2 > q.y1)
			|| points.some((p) => { const px = X(p.x), py = Y(p.y); return px > r.x1 - 4 && px < r.x2 + 4 && py > r.y1 - 4 && py < r.y2 + 4; });
		const out = [];
		[...points].sort((a, b) => b.y - a.y).forEach((p) => {
			const px = X(p.x), py = Y(p.y), w = p.label.length * 6.1;
			const c = [
				{ x: px + 10, y: py + 4, anchor: "start", r: { x1: px + 10, x2: px + 10 + w, y1: py - 8, y2: py + 6 } },
				{ x: px - 10, y: py + 4, anchor: "end", r: { x1: px - 10 - w, x2: px - 10, y1: py - 8, y2: py + 6 } },
				{ x: px, y: py - 12, anchor: "middle", r: { x1: px - w / 2, x2: px + w / 2, y1: py - 24, y2: py - 9 } },
				{ x: px, y: py + 20, anchor: "middle", r: { x1: px - w / 2, x2: px + w / 2, y1: py + 8, y2: py + 23 } },
			].filter((k) => k.r.x1 >= box.l && k.r.x2 <= box.r && k.r.y1 >= box.t - 4 && k.r.y2 <= box.b + 4).find((k) => !hits(k.r));
			if (c) {
				placed.push(c.r);
				out.push({ text: p.label, x: c.x, y: c.y, anchor: c.anchor });
			}
		});
		return out;
	},
	report_cell(t, v, i) {
		const type = t.types[i];
		if (type === "badge") return v ? `<span class="rp-badge ${esc((t.badges || {})[v] || t.badge_default || "")}">${esc(v)}</span>` : "";
		if (v == null || v === "") return "";
		if (type === "sbar") return `<span class="rp-cellbar"><span class="rp-bar"><i class="${v < 0 ? "bad" : ""}" style="width:${Math.min(100, Math.abs(v) * 2)}%"></i></span><b class="${v < 0 ? "down" : "up"}">${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.round(Math.abs(v))}%</b></span>`;
		if (type === "score") return `<span class="rp-cellbar"><span class="rp-bar" style="width:80px"><i class="${v > 70 ? "bad" : v > 45 ? "warn" : ""}" style="width:${Math.min(100, v)}%"></i></span><b>${this.num(v)}</b>${v > 70 ? icon("alert", "rp-risk") : ""}</span>`;
		const txt = this.report_fmt(v, type);
		const ic = (t.icons || {})[i];
		if (ic) return `<span class="rp-cellic">${icon(ic)}${txt}</span>`;
		const thr = (t.bad_above || {})[i];
		if (thr != null && v > thr) return `<b class="down">${txt}</b>`;
		if (t.neg_red && type === "currency" && v < 0) return `<span class="neg">${txt}</span>`;
		if (type === "spct") return `<span class="${v < 0 ? "down" : "up"}">${txt}</span>`;
		return txt;
	},
	async load_report() {
		const [from_date, to_date] = this.report_range();
		const $b = this.$root.find(".rp-rbody");
		$b.html(`<div class="rp-empty">${__("Loading...")}</div>`);
		const args = { report: this._rp.key, from_date, to_date };
		const fv = this._rp.fv[this._rp.key];
		if (fv && Object.keys(fv).length) args.filters = JSON.stringify(fv);
		// filters can change quickly: only the latest request is drawn. The old report is dropped right away so a
		// window resize cannot redraw it over "Loading..." (the screen would show one period with another selected).
		const seq = (this._rp_seq = (this._rp_seq || 0) + 1);
		this._report = null;
		this.report_bell([]);
		let r;
		try {
			r = await this.call("reports.get_report", args, false);
		} catch (e) {
			if (seq !== this._rp_seq) return;
			$b.html(`<div class="rp-empty" style="padding:32px;text-align:center"><p><b>${__("This report could not be loaded.")}</b></p>
				<p class="rp-muted">${esc(this.server_error(e))}</p><button class="rp-btn" data-rp="retry">${__("Try again")}</button></div>`);
			return;
		}
		if (seq !== this._rp_seq) return;
		this._report = r;
		this.render_report(r);
	},
	// readable message from a failed frappe.call (server exception, timeout, no connection)
	server_error(e) {
		try {
			const msgs = JSON.parse((e && e._server_messages) || "[]").map((m) => {
				const x = JSON.parse(m);
				return $("<div>").html(x.message || x).text();
			});
			if (msgs.length) return msgs.join(" ");
		} catch (err) {
			/* not JSON: fall through */
		}
		if (e && e.exc_type) return e.exc_type;
		if (e && e.status) return __("Server error {0}. Please try a shorter period or try again.", [e.status]);
		return __("Check the connection and try again.");
	},
	// header bell: how many insights the open report has
	report_bell(list) {
		const n = (list || []).length;
		this.$root.find(".rp-rbell").toggleClass("has", n > 0).find(".rp-belln").text(n || "");
		if (this.$root.find(".rp-drawer").length) this.report_drawer(false);
	},
	// insights of the open report in a panel that slides in from the right
	report_drawer(open) {
		let $d = this.$root.find(".rp-drawer");
		if (!$d.length && !open) return;
		if (!$d.length) {
			this.$root.append(`<div class="rp-drawer-bg"></div><aside class="rp-drawer" role="dialog" aria-label="${__("Insights")}">
				<div class="rp-drawer-h"><b>${icon("bell")} ${__("Insights")}</b><button class="rp-btn ghost icon" data-dx title="${__("Close")}">${icon("x")}</button></div>
				<div class="rp-drawer-b"></div></aside>`);
			$d = this.$root.find(".rp-drawer");
			const close = () => {
				$(document).off("keydown.rpdrawer");
				this.$root.find(".rp-drawer, .rp-drawer-bg").remove();
			};
			this.$root.find(".rp-drawer-bg").on("click", close);
			$d.on("click", "[data-dx]", close);
			$(document).off("keydown.rpdrawer").on("keydown.rpdrawer", (e) => {
				if (e.key === "Escape") close(); // never return false here: it would block every key on the page
			});
			requestAnimationFrame(() => this.$root.find(".rp-drawer, .rp-drawer-bg").addClass("open"));
		}
		const r = this._report;
		const list = (r && r.insights) || [];
		$d.find(".rp-drawer-b").html(r ? `<p class="rp-muted" style="margin:0 0 12px">${esc(r.title)} · ${esc(this.d(r.from_date))} - ${esc(this.d(r.to_date))}</p>
			${list.length ? list.map((x) => `<div class="rp-insight">${icon("bell")}<span>${esc(x)}</span></div>`).join("") : `<div class="rp-empty">${__("Nothing to flag for this period")}</div>`}`
			: `<div class="rp-empty">${__("Loading...")}</div>`);
	},
	render_report(r) {
		const $b = this.$root.find(".rp-rbody");
		const fmt = (v, t) => this.report_fmt(v, t);
		const meta = (this._rp_list || []).find((x) => x.key === r.report) || {};
		const head = `<div class="rp-rhead"><div class="grow"><h2>${esc(r.title)}</h2>${meta.desc ? `<p>${esc(meta.desc)}</p>` : ""}</div>
			<div class="rp-rmeta"><span class="rp-rdates">${esc(this.d(r.from_date))} – ${esc(this.d(r.to_date))}</span>${r.filter_text ? `<span class="rp-rfilt">${esc(r.filter_text)}</span>` : ""}${meta.hint ? `<span class="rp-badge info">${esc(meta.hint)}</span>` : ""}</div></div>`;
		const finding = r.finding ? `<p class="rp-finding">${esc(r.finding)}</p>` : "";
		const kpis = (r.kpis || []).map((k) => `<div class="rp-kpi ${k.type === "text" ? "txt" : ""}"><small>${esc(k.label)}</small><b title="${fmt(k.value, k.type)}">${k.value == null ? "-" : fmt(k.value, k.type)}</b>
			${k.delta != null ? `<span class="d ${k.delta >= 0 ? "up" : "down"}">${k.delta >= 0 ? "+" : ""}${this.num(k.delta, 1)}% ${esc(k.delta_label || __("vs previous period"))}</span>` : ""}
			${k.sub ? `<span class="d ${esc(k.tone || "")}">${esc(k.sub)}</span>` : ""}</div>`).join("");
		// insights live behind the header bell (they pushed the charts down); see report_drawer
		this.report_bell(r.insights);
		const chart = (c) => {
			const rows = (c.rows || []).filter((x) => x.value != null);
			if (!rows.length) return "";
			const max = Math.max(...rows.map((x) => Math.abs(x.value)), 1);
			const vertical = !c.horizontal && (rows.length > 8 || /day|hour/i.test(c.title));
			const val = (v) => (c.type ? fmt(v, c.type) : c.count ? this.num(v) : this.fmt(v));
			const pct = (v) => Math.max(0, (Math.abs(v) / max) * 100);
			return this.report_card(c.title, c.sub, vertical
				? `<div class="rp-vbars">${rows.map((x) => `<div class="rp-vbar"><em>${esc(x.label)}: ${val(x.value)}</em><i style="height:${pct(x.value)}%"></i><span>${esc(this.report_label(x.label))}</span></div>`).join("")}</div>`
				: `<div class="rp-hbars">${rows.map((x) => `<div class="rp-hbar"><span class="l" title="${esc(x.label)}">${esc(x.label)}</span><span class="t"><i class="${esc(x.tone || c.tone || "")}" style="width:${pct(x.value)}%"></i></span><b class="rp-num">${val(x.value)}</b></div>`).join("")}</div>`);
		};
		const left = (type) => ["text", "datetime", "date", "badge", "sbar", "score"].includes(type);
		const table = (t) => this.report_card(t.title, t.sub || `${t.rows.length} ${__("rows")}`, t.rows.length
			? `<div style="overflow:auto;max-height:${t.row_cls ? "none" : "520px"};margin:-16px"><table class="rp-tbl ${esc(t.cls || "")}"><thead><tr>${t.columns.map((c, i) => `<th class="${left(t.types[i]) ? "" : "r"}">${esc(c)}</th>`).join("")}</tr></thead><tbody>
				${t.rows.map((row, ri) => `<tr class="${esc((t.row_cls || [])[ri] || "")}">${row.map((v, i) => `<td class="${left(t.types[i]) ? "" : "r"}${["date", "datetime"].includes(t.types[i]) ? " nw" : ""}">${this.report_cell(t, v, i)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
			: `<div class="rp-empty" style="padding:24px">${__("No data for this period")}</div>`);
		const charts = (r.charts || []).map(chart);
		const tables = (r.tables || []).map(table);
		// "tables-first": the first table (e.g. the P&L statement) comes right after the KPIs, before the charts
		const lead = r.layout === "tables-first" ? tables.shift() || "" : "";
		const pair = r.layout === "grid-2" && charts.length && tables.length ? `<div class="rp-grid-2">${charts.shift()}${tables.shift()}</div>` : "";
		const actions = (r.actions || []).length ? this.report_card(__("What to do"), "", `<div class="rp-actions">${r.actions.map((x) => `<div class="rp-action"><span class="ico">${icon(r.actions_icon || "clock")}</span><span>${esc(x)}</span></div>`).join("")}</div>`) : "";
		const note = r.note ? `<p class="rp-rnote">${icon("info")}${esc(r.note)}</p>` : "";
		$b.html(`${head}${finding}${kpis ? `<div class="rp-kpis">${kpis}</div>` : ""}${lead}
			${(r.scatter || []).map((s) => this.report_scatter(s)).join("")}${(r.heatmaps || []).map((h) => this.report_heatmap(h)).join("")}
			${(r.columns || []).map((c) => this.report_columns(c)).join("")}${(r.lines || []).map((l) => this.report_lines(l)).join("")}
			${pair}${charts.join("")}${tables.join("")}${actions}${note}`);
	},
	export_report() {
		const r = this._report;
		if (!r) return;
		const num = (v) => (v == null ? "" : typeof v === "number" ? +v.toFixed(4) : v);
		const rows = [[r.title, r.outlet, r.from_date, r.to_date], ...(r.filter_text ? [[r.filter_text]] : []), []];
		if (r.finding) rows.push([r.finding], []);
		(r.kpis || []).forEach((k) => rows.push([k.label, num(k.value), k.sub || ""]));
		if ((r.insights || []).length) rows.push([], ...r.insights.map((x) => [x]));
		(r.heatmaps || []).forEach((h) => {
			rows.push([], [h.title], ["", ...h.cols]);
			h.rows.forEach((x) => rows.push([x.label, ...x.cells.map((c) => (c && c.v != null ? num(c.v) : ""))]));
		});
		(r.columns || []).forEach((c) => {
			rows.push([], [c.title], ["", ...(c.names || [])]);
			c.rows.forEach((x) => rows.push([x.label, ...x.values.map(num)]));
		});
		(r.lines || []).forEach((l) => {
			rows.push([], [l.title], ["", ...l.series.map((s) => s.name)]);
			l.labels.forEach((lab, i) => rows.push([lab, ...l.series.map((s) => num(s.values[i]))]));
		});
		(r.charts || []).forEach((c) => {
			rows.push([], [c.title]);
			(c.rows || []).forEach((x) => rows.push([x.label, num(x.value)]));
		});
		(r.tables || []).forEach((t) => {
			rows.push([], [t.title], t.columns);
			t.rows.forEach((x) => rows.push(x.map(num)));
		});
		if ((r.actions || []).length) rows.push([], [__("What to do")], ...r.actions.map((x) => [x]));
		const slug = String(r.report).replace(/[^0-9A-Za-z]+/g, "_").replace(/^_|_$/g, "").toLowerCase();
		this.csv_download(`${slug}_${r.from_date}_${r.to_date}.csv`, rows);
	},
	print_report() {
		const r = this._report;
		if (!r) return;
		const w = window.open("", "_blank");
		if (!w) return this.toast(__("Allow pop-ups to print reports"));
		// on paper there is no bell: print the insights under the KPIs' heading block
		const ins = (r.insights || []).length ? `<div class="rp-insights">${r.insights.map((x) => `<div class="rp-insight">${icon("bell")}<span>${esc(x)}</span></div>`).join("")}</div>` : "";
		const $copy = $("<div>").html(this.$root.find(".rp-rbody").html());
		$copy.find(".rp-rhead").after(ins);
		const body = $copy.html();
		w.document.write(`<html><head><meta charset="utf-8"><title>${esc(r.title)}</title><link rel="stylesheet" href="/assets/restaurant_pos/css/rpos.css?v=${window.RPOS_V}">${(window.RP_THEME_CSS || []).map((h) => `<link rel="stylesheet" href="${h}?v=${window.RPOS_V}">`).join("")}
			<style>body{background:#fff;padding:20px;font-family:Inter,sans-serif}.rpos-print{position:static;display:block}</style></head>
			<body><div class="rpos rpos-print"><h2>${esc(r.outlet)} · ${esc(r.title)}</h2>${body}</div><script>setTimeout(()=>print(),600)<\/script></body></html>`);
		w.document.close();
	},

	// ================================================================== settings (Admin)
	async go_settings() {
		const $c = this.shell("settings", __("Settings"), this.outlet_sub());
		const s = await this.call("backoffice.get_settings_admin", {}, false);
		const o = s.outlet;
		const st = s.settings;
		const chk = (cls, v, label) => `<label class="rp-check"><input type="checkbox" class="${cls}" ${v ? "checked" : ""}> ${label}</label>`;
		const inp = (cls, v, label, type = "text", extra = "") => `<div class="rp-field"><label>${label}</label><input class="rp-input ${cls}" type="${type}" value="${esc(v == null ? "" : v)}" ${extra}></div>`;
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-setgrid" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:16px;align-items:start">
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("home")} ${__("Outlet")}</h3></div><div class="rp-card-b">
				${s.outlets.length > 1 ? `<div class="rp-field"><label>${__("Working in outlet")}</label><select class="rp-input s-outlet">${s.outlets.map((x) => `<option value="${esc(x.name)}" ${x.name === o.name ? "selected" : ""}>${esc(x.outlet_name)} (${esc(x.company)})</option>`).join("")}</select></div>` : ""}
				<p class="rp-muted">${esc(o.outlet_name)} · ${esc(o.company)} · ${esc(o.currency)}</p>
				${inp("s-ar ar", o.outlet_name_ar, __("Outlet name (Arabic)"))}
				${inp("s-addr", o.address, __("Address"))}
				<div class="rp-grid2">${inp("s-phone", o.phone, __("Phone"))}${inp("s-vat", o.vat_number, __("VAT number (15 digits)"))}</div>
				${inp("s-cr", o.cr_number, __("Commercial registration (CR)"))}
				<div class="rp-grid2">${inp("s-lat", o.latitude || "", __("Latitude"), "number", 'step="any" min="-90" max="90" placeholder="24.7136"')}${inp("s-lng", o.longitude || "", __("Longitude"), "number", 'step="any" min="-180" max="180" placeholder="46.6753"')}</div>
				<p class="rp-muted" style="margin-top:-6px;font-size:12px">${__("Used for prayer times in the reports. Leave empty for Riyadh.")}</p>
				<div class="rp-field"><label>${__("Bill footer")}</label><textarea class="rp-input s-foot" rows="2">${esc(o.bill_footer || "")}</textarea></div>
			</div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("receipt")} ${__("Billing and printing")}</h3></div><div class="rp-card-b">
				<div class="rp-field"><label>${__("Receipt printer width")}</label><select class="rp-input s-pw"><option ${o.print_width === "80mm" ? "selected" : ""}>80mm</option><option ${o.print_width === "58mm" ? "selected" : ""}>58mm</option></select></div>
				${chk("s-apk", o.auto_print_kot, __("Print kitchen tickets automatically"))}
				${chk("s-clean", o.table_cleaning_after_payment, __("Mark table as Cleaning after payment"))}
				${chk("s-round", o.disable_rounding, __("No rounding on bills (show halalas)"))}
			</div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("lock")} ${__("POS rules")}</h3></div><div class="rp-card-b">
				${chk("s-shift", st.require_shift, __("Cashiers must open a shift before taking payments"))}
				${chk("s-void", st.void_needs_manager_pin, __("Voiding a sent item needs manager approval"))}
				${chk("s-reprint", st.reprint_needs_manager_pin, __("Reprinting a paid bill needs manager approval"))}
				<div class="rp-grid2">${inp("s-maxd", st.max_discount_without_pin, __("Max discount % without approval"), "number", 'min="0" max="100"')}${inp("s-late", st.kot_delay_minutes, __("Kitchen ticket late after (min)"), "number", 'min="1"')}</div>
				${chk("s-qr", st.qr_ordering, __("QR menu: guests can order from the table (print the codes in Masters > Table QR codes)"))}
				${chk("s-qracc", st.qr_orders_need_accept, __("Guest QR orders wait for staff to accept them"))}
				${chk("s-loy", st.auto_enroll_loyalty, __("Named customers join the outlet's loyalty program automatically"))}
				${chk("s-qc", st.qc_on_receipt, __("Quality check when receiving goods (temperature, days of life left, rejections)"))}
				${chk("s-blind", st.blind_stock_count, __("Blind stock counts: counters do not see the system quantity"))}
				<div class="rp-grid2">${inp("s-cal", st.count_approval_limit, __("Stock count variance a Manager can approve (0 = Admin only)"), "number", 'min="0" step="any"')}${inp("s-exw", st.expiry_warn_days ?? 3, __("Warn about expiry (days ahead)"), "number", 'min="0"')}</div>
				${"invoice_match" in st ? `${chk("s-im", st.invoice_match, __("Match supplier invoices with the order and the delivery before posting them (3-way match)"))}
				<div class="rp-grid3">${inp("s-mqt", st.match_qty_tolerance || 0, __("Invoice quantity tolerance %"), "number", 'min="0" step="any"')}${inp("s-mrt", st.match_rate_tolerance || 0, __("Invoice price tolerance %"), "number", 'min="0" step="any"')}${inp("s-pap", st.price_alert_percent ?? 10, __("Price alert above recent average %"), "number", 'min="0" step="any"')}</div>` : ""}
				${chk("s-fb", st.feedback_on_receipt, __("Print a feedback QR on paid receipts (guests rate their visit; 2 stars or less opens a complaint)"))}
			</div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("truck")} ${__("Purchasing")}</h3></div><div class="rp-card-b">
				${inp("s-pvat", o.purchase_tax_rate, __("Default purchase VAT %"), "number", 'min="0" step="any"')}
				${chk("s-pr", o.post_purchase_receipt, __("Update stock when goods are received"))}
				${chk("s-pi", o.post_purchase_invoice, __("Post the supplier's Purchase Invoice (payable and input VAT) with each receipt"))}
				${chk("s-consume", st.consume_stock_on_sale, __("Take recipe ingredients out of stock on every sale"))}
				${"auto_86_by_stock" in st ? `${chk("s-86", st.auto_86_by_stock, __("Show a dish as sold out when the store cannot make one more plate (from its recipe)"))}
				${inp("s-86low", st.low_stock_plates, __("Warn on the POS when fewer plates are left than"), "number", 'min="0" step="1"')}` : ""}
			</div></div>
			${(window.RP_SETTINGS || []).filter((x) => x.key in st).map((x) => `<div class="rp-card"><div class="rp-card-h"><h3>${icon(x.icon || "sliders")} ${esc(x.title)}</h3></div><div class="rp-card-b">${x.html(st, inp, chk)}</div></div>`).join("")}
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("bag")} ${__("Delivery platforms")}</h3></div><div class="rp-card-b">
				<p class="rp-muted" style="margin-top:0">${__("Commission and fees per delivery platform.")}</p>
				<datalist id="rp-plat-list">${(s.platform_candidates || []).map((x) => `<option value="${esc(x)}">`).join("")}</datalist>
				<table class="rp-tbl s-plats"><thead><tr><th>${__("Platform (customer)")}</th><th class="r">${__("Commission %")}</th><th class="r">${__("Promo %")}</th><th class="r">${__("Fees / order")}</th><th></th></tr></thead><tbody></tbody></table>
				<button class="rp-btn sm" data-st="addplat" style="margin-top:10px">${icon("plus")} ${__("Add platform")}</button>
			</div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("users")} ${__("Workforce cost")}</h3></div><div class="rp-card-b">
				<p class="rp-muted" style="margin-top:0">${__("Employer rates used in labor cost reports.")}</p>
				<div class="rp-grid2">${inp("s-gsa", st.gosi_saudi_percent, __("GOSI employer % (Saudi)"), "number", 'min="0" max="100" step="any"')}${inp("s-gex", st.gosi_expat_percent, __("GOSI employer % (expat)"), "number", 'min="0" max="100" step="any"')}</div>
				${inp("s-levy", st.expat_levy, __("Expat levy per worker per month"), "number", 'min="0" step="any"')}
			</div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("star")} ${__("Saudi restaurant setup")}</h3></div><div class="rp-card-b">
				<p class="rp-muted">${__("Creates the company, VAT, payment methods, menu, floors, suppliers and raw materials. Safe to run again.")}</p>
				<p>${s.demo_setup_done ? `<span class="rp-badge ok">${__("Done")}</span>` : `<span class="rp-badge warn">${__("Not run yet")}</span>`}</p>
				<button class="rp-btn" data-st="saudi">${icon("refresh")} ${__("Run Saudi setup")}</button><pre class="rp-log s-log" style="display:none;margin-top:12px"></pre>
			</div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("chart")} ${__("Demo data")}</h3></div><div class="rp-card-b">
				<p class="rp-muted">${__("Adds 30 days of sample sales, tickets and purchases to this outlet. No invoices or accounting entries are created.")}</p>
				<p class="s-demo-st rp-muted"></p>
				<div class="rp-toolbar"><button class="rp-btn primary" data-st="demo-load">${icon("download")} ${__("Load demo data")}</button>
				<button class="rp-btn danger" data-st="demo-clear">${icon("trash")} ${__("Remove demo data")}</button></div>
			</div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("truck")} ${__("Online orders")}</h3></div><div class="rp-card-b rp-online-set"><p class="rp-muted">${__("Loading...")}</p></div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("clock")} ${__("Reservations (Eat App)")}</h3></div><div class="rp-card-b rp-eatapp-set"><p class="rp-muted">${__("Loading...")}</p></div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("moon")} ${__("Prayer times: dip and bounce")}</h3></div><div class="rp-card-b">
				<p class="rp-muted">${__("Umm al-Qura times for this outlet's location, cached for offline use.")}</p>
				${chk("s-pa", st.prayer_automation == null ? 1 : st.prayer_automation, __("Prayer-time automation"))}
				<div class="rp-grid3">${inp("s-ppre", st.pre_prayer_minutes || 15, __("Prep mode before adhan (min)"), "number", 'min="0"')}${inp("s-pwin", st.prayer_window_minutes || 20, __("Prayer window after adhan (min)"), "number", 'min="5"')}${inp("s-pbn", st.bounce_minutes || 25, __("Rush after prayer (min)"), "number", 'min="0"')}</div>
				${chk("s-phold", st.hold_delivery_in_prayer == null ? 1 : st.hold_delivery_in_prayer, __("Hold new delivery tickets during prayer, fire them after"))}
				<div class="rp-grid2">${inp("s-pbat", st.fire_batch_size || 3, __("Tickets per batch"), "number", 'min="1"')}${inp("s-pstg", st.fire_stagger_minutes || 2, __("Minutes between batches"), "number", 'min="1"')}</div>
				<button class="rp-btn" data-st="prayer-refresh">${icon("refresh")} ${__("Refresh prayer times now")}</button><pre class="rp-log s-plog" style="display:none;margin-top:12px"></pre>
			</div></div>
		</div><div style="position:sticky;bottom:0;padding:14px 0;text-align:end"><button class="rp-btn primary big" data-st="save">${icon("check")} ${__("Save settings")}</button></div></div>`);
		this.enhance_settings && this.enhance_settings($c);
		this.render_online_settings && this.render_online_settings($c.find(".rp-online-set"));
		this.render_eatapp_settings && this.render_eatapp_settings($c.find(".rp-eatapp-set"));
		const v = (cls) => $c.find(cls).val();
		const c = (cls) => ($c.find(cls).is(":checked") ? 1 : 0);
		const plat_row = (p = {}) => `<tr><td><input class="p-c" list="rp-plat-list" value="${esc(p.customer || "")}" style="width:100%;text-align:start" placeholder="${__("Customer")}"></td>
			<td class="r"><input class="p-com" type="number" min="0" max="100" step="any" value="${esc(p.commission_percent || 0)}"></td>
			<td class="r"><input class="p-pro" type="number" min="0" max="100" step="any" value="${esc(p.promo_percent || 0)}"></td>
			<td class="r"><input class="p-fee" type="number" min="0" step="any" value="${esc(p.cost_per_order || 0)}"></td>
			<td class="r"><button class="rp-btn sm" data-st="delplat" title="${__("Remove")}">${icon("trash")}</button></td></tr>`;
		$c.find(".s-plats tbody").html((o.delivery_platforms || []).map(plat_row).join(""));
		$c.on("click", "[data-st=addplat]", () => $c.find(".s-plats tbody").append(plat_row()));
		$c.on("click", "[data-st=delplat]", (e) => $(e.currentTarget).closest("tr").remove());
		$c.on("change", ".s-outlet", async (e) => {
			await this.call("switch_outlet", { outlet: e.target.value });
			this.floor = null;
			await this.load_boot(true);
			this.toast(__("Switched outlet"));
			this.go_settings();
		});
		$c.on("click", "[data-st=save]", async () => {
			await this.call("backoffice.save_settings_admin", {
				outlet: {
					outlet_name_ar: v(".s-ar"), address: v(".s-addr"), phone: v(".s-phone"), vat_number: v(".s-vat"), cr_number: v(".s-cr"), bill_footer: v(".s-foot"),
					print_width: v(".s-pw"), auto_print_kot: c(".s-apk"),
					table_cleaning_after_payment: c(".s-clean"), disable_rounding: c(".s-round"), purchase_tax_rate: v(".s-pvat"), post_purchase_receipt: c(".s-pr"), post_purchase_invoice: c(".s-pi"),
					latitude: v(".s-lat"), longitude: v(".s-lng"),
					delivery_platforms: $c.find(".s-plats tbody tr").toArray().map((tr) => ({
						customer: $(tr).find(".p-c").val(), commission_percent: $(tr).find(".p-com").val(),
						promo_percent: $(tr).find(".p-pro").val(), cost_per_order: $(tr).find(".p-fee").val(),
					})).filter((p) => (p.customer || "").trim()),
				},
				settings: { qr_ordering: c(".s-qr"), qr_orders_need_accept: c(".s-qracc"), auto_enroll_loyalty: c(".s-loy"), feedback_on_receipt: c(".s-fb"), qc_on_receipt: c(".s-qc"), blind_stock_count: c(".s-blind"), count_approval_limit: v(".s-cal"), expiry_warn_days: v(".s-exw"), ...($c.find(".s-im").length ? { invoice_match: c(".s-im"), match_qty_tolerance: v(".s-mqt"), match_rate_tolerance: v(".s-mrt"), price_alert_percent: v(".s-pap") } : {}), consume_stock_on_sale: c(".s-consume"), ...($c.find(".s-86").length ? { auto_86_by_stock: c(".s-86"), low_stock_plates: v(".s-86low") } : {}), require_shift: c(".s-shift"), void_needs_manager_pin: c(".s-void"), reprint_needs_manager_pin: c(".s-reprint"), max_discount_without_pin: v(".s-maxd"), kot_delay_minutes: v(".s-late"),
					gosi_saudi_percent: v(".s-gsa"), gosi_expat_percent: v(".s-gex"), expat_levy: v(".s-levy"),
					prayer_automation: c(".s-pa"), pre_prayer_minutes: v(".s-ppre"), prayer_window_minutes: v(".s-pwin"), bounce_minutes: v(".s-pbn"),
					hold_delivery_in_prayer: c(".s-phold"), fire_batch_size: v(".s-pbat"), fire_stagger_minutes: v(".s-pstg"),
					// cards added by other files (window.RP_SETTINGS: { key, title, icon, html(st, inp, chk), read(c, v) })
					...Object.assign({}, ...(window.RP_SETTINGS || []).filter((x) => x.key in st).map((x) => x.read(c, v))) },
			});
			await this.load_boot(true);
			this.toast(__("Settings saved"));
		});
		this.call("demo_data.demo_status", {}, false).then((r) => $c.find(".s-demo-st").text(r.bills ? __("{0} demo bills and {1} open demo orders are loaded.", [r.bills, r.orders]) : __("No demo data loaded."))).catch(() => {});
		$c.on("click", "[data-st=prayer-refresh]", async () => {
			const log = await this.call("prayer.refresh_now", {});
			$c.find(".s-plog").show().text((log || []).join("\n"));
			await this.load_boot(true);
		});
		$c.on("click", "[data-st=demo-load]", async () => {
			if (!(await this.confirm(__("Load 30 days of demo data into {0}? It runs in the background and takes 2-4 minutes.", [this.boot.outlet.outlet_name])))) return;
			await this.call("demo_data.start_load", { days: 30 });
			this.toast(__("Loading demo data in the background. You will get a message when it is ready."));
		});
		$c.on("click", "[data-st=demo-clear]", async () => {
			if (!(await this.confirm(__("Remove all demo data? Real orders and bills are not touched.")))) return;
			const n = await this.call("demo_data.start_clear", {});
			this.toast(__("Removed {0} demo records", [n]));
			this.go_settings();
		});
		$c.on("click", "[data-st=saudi]", async () => {
			if (!(await this.confirm(__("Run the Saudi restaurant setup now? It adds a SAR company, menu, floors and purchasing data where missing.")))) return;
			const log = await this.call("backoffice.run_saudi_setup", {});
			$c.find(".s-log").show().text((log || []).join("\n"));
			await this.load_boot(true);
			this.toast(__("Saudi setup finished"));
		});
	},
};
})();
