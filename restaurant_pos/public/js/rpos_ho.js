// Restaurant POS portal: head office and multi-outlet (blueprint 3.1).
// Masters > Head office: brands / regions / zones, central menu publications (with each outlet's result), the outlet's
// menu and price overrides (approval above the limit), stock transfers and central kitchen supply, central buying,
// master-data change history. Mixed into the RPOS class (page/rpos/rpos.js). Server: multioutlet.py, multioutlet_core.py.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const NOT_READY = () => `<p class="rp-muted">${__("Run bench migrate to finish installing head office features.")}</p>`;
const BADGE = { Published: "ok", Failed: "bad", "Partly Failed": "warn", Scheduled: "warn", Draft: "", Pending: "warn", Active: "ok", "Pending Approval": "warn",
	Rejected: "bad", Requested: "warn", Approved: "", Dispatched: "warn", Received: "ok", "Received with Variance": "warn", Cancelled: "" };
const badge = (s) => (s ? `<span class="rp-badge ${BADGE[s] || ""}">${esc(__(s))}</span>` : "");

window.RP_MASTERS = window.RP_MASTERS || [];
window.RP_MASTERS.push({
	items: (ctx) => [
		ctx.is_admin() ? ["hierarchy", "layers", __("Brands, regions & zones"), __("Group outlets, central kitchen")] : null,
		ctx.is_admin() ? ["publications", "send", __("Menu publishing"), __("Send the central menu to outlets")] : null,
		["omenu", "book", __("Outlet menu & prices"), ctx.is_admin() ? __("Overrides and approvals") : __("Change a shared dish here")],
		["transfers", "swap", __("Stock transfers"), __("Between outlets, central kitchen")],
		ctx.is_admin() ? ["centralbuy", "truck", __("Central buying"), __("All outlets' requests in one go")] : null,
		ctx.is_admin() ? ["mdchanges", "clock", __("Change history"), __("Who changed master data")] : null,
	],
});
window.RP_SETTINGS = window.RP_SETTINGS || [];
window.RP_SETTINGS.push({
	key: "central_menu", title: __("Head office"), icon: "layers",
	html: (st, inp, chk) => `${chk("s-cm", st.central_menu, __("Central menu: outlets sell shared dishes only after they are published to them"))}
		<div class="rp-grid2">${inp("s-omp", st.override_max_percent ?? 10, __("Outlet price change allowed without approval (±%)"), "number", 'min="0" step="0.5"')}</div>
		${chk("s-amd", st.audit_master_data ?? 1, __("Record every master-data change in the audit log"))}
		${chk("s-tna", st.transfer_needs_approval ?? 1, __("A stock transfer request needs the sending outlet's approval"))}`,
	read: (c, v) => ({ central_menu: c(".s-cm"), override_max_percent: v(".s-omp"), audit_master_data: c(".s-amd"), transfer_needs_approval: c(".s-tna") }),
});

window.RPOSHO = {
	// ------------------------------------------------------------------ hierarchy
	async master_hierarchy($b) {
		const key = this._mkey;
		const d = await this.call("multioutlet.hierarchy", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		const sel = (list, cur, val, lab) => `<option value=""></option>${list.map((x) => `<option value="${esc(x[val])}" ${x[val] === cur ? "selected" : ""}>${esc(x[lab])}</option>`).join("")}`;
		this.m_wrap($b, `<button class="rp-btn" data-n="brand">${icon("plus")} ${__("Brand")}</button><button class="rp-btn" data-n="region">${icon("plus")} ${__("Region")}</button><button class="rp-btn" data-n="zone">${icon("plus")} ${__("Zone")}</button>`,
			`<div class="rp-grid3" style="display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:14px">
				<div class="rp-card rp-pad"><h4>${__("Brands")}</h4>${d.brands.map((x) => `<div><a data-e="brand|${esc(x.name)}">${esc(x.brand_name)}</a>${x.enabled ? "" : " ·" + __("off")}</div>`).join("") || `<p class="rp-muted">-</p>`}</div>
				<div class="rp-card rp-pad"><h4>${__("Regions")}</h4>${d.regions.map((x) => `<div><a data-e="region|${esc(x.name)}">${esc(x.region_name)}</a> <small class="rp-muted">${esc(x.brand || "")}</small></div>`).join("") || `<p class="rp-muted">-</p>`}</div>
				<div class="rp-card rp-pad"><h4>${__("Zones")}</h4>${d.zones.map((x) => `<div><a data-e="zone|${esc(x.name)}">${esc(x.zone_name)}</a> <small class="rp-muted">${esc(x.region)}</small></div>`).join("") || `<p class="rp-muted">-</p>`}</div></div>
			<table class="rp-tbl"><thead><tr><th>${__("Outlet")}</th><th>${__("Brand")}</th><th>${__("Region")}</th><th>${__("Zone")}</th><th>${__("Central kitchen")}</th><th>${__("May override menu")}</th><th></th></tr></thead><tbody>
			${d.outlets.map((o) => `<tr data-o="${esc(o.name)}" style="${o.disabled ? "opacity:.5" : ""}"><td><b>${esc(o.outlet_name)}</b><br><small class="rp-muted">${esc(o.company)}</small></td>
				<td><select class="o-b">${sel(d.brands, o.brand, "name", "brand_name")}</select></td><td><select class="o-r">${sel(d.regions, o.region, "name", "region_name")}</select></td>
				<td><select class="o-z">${sel(d.zones, o.area_zone, "name", "zone_name")}</select></td><td><input type="checkbox" class="o-ck" ${o.is_central_kitchen ? "checked" : ""}></td>
				<td><input type="checkbox" class="o-ov" ${o.allow_menu_override ? "checked" : ""}></td><td><button class="rp-btn sm" data-save>${__("Save")}</button></td></tr>`).join("")}</tbody></table>
			<p class="rp-muted">${__("Every report's outlet filter now offers brands, regions and zones too, to consolidate by them.")}</p>`);
		const reload = () => this.master_hierarchy($b.off());
		const form = (kind, x = {}) => {
			const f = { brand: [["brand_name", __("Brand")], ["brand_name_ar", __("Arabic name")], ["company", __("Company")]], region: [["region_name", __("Region")], ["brand", __("Brand")], ["manager_user", __("Regional manager (user)")]],
				zone: [["zone_name", __("Zone")], ["region", __("Region")], ["manager_user", __("Area manager (user)")]] }[kind];
			const m = this.modal({ title: __(kind === "brand" ? "Brand" : kind === "region" ? "Region" : "Zone"),
				body: f.map(([k, l]) => k === "brand" ? `<div class="rp-field"><label>${l}</label><select class="f-${k}">${sel(d.brands, x[k], "name", "brand_name")}</select></div>`
					: k === "region" ? `<div class="rp-field"><label>${l}</label><select class="f-${k}">${sel(d.regions, x[k], "name", "region_name")}</select></div>`
					: `<div class="rp-field"><label>${l}</label><input class="f-${k}" value="${esc(x[k] || "")}"></div>`).join("") + (kind === "brand" ? `<label class="rp-check"><input type="checkbox" class="f-en" ${x.name ? (x.enabled ? "checked" : "") : "checked"}> ${__("Enabled")}</label>` : ""),
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				const data = { name: x.name || null };
				f.forEach(([k]) => (data[k] = m.$.find(`.f-${k}`).val() || null));
				if (kind === "brand") data.enabled = m.$.find(".f-en").is(":checked") ? 1 : 0;
				await this.call("multioutlet.save_node", { kind, data: JSON.stringify(data) });
				m.close(true);
				reload();
			});
		};
		$b.on("click", "[data-n]", (e) => form(e.currentTarget.dataset.n));
		$b.on("click", "[data-e]", (e) => { const [k, n] = e.currentTarget.dataset.e.split("|"); form(k, d[k === "brand" ? "brands" : k === "region" ? "regions" : "zones"].find((x) => x.name === n)); });
		$b.on("click", "[data-save]", async (e) => {
			const $r = $(e.currentTarget).closest("tr");
			await this.call("multioutlet.set_outlet", { outlet: $r.data("o"), brand: $r.find(".o-b").val(), region: $r.find(".o-r").val(), area_zone: $r.find(".o-z").val(),
				is_central_kitchen: $r.find(".o-ck").is(":checked") ? 1 : 0, allow_menu_override: $r.find(".o-ov").is(":checked") ? 1 : 0 });
			this.toast(__("Saved"));
		});
	},

	// ------------------------------------------------------------------ publications
	async master_publications($b) {
		const key = this._mkey;
		const d = await this.call("multioutlet.list_publications", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		this.m_wrap($b, `<button class="rp-btn primary" data-new>${icon("plus")} ${__("New publication")}</button>`,
			`<p class="rp-muted">${d.central_menu ? __("Central menu is on: an outlet sells a shared dish only once it is published there.") : __("Central menu is off: every outlet sells all shared dishes; publishing still records which outlets got which items and can reset prices or withdraw items. Turn it on in Settings > Head office.")}</p>
			${d.rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Publication")}</th><th>${__("Action")}</th><th class="r">${__("Items")}</th><th>${__("Outlets and result")}</th><th>${__("Status")}</th><th></th></tr></thead><tbody>
			${d.rows.map((p) => `<tr><td><b>${esc(p.title)}</b><br><small class="rp-muted">${esc(p.name)} · ${esc(String(p.published_on || p.effective_from || p.creation).slice(0, 16))}</small></td><td>${esc(__(p.action))}</td><td class="r">${p.items}</td>
				<td>${p.outlets.map((x) => `<div><small>${esc(x.outlet_name || x.outlet)} ${badge(x.status)}${x.items_published ? ` ${x.items_published}` : ""}${x.error ? ` <span style="color:var(--rp-red)">${esc(x.error)}</span>` : ""}${x.platform_push ? ` · ${esc(x.platform_push)}` : ""}</small></div>`).join("")}</td>
				<td>${badge(p.status)}</td><td class="r">${["Draft", "Scheduled"].includes(p.status) ? `<button class="rp-btn sm primary" data-pub="${esc(p.name)}">${icon("send")} ${__("Publish")}</button>` : ["Failed", "Partly Failed"].includes(p.status) ? `<button class="rp-btn sm" data-pub="${esc(p.name)}">${icon("refresh")} ${__("Retry failed")}</button>` : ""}</td></tr>`).join("")}</tbody></table>` : `<p class="rp-muted">${__("Nothing published yet.")}</p>`}`);
		const reload = () => this.master_publications($b.off());
		$b.on("click", "[data-pub]", async (e) => { const s = await this.call("multioutlet.publish", { name: e.currentTarget.dataset.pub }); this.toast(__(s)); reload(); });
		$b.on("click", "[data-new]", () => {
			const cats = [...new Set(d.menu.map((m) => m.category || ""))];
			const m = this.modal({ title: __("New publication"), wide: true,
				body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Title")}</label><input class="f-t" value="${esc(__("Menu update {0}", [frappe.datetime.get_today()]))}"></div>
					<div class="rp-field"><label>${__("Action")}</label><select class="f-a"><option value="Publish">${__("Publish (add / update)")}</option><option value="Withdraw">${__("Withdraw (take off)")}</option></select></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Publish at (empty = now)")}</label><input type="datetime-local" class="f-at"></div>
					<div><label class="rp-check"><input type="checkbox" class="f-rs"> ${__("Reset outlet prices to the central price")}</label><label class="rp-check"><input type="checkbox" class="f-pp"> ${__("Push the menu to delivery platforms")}</label></div></div>
					<h4>${__("Outlets")} <a data-allo>${__("all")}</a></h4><div style="columns:3">${d.outlets.map((o) => `<label class="rp-check"><input type="checkbox" class="f-o" value="${esc(o.name)}"> ${esc(o.outlet_name)} <small class="rp-muted">${esc([o.brand, o.region, o.area_zone].filter(Boolean).join(" / "))}</small></label>`).join("")}</div>
					<h4>${__("Items")} <a data-alli>${__("all")}</a> <input class="rp-input f-q" placeholder="${__("Search")}" style="width:200px;display:inline-block"></h4>
					<div style="max-height:320px;overflow:auto">${cats.map((c) => `<div class="cat"><b>${esc(c || __("No category"))}</b> <a data-cat="${esc(c)}">${__("all")}</a><div style="columns:3">${d.menu.filter((x) => (x.category || "") === c).map((x) => `<label class="rp-check it" data-n="${esc((x.item_name || "").toLowerCase())}"><input type="checkbox" class="f-i" data-c="${esc(c)}" value="${esc(x.name)}"> ${esc(x.item_name)} <small class="rp-muted">${this.fmt(x.rate || 0)}</small></label>`).join("")}</div></div>`).join("")}</div>`,
				footer: `<button class="rp-btn" data-save>${__("Save draft")}</button><button class="rp-btn primary" data-go>${icon("send")} ${__("Save and publish")}</button>` });
			m.$.on("click", "[data-allo]", () => m.$.find(".f-o").prop("checked", true));
			m.$.on("click", "[data-alli]", () => m.$.find(".f-i:visible").prop("checked", true));
			m.$.on("click", "[data-cat]", (e) => m.$.find(`.f-i[data-c="${e.currentTarget.dataset.cat}"]`).prop("checked", true));
			m.$.on("input", ".f-q", (e) => { const q = e.currentTarget.value.toLowerCase(); m.$.find(".it").each((_, el) => $(el).toggle(!q || el.dataset.n.includes(q))); });
			const save = async (go) => {
				const name = await this.call("multioutlet.save_publication", { data: JSON.stringify({ title: m.$.find(".f-t").val(), action: m.$.find(".f-a").val(),
					effective_from: (m.$.find(".f-at").val() || "").replace("T", " ") || null, reset_overrides: m.$.find(".f-rs").is(":checked") ? 1 : 0,
					push_platforms: m.$.find(".f-pp").is(":checked") ? 1 : 0, outlets: m.$.find(".f-o:checked").toArray().map((x) => x.value), items: m.$.find(".f-i:checked").toArray().map((x) => x.value) }) });
				if (go) this.toast(__(await this.call("multioutlet.publish", { name })));
				m.close(true);
				reload();
			};
			m.$.on("click", "[data-save]", () => save(false));
			m.$.on("click", "[data-go]", () => save(true));
		});
	},

	// ------------------------------------------------------------------ outlet menu and overrides
	async master_omenu($b) {
		const key = this._mkey;
		let d, pend = [];
		try {
			d = await this.call("multioutlet.outlet_menu", { outlet: this._ho_out || null }, false);
			if (this.is_admin()) pend = await this.call("multioutlet.pending_overrides", {}, false);
		} catch (e) {
			return this.m_wrap($b, "", NOT_READY());
		}
		if (this._mkey !== key) return;
		const q = (this._ho_q || "").toLowerCase();
		const items = d.items.filter((i) => !q || (i.item_name || "").toLowerCase().includes(q));
		this.m_wrap($b, `<input class="rp-input h-q" placeholder="${__("Search")}" value="${esc(this._ho_q || "")}">`,
			`${pend.length ? `<div class="rp-card rp-pad" style="margin-bottom:12px"><h4>${__("Waiting for head office")} (${pend.length})</h4><table class="rp-tbl"><tbody>${pend.map((p) => `<tr><td>${esc(p.outlet_name)}</td><td><b>${esc(p.item_name)}</b></td>
				<td>${p.requested_unavailable ? __("stop selling here") : `${this.fmt(p.central_rate)} → <b>${this.fmt(p.requested_rate)}</b>`}</td><td><small>${esc(p.reason || "")}</small></td>
				<td class="r"><button class="rp-btn sm green" data-ok="${esc(p.name)}">${__("Approve")}</button><button class="rp-btn sm danger" data-no="${esc(p.name)}">${__("Reject")}</button></td></tr>`).join("")}</tbody></table></div>` : ""}
			<p class="rp-muted">${esc(d.outlet_name)}: ${d.allow_override ? __("this outlet may change shared dishes; up to ±{0}% is live at once, more waits for head office.", [d.max_percent]) : __("this outlet may not change shared dishes (head office allows it in Brands, regions & zones).")}</p>
			<table class="rp-tbl"><thead><tr><th>${__("Dish")}</th><th>${__("Category")}</th><th>${__("Sold here")}</th><th class="r">${__("Central price")}</th><th class="r">${__("Price here")}</th><th>${__("Override")}</th><th></th></tr></thead><tbody>
			${items.map((i) => `<tr><td><b>${esc(i.item_name)}</b></td><td>${esc(i.category || "")}</td><td>${i.listed ? icon("check") : "-"}</td><td class="r">${this.fmt(i.central_rate)}</td>
				<td class="r">${i.outlet_rate !== i.central_rate ? `<b>${this.fmt(i.outlet_rate)}</b>` : this.fmt(i.outlet_rate)}</td><td>${badge(i.override_status)}${i.override_status === "Pending Approval" ? ` <small>${i.requested_unavailable ? __("stop selling") : this.fmt(i.requested_rate)}</small>` : ""}</td>
				<td class="r">${d.allow_override || this.is_admin() ? `<button class="rp-btn sm" data-ov="${esc(i.name)}">${icon("edit")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`);
		const reload = () => this.master_omenu($b.off());
		$b.on("change", ".h-q", (e) => { this._ho_q = e.currentTarget.value; reload(); });
		$b.on("click", "[data-ok]", async (e) => { await this.call("multioutlet.decide_override", { name: e.currentTarget.dataset.ok, approve: 1 }); reload(); });
		$b.on("click", "[data-no]", async (e) => { const note = await this.text_prompt(__("Why is it rejected?"), ""); if (note == null) return; await this.call("multioutlet.decide_override", { name: e.currentTarget.dataset.no, approve: 0, note }); reload(); });
		$b.on("click", "[data-ov]", (e) => {
			const i = d.items.find((x) => x.name === e.currentTarget.dataset.ov);
			const m = this.modal({ title: i.item_name,
				body: `<p class="rp-muted">${__("Central price")}: ${this.fmt(i.central_rate)}</p>
					<div class="rp-field"><label>${__("Price at this outlet (0 = central price)")}</label><input type="number" step="0.01" class="f-r" value="${i.outlet_rate !== i.central_rate ? i.outlet_rate : 0}"></div>
					<label class="rp-check"><input type="checkbox" class="f-u" ${i.unavailable ? "checked" : ""}> ${__("Do not sell it at this outlet")}</label>
					<div class="rp-field"><label>${__("Reason")}</label><input class="f-why"></div>`,
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				const s = await this.call("multioutlet.request_override", { menu_item: i.name, rate: m.$.find(".f-r").val() || 0, unavailable: m.$.find(".f-u").is(":checked") ? 1 : 0, reason: m.$.find(".f-why").val() });
				this.toast(s === "Active" ? __("Live at this outlet") : __("Sent to head office for approval"));
				m.close(true);
				reload();
			});
		});
	},

	// ------------------------------------------------------------------ transfers
	async master_transfers($b) {
		const key = this._mkey;
		const d = await this.call("multioutlet.list_transfers", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		const mine = (o) => d.is_admin || o === d.me;
		this.m_wrap($b, `<button class="rp-btn primary" data-new="in">${icon("plus")} ${__("Request stock")}</button><button class="rp-btn" data-new="out">${icon("send")} ${__("Send stock")}</button>`,
			d.rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Transfer")}</th><th>${__("From")}</th><th>${__("To")}</th><th>${__("Items")}</th><th class="r">${__("Value")}</th><th>${__("Status")}</th><th></th></tr></thead><tbody>
			${d.rows.map((t) => `<tr><td><b>${esc(t.name)}</b><br><small class="rp-muted">${esc(__(t.kind))} · ${esc(String(t.creation).slice(0, 10))}${t.required_by ? ` · ${__("needed by {0}", [t.required_by])}` : ""}</small></td>
				<td>${esc(t.from_name)}</td><td>${esc(t.to_name)}</td><td><small>${t.items.map((i) => `${esc(i.item_name)} ${i.qty_sent || i.qty_requested} ${esc(i.uom || "")}${i.variance_qty ? ` <b style="color:var(--rp-red)">-${i.variance_qty}</b>` : ""}`).join("<br>")}</small></td>
				<td class="r">${t.transfer_value ? this.fmt(t.transfer_value) : ""}${t.variance_value ? `<br><small>${__("short")} ${this.fmt(t.variance_value)}</small>` : ""}</td><td>${badge(t.status)}</td>
				<td class="r">${t.status === "Requested" && mine(t.from_outlet) ? `<button class="rp-btn sm green" data-ap="${esc(t.name)}">${__("Approve")}</button><button class="rp-btn sm danger" data-rj="${esc(t.name)}">${__("Reject")}</button>` : ""}
					${["Requested", "Approved"].includes(t.status) && mine(t.from_outlet) ? `<button class="rp-btn sm primary" data-ds="${esc(t.name)}">${icon("truck")} ${__("Dispatch")}</button>` : ""}
					${t.status === "Dispatched" && mine(t.to_outlet) ? `<button class="rp-btn sm primary" data-rc="${esc(t.name)}">${icon("check")} ${__("Receive")}</button>` : ""}
					${["Requested", "Approved"].includes(t.status) ? `<button class="rp-btn sm ghost" data-cn="${esc(t.name)}">${icon("x")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No transfers yet.")}</p>`);
		const reload = () => this.master_transfers($b.off());
		const qty_modal = (t, field, title, btn, note) => new Promise((resolve) => {
			const m = this.modal({ title: `${title} · ${t.name}`,
				body: `<table class="rp-tbl"><thead><tr><th>${__("Item")}</th><th class="r">${field === "qty_sent" ? __("Requested") : __("Sent")}</th><th class="r">${field === "qty_sent" ? __("Send") : __("Received")}</th>${field === "qty_received" ? `<th>${__("Note")}</th>` : ""}</tr></thead><tbody>
					${t.items.map((i) => `<tr data-i="${i.idx}"><td>${esc(i.item_name)} <small>${esc(i.uom || "")}</small></td><td class="r">${field === "qty_sent" ? i.qty_requested : i.qty_sent}</td>
					<td class="r"><input type="number" step="0.001" class="q" style="width:90px" value="${field === "qty_sent" ? i.qty_sent || i.qty_requested : i.qty_sent}"></td>${field === "qty_received" ? `<td><input class="n"></td>` : ""}</tr>`).join("")}</tbody></table>
					${note ? `<div class="rp-field"><label>${__("Why short or damaged (if any)")}</label><input class="f-note"></div>` : ""}`,
				footer: `<button class="rp-btn primary" data-go>${btn}</button>` });
			m.$.on("click", "[data-go]", () => { const lines = m.$.find("[data-i]").toArray().map((tr) => ({ idx: Number(tr.dataset.i), [field]: $(tr).find(".q").val(), note: $(tr).find(".n").val() })); m.close(true); resolve({ lines, note: m.$.find(".f-note").val() }); });
		});
		$b.on("click", "[data-ap]", async (e) => { await this.call("multioutlet.decide_transfer", { name: e.currentTarget.dataset.ap, approve: 1 }); reload(); });
		$b.on("click", "[data-rj]", async (e) => { const note = await this.text_prompt(__("Why is it rejected?"), ""); if (note == null) return; await this.call("multioutlet.decide_transfer", { name: e.currentTarget.dataset.rj, approve: 0, note }); reload(); });
		$b.on("click", "[data-cn]", async (e) => { const reason = await this.text_prompt(__("Why cancel?"), ""); if (reason == null) return; await this.call("multioutlet.cancel_transfer", { name: e.currentTarget.dataset.cn, reason }); reload(); });
		$b.on("click", "[data-ds]", async (e) => { const t = d.rows.find((x) => x.name === e.currentTarget.dataset.ds); const r = await qty_modal(t, "qty_sent", __("Dispatch"), __("Dispatch")); await this.call("multioutlet.dispatch_transfer", { name: t.name, lines: JSON.stringify(r.lines) }); reload(); });
		$b.on("click", "[data-rc]", async (e) => { const t = d.rows.find((x) => x.name === e.currentTarget.dataset.rc); const r = await qty_modal(t, "qty_received", __("Receive"), __("Confirm receipt"), true); const s = await this.call("multioutlet.receive_transfer", { name: t.name, lines: JSON.stringify(r.lines), note: r.note }); this.toast(__(s)); reload(); });
		$b.on("click", "[data-new]", async (e) => {
			const inward = e.currentTarget.dataset.new === "in";
			const others = d.outlets.filter((o) => o.name !== d.me);
			const m = this.modal({ title: inward ? __("Request stock from") : __("Send stock to"), wide: true,
				body: `<div class="rp-grid2"><div class="rp-field"><label>${inward ? __("From outlet") : __("To outlet")}</label><select class="f-o">${others.map((o) => `<option value="${esc(o.name)}" data-ck="${o.is_central_kitchen ? 1 : 0}">${esc(o.outlet_name)}${o.is_central_kitchen ? " · " + __("central kitchen") : ""}</option>`).join("")}</select></div>
					<div class="rp-field"><label>${__("Needed by")}</label><input type="date" class="f-d"></div></div>
					<div class="rp-field"><label>${__("Find items in stock at the sending outlet")}</label><input class="rp-input f-s" placeholder="${__("Search")}"></div><div class="f-res" style="max-height:180px;overflow:auto"></div>
					<table class="rp-tbl"><thead><tr><th>${__("Item")}</th><th class="r">${__("Qty")}</th><th></th></tr></thead><tbody class="f-lines"></tbody></table>
					<div class="rp-field"><label>${__("Note")}</label><input class="f-n"></div>`,
				footer: `<button class="rp-btn primary" data-go>${inward ? __("Send request") : __("Create")}</button>` });
			const src = () => (inward ? m.$.find(".f-o").val() : d.me);
			// what the sending outlet has in stock: listed when the box is clicked, narrowed by typing, again when the outlet changes
			const search = this.live_search(m.$, ".f-s", ".f-res", async (q) => {
				const rows = await this.call("multioutlet.item_stock", { outlet: src(), txt: q }, false);
				return rows.map((r) => `<div><a data-add="${esc(r.item)}" data-nm="${esc(r.item_name)}" data-u="${esc(r.uom)}">${esc(r.item_name)}</a> <small class="rp-muted">${r.qty} ${esc(r.uom)}</small></div>`).join("")
					|| `<p class="rp-muted">${q ? __("No match") : __("Nothing in stock there.")}</p>`;
			});
			m.$.on("change", ".f-o", search);
			m.$.on("click", "[data-add]", (ev) => { const a = ev.currentTarget.dataset; if (m.$.find(`.f-lines [data-it="${a.add}"]`).length) return; m.$.find(".f-lines").append(`<tr data-it="${esc(a.add)}"><td>${esc(a.nm)} <small>${esc(a.u)}</small></td><td class="r"><input type="number" step="0.001" class="q" style="width:90px" value="1"></td><td><button class="rp-btn sm ghost" data-rm>${icon("x")}</button></td></tr>`); });
			m.$.on("click", "[data-rm]", (ev) => $(ev.currentTarget).closest("tr").remove());
			search();
			m.$.on("click", "[data-go]", async () => {
				const other = m.$.find(".f-o").val();
				const ck = m.$.find(".f-o option:selected").data("ck") === 1;
				await this.call("multioutlet.create_transfer", { from_outlet: inward ? other : d.me, to_outlet: inward ? d.me : other, kind: inward && ck ? "Central kitchen supply" : "Inter-outlet",
					required_by: m.$.find(".f-d").val() || null, notes: m.$.find(".f-n").val(), items: JSON.stringify(m.$.find(".f-lines tr").toArray().map((tr) => ({ item: tr.dataset.it, qty: $(tr).find(".q").val() }))) });
				m.close(true);
				reload();
			});
		});
	},

	// ------------------------------------------------------------------ central buying
	async master_centralbuy($b) {
		const key = this._mkey;
		const d = await this.call("multioutlet.central_demand", {}, false);
		if (this._mkey !== key) return;
		this.m_wrap($b, `<button class="rp-btn" data-rfq ${d.items.length ? "" : "disabled"}>${icon("clipboard")} ${__("One RFQ for everything")}</button><button class="rp-btn primary" data-order ${d.requests.length ? "" : "disabled"}>${icon("truck")} ${__("Order the ticked requests")}</button>`,
			`<p class="rp-muted">${__("Approved material requests of every outlet that are not ordered yet. Each request becomes its own purchase order, delivered to its outlet; or the central kitchen supplies it.")}</p>
			<h4>${__("Requests")}</h4>${d.requests.length ? `<table class="rp-tbl"><thead><tr><th></th><th>${__("Request")}</th><th>${__("Outlet")}</th><th>${__("Needed by")}</th><th class="r">${__("Lines")}</th><th class="r">${__("Estimate")}</th><th>${__("Supplier")}</th><th></th></tr></thead><tbody>
			${d.requests.map((r) => `<tr data-mr="${esc(r.name)}"><td><input type="checkbox" class="pick" checked></td><td>${esc(r.name)} ${r.priority === "Urgent" ? `<span class="rp-badge bad">${__("urgent")}</span>` : ""}</td><td>${esc(r.outlet_name)}</td><td>${esc(r.required_by || "")}</td><td class="r">${r.lines}</td><td class="r">${this.fmt(r.value)}</td>
				<td><input class="rp-input sup" list="rp-sups" value="${esc(r.suppliers[0] || "")}" placeholder="${__("Supplier")}">${r.suppliers.length > 1 ? `<small class="rp-muted">${__("usual suppliers")}: ${r.suppliers.map(esc).join(", ")}</small>` : ""}</td>
				<td>${d.kitchens.length ? `<button class="rp-btn sm" data-ck="${esc(r.name)}">${icon("restaurant")} ${__("From central kitchen")}</button>` : ""}</td></tr>`).join("")}</tbody></table>` : `<p class="rp-muted">${__("Nothing waiting.")}</p>`}
			<h4>${__("Combined quantities")}</h4>${d.items.length ? `<table class="rp-tbl"><thead><tr><th>${__("Item")}</th><th>${__("Usual supplier")}</th><th class="r">${__("Total")}</th><th>${__("By outlet")}</th></tr></thead><tbody>
			${d.items.map((i) => `<tr><td>${esc(i.item_name)}</td><td>${esc(i.supplier || "")}</td><td class="r"><b>${i.qty}</b> ${esc(i.uom || "")}</td><td><small>${Object.entries(i.outlets).map(([o, q]) => `${esc(d.outlet_names[o] || o)} ${q}`).join(" · ")}</small></td></tr>`).join("")}</tbody></table>` : ""}`);
		const reload = () => this.master_centralbuy($b.off());
		$b.on("click", "[data-order]", async () => {
			const orders = $b.find("[data-mr]").toArray().filter((tr) => $(tr).find(".pick").is(":checked")).map((tr) => ({ material_request: tr.dataset.mr, supplier: $(tr).find(".sup").val() }));
			if (orders.some((o) => !o.supplier)) return this.toast(__("Choose a supplier for every ticked request"));
			const r = await this.call("multioutlet.central_order", { orders: JSON.stringify(orders) });
			frappe.msgprint(`${__("{0} purchase order(s) placed", [r.done.length])}${r.failed.length ? `<br>${r.failed.map((f) => `${esc(f.material_request)}: ${esc(f.error)}`).join("<br>")}` : ""}`);
			reload();
		});
		$b.on("click", "[data-rfq]", async () => {
			const name = await this.call("multioutlet.central_rfq", { items: JSON.stringify(d.items.map((i) => ({ item: i.item, qty: i.qty, uom: i.uom }))) });
			this.toast(__("RFQ {0} created: send it to suppliers from Purchasing", [name && (name.name || name)]));
		});
		$b.on("click", "[data-ck]", async (e) => {
			const kitchen = d.kitchens.length === 1 ? d.kitchens[0].name : await new Promise((res) => {
				const m = this.modal({ title: __("Which central kitchen?"), body: d.kitchens.map((k) => `<button class="rp-btn" data-k="${esc(k.name)}">${esc(k.outlet_name)}</button>`).join(" ") });
				m.$.on("click", "[data-k]", (ev) => { m.close(true); res(ev.currentTarget.dataset.k); });
			});
			const t = await this.call("multioutlet.supply_from_kitchen", { material_request: e.currentTarget.dataset.ck, kitchen });
			this.toast(__("Transfer {0} created for the central kitchen to dispatch", [t]));
			reload();
		});
	},

	// ------------------------------------------------------------------ change history
	async master_mdchanges($b) {
		const key = this._mkey;
		const rows = await this.call("multioutlet.master_changes", { doctype: this._ho_dt || null }, false);
		if (this._mkey !== key) return;
		const types = ["", "RPOS Menu Item", "Item Price", "RPOS Outlet", "RPOS Staff", "RPOS Settings", "RPOS Menu Category", "RPOS Coupon", "Supplier", "RPOS Approval Rule"];
		this.m_wrap($b, `<select class="rp-input h-dt">${types.map((t) => `<option value="${esc(t)}" ${t === (this._ho_dt || "") ? "selected" : ""}>${esc(t ? __(t) : __("All records"))}</option>`).join("")}</select>`,
			rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("When")}</th><th>${__("Record")}</th><th>${__("What changed")}</th></tr></thead><tbody>
			${rows.map((r) => `<tr><td><small>${esc(String(r.creation).slice(0, 16))}</small></td><td>${esc(r.reason || "")}</td><td><small>${esc(r.details || "")}</small></td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No changes recorded yet.")}</p>`);
		$b.on("change", ".h-dt", (e) => { this._ho_dt = e.currentTarget.value; this.master_mdchanges($b.off()); });
	},
};
})();
