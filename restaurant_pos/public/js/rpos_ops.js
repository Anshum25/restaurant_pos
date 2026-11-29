// Restaurant POS portal: floor side panel (quick actions, waiting list, takeaway/delivery queue),
// receipt (screen + print), and the Masters screen. Mixed into the RPOS class (see page/rpos/rpos.js).
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;

// Receipt styles: used on screen (inside .rp-receipt) and in the print window, so both look the same.
window.RP_RECEIPT_CSS = `
.rc { font: 13px/1.4 Inter, "Helvetica Neue", Arial, "IBM Plex Sans Arabic", Tahoma, sans-serif; color: #111; }
.rc .h { text-align: center; font-size: 19px; font-weight: 800; letter-spacing: .2px; text-transform: uppercase; line-height: 1.2; margin: 0; }
.rc .har { text-align: center; direction: rtl; font-size: 14px; font-weight: 600; margin-top: 2px; }
.rc .meta { text-align: center; font-size: 11.5px; color: #333; margin-top: 3px; }
.rc .ttl { text-align: center; font-size: 13px; font-weight: 800; letter-spacing: 3px; margin: 8px 0 0; }
.rc .tar { text-align: center; direction: rtl; font-size: 12px; margin-bottom: 4px; }
.rc .dash { border-top: 1px dashed #555; margin: 7px 0; }
.rc .solid { border-top: 1.5px solid #111; margin: 6px 0; }
.rc .kv { display: flex; justify-content: space-between; gap: 8px; font-size: 13px; }
.rc .kv b { font-weight: 700; text-align: right; }
.rc table { width: 100%; border-collapse: collapse; }
.rc th { font-size: 12.5px; font-weight: 700; text-align: right; padding: 2px 0 5px; border-bottom: 1.5px solid #111; }
.rc th:first-child, .rc td:first-child { text-align: left; }
.rc td { text-align: right; padding: 1px 0; font-size: 13px; vertical-align: top; }
.rc td.n { padding-top: 7px; font-weight: 700; font-size: 14px; }
.rc td.ar { direction: rtl; text-align: right; font-size: 12px; color: #333; padding: 0; }
.rc .tot { display: flex; justify-content: space-between; align-items: baseline; font-size: 21px; font-weight: 800; padding: 3px 0; }
.rc .foot { text-align: center; font-weight: 700; font-size: 14px; margin-top: 4px; }
.rc .foot small { display: block; font-weight: 600; font-size: 12.5px; }
.rc .dup { text-align: center; font-weight: 800; letter-spacing: 2px; border: 1.5px solid #111; padding: 2px; margin-top: 6px; }
`;

window.RPOSOps = {
	// ================================================================== receipt
	receipt_html(b, reprint) {
		const o = this.boot.outlet;
		const paid = b.status === "Paid";
		const n2 = (v) => format_number(v || 0, null, 2);
		const ar_of = (name) => {
			const it = (this.boot.items || []).find((i) => i.item_name && name && name.startsWith(i.item_name));
			return it && it.item_name_ar ? it.item_name_ar : "";
		};
		const qty = (b.items || []).reduce((s, i) => s + (Number(i.qty) || 0), 0);
		const when = `${frappe.datetime.str_to_user(b.posting_date)} ${(b.posting_time || "").slice(0, 5)}`;
		const rows = [
			[paid ? __("Bill No") : __("Order"), paid ? b.sales_invoice || b.name : b.order || b.name],
			[__("Date"), when],
			[b.order_type === "Dine-in" ? __("Table") : __("Type"), b.table_name || __(b.order_type || "")],
			b.waiter_name ? [__("Waiter"), b.waiter_name] : null,
			paid && b.cashier_name ? [__("Cashier"), b.cashier_name] : null,
			b.customer_name && b.customer !== o.customer ? [__("Customer"), b.customer_name] : null,
		].filter(Boolean);
		return `
			<p class="h">${esc(o.outlet_name)}</p>${o.outlet_name_ar ? `<div class="har">${esc(o.outlet_name_ar)}</div>` : ""}
			${o.address ? `<div class="meta">${esc(o.address).replace(/\n/g, "<br>")}</div>` : ""}
			${o.phone || o.vat_number || o.cr_number || o.gstin ? `<div class="meta">${[o.phone ? __("Tel") + " " + esc(o.phone) : "", o.vat_number ? __("VAT No") + " " + esc(o.vat_number) : o.gstin ? "GSTIN " + esc(o.gstin) : "", o.cr_number ? __("CR") + " " + esc(o.cr_number) : ""].filter(Boolean).join(" · ")}</div>` : ""}
			<div class="ttl">${paid ? __("TAX INVOICE") : __("PRE-BILL")}</div>
			${paid ? `<div class="tar">فاتورة ضريبية مبسطة</div>` : `<div class="tar">${__("Not paid")}</div>`}
			<div class="dash"></div>
			${rows.map(([k, v]) => `<div class="kv"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("")}
			<div class="dash"></div>
			<table><thead><tr><th>${__("Item")}</th><th>${__("Qty")}</th><th>${__("Rate")}</th><th>${__("Amount")}</th></tr></thead><tbody>
			${(b.items || []).map((i) => {
				const ar = ar_of(i.item_name);
				return `<tr><td class="n" colspan="4">${esc(i.item_name)}</td></tr>${ar ? `<tr><td class="ar" colspan="4">${esc(ar)}</td></tr>` : ""}
					<tr><td></td><td>${format_number(i.qty, null, Number.isInteger(Number(i.qty)) ? 0 : 2)}</td><td>${n2(i.rate)}</td><td>${n2(i.amount)}</td></tr>`;
			}).join("")}</tbody></table>
			<div class="dash"></div>
			<div class="kv"><span>${__("Items {0} · Qty {1}", [(b.items || []).length, format_number(qty, null, 0)])}</span></div>
			<div class="kv"><span>${__("Subtotal")}</span><span>${n2(b.net_total)}</span></div>
			${b.discount_amount ? `<div class="kv"><span>${__("Discount")}${b.discount_reason ? " (" + esc(b.discount_reason) + ")" : ""}</span><span>-${n2(b.discount_amount)}</span></div>` : ""}
			${(b.taxes || []).map((t) => `<div class="kv"><span>${esc(t.description)}</span><span>${n2(t.tax_amount)}</span></div>`).join("")}
			${b.rounding_adjustment ? `<div class="kv"><span>${__("Round off")}</span><span>${n2(b.rounding_adjustment)}</span></div>` : ""}
			<div class="solid"></div>
			<div class="tot"><span>${__("TOTAL")}</span><span>${esc(this.fmt(b.payable_amount))}</span></div>
			<div class="solid"></div>
			${paid ? `${(b.payments || []).map((p) => `<div class="kv"><span>${esc(p.mode_of_payment)}</span><span>${n2(p.amount)}</span></div>`).join("")}
				${b.change_amount ? `<div class="kv"><span>${__("Change")}</span><span>${n2(b.change_amount)}</span></div>` : ""}<div class="dash"></div>` : ""}
			<div class="foot">${(o.bill_footer || __("Thank you for dining with us")).split("\n").map((l, i) => (i ? `<small>${esc(l)}</small>` : esc(l))).join("")}</div>
			${reprint ? `<div class="dup">${__("COPY")}</div>` : ""}`;
	},
	receipt_preview(b, change) {
		const m = this.modal({
			title: __("Receipt"),
			body: `<style>${window.RP_RECEIPT_CSS}</style>
				${change ? `<div class="rp-balance ok" style="margin:0 0 14px">${__("Give change {0}", [this.fmt(change)])}</div>` : ""}
				<div class="rp-receipt"><div class="rc">${this.receipt_html(b)}</div></div>`,
			footer: `<span class="rp-muted grow">${esc(b.sales_invoice || b.name)}</span><button class="rp-btn" data-x>${__("Close")}</button>
				<button class="rp-btn primary big" data-print>${icon("printer")} ${__("Print")} <kbd class="rp-kbd">P</kbd></button>`,
		});
		const print = () => {
			this.print_bill(b);
			this.call("bill_printed", { token: this.tok(), bill: b.name }, false).catch(() => {});
			m.close(true);
		};
		m.$.on("click", "[data-print]", print);
		$(document).off("keydown.rprc").on("keydown.rprc", (e) => {
			if (!document.body.contains(m.$[0])) return $(document).off("keydown.rprc");
			if ((e.key === "p" || e.key === "P") && !$(e.target).is("input, textarea")) {
				e.preventDefault();
				print();
			} else if (e.key === "Escape") m.close(true);
		});
		m.$.find("[data-print]").trigger("focus");
	},

	// ================================================================== floor side panel
	render_panel() {
		const acts = [
			["new_takeaway", "bag", __("Takeaway"), "Takeaway", "order", "primary"],
			["new_takeaway", "truck", __("Delivery"), "Delivery", "order", "primary"],
			["active_orders", "list", __("Open orders"), "", "order"],
			["merge_tables", "link", __("Merge tables"), "", "order"],
			["nav", "receipt", __("Bills"), "bills", "pay"],
			["nav", "monitor", __("Kitchen"), "kitchen", "kitchen"],
			["availability", "slash", __("Sold out"), "", "kitchen"],
			["shift", "lock", this.boot.shift ? __("Close shift") : __("Open shift"), "", "pay"],
		].filter((a) => this.can(a[4]));
		this.$root.find(".rp-fpanel").html(`
			<div class="rp-pgrid">${acts.map(([a, ic, l, arg, , cls]) => `<button class="rp-pbtn ${cls || ""}" data-a="${a}" ${a === "nav" ? `data-s="${arg}"` : arg ? `data-t="${arg}"` : ""}>${icon(ic)}<span>${l}</span></button>`).join("")}</div>
			<div class="rp-psec"><div class="rp-psec-h">${icon("users")} ${__("Waiting list")} <span class="rp-badge rp-wl-n">0</span>
				<button class="rp-btn sm primary" data-wl="add" style="margin-left:auto">${icon("plus")} ${__("Add")}</button></div>
				<div class="rp-wl-form" style="display:none">
					<input class="rp-input wl-name" placeholder="${__("Guest name")}">
					<div class="rp-wl-row"><input class="rp-input wl-phone" placeholder="${__("Mobile")}" inputmode="tel">
					<div class="rp-qty"><button data-wl="dec">${icon("minus")}</button><span class="wl-size">2</span><button data-wl="inc">${icon("plus")}</button></div></div>
					<div class="rp-wl-row"><button class="rp-btn sm" data-wl="cancel">${__("Cancel")}</button><button class="rp-btn sm primary" data-wl="save" style="flex:1">${__("Add to list")}</button></div>
				</div>
				<div class="rp-wl-list"></div></div>
			<div class="rp-psec"><div class="rp-psec-h">${icon("bag")} ${__("Takeaway & delivery")} <span class="rp-badge rp-tq-n">0</span></div><div class="rp-tq-list"></div></div>`);
		const $p = this.$root.find(".rp-fpanel");
		let size = 2;
		$p.on("click", "[data-wl]", async (e) => {
			const a = e.currentTarget.dataset.wl;
			const $f = $p.find(".rp-wl-form");
			if (a === "add") return $f.slideDown(120) && $f.find(".wl-name").trigger("focus");
			if (a === "cancel") return $f.slideUp(120);
			if (a === "inc" || a === "dec") {
				size = Math.max(1, Math.min(40, size + (a === "inc" ? 1 : -1)));
				return $f.find(".wl-size").text(size);
			}
			if (a === "save") {
				const name = $f.find(".wl-name").val().trim();
				if (!name) return this.toast(__("Enter the guest name"));
				await this.call("add_waitlist", { guest_name: name, party_size: size, phone: $f.find(".wl-phone").val() }, false);
				$f.find("input").val("");
				size = 2;
				$f.find(".wl-size").text(size);
				$f.slideUp(120);
				this.load_panel();
			}
		});
		$p.on("keydown", ".wl-name, .wl-phone", (e) => e.key === "Enter" && $p.find("[data-wl=save]").trigger("click"));
		$p.on("click", "[data-seat]", (e) => this.seat_guest(e.currentTarget.dataset.seat));
		$p.on("click", "[data-left]", async (e) => {
			await this.call("remove_waitlist", { name: e.currentTarget.dataset.left }, false);
			this.load_panel();
		});
		$p.on("click", "[data-tq]", (e) => this.load_order(e.currentTarget.dataset.tq));
		this.load_panel();
	},
	async load_panel() {
		if (this.screen !== "floor") return;
		const [wl, orders] = await Promise.all([this.call("get_waitlist", {}, false), this.call("get_active_orders", {}, false)]);
		this._waitlist = wl.rows;
		const off = moment(wl.server_time).diff(moment());
		const now = moment().add(off, "ms");
		const $p = this.$root.find(".rp-fpanel");
		$p.find(".rp-wl-n").text(wl.rows.length);
		$p.find(".rp-wl-list").html(wl.rows.length
			? wl.rows.map((w) => {
				const mins = Math.max(0, now.diff(moment(w.creation), "minutes"));
				const fit = this.best_table(w.party_size);
				return `<div class="rp-wl ${mins >= 20 ? "late" : ""}"><div class="grow"><b>${esc(w.guest_name)}</b> <span class="rp-badge">${w.party_size} ${icon("user")}</span>
					<small>${mins} ${__("min")}${w.phone ? " · " + esc(w.phone) : ""}${fit ? ` · ${__("fits")} <b>${esc(fit.table_name)}</b>` : ""}</small></div>
					<button class="rp-btn sm primary" data-seat="${esc(w.name)}">${__("Seat")}</button><button class="rp-btn sm ghost icon" data-left="${esc(w.name)}" title="${__("Left")}">${icon("x")}</button></div>`;
			}).join("")
			: `<p class="rp-muted rp-pempty">${__("Nobody is waiting")}</p>`);
		const tq = orders.filter((r) => r.order_type !== "Dine-in");
		$p.find(".rp-tq-n").text(tq.length);
		$p.find(".rp-tq-list").html(tq.length
			? tq.map((r) => `<button class="rp-wl" data-tq="${esc(r.name)}"><div class="grow" style="text-align:left"><b>${esc(__(r.order_type))}</b> <small style="display:inline">${esc(r.name)}</small>
				<small>${frappe.datetime.prettyDate(r.creation)}${r.customer && r.customer !== this.boot.outlet.customer ? " · " + esc(r.customer) : ""}</small></div>
				<span class="rp-badge ${r.status === "On Hold" ? "warn" : ""}">${__(r.status)}</span><b class="rp-num">${this.fmt(r.net_total)}</b></button>`).join("")
			: `<p class="rp-muted rp-pempty">${__("No open takeaway or delivery orders")}</p>`);
	},
	best_table(size) {
		const free = (this.tables || []).filter((t) => !t.current_order && t.status === "Available" && (t.capacity || 0) >= size);
		free.sort((a, b) => a.capacity - b.capacity || (a.floor === this.floor ? -1 : 1));
		return free[0];
	},
	async seat_guest(name) {
		const w = (this._waitlist || []).find((x) => x.name === name);
		if (!w) return;
		const t = await this.pick_table(__("Seat {0} ({1} guests) at", [w.guest_name, w.party_size]),
			(x) => !x.current_order && x.status !== "Cleaning" && x.status !== "Occupied");
		if (!t) return;
		if ((t.capacity || 0) < w.party_size && !(await this.confirm(__("{0} has {1} seats for {2} guests. Seat them anyway?", [t.table_name, t.capacity, w.party_size])))) return;
		const o = await this.call("seat_waitlist", { name, table: t.name });
		this.toast(__("{0} seated at {1}", [w.guest_name, t.table_name]));
		this.show_order(o);
	},

	// ================================================================== masters
	async go_masters() {
		const $c = this.shell("masters", __("Masters"), __("Master data for {0}", [this.boot.outlet.outlet_name]));
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-mgrid"></div></div>`);
		const s = await this.call("backoffice.get_masters_summary", {}, false);
		const n = s.counts;
		const admin = s.is_admin;
		const cards = [
			["dishes", "book", __("Dishes"), __("Menu items, prices, photos, Arabic names"), n.dishes, () => this.go_menu()],
			["categories", "layers", __("Categories"), __("Menu groups, order and colours"), n.categories, () => this.master_categories()],
			["modifiers", "sliders", __("Modifiers"), __("Options like rice choice, spice level, sides"), n.modifiers, () => this.master_modifiers()],
			["stations", "monitor", __("Kitchen stations"), __("Where each dish is cooked"), n.stations, () => this.master_stations()],
			["floors", "layout", __("Floors & tables"), __("{0} floors · {1} tables", [n.floors, n.tables]), n.tables, () => { this.go_tables().then(() => this.a_edit_layout()); }],
			["branches", "home", __("Branches"), __("Restaurants / outlets"), n.branches, () => this.master_branches(), true],
			["users", "users", __("Users"), __("Admin, Manager and Staff logins"), n.users, () => this.go_users()],
			["suppliers", "truck", __("Suppliers"), __("Who you buy from"), n.suppliers, () => this.go_purchasing("suppliers")],
			["materials", "package", __("Raw materials"), __("Stock items, par levels, last rates"), n.materials, () => this.go_purchasing("stock")],
			["reasons", "percent", __("Discount reasons"), __("Reasons cashiers pick for discounts"), n.reasons, () => this.master_reasons()],
			["payments", "card", __("Payment methods"), __("Cash, Mada, cards for this branch"), n.payments, () => this.master_payments()],
		].filter((c) => admin || !c[6]);
		this._mcards = cards;
		$c.find(".rp-mgrid").html(cards.map(([k, ic, t, d, cnt]) => `<button class="rp-mcard" data-mk="${k}"><span class="ic">${icon(ic)}</span>
			<span class="grow"><b>${t}</b><small>${esc(d)}</small></span><span class="cnt">${cnt}</span></button>`).join(""));
		$c.on("click", "[data-mk]", (e) => {
			const c = this._mcards.find((x) => x[0] === e.currentTarget.dataset.mk);
			if (c) c[5]();
		});
	},
	async master_categories() {
		this._menu = await this.call("backoffice.get_menu_admin", {}, false);
		this.categories_form();
	},
	async master_modifiers() {
		const rows = await this.call("backoffice.list_modifier_groups", {}, false);
		const admin = this.is_admin();
		const m = this.modal({
			title: __("Modifiers"),
			wide: true,
			body: rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Group")}</th><th>${__("Choose")}</th><th>${__("Options")}</th></tr></thead><tbody>
				${rows.map((g) => `<tr class="${admin ? "click" : ""}" data-g="${esc(g.name)}"><td><b>${esc(g.name)}</b></td><td>${g.min_select ? __("required") : __("optional")}${g.max_select ? " · " + __("max {0}", [g.max_select]) : ""}</td>
					<td>${g.options.map((o) => esc(o.name) + (o.price ? ` (${o.price > 0 ? "+" : ""}${this.fmt(o.price)})` : "")).join(", ")}</td></tr>`).join("")}</tbody></table>`
				: `<div class="rp-empty">${__("No modifier groups yet")}</div>`,
			footer: admin ? `<button class="rp-btn primary" data-new>${icon("plus")} ${__("New group")}</button>` : "",
		});
		m.$.on("click", "[data-new]", () => (m.close(true), this.modifier_form({ options: [{ name: "", price: 0 }] })));
		m.$.on("click", "tr[data-g]", (e) => (m.close(true), this.modifier_form(rows.find((g) => g.name === e.currentTarget.dataset.g))));
	},
	modifier_form(g) {
		const opts = g.options.map((o) => ({ ...o }));
		const rows = () => opts.map((o, i) => `<tr><td><input class="rp-input" data-on="${i}" value="${esc(o.name)}" style="width:100%;text-align:left"></td>
			<td class="r"><input type="number" step="any" data-op="${i}" value="${esc(o.price || 0)}"></td><td><button class="rp-btn sm ghost" data-od="${i}">${icon("x")}</button></td></tr>`).join("");
		const m = this.modal({
			title: g.name ? __("Edit {0}", [g.name]) : __("New modifier group"),
			wide: true,
			body: `<div class="rp-grid3"><div class="rp-field"><label>${__("Group name")}</label><input class="f-n" value="${esc(g.name || "")}" ${g.name ? "disabled" : ""}></div>
				<div class="rp-field"><label>${__("Minimum choices (1 = required)")}</label><input class="f-min" type="number" min="0" value="${esc(g.min_select || 0)}"></div>
				<div class="rp-field"><label>${__("Maximum choices (0 = no limit)")}</label><input class="f-max" type="number" min="0" value="${esc(g.max_select || 0)}"></div></div>
				<table class="rp-tbl"><thead><tr><th>${__("Option")}</th><th class="r">${__("Extra price")}</th><th></th></tr></thead><tbody class="f-rows">${rows()}</tbody></table>
				<button class="rp-btn sm" data-add style="margin-top:8px">${icon("plus")} ${__("Add option")}</button>`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Save")}</button>`,
		});
		const redraw = () => m.$.find(".f-rows").html(rows());
		m.$.on("input", "[data-on]", (e) => (opts[e.target.dataset.on].name = e.target.value));
		m.$.on("input", "[data-op]", (e) => (opts[e.target.dataset.op].price = e.target.value));
		m.$.on("click", "[data-od]", (e) => (opts.splice(Number(e.currentTarget.dataset.od), 1), redraw()));
		m.$.on("click", "[data-add]", () => (opts.push({ name: "", price: 0 }), redraw()));
		m.$.on("click", "[data-ok]", async () => {
			await this.call("backoffice.save_modifier_group", { data: { name: g.name || null, group_name: m.$.find(".f-n").val(), min_select: m.$.find(".f-min").val(), max_select: m.$.find(".f-max").val(), options: opts } });
			m.close(true);
			this.toast(__("Saved"));
			this.master_modifiers();
		});
	},
	async master_stations() {
		const rows = await this.call("backoffice.list_stations", {}, false);
		const admin = this.is_admin();
		const types = ["Kitchen", "Bar", "Tandoor", "Dessert", "Other"];
		const m = this.modal({
			title: __("Kitchen stations"),
			wide: true,
			body: `<table class="rp-tbl"><thead><tr><th>${__("Station")}</th><th>${__("Type")}</th><th>${__("Colour")}</th><th></th></tr></thead><tbody>
				${rows.map((r) => `<tr data-s="${esc(r.name)}"><td><b>${esc(r.name)}</b></td><td><select class="s-t" ${admin ? "" : "disabled"}>${types.map((t) => `<option ${r.station_type === t ? "selected" : ""}>${t}</option>`).join("")}</select></td>
					<td><input type="color" class="s-c" value="${esc(r.color || "#0e5a4a")}" ${admin ? "" : "disabled"} style="width:48px;padding:2px"></td>
					<td class="r">${admin ? `<button class="rp-btn sm" data-save="${esc(r.name)}">${__("Save")}</button>` : ""}</td></tr>`).join("")}</tbody></table>
				${admin ? `<div class="rp-toolbar" style="margin-top:12px"><input class="rp-input s-new" placeholder="${__("New station name")}" style="max-width:260px">
				<select class="rp-input s-newt" style="width:auto">${types.map((t) => `<option>${t}</option>`).join("")}</select><button class="rp-btn primary" data-add>${icon("plus")} ${__("Add")}</button></div>` : ""}`,
		});
		m.$.on("click", "[data-save]", async (e) => {
			const $r = $(e.currentTarget).closest("tr");
			await this.call("backoffice.save_station", { data: { name: e.currentTarget.dataset.save, station_type: $r.find(".s-t").val(), color: $r.find(".s-c").val() } });
			this.toast(__("Saved"));
		});
		m.$.on("click", "[data-add]", async () => {
			const name = m.$.find(".s-new").val().trim();
			if (!name) return;
			await this.call("backoffice.save_station", { data: { station_name: name, station_type: m.$.find(".s-newt").val() } });
			m.close(true);
			this.master_stations();
		});
	},
	async master_reasons() {
		const rows = await this.call("backoffice.list_reasons", {}, false);
		const admin = this.is_admin();
		const m = this.modal({
			title: __("Discount reasons"),
			body: `${rows.map((r) => `<div class="rp-list-row"><span class="grow">${esc(r)}</span>${admin ? `<button class="rp-btn sm ghost" data-del="${esc(r)}">${icon("trash")}</button>` : ""}</div>`).join("")}
				${admin ? `<div class="rp-toolbar" style="margin-top:12px"><input class="rp-input r-new" placeholder="${__("New reason")}" style="flex:1"><button class="rp-btn primary" data-add>${icon("plus")} ${__("Add")}</button></div>` : ""}`,
		});
		m.$.on("click", "[data-add]", async () => {
			const v = m.$.find(".r-new").val().trim();
			if (!v) return;
			await this.call("backoffice.save_reason", { reason: v });
			m.close(true);
			await this.load_boot(true);
			this.master_reasons();
		});
		m.$.on("click", "[data-del]", async (e) => {
			if (!(await this.confirm(__("Delete reason {0}?", [e.currentTarget.dataset.del])))) return;
			await this.call("backoffice.delete_reason", { reason: e.currentTarget.dataset.del });
			m.close(true);
			await this.load_boot(true);
			this.master_reasons();
		});
	},
	master_payments() {
		const modes = this.boot.outlet.payment_modes || [];
		this.modal({
			title: __("Payment methods"),
			body: `${modes.map((p) => `<div class="rp-list-row">${icon(p.is_cash ? "package" : "card")}<span class="grow">${esc(p.mode)}</span>
				${p.is_cash ? `<span class="rp-badge ok">${__("Cash")}</span>` : p.is_credit ? `<span class="rp-badge warn">${__("Credit")}</span>` : `<span class="rp-badge info">${__("Card / bank")}</span>`}</div>`).join("")}
				<p class="rp-muted" style="margin-top:12px">${__("Payment methods are linked to accounts. Ask your accountant to add a new method, then it appears here.")}</p>`,
		});
	},
	async master_branches() {
		const res = await this.call("backoffice.list_branches", {}, false);
		const m = this.modal({
			title: __("Branches"),
			xwide: true,
			body: `<table class="rp-tbl"><thead><tr><th>${__("Branch")}</th><th>${__("Company")}</th><th>${__("Address")}</th><th>${__("VAT No")}</th><th class="r">${__("Tables")}</th><th>${__("Status")}</th></tr></thead><tbody>
				${res.rows.map((r) => `<tr class="click" data-b="${esc(r.name)}"><td><b>${esc(r.outlet_name)}</b>${r.outlet_name_ar ? `<div class="ar rp-muted" style="text-align:left">${esc(r.outlet_name_ar)}</div>` : ""}</td>
					<td>${esc(r.company)}</td><td class="rp-muted">${esc(r.address || "")}</td><td>${esc(r.vat_number || "")}</td><td class="r">${r.tables}</td>
					<td>${r.disabled ? `<span class="rp-badge">${__("Closed")}</span>` : `<span class="rp-badge ok">${__("Open")}</span>`}${r.name === res.default ? ` <span class="rp-badge info">${__("Default")}</span>` : ""}</td></tr>`).join("")}</tbody></table>`,
			footer: `<button class="rp-btn primary" data-new>${icon("plus")} ${__("New branch")}</button>`,
		});
		m.$.on("click", "[data-new]", () => (m.close(true), this.branch_form({}, res.companies)));
		m.$.on("click", "tr[data-b]", (e) => (m.close(true), this.branch_form(res.rows.find((r) => r.name === e.currentTarget.dataset.b), res.companies)));
	},
	branch_form(b, companies) {
		const m = this.modal({
			title: b.name ? __("Edit {0}", [b.outlet_name]) : __("New branch"),
			wide: true,
			body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Branch name")}</label><input class="f-n" value="${esc(b.outlet_name || "")}" ${b.name ? "disabled" : ""}></div>
				<div class="rp-field"><label>${__("Arabic name")}</label><input class="f-ar ar" value="${esc(b.outlet_name_ar || "")}"></div></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Company")}</label><select class="f-co" ${b.name ? "disabled" : ""}>${companies.map((c) => `<option ${b.company === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></div>
				<div class="rp-field"><label>${__("Phone")}</label><input class="f-ph" value="${esc(b.phone || "")}"></div></div>
				<div class="rp-field"><label>${__("Address")}</label><input class="f-ad" value="${esc(b.address || "")}"></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("VAT number")}</label><input class="f-vat" value="${esc(b.vat_number || "")}"></div>
				<div class="rp-field"><label>${__("CR number")}</label><input class="f-cr" value="${esc(b.cr_number || "")}"></div></div>
				${b.name ? `<label class="rp-check"><input type="checkbox" class="f-dis" ${b.disabled ? "checked" : ""}> ${__("Branch closed (hidden from the POS)")}</label>` : `<p class="rp-muted">${__("The new branch uses the company's warehouse, VAT template and payment methods. Add floors and tables after saving.")}</p>`}`,
			footer: `<button class="rp-btn primary big" data-ok>${__("Save branch")}</button>`,
		});
		m.$.on("click", "[data-ok]", async () => {
			await this.call("backoffice.save_branch", {
				data: {
					name: b.name || null, outlet_name: m.$.find(".f-n").val(), company: m.$.find(".f-co").val(), outlet_name_ar: m.$.find(".f-ar").val(),
					phone: m.$.find(".f-ph").val(), address: m.$.find(".f-ad").val(), vat_number: m.$.find(".f-vat").val(), cr_number: m.$.find(".f-cr").val(),
					...(b.name ? { disabled: m.$.find(".f-dis").is(":checked") ? 1 : 0 } : {}),
				},
			});
			m.close(true);
			this.toast(__("Branch saved"));
			await this.load_boot(true);
			this.master_branches();
		});
	},
};
})();
