// Restaurant POS portal: back-office screens, mixed into the RPOS class (see page/rpos/rpos.js).
// Floor editor, users, menu, material requests, purchasing, reports, settings.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
window.RPOSBack = {
	// ================================================================== helpers
	date_in(cls, val) {
		return `<input type="date" class="rp-input ${cls}" value="${esc(val || "")}" style="width:auto">`;
	},
	badge_for(status) {
		const map = { Pending: "warn", Approved: "info", Ordered: "info", Received: "ok", Rejected: "bad", Cancelled: "", Draft: "", Paid: "ok", Open: "warn", Closed: "" };
		return `<span class="rp-badge ${map[status] || ""}">${esc(__(status))}</span>`;
	},
	seg_html(options, cur, attr) {
		return `<div class="rp-seg">${options.map(([v, l]) => `<button class="${cur === v ? "on" : ""}" ${attr}="${esc(v)}">${l}</button>`).join("")}</div>`;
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
			m.$.find("[data-sh]").each((i, el) => el.classList.toggle("on", el.dataset.sh === shape));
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
	async go_users() {
		const $c = this.shell("users", __("Users"), __("Admin, Manager and Staff logins for this POS"),
			`<button class="rp-btn primary" data-u="new">${icon("plus")} ${__("Add user")}</button>`);
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-users"></div></div>`);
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
				<div class="f-duty"><div class="rp-label">${__("Staff duty")}</div><div class="rp-types">${duties.map(([v, l, d]) => `<button class="rp-type" data-d="${v}"><b>${l}</b><small>${d}</small></button>`).join("")}</div></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Full name")}</label><input class="f-name" value="${esc(s.staff_name || "")}"></div>
				<div class="rp-field"><label>${__("Login email")}</label><input class="f-email" type="email" autocomplete="off" value="${esc(s.user || "")}" ${s.user ? "disabled" : ""} placeholder="name@restaurant.com"></div></div>
				<div class="rp-grid2"><div class="rp-field"><label>${s.user ? __("New password (leave blank to keep)") : __("Password (min 6 characters)")}</label><input class="f-pass" type="password" autocomplete="new-password"></div>
				${admin && outlets.length > 1 ? `<div class="rp-field"><label>${__("Outlet")}</label><select class="f-outlet">${outlets.map((o) => `<option value="${esc(o.name)}" ${(s.outlet || this.boot.outlet.name) === o.name ? "selected" : ""}>${esc(o.outlet_name)}</option>`).join("")}</select></div>` : "<div></div>"}</div>
				${s.name ? `<label class="rp-check"><input type="checkbox" class="f-en" ${s.enabled ? "checked" : ""}> ${__("Active (can log in)")}</label>` : ""}`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Save user")}</button>`,
		});
		const mark = () => {
			m.$.find("[data-t]").each((i, el) => el.classList.toggle("on", el.dataset.t === type));
			m.$.find("[data-d]").each((i, el) => el.classList.toggle("on", el.dataset.d === duty));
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
			});
			m.close(true);
			this.toast(__("Saved. They can log in at {0}", [window.location.origin + "/login"]));
			this.go_users();
		});
	},

	// ================================================================== menu (Admin edits, Manager toggles availability)
	async go_menu() {
		const admin = this.is_admin();
		const $c = this.shell("menu", __("Menu"), __("{0} dishes", [this.boot.items.length]),
			admin ? `<button class="rp-btn" data-mn="cats">${icon("layers")} ${__("Categories")}</button><button class="rp-btn primary" data-mn="new">${icon("plus")} ${__("Add dish")}</button>` : "");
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
			$c.find(".rp-mlist").html(list.length
				? `<table class="rp-tbl"><thead><tr><th></th><th>${__("Dish")}</th><th>${__("Category")}</th><th>${__("Station")}</th><th class="r">${__("kcal")}</th><th class="r">${__("Price")}</th><th>${__("Status")}</th></tr></thead><tbody>
					${list.map((i) => `<tr class="${admin ? "click" : ""}" data-mi="${esc(i.name)}">
						<td>${i.image ? `<img class="thumb" src="${esc(i.image)}" loading="lazy" alt="">` : `<span class="thumb"></span>`}</td>
						<td><b>${esc(i.item_name)}</b>${i.is_signature ? ` <span class="rp-badge warn">${__("Signature")}</span>` : ""}${i.item_name_ar ? `<div class="ar rp-muted" style="text-align:left">${esc(i.item_name_ar)}</div>` : ""}</td>
						<td>${esc(catname(i.category))}</td><td class="rp-muted">${esc(i.station || "")}</td><td class="r">${i.calories || ""}</td>
						<td class="r"><b>${this.fmt(i.rate)}</b></td>
						<td>${i.disabled ? `<span class="rp-badge">${__("Hidden")}</span>` : `<button class="rp-btn sm" data-av="${esc(i.name)}">${i.available ? `<span class="rp-badge ok">${__("Available")}</span>` : `<span class="rp-badge bad">${__("Sold out")}</span>`}</button>`}</td></tr>`).join("")}</tbody></table>`
				: `<div class="rp-empty">${icon("book")}${__("No dishes found")}</div>`);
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
		}
	},
	dish_form(d) {
		const data = this._menu;
		let image = d.image || "";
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
				${d.name ? `<label class="rp-check"><input type="checkbox" class="f-dis" ${d.disabled ? "checked" : ""}> ${__("Hide from the POS menu")}</label>` : ""}`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Save dish")}</button>`,
		});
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
				},
			});
			m.close(true);
			this.toast(__("Dish saved"));
			await this.load_boot(true);
			this.go_menu();
		});
	},
	categories_form() {
		const data = this._menu;
		const m = this.modal({
			title: __("Menu categories"),
			wide: true,
			body: `<table class="rp-tbl"><thead><tr><th>${__("Order")}</th><th>${__("Name")}</th><th>${__("Arabic")}</th><th>${__("Station")}</th><th>${__("Colour")}</th><th></th></tr></thead><tbody>
				${data.categories.map((c) => `<tr data-c="${esc(c.name)}"><td><input class="c-ord" type="number" value="${esc(c.sort_order || 0)}" style="width:64px"></td><td><b>${esc(c.category_name)}</b></td>
					<td><input class="c-ar ar" value="${esc(c.category_name_ar || "")}" style="width:150px;text-align:right"></td>
					<td><select class="c-st">${["", ...data.stations].map((s) => `<option value="${esc(s)}" ${c.default_station === s ? "selected" : ""}>${esc(s || "-")}</option>`).join("")}</select></td>
					<td><input class="c-col" type="color" value="${esc(c.color || "#0e5a4a")}" style="width:48px;padding:2px"></td>
					<td><button class="rp-btn sm" data-save="${esc(c.name)}">${__("Save")}</button></td></tr>`).join("")}</tbody></table>
				<div class="rp-toolbar" style="margin-top:14px"><input class="rp-input c-new" placeholder="${__("New category name")}" style="max-width:260px">
				<input class="rp-input c-new-ar ar" placeholder="${__("Arabic name")}" style="max-width:200px"><button class="rp-btn primary" data-add>${icon("plus")} ${__("Add")}</button></div>`,
		});
		m.$.on("click", "[data-save]", async (e) => {
			const $r = $(e.currentTarget).closest("tr");
			const c = data.categories.find((x) => x.name === e.currentTarget.dataset.save);
			await this.call("backoffice.save_category", { data: { name: c.name, category_name: c.category_name, category_name_ar: $r.find(".c-ar").val(), sort_order: $r.find(".c-ord").val(), default_station: $r.find(".c-st").val(), color: $r.find(".c-col").val() } });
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
		const $c = this.shell("requests", __("Material requests"), this.is_admin() ? __("Approve what the managers need") : __("Ask the Admin for kitchen materials"),
			`<button class="rp-btn" data-mr="low">${icon("alert")} ${__("Low stock")}</button><button class="rp-btn primary" data-mr="new">${icon("plus")} ${__("New request")}</button>`);
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-toolbar rp-mrseg"></div><div class="rp-card"><div class="rp-mrlist"></div></div><div class="rp-mrmore" style="text-align:center;margin-top:12px"></div></div>`);
		this.$root.find("[data-mr=new]").on("click", () => this.request_form([]));
		this.$root.find("[data-mr=low]").on("click", () => this.request_from_low_stock());
		$c.on("click", "[data-mrs]", (e) => ((this._mr_status = e.currentTarget.dataset.mrs), this.load_requests()));
		$c.on("click", "tr[data-mr]", (e) => this.request_detail(e.currentTarget.dataset.mr));
		$c.on("click", "[data-more]", () => this.load_requests(true));
		await this.load_requests();
	},
	async load_requests(more) {
		if (this.screen !== "requests") return;
		this._mr_rows = more ? this._mr_rows || [] : [];
		const res = await this.call("purchasing.list_material_requests", { status: this._mr_status, start: this._mr_rows.length }, false);
		this._mr_rows = this._mr_rows.concat(res.rows);
		this.boot.pending_requests = res.summary.Pending || 0;
		this.render_side();
		const sts = ["Pending", "Approved", "Ordered", "Received", "Rejected", ""];
		this.$root.find(".rp-mrseg").html(this.seg_html(sts.map((s) => [s, `${s ? __(s) : __("All")}${s && res.summary[s] ? ` (${res.summary[s]})` : ""}`]), this._mr_status, "data-mrs"));
		this.$root.find(".rp-mrlist").html(this._mr_rows.length
			? `<table class="rp-tbl"><thead><tr><th>${__("Request")}</th><th>${__("Raised")}</th><th>${__("By")}</th><th>${__("Priority")}</th><th>${__("Needed by")}</th><th class="r">${__("Items")}</th><th class="r">${__("Est. value")}</th><th>${__("Status")}</th></tr></thead><tbody>
				${this._mr_rows.map((r) => `<tr class="click" data-mr="${esc(r.name)}"><td><b>${esc(r.name)}</b></td><td>${frappe.datetime.prettyDate(r.creation)}</td><td>${esc(r.requested_by_name || "")}</td>
					<td>${r.priority === "Urgent" ? `<span class="rp-badge bad">${__("Urgent")}</span>` : __("Normal")}</td><td>${r.required_by ? esc(frappe.datetime.str_to_user(r.required_by)) : "-"}</td>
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
		let timer;
		const redraw = () => {
			m.$.find(".mp-rows").html(this.material_rows_html(rows, with_rate));
			on_change && on_change();
		};
		m.$.on("input", ".mp-q", (e) => {
			clearTimeout(timer);
			timer = setTimeout(async () => {
				const q = e.target.value.trim();
				if (!q) return m.$.find(".mp-res").html("");
				const list = await this.call("purchasing.list_materials", { txt: q }, false);
				m.$.find(".mp-res").html(list.slice(0, 30).map((x) => `<button class="rp-list-row" data-madd="${esc(x.item)}"><span class="grow"><b>${esc(x.item_name)}</b> ${x.item_name_ar ? `<span class="ar rp-muted">${esc(x.item_name_ar)}</span>` : ""}<br>
					<small>${esc(x.category || "")} · ${__("On hand")} ${this.num(x.on_hand, 2)} ${esc(x.uom || "")}${x.par_level ? ` · ${__("Par")} ${this.num(x.par_level, 2)}` : ""}</small></span>
					${x.low ? `<span class="rp-badge bad">${__("Low")}</span>` : ""}<span class="rp-muted">${this.fmt(x.last_rate)}</span></button>`).join("") || `<small class="rp-muted">${__("No match")}</small>`);
				m._mp_list = list;
			}, 250);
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
				<div class="rp-field"><label>${__("Needed by")}</label>${this.date_in("f-req", frappe.datetime.add_days(frappe.datetime.get_today(), 1))}</div><div></div></div>
				${this.material_picker_html(rows, false)}
				<div class="rp-field" style="margin-top:12px"><label>${__("Note for the Admin")}</label><textarea class="f-notes" rows="2" placeholder="${__("Why it is needed, preferred supplier...")}"></textarea></div>`,
			footer: `<span class="rp-muted grow">${__("The Admin is notified and approves or rejects the request.")}</span><button class="rp-btn primary big" data-ok>${icon("send")} ${__("Send request")}</button>`,
		});
		this.bind_material_picker(m, rows, false);
		m.$.on("click", "[data-pr]", (e) => {
			priority = e.currentTarget.dataset.pr;
			m.$.find("[data-pr]").each((i, el) => el.classList.toggle("on", el.dataset.pr === priority));
		});
		m.$.on("click", "[data-ok]", async () => {
			const items = rows.filter((r) => Number(r.qty) > 0).map((r) => ({ item: r.item, qty: r.qty, rate: r.rate }));
			if (!items.length) return this.toast(__("Add at least one item with a quantity"));
			const doc = await this.call("purchasing.create_material_request", { items, priority, required_by: m.$.find(".f-req").val(), notes: m.$.find(".f-notes").val() });
			m.close(true);
			this.toast(__("Request {0} sent to the Admin", [doc.name]));
			if (this.screen === "requests") this.load_requests();
			else this.go_requests();
		});
	},
	async request_detail(name) {
		const d = await this.call("purchasing.get_material_request", { name });
		const admin = this.is_admin();
		const pending = d.status === "Pending";
		const editable = admin && pending;
		const steps = ["Pending", "Approved", "Ordered", "Received"];
		const idx = steps.indexOf(d.status);
		const m = this.modal({
			title: `${d.name} · ${__(d.status)}`,
			xwide: true,
			body: `<div class="rp-steps">${steps.map((s, i) => `<span class="${d.status === "Rejected" || d.status === "Cancelled" ? (i === 0 ? "bad" : "") : i <= idx ? "done" : ""}">${i === 0 ? __("Requested") : __(s)}</span>`).join("")}</div>
				<div class="rp-grid3" style="margin-bottom:12px"><div><div class="rp-label">${__("Requested by")}</div>${esc(d.requested_by_name || "")}<br><small class="rp-muted">${frappe.datetime.str_to_user(d.creation)}</small></div>
				<div><div class="rp-label">${__("Priority / needed by")}</div>${d.priority === "Urgent" ? `<span class="rp-badge bad">${__("Urgent")}</span>` : __("Normal")} · ${d.required_by ? esc(frappe.datetime.str_to_user(d.required_by)) : "-"}</div>
				<div><div class="rp-label">${__("Decision")}</div>${d.approved_by_name ? `${esc(d.approved_by_name)}<br><small class="rp-muted">${frappe.datetime.str_to_user(d.approved_on)}</small>` : "-"}</div></div>
				${d.notes ? `<p><b>${__("Note")}:</b> ${esc(d.notes)}</p>` : ""}${d.decision_note ? `<p><b>${__("Admin note")}:</b> ${esc(d.decision_note)}</p>` : ""}
				<table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th class="r">${__("On hand")}</th><th class="r">${__("Requested")}</th><th class="r">${__("Approved")}</th><th class="r">${__("Est. rate")}</th><th class="r">${__("Est. amount")}</th></tr></thead><tbody>
				${d.items.map((i) => `<tr><td><b>${esc(i.item_name)}</b> <small class="rp-muted">${esc(i.uom || "")}</small></td><td class="r">${this.num(i.on_hand, 2)}</td><td class="r">${this.num(i.qty, 2)}</td>
					<td class="r">${editable ? `<input type="number" min="0" step="any" data-aq="${esc(i.name)}" value="${esc(i.approved_qty != null ? i.approved_qty : i.qty)}">` : this.num(i.approved_qty, 2)}</td>
					<td class="r">${this.fmt(i.rate)}</td><td class="r">${this.fmt(i.amount)}</td></tr>`).join("")}</tbody></table>
				<p style="text-align:right;margin-top:10px"><b>${__("Estimated total")}: ${this.fmt(d.total_estimate)}</b></p>
				${editable ? `<div class="rp-field"><label>${__("Admin note (required to reject)")}</label><input class="f-note"></div>` : ""}
				${d.purchase ? `<p>${__("Purchase order")}: <b>${esc(d.purchase)}</b></p>` : ""}`,
			footer: `${pending && (admin || d.requested_by === this.session.staff) ? `<button class="rp-btn" data-cancel>${__("Cancel request")}</button>` : ""}<span class="grow"></span>
				${editable ? `<button class="rp-btn danger" data-reject>${icon("x")} ${__("Reject")}</button><button class="rp-btn green big" data-approve>${icon("check")} ${__("Approve")}</button>` : ""}
				${admin && d.status === "Approved" ? `<button class="rp-btn primary big" data-po>${icon("truck")} ${__("Create purchase order")}</button>` : ""}`,
		});
		const decide = async (action) => {
			const items = [];
			m.$.find("[data-aq]").each((i, el) => items.push({ name: el.dataset.aq, approved_qty: el.value }));
			const res = await this.call("purchasing.decide_material_request", { name, action, items, note: m.$.find(".f-note").val() });
			m.close(true);
			this.toast(action === "approve" ? __("Approved") : __("Rejected"));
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
		const $c = this.shell("purchasing", __("Purchasing"), __("Purchase orders, stock and suppliers"),
			admin ? `<button class="rp-btn primary" data-pu="new">${icon("plus")} ${__("New purchase order")}</button>` : "");
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-toolbar">${this.seg_html([["orders", __("Purchase orders")], ["stock", __("Materials & stock")], ["suppliers", __("Suppliers")]], this._pur_tab, "data-pt")}
			<span class="grow"></span><span class="rp-putools"></span></div><div class="rp-pubody"></div></div>`);
		this.$root.find("[data-pu=new]").on("click", () => this.purchase_form([]));
		$c.on("click", "[data-pt]", (e) => this.go_purchasing(e.currentTarget.dataset.pt));
		await this.load_purchasing();
	},
	async load_purchasing(more) {
		if (this.screen !== "purchasing") return;
		const tab = this._pur_tab;
		const $b = this.$root.find(".rp-pubody");
		const $t = this.$root.find(".rp-putools");
		const admin = this.is_admin();
		if (tab === "orders") {
			this._pu_rows = more ? this._pu_rows || [] : [];
			const res = await this.call("purchasing.list_purchases", { status: this._pur_status, start: this._pu_rows.length }, false);
			this._pu_rows = this._pu_rows.concat(res.rows);
			$t.html(this.seg_html(["", "Ordered", "Received", "Cancelled"].map((s) => [s, `${s ? __(s) : __("All")}${s && res.summary[s] ? ` (${res.summary[s]})` : ""}`]), this._pur_status, "data-pus"));
			$b.html(`<div class="rp-card">${this._pu_rows.length
				? `<table class="rp-tbl"><thead><tr><th>${__("Order")}</th><th>${__("Supplier")}</th><th>${__("Ordered")}</th><th>${__("Expected")}</th><th>${__("From request")}</th><th class="r">${__("Total")}</th><th>${__("Status")}</th></tr></thead><tbody>
					${this._pu_rows.map((r) => `<tr class="click" data-po="${esc(r.name)}"><td><b>${esc(r.name)}</b></td><td>${esc(r.supplier_name || r.supplier)}</td><td>${esc(frappe.datetime.str_to_user(r.order_date))}</td>
						<td>${r.expected_date ? esc(frappe.datetime.str_to_user(r.expected_date)) : "-"}</td><td class="rp-muted">${esc(r.material_request || "")}</td><td class="r"><b>${this.fmt(r.grand_total)}</b></td><td>${this.badge_for(r.status)}</td></tr>`).join("")}</tbody></table>`
				: `<div class="rp-empty">${icon("truck")}${__("No purchase orders")}</div>`}</div>
				${res.more ? `<div style="text-align:center;margin-top:12px"><button class="rp-btn" data-pmore>${__("Load more")}</button></div>` : ""}`);
			$t.off("click").on("click", "[data-pus]", (e) => ((this._pur_status = e.currentTarget.dataset.pus), this.load_purchasing()));
			$b.off("click").on("click", "tr[data-po]", (e) => this.purchase_detail(e.currentTarget.dataset.po)).on("click", "[data-pmore]", () => this.load_purchasing(true));
		} else if (tab === "stock") {
			const rows = await this.call("purchasing.list_materials", {}, false);
			$t.html(`<div class="rp-searchbox" style="width:240px">${icon("search")}<input class="rp-input st-q" placeholder="${__("Filter materials")}"></div>
				<button class="rp-btn" data-st="req">${icon("clipboard")} ${__("Request low stock")}</button>${admin ? `<button class="rp-btn" data-st="new">${icon("plus")} ${__("Add material")}</button>` : ""}`);
			const draw = (q = "") => {
				const f = rows.filter((r) => !q || `${r.item_name} ${r.item_name_ar || ""} ${r.category || ""}`.toLowerCase().includes(q.toLowerCase()));
				$b.html(`<div class="rp-card">${f.length
					? `<table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th>${__("Category")}</th><th>${__("Unit")}</th><th class="r">${__("On hand")}</th><th class="r">${__("Par level")}</th><th class="r">${__("To order")}</th><th class="r">${__("Last rate")}</th><th>${__("Supplier")}</th></tr></thead><tbody>
						${f.map((r) => `<tr class="${admin ? "click" : ""}" data-mat="${esc(r.name)}"><td><b>${esc(r.item_name)}</b>${r.item_name_ar ? ` <span class="ar rp-muted">${esc(r.item_name_ar)}</span>` : ""}</td><td>${esc(r.category || "")}</td><td>${esc(r.uom || "")}</td>
							<td class="r">${r.low ? `<span class="rp-badge bad">${this.num(r.on_hand, 2)}</span>` : this.num(r.on_hand, 2)}</td><td class="r">${this.num(r.par_level, 2)}</td>
							<td class="r">${r.suggest ? `<b>${this.num(r.suggest, 2)}</b>` : "-"}</td><td class="r">${this.fmt(r.last_rate)}</td><td class="rp-muted">${esc(r.supplier_name || "")}</td></tr>`).join("")}</tbody></table>`
					: `<div class="rp-empty">${icon("package")}${__("No materials yet")}</div>`}</div>`);
			};
			draw();
			$t.off("input click").on("input", ".st-q", (e) => draw(e.target.value)).on("click", "[data-st=req]", () => this.request_from_low_stock()).on("click", "[data-st=new]", () => this.material_form({}));
			$b.off("click").on("click", "tr[data-mat]", (e) => admin && this.material_form(rows.find((r) => r.name === e.currentTarget.dataset.mat)));
		} else {
			const rows = await this.call("purchasing.list_suppliers", {}, false);
			$t.html(admin ? `<button class="rp-btn" data-sup="new">${icon("plus")} ${__("Add supplier")}</button>` : "");
			$b.html(`<div class="rp-card">${rows.length
				? `<table class="rp-tbl"><thead><tr><th>${__("Supplier")}</th><th>${__("Group")}</th><th>${__("Mobile")}</th><th>${__("Email")}</th><th>${__("VAT number")}</th></tr></thead><tbody>
					${rows.map((r) => `<tr class="${admin ? "click" : ""}" data-sup="${esc(r.name)}"><td><b>${esc(r.supplier_name)}</b></td><td>${esc(r.supplier_group || "")}</td><td>${esc(r.mobile_no || "")}</td><td>${esc(r.email_id || "")}</td><td>${esc(r.tax_id || "")}</td></tr>`).join("")}</tbody></table>`
				: `<div class="rp-empty">${icon("users")}${__("No suppliers yet")}</div>`}</div>`);
			$t.off("click").on("click", "[data-sup=new]", () => this.supplier_form({}));
			$b.off("click").on("click", "tr[data-sup]", (e) => admin && this.supplier_form(rows.find((r) => r.name === e.currentTarget.dataset.sup)));
		}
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
				<div class="rp-field"><label>${__("Default supplier")}</label><select class="f-sup"><option value="">-</option></select></div></div>`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Save material")}</button>`,
		});
		this.call("purchasing.list_suppliers", {}, false).then((rows) => m.$.find(".f-sup").append(rows.map((r) => `<option value="${esc(r.name)}" ${d.default_supplier === r.name ? "selected" : ""}>${esc(r.supplier_name)}</option>`).join("")));
		m.$.on("click", "[data-ok]", async () => {
			await this.call("purchasing.save_material", { data: { name: d.name || null, item_name: m.$.find(".f-name").val(), item_name_ar: m.$.find(".f-ar").val(), category: m.$.find(".f-cat").val(), uom: m.$.find(".f-uom").val(), par_level: m.$.find(".f-par").val(), last_rate: m.$.find(".f-rate").val(), default_supplier: m.$.find(".f-sup").val() } });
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
				<div class="rp-field"><label>${__("Expected delivery")}</label>${this.date_in("f-exp", frappe.datetime.add_days(frappe.datetime.get_today(), 1))}</div>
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
			const doc = await this.call("purchasing.create_purchase", { supplier, items, expected_date: m.$.find(".f-exp").val(), notes: m.$.find(".f-notes").val(), material_request: material_request || null, tax_rate: m.$.find(".f-vat").val() });
			m.close(true);
			this.toast(__("Purchase order {0} placed", [doc.name]));
			this._pur_tab = "orders";
			this.go_purchasing("orders");
		});
	},
	async purchase_detail(name) {
		const d = await this.call("purchasing.get_purchase", { name });
		const can_receive = d.status === "Ordered" && this.is_manager();
		const m = this.modal({
			title: `${d.name} · ${d.supplier_name || d.supplier}`,
			xwide: true,
			body: `<div class="rp-grid3" style="margin-bottom:12px"><div><div class="rp-label">${__("Status")}</div>${this.badge_for(d.status)}</div>
				<div><div class="rp-label">${__("Ordered / expected")}</div>${esc(frappe.datetime.str_to_user(d.order_date))} · ${d.expected_date ? esc(frappe.datetime.str_to_user(d.expected_date)) : "-"}</div>
				<div><div class="rp-label">${__("From request")}</div>${esc(d.material_request || "-")}</div></div>
				${d.notes ? `<p><b>${__("Notes")}:</b> ${esc(d.notes)}</p>` : ""}
				<table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th class="r">${__("Ordered")}</th><th class="r">${__("Received")}</th><th class="r">${__("Rate")}</th><th class="r">${__("Amount")}</th></tr></thead><tbody>
				${d.items.map((i) => `<tr><td><b>${esc(i.item_name)}</b> <small class="rp-muted">${esc(i.uom || "")}</small></td><td class="r">${this.num(i.qty, 2)}</td>
					<td class="r">${can_receive ? `<input type="number" min="0" step="any" data-rq="${esc(i.name)}" value="${esc(i.qty)}">` : this.num(i.received_qty, 2)}</td>
					<td class="r">${can_receive ? `<input type="number" min="0" step="any" data-rr="${esc(i.name)}" value="${esc(i.rate)}">` : this.fmt(i.rate)}</td><td class="r">${this.fmt(i.amount)}</td></tr>`).join("")}</tbody></table>
				<div class="rp-sum" style="max-width:320px;margin:12px 0 0 auto"><div><span>${__("Net")}</span><span>${this.fmt(d.net_total)}</span></div><div><span>${__("VAT")} ${d.tax_rate || 0}%</span><span>${this.fmt(d.tax_amount)}</span></div><div class="gt"><span>${__("Total")}</span><span>${this.fmt(d.grand_total)}</span></div></div>
				${d.stock_note ? `<p style="margin-top:12px" class="${d.purchase_receipt ? "" : "rp-muted"}">${icon(d.purchase_receipt ? "check" : "alert")} ${esc(d.stock_note)}</p>` : ""}`,
			footer: `${d.status === "Ordered" && this.is_admin() ? `<button class="rp-btn danger" data-cancel>${__("Cancel order")}</button>` : ""}<span class="grow"></span>
				<button class="rp-btn" data-print>${icon("printer")} ${__("Print")}</button>
				${can_receive ? `<button class="rp-btn green big" data-recv>${icon("package")} ${__("Receive goods")}</button>` : ""}`,
		});
		m.$.on("click", "[data-recv]", async () => {
			const items = d.items.map((i) => ({ name: i.name, received_qty: m.$.find(`[data-rq="${i.name}"]`).val(), rate: m.$.find(`[data-rr="${i.name}"]`).val() }));
			const res = await this.call("purchasing.receive_purchase", { name, items });
			m.close(true);
			frappe.msgprint({ title: __("Goods received"), message: esc(res.stock_note || ""), indicator: res.purchase_receipt ? "green" : "orange" });
			this.load_purchasing();
		});
		m.$.on("click", "[data-cancel]", async () => {
			const reason = await this.ask_reason(__("Why cancel {0}?", [name]), [__("Supplier cannot deliver"), __("Ordered by mistake"), __("Price changed")]);
			if (!reason) return;
			await this.call("purchasing.cancel_purchase", { name, reason });
			m.close(true);
			this.load_purchasing();
		});
		m.$.on("click", "[data-print]", () => {
			const o = this.boot.outlet;
			this.print_html(`<h1>${__("PURCHASE ORDER")}</h1><div class="c">${esc(o.outlet_name)}</div>${o.vat_number ? `<div class="c">${__("VAT No")}: ${esc(o.vat_number)}</div>` : ""}<hr>
				<table><tr><td>${esc(d.name)}</td><td class="r">${esc(frappe.datetime.str_to_user(d.order_date))}</td></tr><tr><td colspan="2">${__("Supplier")}: ${esc(d.supplier_name || d.supplier)}</td></tr></table><hr>
				<table>${d.items.map((i) => `<tr><td colspan="3">${esc(i.item_name)}</td></tr><tr><td>${this.num(i.qty, 2)} ${esc(i.uom || "")} x ${format_number(i.rate, null, 2)}</td><td></td><td class="r">${format_number(i.amount, null, 2)}</td></tr>`).join("")}</table><hr>
				<table><tr><td>${__("Net")}</td><td class="r">${format_number(d.net_total, null, 2)}</td></tr><tr><td>${__("VAT")}</td><td class="r">${format_number(d.tax_amount, null, 2)}</td></tr>
				<tr class="big"><td>${__("TOTAL")}</td><td class="r">${this.fmt(d.grand_total)}</td></tr></table>`);
		});
	},

	// ================================================================== reports
	async go_reports() {
		const $c = this.shell("reports", __("Reports"), this.outlet_sub(),
			`<button class="rp-btn" data-rp="csv">${icon("download")} ${__("Export CSV")}</button><button class="rp-btn" data-rp="print">${icon("printer")} ${__("Print")}</button>`);
		const list = await this.call("reports.report_list", {}, false);
		this._rp = this._rp || { key: list[0] && list[0].key, period: "7", from: null, to: null };
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-split">
			<div class="rp-card"><div class="rp-list">${list.map((r) => `<button class="rp-list-row ${this._rp.key === r.key ? "on" : ""}" data-rk="${esc(r.key)}">${icon("chart")}<span class="grow">${esc(r.title)}</span>${icon("chevron")}</button>`).join("")}</div></div>
			<div><div class="rp-toolbar">${this.seg_html([["0", __("Today")], ["1", __("Yesterday")], ["7", __("7 days")], ["30", __("30 days")], ["month", __("This month")], ["custom", __("Custom")]], this._rp.period, "data-per")}
				<span class="rp-custom" style="display:${this._rp.period === "custom" ? "inline-flex" : "none"};gap:6px;align-items:center">${this.date_in("rp-from", this._rp.from || frappe.datetime.add_days(frappe.datetime.get_today(), -7))}<span>-</span>${this.date_in("rp-to", this._rp.to || frappe.datetime.get_today())}<button class="rp-btn sm" data-rp="go">${__("Show")}</button></span></div>
				<div class="rp-rbody"></div></div></div></div>`);
		$c.on("click", "[data-rk]", (e) => {
			this._rp.key = e.currentTarget.dataset.rk;
			$c.find("[data-rk]").each((i, el) => el.classList.toggle("on", el.dataset.rk === this._rp.key));
			this.load_report();
		});
		$c.on("click", "[data-per]", (e) => {
			this._rp.period = e.currentTarget.dataset.per;
			$c.find("[data-per]").each((i, el) => el.classList.toggle("on", el.dataset.per === this._rp.period));
			$c.find(".rp-custom").css("display", this._rp.period === "custom" ? "inline-flex" : "none");
			if (this._rp.period !== "custom") this.load_report();
		});
		$c.on("click", "[data-rp=go]", () => this.load_report());
		this.$root.find("[data-rp=csv]").on("click", () => this.export_report());
		this.$root.find("[data-rp=print]").on("click", () => this.print_report());
		if (this._rp.key) this.load_report();
	},
	report_range() {
		const today = frappe.datetime.get_today();
		const p = this._rp.period;
		if (p === "custom") return [this.$root.find(".rp-from").val() || today, this.$root.find(".rp-to").val() || today];
		if (p === "month") return [moment(today).startOf("month").format("YYYY-MM-DD"), today];
		if (p === "1") {
			const y = frappe.datetime.add_days(today, -1);
			return [y, y];
		}
		return [frappe.datetime.add_days(today, -Math.max(0, Number(p) - 1)), today];
	},
	async load_report() {
		const [from_date, to_date] = this.report_range();
		const $b = this.$root.find(".rp-rbody");
		$b.html(`<div class="rp-empty">${__("Loading...")}</div>`);
		const r = await this.call("reports.get_report", { report: this._rp.key, from_date, to_date }, false);
		this._report = r;
		const fmt = (v, t) => (t === "currency" ? this.fmt(v) : t === "int" ? this.num(v) : t === "float" ? this.num(v, 2) : t === "pct" ? this.num(v, 1) + "%" : t === "datetime" ? (v ? esc(frappe.datetime.str_to_user(v)) : "") : esc(v == null ? "" : v));
		const kpis = (r.kpis || []).map((k) => `<div class="rp-kpi"><small>${esc(k.label)}</small><b title="${esc(fmt(k.value, k.type))}">${fmt(k.value, k.type)}</b>
			${k.delta != null ? `<span class="d ${k.delta >= 0 ? "up" : "down"}">${k.delta >= 0 ? "+" : ""}${this.num(k.delta, 1)}% ${__("vs previous period")}</span>` : ""}</div>`).join("");
		const chart = (c) => {
			if (!c.rows.length) return "";
			const max = Math.max(...c.rows.map((x) => x.value), 1);
			const vertical = c.rows.length > 8 || /day|hour/i.test(c.title);
			const val = (v) => (c.count ? this.num(v) : this.fmt(v));
			return `<div class="rp-card" style="margin-bottom:16px"><div class="rp-card-h"><h3>${esc(c.title)}</h3></div><div class="rp-card-b">
				${vertical
					? `<div class="rp-vbars">${c.rows.map((x) => `<div class="rp-vbar"><em>${esc(x.label)}: ${val(x.value)}</em><i style="height:${(x.value / max) * 100}%"></i><span>${esc(String(x.label).slice(-5))}</span></div>`).join("")}</div>`
					: `<div class="rp-hbars">${c.rows.map((x) => `<div class="rp-hbar"><span class="l">${esc(x.label)}</span><span class="t"><i style="width:${(x.value / max) * 100}%"></i></span><b class="rp-num">${val(x.value)}</b></div>`).join("")}</div>`}
			</div></div>`;
		};
		const table = (t) => `<div class="rp-card" style="margin-bottom:16px"><div class="rp-card-h"><h3>${esc(t.title)}</h3><span class="rp-muted">${t.rows.length} ${__("rows")}</span></div>
			${t.rows.length ? `<div style="overflow:auto;max-height:520px"><table class="rp-tbl"><thead><tr>${t.columns.map((c, i) => `<th class="${["text", "datetime"].includes(t.types[i]) ? "" : "r"}">${esc(c)}</th>`).join("")}</tr></thead><tbody>
				${t.rows.map((row) => `<tr>${row.map((v, i) => `<td class="${["text", "datetime"].includes(t.types[i]) ? "" : "r"}">${fmt(v, t.types[i])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : `<div class="rp-empty">${__("No data for this period")}</div>`}</div>`;
		$b.html(`<p class="rp-muted" style="margin:0 0 12px">${esc(r.title)} · ${esc(frappe.datetime.str_to_user(r.from_date))} - ${esc(frappe.datetime.str_to_user(r.to_date))}</p>
			${kpis ? `<div class="rp-kpis">${kpis}</div>` : ""}${(r.charts || []).map(chart).join("")}${(r.tables || []).map(table).join("")}
			${r.note ? `<p class="rp-muted">${esc(r.note)}</p>` : ""}`);
	},
	export_report() {
		const r = this._report;
		if (!r) return;
		const rows = [[r.title, r.outlet, r.from_date, r.to_date], []];
		(r.kpis || []).forEach((k) => rows.push([k.label, k.value]));
		(r.tables || []).forEach((t) => {
			rows.push([], [t.title], t.columns);
			t.rows.forEach((x) => rows.push(x));
		});
		this.csv_download(`${r.report}_${r.from_date}_${r.to_date}.csv`, rows);
	},
	print_report() {
		const r = this._report;
		if (!r) return;
		const w = window.open("", "_blank");
		if (!w) return this.toast(__("Allow pop-ups to print reports"));
		const body = this.$root.find(".rp-rbody").html();
		w.document.write(`<html><head><meta charset="utf-8"><title>${esc(r.title)}</title><link rel="stylesheet" href="/assets/restaurant_pos/css/rpos.css?v=${window.RPOS_V}">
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
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1"><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:16px;align-items:start">
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("home")} ${__("Outlet")}</h3></div><div class="rp-card-b">
				${s.outlets.length > 1 ? `<div class="rp-field"><label>${__("Working in outlet")}</label><select class="rp-input s-outlet">${s.outlets.map((x) => `<option value="${esc(x.name)}" ${x.name === o.name ? "selected" : ""}>${esc(x.outlet_name)} (${esc(x.company)})</option>`).join("")}</select></div>` : ""}
				<p class="rp-muted">${esc(o.outlet_name)} · ${esc(o.company)} · ${esc(o.currency)}</p>
				${inp("s-ar ar", o.outlet_name_ar, __("Outlet name (Arabic)"))}
				${inp("s-addr", o.address, __("Address"))}
				<div class="rp-grid2">${inp("s-phone", o.phone, __("Phone"))}${inp("s-vat", o.vat_number, __("VAT number (15 digits)"))}</div>
				${inp("s-cr", o.cr_number, __("Commercial registration (CR)"))}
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
			</div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("truck")} ${__("Purchasing")}</h3></div><div class="rp-card-b">
				${inp("s-pvat", o.purchase_tax_rate, __("Default purchase VAT %"), "number", 'min="0" step="any"')}
				${chk("s-pr", o.post_purchase_receipt, __("Update ERPNext stock when goods are received"))}
			</div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${icon("star")} ${__("Saudi restaurant setup")}</h3></div><div class="rp-card-b">
				<p class="rp-muted">${__("Creates the SAR company with 15% VAT, Mada / card payments, the Sufra menu with photos, three floors with tables, suppliers and raw materials. Safe to run again: it only adds what is missing.")}</p>
				<p>${s.demo_setup_done ? `<span class="rp-badge ok">${__("Done")}</span>` : `<span class="rp-badge warn">${__("Not run yet")}</span>`}</p>
				<button class="rp-btn" data-st="saudi">${icon("refresh")} ${__("Run Saudi setup")}</button><pre class="rp-log s-log" style="display:none;margin-top:12px"></pre>
			</div></div>
		</div><div style="position:sticky;bottom:0;padding:14px 0;text-align:right"><button class="rp-btn primary big" data-st="save">${icon("check")} ${__("Save settings")}</button></div></div>`);
		const v = (cls) => $c.find(cls).val();
		const c = (cls) => ($c.find(cls).is(":checked") ? 1 : 0);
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
					table_cleaning_after_payment: c(".s-clean"), disable_rounding: c(".s-round"), purchase_tax_rate: v(".s-pvat"), post_purchase_receipt: c(".s-pr"),
				},
				settings: { require_shift: c(".s-shift"), void_needs_manager_pin: c(".s-void"), reprint_needs_manager_pin: c(".s-reprint"), max_discount_without_pin: v(".s-maxd"), kot_delay_minutes: v(".s-late") },
			});
			await this.load_boot(true);
			this.toast(__("Settings saved"));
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
