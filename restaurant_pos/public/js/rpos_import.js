// Restaurant POS portal: Masters > Import data (Admins), mixed into the RPOS class (see page/rpos/rpos.js).
// Download a template, upload the file, match its columns, check, import. Server side: restaurant_pos/importer/api.py.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const API = "importer.api.";
// list in Masters -> module whose template belongs to it
const MODULE_OF = { dishes: "dishes", categories: "categories", modifiers: "modifiers", stations: "stations", floors: "tables", reasons: "reasons", branches: "branches", users: "staff", suppliers: "suppliers", materials: "materials" };

window.RPOSImport = {
	// "Import" button above a list: in Masters, on the Menu and in Purchasing
	import_button(key) {
		return this.is_admin() && MODULE_OF[key] ? `<button class="rp-btn sm" data-a="import_open" data-m="${MODULE_OF[key]}">${icon("upload")} ${__("Import")}</button>` : "";
	},
	a_import_open(d) {
		this._imp_open = d.m;
		this._flow = null;
		this.go_masters("import");
	},
	import_download(method, args) {
		const a = document.createElement("a");
		a.href = `/api/method/restaurant_pos.${API}${method}?${new URLSearchParams(args || {})}`;
		a.download = "";
		document.body.appendChild(a);
		a.click();
		a.remove();
	},
	async master_import($b) {
		this.$imp = $b;
		$b.html(`<div class="rp-scroll rp-pad rp-imp" style="flex:1"></div>`);
		this._imp_modules = this._imp_modules || (await this.call(API + "modules", {}, false));
		$b.on("click", "[data-imp]", (e) => {
			const d = e.currentTarget.dataset;
			const fn = this["imp_" + d.imp];
			if (fn) fn.call(this, d);
		});
		$b.on("change", ".imp-file", (e) => {
			const file = e.target.files[0];
			e.target.value = ""; // the same file can be chosen again after correcting it
			if (file) this.imp_upload(file, e.target.dataset.m || "");
		});
		$b.on("change", ".imp-map", (e) => this.imp_remap(e.target));
		$b.on("change", ".imp-update", (e) => (this._imp.update = e.target.checked ? 1 : 0));
		// an import that is still running is shown again when the Admin comes back to this screen
		if (this._imp && this._imp.running) return this.imp_poll();
		this._imp = null;
		this.imp_home();
	},
	imp_draw(html) {
		this.$imp.find(".rp-imp").html(html).scrollTop(0);
	},

	// ------------------------------------------------------------ 1. templates
	imp_pick(module, label, cls = "") {
		return `<label class="rp-btn ${cls}">${icon("upload")} ${label}<input type="file" class="imp-file" data-m="${esc(module)}" accept=".xlsx,.csv,.txt,.tsv" hidden></label>`;
	},
	imp_home() {
		this._imp = null;
		const open = this._imp_open;
		this._imp_open = null;
		const sections = [...new Set(this._imp_modules.map((m) => m.section))];
		this.imp_draw(`
			<div class="rp-card imp-whole"><div class="grow"><b>${__("Whole restaurant in one file")}</b>
				<p>${__("One Excel file with a sheet for every module below. Fill in the sheets you need and upload it once.")}</p></div>
				<button class="rp-btn" data-imp="template" data-f="xlsx">${icon("download")} ${__("Excel template")}</button>${this.imp_pick("", __("Upload file"), "primary")}</div>
			<p class="rp-muted">${__("Or work module by module, in this order. You can also upload an export of your old system: its columns are matched to ours, and you can correct the match before anything is saved.")}</p>
			${sections.map((s) => `<div class="rp-floor-h">${esc(__(s))}</div><div class="rp-card">${this._imp_modules.filter((m) => m.section === s).map((m) => `
				<div class="imp-mod" data-mod="${m.key}"><span class="ic">${icon(m.icon)}</span>
					<span class="grow"><b>${esc(__(m.label))}</b><small>${esc(__(m.help))}</small></span>
					<span class="acts"><button class="rp-btn sm ghost" data-imp="columns" data-m="${m.key}">${__("Columns")}</button>
						<button class="rp-btn sm" data-imp="template" data-m="${m.key}" data-f="xlsx">${icon("download")} Excel</button>
						<button class="rp-btn sm" data-imp="template" data-m="${m.key}" data-f="csv">${icon("download")} CSV</button>${this.imp_pick(m.key, __("Upload"), "sm primary")}</span>
				</div>`).join("")}</div>`).join("")}`);
		if (open) {
			const el = this.$imp.find(`[data-mod="${open}"]`).addClass("on")[0];
			if (el) el.scrollIntoView({ block: "center" });
		}
	},
	imp_template(d) {
		this.import_download("template", d.m ? { module: d.m, fmt: d.f } : {});
	},
	imp_columns(d) {
		const m = this._imp_modules.find((x) => x.key === d.m);
		this.modal({
			title: __(m.label),
			xwide: true,
			body: `<p class="rp-muted">${esc(__(m.help))}</p><table class="rp-tbl"><thead><tr><th>${__("Column")}</th><th>${__("Enter")}</th><th>${__("Notes")}</th><th>${__("Example")}</th></tr></thead><tbody>
				${m.columns.map((c) => `<tr><td style="white-space:nowrap"><b>${esc(c.label)}</b>${c.req ? ` <span class="rp-badge ok">${__("Required")}</span>` : ""}</td><td>${esc(c.rule)}</td><td>${esc(c.help)}</td><td>${esc(c.ex)}</td></tr>`).join("")}</tbody></table>`,
			footer: `<button class="rp-btn primary" data-x>${__("Close")}</button>`,
		});
	},

	// ------------------------------------------------------------ 2. upload and column match
	async imp_upload(file, module) {
		const fd = new FormData();
		fd.append("file", file, file.name);
		if (module) fd.append("module", module);
		frappe.dom.freeze(__("Reading the file..."));
		let j;
		try {
			const r = await fetch(`/api/method/restaurant_pos.${API}upload`, { method: "POST", body: fd, headers: { "X-Frappe-CSRF-Token": frappe.csrf_token, Accept: "application/json" } });
			j = await r.json().catch(() => ({}));
			if (!r.ok || !j.message) throw new Error(this.imp_error(j) || __("The file could not be uploaded"));
		} catch (e) {
			return frappe.msgprint({ title: __("Import"), message: esc(e.message), indicator: "red" });
		} finally {
			frappe.dom.unfreeze();
		}
		this._imp = { file: file.name, token: j.message.token, sheets: j.message.sheets, update: 1 };
		this.imp_match();
	},
	imp_error(j) {
		try {
			const m = JSON.parse(JSON.parse(j._server_messages)[0]);
			return $("<div>").html(m.message || "").text();
		} catch (e) {
			return "";
		}
	},
	imp_steps(n) {
		return `<div class="imp-steps">${[__("Match columns"), __("Check"), __("Import")].map((l, i) => `<span class="${i + 1 === n ? "on" : i + 1 < n ? "done" : ""}"><i>${i + 1 < n ? icon("check") : i + 1}</i>${l}</span>`).join("")}
			<span class="file">${esc(this._imp.file)}</span></div>`;
	},
	imp_missing(s) {
		return this._imp_modules.find((m) => m.key === s.entity).columns.filter((c) => c.req && s.mapping[c.key] == null);
	},
	imp_match() {
		const many = this._imp.sheets.length > 1;
		this.imp_draw(`${this.imp_steps(1)}
			${this._imp.sheets.map((s) => {
				const cols = this._imp_modules.find((m) => m.key === s.entity).columns;
				const missing = this.imp_missing(s);
				const used = new Set(Object.values(s.mapping));
				const left = s.headers.filter((h, i) => h && !used.has(i));
				return `<details class="rp-card imp-sheet" data-e="${s.entity}" ${!many || missing.length ? "open" : ""}><summary><b>${esc(__(s.label))}</b>
						<span class="rp-muted">${__("{0} lines", [s.rows])} · ${__("{0} of {1} columns matched", [used.size, cols.length])}</span>
						${missing.length ? `<span class="rp-badge bad">${__("Choose: {0}", [missing.map((c) => esc(c.label)).join(", ")])}</span>` : `<span class="rp-badge ok">${__("Ready")}</span>`}</summary>
					<table class="rp-tbl"><thead><tr><th>${__("Our column")}</th><th>${__("Column in your file")}</th><th>${__("First values")}</th></tr></thead><tbody>
					${cols.map((c) => {
						const i = s.mapping[c.key];
						return `<tr><td><b>${esc(c.label)}</b>${c.req ? ` <span class="imp-req">*</span>` : ""}<div class="rp-muted imp-help">${esc(c.help || c.rule)}</div></td>
							<td><select class="rp-input imp-map ${c.req && i == null ? "bad" : ""}" data-e="${s.entity}" data-c="${c.key}"><option value="">${__("(not in the file)")}</option>
								${s.headers.map((h, n) => `<option value="${n}" ${i === n ? "selected" : ""}>${esc(h || __("Column {0}", [n + 1]))}</option>`).join("")}</select></td>
							<td class="rp-muted">${i == null ? "" : s.sample.map((r) => esc(r[i] || "")).filter(Boolean).join(" · ")}</td></tr>`;
					}).join("")}</tbody></table>
					${left.length ? `<p class="rp-muted imp-left">${__("Not used: {0}", [left.map(esc).join(", ")])}</p>` : ""}</details>`;
			}).join("")}
			<label class="rp-check"><input type="checkbox" class="imp-update" ${this._imp.update ? "checked" : ""}> ${__("Update records that already exist (empty cells change nothing). Untick to only add new ones.")}</label>
			<div class="imp-foot"><button class="rp-btn" data-imp="home">${__("Cancel")}</button><span class="grow"></span>
				<button class="rp-btn primary big" data-imp="check">${__("Check the file")} ${icon("chevron")}</button></div>`);
	},
	imp_remap(el) {
		const s = this._imp.sheets.find((x) => x.entity === el.dataset.e);
		if (el.value === "") delete s.mapping[el.dataset.c];
		else {
			const i = Number(el.value);
			Object.keys(s.mapping).forEach((k) => s.mapping[k] === i && delete s.mapping[k]); // one column, one meaning
			s.mapping[el.dataset.c] = i;
		}
		const open = this.$imp.find("details[open]").map((i, d) => d.dataset.e).get();
		const top = this.$imp.find(".rp-imp").scrollTop();
		this.imp_match();
		this.$imp.find("details").each((i, d) => (d.open = d.open || open.includes(d.dataset.e)));
		this.$imp.find(".rp-imp").scrollTop(top);
	},
	imp_args() {
		return { token: this._imp.token, update: this._imp.update, mapping: Object.fromEntries(this._imp.sheets.map((s) => [s.entity, s.mapping])) };
	},

	// ------------------------------------------------------------ 3. check
	async imp_check() {
		const bad = this._imp.sheets.filter((s) => this.imp_missing(s).length);
		if (bad.length) return this.toast(__("Choose the required columns of {0} first", [bad.map((s) => __(s.label)).join(", ")]));
		const results = await this.call(API + "check", this.imp_args());
		const sum = (k) => results.reduce((n, r) => n + (r[k] || 0), 0);
		const ready = sum("new") + sum("updated");
		this.imp_draw(`${this.imp_steps(2)}
			<p>${sum("failed") ? __("Nothing is saved yet. Lines with a problem will be left out; you can import the rest now and the corrected lines later.") : __("Nothing is saved yet. Every line can be imported.")}</p>
			${this.imp_results(results, true)}
			<div class="imp-foot"><button class="rp-btn" data-imp="match">${icon("back")} ${__("Back")}</button><button class="rp-btn" data-imp="home">${__("Cancel")}</button><span class="grow"></span>
				${sum("failed") ? `<button class="rp-btn" data-imp="problems">${icon("download")} ${__("Lines to correct")}</button>` : ""}
				<button class="rp-btn primary big" data-imp="start" ${ready ? "" : "disabled"}>${ready ? __("Import {0} records", [ready]) : __("Nothing to import")}</button></div>`);
	},
	imp_results(results, dry) {
		const n = (v, cls) => `<td class="r">${v ? `<span class="rp-badge ${cls}">${v}</span>` : "0"}</td>`;
		return `<div class="rp-card"><table class="rp-tbl"><thead><tr><th>${__("Module")}</th><th class="r">${__("Lines")}</th><th class="r">${__("New")}</th><th class="r">${__("Updated")}</th>
				<th class="r">${__("Skipped")}</th><th class="r">${__("Lines refused")}</th></tr></thead><tbody>
			${results.map((r) => `<tr><td><b>${esc(__(r.label))}</b></td><td class="r">${r.rows}</td>${n(r.new, "ok")}${n(r.updated, "info")}${n(r.skipped, "")}${n(r.failed, "bad")}</tr>`).join("")}</tbody></table></div>
			${results.map((r) => `${r.problems.length ? `<div class="rp-card imp-list"><div class="rp-card-h"><h3>${icon("alert")} ${esc(__(r.label))}: ${__("lines refused")}</h3></div>
				<table class="rp-tbl"><thead><tr><th>${__("Line")}</th><th>${__("Problem")}</th></tr></thead><tbody>${r.problems.map((p) => `<tr><td class="imp-no">${esc(p.rows)}</td><td>${esc(p.message)}</td></tr>`).join("")}</tbody></table>
				${r.more_problems ? `<p class="rp-muted imp-left">${__("{0} more in the download", [r.more_problems])}</p>` : ""}</div>` : ""}
				${dry && r.warnings.length ? `<div class="rp-card imp-list"><div class="rp-card-h"><h3>${icon("info")} ${esc(__(r.label))}: ${__("please read")}</h3></div>
				<ul>${r.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}${r.more_warnings ? `<li>${__("and {0} more", [r.more_warnings])}</li>` : ""}</ul></div>` : ""}`).join("")}`;
	},
	imp_problems() {
		this.import_download("problems", { token: this._imp.token });
	},

	// ------------------------------------------------------------ 4. import
	async imp_start() {
		if (this._imp.running) return;
		this._imp.running = true;
		try {
			await this.call(API + "start", this.imp_args());
		} catch (e) {
			this._imp.running = false;
			return;
		}
		this.imp_poll();
	},
	async imp_poll() {
		const imp = this._imp;
		clearTimeout(this._imp_t);
		const visible = () => this._imp === imp && this.$imp && this.$imp[0].isConnected;
		if (!visible()) return;
		let s;
		try {
			s = await this.call(API + "status", { token: imp.token }, false);
		} catch (e) {
			s = null; // a short network break does not stop the import on the server
		}
		if (!visible()) return;
		if (s && s.status === "done") {
			imp.running = false;
			return this.imp_done(s.results);
		}
		if (s && ["failed", "unknown"].includes(s.status)) {
			imp.running = false;
			return this.imp_draw(`${this.imp_steps(3)}<div class="rp-card imp-state">${icon("alert")}<b>${__("The import stopped")}</b><p>${esc(s.error || __("Its progress is no longer available."))}</p>
				<p class="rp-muted">${__("Records saved before that are kept. Uploading the same file again does not create them twice.")}</p><button class="rp-btn primary" data-imp="home">${__("Back to Import data")}</button></div>`);
		}
		if (s) {
			const pct = s.total ? Math.min(100, Math.round((s.done / s.total) * 100)) : 0;
			const slow = s.status === "queued" && s.waiting > 30;
			this.imp_draw(`${this.imp_steps(3)}<div class="rp-card imp-state"><b>${s.status === "queued" ? __("Waiting to start...") : __("Importing: {0} of {1} lines", [s.done, s.total])}</b>
				<div class="imp-bar"><i style="width:${pct}%"></i></div>
				<p class="rp-muted">${slow ? __("The server's background workers are busy or not running. Ask your administrator if this takes longer.") : __("You can keep working in the POS; the import goes on. Come back here to see the result.")}</p></div>`);
		}
		this._imp_t = setTimeout(() => this.imp_poll(), 1500);
	},
	async imp_done(results) {
		const failed = results.reduce((n, r) => n + r.failed, 0);
		this.imp_draw(`${this.imp_steps(4)}<h3>${failed ? __("Import finished. Lines refused: {0}", [failed]) : __("Import finished")}</h3>${this.imp_results(results)}
			<div class="imp-foot">${failed ? `<button class="rp-btn" data-imp="problems">${icon("download")} ${__("Lines to correct")}</button>` : ""}<span class="grow"></span>
				<button class="rp-btn primary" data-imp="home">${__("Back to Import data")}</button></div>`);
		await this.load_boot(true);
		this.masters_counts();
	},
};
})();
