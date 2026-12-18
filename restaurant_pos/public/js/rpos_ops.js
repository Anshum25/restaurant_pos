// Restaurant POS portal: floor side panel (quick actions, waiting list, takeaway/delivery queue),
// receipt (screen + print), and the Masters screen. Mixed into the RPOS class (see page/rpos/rpos.js).
(function () {
const esc = window.rp_esc;
// Text of a failed frappe.call: the server's msgprint/throw message, else the exception line.
function server_error(err) {
	if (!err) return "";
	if (err.message && typeof err.message === "string") return err.message;
	try {
		const msgs = JSON.parse(err._server_messages || "[]").map((m) => {
			try { return JSON.parse(m).message || m; } catch (e) { return m; }
		});
		if (msgs.length) return $("<div>").html(msgs.join(" ")).text();
	} catch (e) { /* fall through */ }
	return (err.exception || "").split(/\r?\n/)[0];
}
const icon = window.rp_icon;
const RP_SCREENS = () => (window.RP_SCREENS ? window.RP_SCREENS() : []);

// Receipt styles: used on screen (inside .rp-receipt) and in the print window, so both look the same.
window.RP_RECEIPT_CSS = `
.rc { direction: ltr; font: 13px/1.4 Inter, "Helvetica Neue", Arial, "IBM Plex Sans Arabic", Tahoma, sans-serif; color: #111; }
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
.rc .kv .ar, .rc .bl .ar { direction: rtl; font-size: 11px; color: #333; margin: 0 3px; }
.rc .bl { font-size: 11.5px; margin: 2px 0; }
.rc .bl b { display: block; font-size: 12px; }
.rc .qr { text-align: center; margin: 8px 0 2px; }
.rc .qr img { width: 42mm; height: 42mm; image-rendering: pixelated; }
.rc .qr small { display: block; font-size: 10px; color: #444; }
`;

window.RPOSOps = {
	// ================================================================== receipt
	receipt_html(b, reprint) {
		const o = this.boot.outlet;
		const paid = b.status === "Paid" || b.status === "Refunded";
		const k = b.ksa || {};
		const seller = k.seller || {};
		const n2 = (v) => format_number(v || 0, null, 2);
		// Saudi tax invoice: every label in English and Arabic
		const bi = (en, ar) => `${en}<span class="ar">${ar}</span>`;
		const ar_of = (name) => {
			const it = (this.boot.items || []).find((i) => i.item_name && name && name.startsWith(i.item_name));
			return it && it.item_name_ar ? it.item_name_ar : "";
		};
		const qty = (b.items || []).reduce((s, i) => s + (Number(i.qty) || 0), 0);
		const when = `${this.d(b.posting_date)} ${(b.posting_time || "").slice(0, 5)}`;
		const vat_no = seller.vat || o.vat_number;
		const cr_no = seller.cr || o.cr_number;
		const rows = [
			[paid ? bi("Invoice No", "رقم الفاتورة") : __("Order"), paid ? b.sales_invoice || b.name : b.order || b.name],
			[bi("Date", "التاريخ"), when],
			[b.order_type === "Dine-in" ? bi("Table", "الطاولة") : __("Type"), b.table_name || __(b.order_type || "")],
			b.waiter_name ? [__("Waiter"), b.waiter_name] : null,
			paid && b.cashier_name ? [__("Cashier"), b.cashier_name] : null,
			b.customer_name && b.customer !== o.customer && !k.buyer ? [bi("Customer", "العميل"), b.customer_name] : null,
		].filter(Boolean);
		const buyer = k.buyer
			? `<div class="dash"></div><div class="bl"><b>${bi("Buyer", "المشتري")}</b>${esc(k.buyer.name || "")}<br>
				${bi("VAT No", "الرقم الضريبي")} ${esc(k.buyer.vat)}${k.buyer.cr ? `<br>${bi("CR", "السجل التجاري")} ${esc(k.buyer.cr)}` : ""}
				${k.buyer.address ? `<br>${esc(k.buyer.address)}` : ""}</div>`
			: "";
		return `
			<p class="h">${esc(o.outlet_name)}</p>${o.outlet_name_ar ? `<div class="har">${esc(o.outlet_name_ar)}</div>` : ""}
			${seller.name && seller.name !== o.outlet_name ? `<div class="meta">${esc(seller.name)}</div>` : ""}
			${o.address ? `<div class="meta">${esc(o.address).replace(/\n/g, "<br>")}</div>` : ""}
			${o.phone ? `<div class="meta">${__("Tel")} ${esc(o.phone)}</div>` : ""}
			${vat_no ? `<div class="meta">${bi("VAT No", "الرقم الضريبي")} ${esc(vat_no)}</div>` : o.gstin ? `<div class="meta">GSTIN ${esc(o.gstin)}</div>` : ""}
			${cr_no ? `<div class="meta">${bi("CR", "السجل التجاري")} ${esc(cr_no)}</div>` : ""}
			<div class="ttl">${paid ? esc(k.title || "SIMPLIFIED TAX INVOICE") : "PRE-BILL"}</div>
			${paid ? `<div class="tar">${esc(k.title_ar || "فاتورة ضريبية مبسطة")}</div>` : `<div class="tar">${"Not paid"} · غير مدفوعة</div>`}
			${buyer}
			<div class="dash"></div>
			${rows.map(([key, v]) => `<div class="kv"><span>${key}</span><b>${esc(v)}</b></div>`).join("")}
			<div class="dash"></div>
			<table><thead><tr><th>${bi("Item", "الصنف")}</th><th>${__("Qty")}</th><th>${__("Rate")}</th><th>${__("Amount")}</th></tr></thead><tbody>
			${(b.items || []).map((i) => {
				const ar = ar_of(i.item_name);
				return `<tr><td class="n" colspan="4">${esc(i.item_name)}</td></tr>${ar ? `<tr><td class="ar" colspan="4">${esc(ar)}</td></tr>` : ""}
					<tr><td></td><td>${format_number(i.qty, null, Number.isInteger(Number(i.qty)) ? 0 : 2)}</td><td>${n2(i.rate)}</td><td>${n2(i.amount)}</td></tr>`;
			}).join("")}</tbody></table>
			<div class="dash"></div>
			<div class="kv"><span>${__("Items {0} · Qty {1}", [(b.items || []).length, format_number(qty, null, 0)])}</span></div>
			<div class="kv"><span>${bi("Subtotal", "المجموع")}</span><span>${n2(b.net_total)}</span></div>
			${b.discount_amount ? `<div class="kv"><span>${bi("Discount", "الخصم")}${b.discount_reason ? " (" + esc(b.discount_reason) + ")" : ""}</span><span>-${n2(b.discount_amount)}</span></div>` : ""}
			${(b.taxes || []).map((t) => `<div class="kv"><span>${/vat/i.test(t.description) ? bi(esc(t.description), "ضريبة القيمة المضافة") : esc(t.description)}</span><span>${n2(t.tax_amount)}</span></div>`).join("")}
			${b.rounding_adjustment ? `<div class="kv"><span>${__("Round off")}</span><span>${n2(b.rounding_adjustment)}</span></div>` : ""}
			<div class="solid"></div>
			<div class="tot"><span>${bi("TOTAL", "الإجمالي")}</span><span>${esc(this.fmt((Number(b.payable_amount) || 0) + (Number(b.loyalty_amount) || 0)))}</span></div>
			<div class="kv"><span>${__("Total incl. VAT")} · ${__("SAR")}</span><span></span></div>
			<div class="solid"></div>
			${paid ? `${(b.payments || []).map((p) => `<div class="kv"><span>${esc(p.mode_of_payment)}</span><span>${n2(p.amount)}</span></div>`).join("")}
				${b.change_amount ? `<div class="kv"><span>${bi("Change", "الباقي")}</span><span>${n2(b.change_amount)}</span></div>` : ""}
				${this.loyalty_receipt_html ? this.loyalty_receipt_html(b) : ""}<div class="dash"></div>` : ""}
			${paid && b.refunded_amount ? `<div class="kv"><span>${bi("Refunded", "مسترد")}</span><span>-${n2(b.refunded_amount)}</span></div><div class="dash"></div>` : ""}
			${paid && this.feedback_receipt_html ? this.feedback_receipt_html(b) : ""}
			${paid && k.qr ? `<div class="qr"><img src="${k.qr}" alt="ZATCA QR"><small>${k.qr_phase === 2 ? __("ZATCA e-invoice") : __("ZATCA QR")}${k.icv ? " · ICV " + esc(k.icv) : ""}</small></div>` : ""}
			<div class="foot">${(o.bill_footer || __("Thank you for dining with us")).split("\n").map((l, i) => (i ? `<small>${esc(l)}</small>` : esc(l))).join("")}</div>
			${reprint ? `<div class="dup">${__("COPY")} · نسخة</div>` : ""}`;
	},
	credit_note_html(b, cn) {
		// a refund's credit note (ZATCA: إشعار دائن), printed for the guest
		const o = this.boot.outlet;
		const seller = cn.seller || {};
		const n2 = (v) => format_number(v || 0, null, 2);
		const bi = (en, ar) => `${en}<span class="ar">${ar}</span>`;
		const r = (b.refunds || []).find((x) => x.credit_note === cn.invoice) || {};
		return `
			<p class="h">${esc(o.outlet_name)}</p>${o.outlet_name_ar ? `<div class="har">${esc(o.outlet_name_ar)}</div>` : ""}
			${seller.vat ? `<div class="meta">${bi("VAT No", "الرقم الضريبي")} ${esc(seller.vat)}</div>` : ""}
			${seller.cr ? `<div class="meta">${bi("CR", "السجل التجاري")} ${esc(seller.cr)}</div>` : ""}
			<div class="ttl">${esc(cn.title)}</div><div class="tar">${esc(cn.title_ar)}</div>
			<div class="dash"></div>
			<div class="kv"><span>${bi("Credit note No", "رقم الإشعار")}</span><b>${esc(cn.invoice)}</b></div>
			<div class="kv"><span>${bi("Against invoice", "مقابل الفاتورة")}</span><b>${esc(cn.return_against || b.sales_invoice || "")}</b></div>
			<div class="kv"><span>${bi("Date", "التاريخ")}</span><b>${esc(cn.when || "")}</b></div>
			${r.reason ? `<div class="kv"><span>${bi("Reason", "السبب")}</span><b>${esc(r.reason)}</b></div>` : ""}
			<div class="dash"></div>
			${r.lines ? `<div class="bl">${esc(r.lines)}</div><div class="dash"></div>` : ""}
			<div class="kv"><span>${bi("VAT", "ضريبة القيمة المضافة")}</span><span>-${n2(cn.vat)}</span></div>
			<div class="solid"></div>
			<div class="tot"><span>${bi("REFUND", "المبلغ المسترد")}</span><span>-${n2(cn.total)}</span></div>
			<div class="solid"></div>
			${r.mode_of_payment ? `<div class="kv"><span>${esc(r.mode_of_payment)}</span><span>-${n2(cn.total)}</span></div>` : ""}
			${cn.qr ? `<div class="qr"><img src="${cn.qr}" alt="ZATCA QR"><small>${cn.qr_phase === 2 ? __("ZATCA e-invoice") : __("ZATCA QR")}</small></div>` : ""}`;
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
				<button class="rp-btn sm primary" data-wl="add" style="margin-inline-start:auto">${icon("plus")} ${__("Add")}</button></div>
				<div class="rp-wl-form" style="display:none">
					<input class="rp-input wl-name" placeholder="${__("Guest name")}">
					<div class="rp-wl-row"><input class="rp-input wl-phone" placeholder="${__("Mobile")}" inputmode="tel">
					<div class="rp-qty"><button data-wl="dec">${icon("minus")}</button><span class="wl-size">2</span><button data-wl="inc">${icon("plus")}</button></div></div>
					<div class="rp-wl-row"><button class="rp-btn sm" data-wl="cancel">${__("Cancel")}</button><button class="rp-btn sm primary" data-wl="save" style="flex:1">${__("Add to list")}</button></div>
				</div>
				<div class="rp-wl-list"></div></div>
			<div class="rp-psec"><div class="rp-psec-h">${icon("bag")} ${__("Takeaway & delivery")} <span class="rp-badge rp-tq-n">0</span></div><div class="rp-tq-list"></div></div>
			<div class="rp-psec"><div class="rp-psec-h">${icon("chart")} <span class="rp-ft-t">${__("Floor today")}</span></div><div class="rp-ft"></div></div>
			<div class="rp-psec"><div class="rp-psec-h">${icon("clock")} ${__("Reserved tables")}</div><div class="rp-res"></div></div>`);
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
		// braces matter: a jQuery handler that returns false blocks the key, so `(e) => e.key === "Enter" && ...`
		// would swallow every other key typed into the field
		$p.on("keydown", ".wl-name, .wl-phone", (e) => {
			if (e.key === "Enter") $p.find("[data-wl=save]").trigger("click");
		});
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
		const [wl, orders, ft] = await Promise.all([this.call("get_waitlist", {}, false), this.call("get_active_orders", {}, false),
			this.call("dashboard.floor_today", { floor: this.floor || null }, false)]);
		this._waitlist = wl.rows;
		const off = this.srv_ms(wl.server_time) - Date.now();
		const now = moment().add(off, "ms");
		const $p = this.$root.find(".rp-fpanel");
		$p.find(".rp-wl-n").text(wl.rows.length);
		$p.find(".rp-wl-list").html(wl.rows.length
			? wl.rows.map((w) => {
				const mins = Math.max(0, now.diff(moment(w.creation), "minutes"));
				const fit = this.best_table(w.party_size);
				return `<div class="rp-wl ${mins >= 20 ? "late" : ""}"><div class="grow"><b>${esc(w.guest_name)}</b> <span class="rp-badge">${w.party_size} ${icon("user")}</span>
					<small>${mins} ${__("min")}${w.est_minutes != null && !fit ? ` · ${__("about {0} min more", [w.est_minutes])}` : w.est_minutes === null && "est_minutes" in w ? ` · ${__("needs joined tables")}` : ""}${w.phone ? " · " + esc(w.phone) : ""}${fit ? ` · ${__("fits")} <b>${esc(fit.table_name)}</b>` : ""}</small></div>
					<button class="rp-btn sm primary" data-seat="${esc(w.name)}">${__("Seat")}</button><button class="rp-btn sm ghost icon" data-left="${esc(w.name)}" title="${__("Left")}">${icon("x")}</button></div>`;
			}).join("")
			: `<p class="rp-muted rp-pempty">${__("Nobody is waiting")}</p>`);
		const tq = orders.filter((r) => r.order_type !== "Dine-in");
		$p.find(".rp-tq-n").text(tq.length);
		$p.find(".rp-tq-list").html(tq.length
			? tq.map((r) => `<button class="rp-wl" data-tq="${esc(r.name)}">${r.channel_name ? window.rp_channel_logo(r.channel_name, "sm") : ""}<div class="grow" style="text-align:start"><b>${esc(r.channel_name ? `${r.channel_name} #${r.channel_display_id || ""}` : __(r.order_type))}</b> <small style="display:inline">${esc(r.channel_name ? (r.external_paid ? __("paid online") : __("collect payment")) : r.name)}</small>
				<small>${frappe.datetime.prettyDate(r.creation)}${r.customer && r.customer !== this.boot.outlet.customer ? " · " + esc(r.customer) : ""}</small></div>
				<span class="rp-badge ${r.status === "On Hold" ? "warn" : ""}">${__(r.status)}</span><b class="rp-num">${this.fmt(r.net_total)}</b></button>`).join("")
			: `<p class="rp-muted rp-pempty">${__("No open takeaway or delivery orders")}</p>`);
		const fl = (this.boot.floors || []).find((f) => f.name === this.floor);
		$p.find(".rp-ft-t").text(fl ? __("{0} today", [fl.floor_name]) : __("All floors today"));
		$p.find(".rp-ft").html([
			[__("Revenue per seat-hour"), this.fmt(ft.revenue_seat_hour)],
			[__("Average dwell time"), `${ft.dwell} ${__("min")}`],
			[__("Table turns"), `${format_number(ft.turns, null, 1)}x`],
			[__("Average check"), this.fmt(ft.avg_check)],
			[__("Floor revenue today"), this.fmt(ft.revenue)],
		].map(([k, v]) => `<div class="rp-kvrow"><span>${k}</span><b>${v}</b></div>`).join(""));
		$p.find(".rp-res").html(ft.reserved.length
			? ft.reserved.map((t) => `<div class="rp-wl"><span class="rp-resic">${icon("clock")}</span><div class="grow"><b>${esc(t.table_name)} · ${esc(t.floor_name || "")}</b><small>${t.capacity} ${__("seats")}</small></div><span class="rp-badge info">${__("Reserved")}</span></div>`).join("")
			: `<p class="rp-muted rp-pempty">${__("No reserved tables")}</p>`);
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

	// ================================================================== command center (dashboard)
	async go_dashboard() {
		if (!this.can("manage")) return this.home();
		const $c = this.shell("dashboard", __("Command center"), this.outlet_sub(),
			`<button class="rp-btn sm" data-a="dash_refresh">${icon("refresh")} ${__("Refresh")}</button>`);
		$c.html(`<div class="rp-scroll rp-pad rp-dash" style="flex:1"><div class="rp-empty">${__("Loading...")}</div></div>`);
		this._tint = setInterval(() => this.screen === "dashboard" && this.load_dashboard(), 120000);
		await this.load_dashboard();
	},
	a_dash_refresh() {
		this.load_dashboard();
	},
	async load_dashboard() {
		const d = await this.call("dashboard.get_dashboard", {}, false);
		if (this.screen !== "dashboard") return;
		if (d.prayer) this.boot.prayer = d.prayer;
		const k = d.kpis;
		const m = d.more || { stats: {}, trend: [], payments: [], staff: [], kitchen: [], low_stock: [] };
		const st = m.stats || {};
		const pct = (v) => (v == null ? "-" : `${format_number(v, null, 1)}%`);
		const sign = (v) => (v == null ? "" : `${v >= 0 ? "+" : ""}${format_number(v, null, 1)}%`);
		const tiles = [
			[__("Net sales · Today"), this.fmt0(k.net), k.vs_forecast == null ? __("{0} bills", [k.bills]) : `${sign(k.vs_forecast)} ${__("vs forecast")}`, k.vs_forecast == null ? "" : k.vs_forecast >= 0 ? "up" : "down"],
			[__("Full-day forecast"), this.fmt0(k.forecast), __("same weekday, last 4 weeks"), ""],
			[__("Covers"), format_number(k.covers, null, 0), __("{0} in now", [k.in_now]), ""],
			[__("Average check"), this.fmt0(k.avg_check), __("dine-in"), ""],
			[__("Food cost · 28d"), pct(k.food_pct), __("target {0}%", [k.food_target]), k.food_pct != null && k.food_pct > k.food_target ? "down" : "up"],
			[__("Labor · 28d"), pct(k.labor_pct), k.prime_pct != null ? __("Prime cost {0}", [pct(k.prime_pct)]) : __("add wages in Users"), ""],
		];
		const minis = [
			["receipt", __("Bills today"), format_number(st.bills || 0, null, 0)],
			["refresh", __("Table turns"), `${format_number(st.turns || 0, null, 1)}x`],
			["clock", __("Avg ticket time"), st.ticket_min ? `${format_number(st.ticket_min, null, 0)} ${__("min")}` : "-"],
			["truck", __("Delivery share"), pct(st.delivery_pct || 0)],
			["percent", __("Discounts"), this.fmt0(st.discount)],
			["slash", __("Voids"), `${st.voids || 0} · ${this.fmt0(st.void_amount)}`],
		];
		const ch_max = Math.max(1, ...d.channels.map((c) => c.net));
		const ch_col = { "Dine-in": "var(--series-1, var(--rp-brand))", Takeaway: "var(--series-2, var(--rp-gold))", Delivery: "var(--series-3, var(--rp-reserved))" };
		const pay_total = m.payments.reduce((a, x) => a + x.amount, 0) || 1;
		const pay_cols = [1, 2, 3, 4, 5, 6].map((n) => `var(--series-${n})`); // theme order (rpos-theme/tokens.css)
		const card = (title, sub, body, extra = "") => `<div class="rp-card"><div class="rp-card-h"><div><h3>${title}</h3>${sub ? `<small class="rp-muted">${sub}</small>` : ""}</div>${extra}</div>${body}</div>`;
		const empty = (t) => `<p class="rp-muted" style="margin:0">${t}</p>`;
		this.$root.find(".rp-dash").html(`
			<div class="rp-dash-top"><div><p class="rp-muted" style="margin:0 0 4px">${esc(d.outlet)} · ${__("updated {0}", [d.updated])}</p>
				<h2 class="rp-headline">${esc(d.headline)}</h2></div>${this.prayer_chip()}</div>
			<div class="rp-kstrip">${tiles.map(([l, v, sub, tone]) => `<div><small>${l}</small><b>${v}</b><span class="${tone}">${esc(sub)}</span></div>`).join("")}</div>
			<div class="rp-minis">${minis.map(([ic, l, v]) => `<div><span class="ic">${icon(ic)}</span><span><small>${l}</small><b>${v}</b></span></div>`).join("")}</div>
			<div class="rp-dgrid">
				${card(__("Sales by hour"), __("Net sales excluding VAT"), `<div class="rp-card-b">${this.hour_chart(d.hourly)}
					<div class="rp-legend" style="margin-top:8px"><span><i style="background:var(--data-1, var(--rp-brand))"></i>${__("Actual")}</span><span><i style="background:var(--rp-gold)"></i>${__("Forecast")}</span><span><i style="background:#cbbbb1"></i>${__("Same day last week")}</span><span><i style="background:color-mix(in srgb,var(--rp-reserved) 25%,white)"></i>${__("Prayer windows")}</span></div></div>`)}
				${card(__("Prayer rhythm today"), __("Dip before each adhan, bounce after"), this.prayer_rhythm(d.prayer))}
				${card(__("Last 14 days"), __("Net sales per day"), `<div class="rp-card-b">${this.trend_chart(m.trend)}</div>`)}
				${card(__("Floors right now"), "", `<div class="rp-card-b">${d.floors.map((f) => `<div class="rp-fbar"><div><b>${esc(f.label)}</b><span>${f.bills ? `<span class="rp-badge warn">${f.bills} ${__("bill")}</span>` : ""} ${f.seated}/${f.seats}</span></div>
						<i><em style="width:${Math.min(100, (f.seated / Math.max(1, f.seats)) * 100)}%"></em></i></div>`).join("") || empty(__("No floors yet"))}
						<div class="rp-kvrow" style="margin-top:12px"><span>${icon("monitor")} ${__("Kitchen tickets")}</span><b>${d.kitchen.open} ${d.kitchen.late ? `<span class="rp-badge bad">${d.kitchen.late} ${__("late")}</span>` : ""}</b></div>
						<div class="rp-kvrow"><span>${icon("users")} ${__("Waiting list")}</span><b>${d.waitlist}</b></div></div>`,
					`<div class="acts"><button class="rp-btn sm" data-a="nav" data-s="floor">${icon("layout")} ${__("Open")}</button></div>`)}
				${card(__("Decisions for today"), __("What needs attention now"), d.decisions.length ? d.decisions.map((x) => `<div class="rp-dec"><span class="ic ${x.tone}">${icon(x.icon)}</span><div class="grow"><b>${esc(x.title)}</b><small>${esc(x.detail)}</small></div>
					<button class="rp-btn sm" data-a="nav" data-s="${esc(x.action)}">${esc(x.label)} ${icon("chevron")}</button></div>`).join("") : `<div class="rp-empty">${icon("check")}${__("All good. Nothing needs your attention right now.")}</div>`)}
				<div class="rp-dcol">
					${card(__("Sales by channel"), __("Today so far"), `<div class="rp-card-b">${d.channels.map((c) => `<div class="rp-hbar"><span class="l">${esc(__(c.label))}</span><span class="t"><i style="width:${(c.net / ch_max) * 100}%;background:${ch_col[c.label] || "var(--data-1, var(--rp-brand))"}"></i></span><b class="rp-num">${this.fmt0(c.net)}</b></div>`).join("") || empty(__("No sales yet today"))}</div>`)}
					${card(__("Payment mix"), __("Today so far"), `<div class="rp-card-b">${m.payments.length ? `<div class="rp-stack">${m.payments.map((x, i) => `<i style="width:${(x.amount / pay_total) * 100}%;background:${pay_cols[i % pay_cols.length]}" title="${esc(x.label)}"></i>`).join("")}</div>
						${m.payments.map((x, i) => `<div class="rp-kvrow"><span><i class="rp-sw" style="background:${pay_cols[i % pay_cols.length]}"></i>${esc(x.label)}</span><b>${this.fmt0(x.amount)} <small class="rp-muted">${format_number((x.amount / pay_total) * 100, null, 0)}%</small></b></div>`).join("")}` : empty(__("No payments yet today"))}</div>`)}
				</div>
			</div>
			<div class="rp-dgrid4">
				${card(__("Top dishes today"), "", `<div class="rp-card-b">${d.top.map((t, i) => `<div class="rp-kvrow"><span><span class="rp-rank">${i + 1}</span>${esc(t.name)}</span><b>${format_number(t.qty, null, 0)}</b></div>`).join("") || empty(__("No sales yet today"))}</div>`)}
				${card(__("Staff today"), __("Sales by waiter"), `<div class="rp-card-b">${m.staff.map((x, i) => `<div class="rp-kvrow"><span><span class="rp-rank">${i + 1}</span>${esc(x.name)}</span><b>${this.fmt0(x.net)} <small class="rp-muted">${x.bills}</small></b></div>`).join("") || empty(__("No sales yet today"))}</div>`)}
				${card(__("Kitchen speed"), __("Average minutes to ready, today"), `<div class="rp-card-b">${m.kitchen.map((x) => `<div class="rp-kvrow"><span>${esc(x.station)}</span><b class="${x.mins > (this.boot.settings.kot_delay_minutes || 15) ? "rp-bad" : ""}">${format_number(x.mins || 0, null, 0)} ${__("min")} <small class="rp-muted">${x.n}</small></b></div>`).join("") || empty(__("No tickets ready yet today"))}</div>`)}
				${card(__("Low stock"), __("Below 60% of par level"), `<div class="rp-card-b">${m.low_stock.map((x) => `<div class="rp-lowrow"><div><span>${esc(x.name)}</span><b>${format_number(x.on_hand, null, 1)} / ${format_number(x.par, null, 0)} ${esc(x.uom || "")}</b></div><i><em style="width:${Math.min(100, x.pct)}%"></em></i></div>`).join("") || empty(__("Stock is above par"))}</div>`,
					m.low_stock.length && this.can("manage") ? `<div class="acts"><button class="rp-btn sm" data-a="nav" data-s="requests">${__("Request")}</button></div>` : "")}
			</div>
			<div class="rp-controls"></div>
			${card(__("Coming up on the Saudi calendar"), __("Plan menus, staff and stock ahead"), `<div class="rp-events">${d.events.map((e) => `<div class="rp-dec"><span class="ic info">${icon("clock")}</span><div class="grow"><b>${esc(e.title)} · ${esc(this.d(e.date))}</b><small>${esc(e.impact || "")} · ${esc(e.action)}</small></div><span class="rp-badge">${e.days} d</span></div>`).join("") || `<div class="rp-empty">${__("Nothing in the next 120 days")}</div>`}</div>`)}`);
		this.load_controls && this.load_controls();
	},
	nice_max(v) {
		if (!(v > 0)) return 100;
		const p = Math.pow(10, Math.floor(Math.log10(v)));
		for (const f of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (f * p >= v) return f * p;
		return 10 * p;
	},
	hour_chart(h) {
		const W = 720, H = 230, L = 50, B = 24, T = 10;
		const hours = [];
		for (let i = 10; i < 24; i++) hours.push(i);
		hours.push(0, 1);
		const val = (arr, hr) => arr[hr] || 0;
		const max = this.nice_max(Math.max(...hours.map((x) => Math.max(val(h.actual, x), val(h.forecast, x), val(h.last_week, x)))) * 1.08);
		const X = (i) => L + (i / (hours.length - 1)) * (W - L - 8);
		const Y = (v) => T + (1 - v / max) * (H - T - B);
		const xh = (hr) => { // fractional hour -> x (10:00 .. 01:00 next day)
			const idx = hr >= 10 ? hr - 10 : hr + 14;
			return L + (Math.max(0, Math.min(hours.length - 1, idx)) / (hours.length - 1)) * (W - L - 8);
		};
		const now_idx = hours.indexOf(Math.floor(h.now));
		const path = (arr, upto) => hours.map((x, i) => (upto == null || i <= upto ? `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(val(arr, x)).toFixed(1)}` : "")).join(" ");
		const upto = now_idx < 0 ? hours.length - 1 : now_idx;
		const area = `${path(h.actual, upto)} L${X(upto).toFixed(1)},${Y(0)} L${X(0)},${Y(0)} Z`;
		const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => max * f);
		// shade prayer windows (adhan -> end of prayer) behind the lines: the dip and the bounce become visible
		const P = this.boot.prayer || {};
		const shour = (ms) => { // hour of day on the server clock (the clock bills are recorded in)
			const d = moment.utc(ms + this.srv_off() * 60000);
			return d.hours() + d.minutes() / 60;
		};
		const pr = (P.windows || []).filter((w) => w.today).map((w) => {
			const ha = shour(w.at), he = shour(w.end);
			if ((ha < 10 && ha > 1.5) || (he < ha)) return "";
			return `<rect x="${xh(ha)}" y="${T}" width="${Math.max(2, xh(he) - xh(ha))}" height="${H - T - B}" class="pr"/><text x="${xh(ha) + 3}" y="${T + 11}" class="prt">${esc(w.label)}</text>`;
		}).join("");
		const lbl = (v) => (v >= 1000 ? `${format_number(v / 1000, null, v % 1000 ? 1 : 0)}k` : format_number(v, null, 0));
		return `<svg class="rp-chart" viewBox="0 0 ${W} ${H}">${pr}
			${ticks.map((v) => `<line x1="${L}" x2="${W - 8}" y1="${Y(v)}" y2="${Y(v)}" class="grid"/><text x="${L - 6}" y="${Y(v) + 4}" text-anchor="end">${lbl(v)}</text>`).join("")}
			${hours.map((x, i) => (i % 2 === 0 ? `<text x="${X(i)}" y="${H - 6}" text-anchor="middle">${String(x).padStart(2, "0")}:00</text>` : "")).join("")}
			<path d="${area}" class="area"/>
			<path d="${path(h.last_week)}" class="lw"/>
			<path d="${path(h.forecast)}" class="fc"/>
			<path d="${path(h.actual, upto)}" class="ac"/>
			${now_idx >= 0 ? `<line x1="${X(now_idx)}" x2="${X(now_idx)}" y1="${T}" y2="${H - B}" class="now"/>` : ""}
		</svg>`;
	},
	trend_chart(rows) {
		if (!rows.length) return "";
		const max = this.nice_max(Math.max(...rows.map((r) => r.net)) * 1.05);
		return `<div class="rp-trend">${rows.map((r, i) => {
			const d = moment(r.d);
			return `<div class="c ${i === rows.length - 1 ? "today" : ""} ${[5, 6].includes(d.day()) ? "wk" : ""}" title="${esc(d.format("ddd D MMM"))}: ${esc(this.fmt0(r.net))}">
				<span class="v">${r.net >= 1000 ? format_number(r.net / 1000, null, 1) + "k" : format_number(r.net, null, 0)}</span><i style="height:${(r.net / max) * 100}%"></i><span class="d">${esc(d.format("dd D"))}</span></div>`;
		}).join("")}</div>`;
	},
	prayer_chip() {
		const p = this.prayer_now ? this.prayer_now() : {};
		if (!p.w && !p.next) return "";
		const w = p.w || p.next;
		const txt = { pre: __("Prep mode"), prayer: __("Prayer time"), bounce: __("Post-prayer rush") }[p.phase] || __("Next prayer");
		return `<div class="rp-pchip ${p.phase || ""}">${icon("moon")}<span><small>${txt}</small><b>${esc(w.label)} ${esc(w.adhan)}</b></span></div>`;
	},
	prayer_rhythm(info) {
		const p = info || this.boot.prayer || {};
		// today on the restaurant's calendar, not the server's flag: data fetched before midnight would
		// otherwise show yesterday's prayers (all "Done") until the next refetch
		const day = this.today();
		const wins = (p.windows || []).filter((w) => this.at(w.at).format("YYYY-MM-DD") === day);
		if (!wins.length) return `<div class="rp-empty">${__("Prayer times are not available yet")}</div>`;
		const now = this.now();
		const t = (ms) => this.ptime(ms);
		return `<div class="rp-prhythm">${wins.map((w) => {
			const state = now >= w.bounce_end ? ["done", __("Done")] : now >= w.end ? ["bounce", __("Rush now")] : now >= w.at ? ["prayer", __("Prayer now")]
				: now >= w.pre ? ["pre", __("Prep now")] : ["next", __("in {0}", [moment.duration(w.at - now).humanize()])]; // corrected clock, not the till's
			return `<div class="r ${state[0]}"><span class="n"><b>${esc(w.label)}</b><small>${esc(w.adhan)}</small></span>
				<span class="ph"><i class="a" title="${__("Prep")}">${t(w.pre)}</i><i class="b" title="${__("Prayer")}">${t(w.at)}-${t(w.end)}</i><i class="c" title="${__("Rush")}">${__("to")} ${t(w.bounce_end)}</i></span>
				<span class="rp-badge ${{ prayer: "info", pre: "warn", bounce: "bad", done: "" }[state[0]] || "ok"}">${state[1]}</span></div>`;
		}).join("")}
		<div class="rp-kvrow" style="padding:10px 16px 0"><span>${icon("truck")} ${__("Delivery tickets held now")}</span><b>${p.held || 0}</b></div>
		<p class="rp-muted" style="margin:6px 16px 12px;font-size:12px">${__("Source")}: ${esc(p.source || "-")} · ${p.enabled ? __("automation on") : __("automation off")}${p.hold ? " · " + __("holding delivery in prayer") : ""}</p></div>`;
	},
	// time on the restaurant's clock, whatever the till's time zone
	ptime(ms) {
		return this.at(ms).format(RP_TIME);
	},
	prayer_now() {
		const p = (this.boot && this.boot.prayer) || {};
		const wins = p.windows || [];
		const now = this.now();
		if (p.enabled) {
			for (const w of wins) {
				if (now >= w.pre && now < w.at) return { phase: "pre", w };
				if (now >= w.at && now < w.end) return { phase: "prayer", w };
				if (now >= w.end && now < w.bounce_end) return { phase: "bounce", w };
			}
		}
		return { phase: null, next: wins.find((w) => w.at > now) };
	},
	render_prayer_bar() {
		const $b = this.$root.find(".rp-prayerbar");
		if (!$b.length || !this.boot) return;
		const p = this.boot.prayer || {};
		if (p.loaded_at == null) p.loaded_at = Date.now();
		if (Date.now() - p.loaded_at > 30 * 60000 && !this._prayer_loading) {
			this._prayer_loading = true;
			this.call("prayer.get_prayer_info", {}, false).then((r) => ((this.boot.prayer = Object.assign(r, { loaded_at: Date.now() })), (this._prayer_loading = false))).catch(() => (this._prayer_loading = false));
		}
		const ph = this.prayer_now();
		const prev = this._last_phase;
		this._last_phase = ph.phase;
		if (!ph.phase) return $b.removeClass("pre prayer bounce").html("");
		const w = ph.w;
		const mins = (ms) => Math.max(0, Math.round((ms - this.now()) / 60000));
		const t = (ms) => this.ptime(ms);
		const msg = {
			pre: [__("Prep mode"), __("{0} at {1}, in {2} min", [w.label, w.adhan, mins(w.at)]), __("Restock stations, pre-portion sides, clear pending tickets.")],
			prayer: [__("{0} prayer", [w.label]), __("until {0}", [t(w.end)]), p.hold ? __("Kitchen timers paused. New delivery tickets are held and fire in batches after the prayer.") : __("Kitchen timers paused.")],
			bounce: [__("Post-prayer rush"), __("until {0}", [t(w.bounce_end)]), __("Held delivery tickets are firing in batches. Expect a dine-in and pickup surge.")],
		}[ph.phase];
		// one line, read left to right: phase, time, what it means. Held delivery tickets get a shortcut
		// to the kitchen display on the right, so the strip never leaves an empty middle.
		const held = Number(p.held) || 0;
		$b.attr("class", `rp-prayerbar ${ph.phase}`).html(`${icon("moon")}<b>${esc(msg[0])}</b><span class="t">${esc(msg[1])}</span><small title="${esc(msg[2])}">${esc(msg[2])}</small>`
			+ (held && this.can("kitchen") ? `<button class="rp-pb-act" data-a="nav" data-s="kitchen" title="${__("Delivery tickets held for prayer")}">${icon("truck")}${held}</button>` : ""));
		if (prev !== undefined && prev !== ph.phase) {
			this.toast(`${msg[0]}: ${msg[2]}`);
			if (ph.phase === "bounce" && frappe.utils.play_sound) frappe.utils.play_sound("alert");
			if (this.screen === "kitchen") this.load_kitchen(true);
		}
	},

	// ================================================================== quick search (top bar, Ctrl K)
	async a_quick_search() {
		if (this.$root.find(".rp-qs").length) return;
		const screens = RP_SCREENS().filter((x) => this.can(x[3]));
		let tables = this.tables || [];
		let orders = [];
		const m = this.modal({
			title: __("Quick search"),
			wide: true,
			body: `<div class="rp-qs"><div class="rp-searchbox">${icon("search")}<input class="rp-input qs-in" placeholder="${__("Table, order number, customer, dish or screen")}" autocomplete="off"></div>
				<div class="qs-res"></div><p class="rp-muted qs-tip">${__("Enter opens the first result · Esc closes")}</p></div>`,
		});
		const $in = m.$.find(".qs-in").trigger("focus");
		const draw = () => {
			const q = ($in.val() || "").toLowerCase().trim();
			const hit = (s) => !q || (s || "").toLowerCase().includes(q);
			const sec = [];
			const rows = (title, list) => list.length && sec.push(`<div class="qs-g">${title}</div>${list.join("")}`);
			if (this.can("order")) {
				rows(__("Tables"), tables.filter((t) => hit(t.table_name) || hit(t.zone)).slice(0, 8).map((t) =>
					`<button class="rp-list-row qs-r" data-qt="${esc(t.name)}">${icon("layout")}<span class="grow"><b>${esc(t.table_name)}</b> <small>${t.capacity} ${__("seats")}${t.zone ? " · " + esc(t.zone) : ""}</small></span>
					<span class="rp-badge ${t.current_order ? "bad" : "ok"}">${t.current_order ? this.fmt(t.order_total) : __("Free")}</span></button>`));
				rows(__("Open orders"), orders.filter((o) => hit(o.name) || hit(o.table_name) || hit(o.customer) || hit(o.order_type)).slice(0, 8).map((o) =>
					`<button class="rp-list-row qs-r" data-qo="${esc(o.name)}">${icon(o.order_type === "Dine-in" ? "layout" : "bag")}<span class="grow"><b>${esc(o.table_name || __(o.order_type))}</b> <small>${esc(o.name)}${o.customer && o.customer !== this.boot.outlet.customer ? " · " + esc(o.customer) : ""}</small></span>
					<b>${this.fmt(o.net_total)}</b></button>`));
			}
			rows(__("Go to"), screens.filter((x) => hit(x[1])).slice(0, 8).map((x) =>
				`<button class="rp-list-row qs-r" data-qn="${x[0]}">${icon(x[2])}<span class="grow"><b>${esc(x[1])}</b></span>${icon("chevron")}</button>`));
			if (q) {
				rows(__("Dishes"), (this.boot.items || []).filter((i) => hit(i.item_name) || hit(i.item_name_ar)).slice(0, 8).map((i) =>
					`<button class="rp-list-row qs-r" data-qd="${esc(i.name)}">${i.image ? `<img class="thumb" src="${esc(i.image)}" alt="" style="width:40px;height:30px;border-radius:6px;object-fit:cover">` : icon("book")}
					<span class="grow"><b>${esc(i.item_name)}</b> ${i.item_name_ar ? `<small class="ar">${esc(i.item_name_ar)}</small>` : ""}</span>
					<span class="rp-muted">${this.screen === "order" ? __("Add to order") : this.fmt(i.price)}</span></button>`));
			}
			m.$.find(".qs-res").html(sec.join("") || `<div class="rp-empty">${__("Nothing found")}</div>`);
		};
		draw();
		if (this.can("order")) {
			Promise.all([this.call("get_tables", {}, false), this.call("get_active_orders", {}, false)]).then(([t, o]) => {
				tables = t;
				orders = o;
				draw();
			}).catch(() => {});
		}
		$in.on("input", draw);
		$in.on("keydown", (e) => {
			if (e.key === "Enter") m.$.find(".qs-r").first().trigger("click");
			if (e.key === "Escape") m.close(true);
		});
		m.$.on("click", "[data-qt]", (e) => {
			m.close(true);
			const t = tables.find((x) => x.name === e.currentTarget.dataset.qt);
			this.tables = this.tables || tables;
			if (!this.tables.find((x) => x.name === t.name)) this.tables.push(t);
			this.a_table({ t: t.name });
		});
		m.$.on("click", "[data-qo]", (e) => (m.close(true), this.keep_cart().then(() => this.load_order(e.currentTarget.dataset.qo))));
		m.$.on("click", "[data-qn]", (e) => (m.close(true), this.a_nav({ s: e.currentTarget.dataset.qn })));
		m.$.on("click", "[data-qd]", (e) => {
			m.close(true);
			if (this.screen === "order") this.a_add({ i: e.currentTarget.dataset.qd });
			else {
				const i = this.boot.items.find((x) => x.name === e.currentTarget.dataset.qd);
				this.toast(`${i.item_name} · ${this.fmt(i.price)}${i.available ? "" : " · " + __("Sold out")}`);
			}
		});
	},

	// ================================================================== online orders (Deliverect) settings
	async render_online_settings($b) {
		if (!$b.length) return;
		let d;
		try {
			d = await this.call("integrations.get_online_settings", {}, false);
		} catch (e) {
			return $b.html(`<p class="rp-muted">${__("Online orders are not available.")}</p>`);
		}
		const v = d.values;
		const sec = (f) => (d.secrets_set[f] ? __("Saved. Leave empty to keep it.") : __("Not set"));
		const copy = (label, url) => `<div class="rp-field"><label>${label}</label><div class="rp-copy"><input class="rp-input" value="${esc(url)}" readonly><button class="rp-btn sm" data-copy="${esc(url)}">${__("Copy")}</button></div></div>`;
		$b.html(`
			<p class="rp-muted" style="margin-top:0">${__("Delivery-app orders arrive through Deliverect and go straight to the kitchen display. Status updates are sent back automatically.")}</p>
			<div class="rp-steps-box"><b>${__("Setup")}</b><ol>
				<li>${__("The restaurant signs up with Deliverect and links its delivery apps there.")}</li>
				<li>${__("In Deliverect location settings, set the POS location ID to")} <code>${esc(d.outlet)}</code> ${__("and the registration URL below.")}</li>
				<li>${__("Enter the API client ID and secret from Deliverect, save, then press Test connection and Send menu.")}</li></ol></div>
			${copy(__("Registration URL (give this to Deliverect)"), d.urls.register)}
			<label class="rp-check"><input type="checkbox" class="o-en" ${v.deliverect_enabled ? "checked" : ""}> ${__("Receive online orders for this outlet")}</label>
			<div class="rp-grid2"><div class="rp-field"><label>${__("Environment")}</label><select class="rp-input o-env">${["Staging", "Production"].map((x) => `<option ${v.deliverect_environment === x ? "selected" : ""}>${x}</option>`).join("")}</select></div>
				<div class="rp-field"><label>${__("Paid-online orders are closed with")}</label><select class="rp-input o-pm"><option value="">${__("Choose a payment method")}</option>${d.payment_modes.map((x) => `<option ${v.deliverect_payment_mode === x ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></div></div>
			<div class="rp-grid2"><div class="rp-field"><label>${__("Deliverect account ID")}</label><input class="rp-input o-acc" value="${esc(v.deliverect_account_id || "")}" placeholder="${__("from the Deliverect dashboard")}"></div>
				<div class="rp-field"><label>${__("Deliverect location ID (required)")}</label><input class="rp-input o-loc" value="${esc(v.deliverect_location_id || "")}" placeholder="${__("from the Deliverect dashboard")}"></div></div>
			<div class="rp-grid2"><div class="rp-field"><label>${__("API client ID")}</label><input class="rp-input o-cid" value="${esc(v.deliverect_client_id || "")}" autocomplete="off"></div>
				<div class="rp-field"><label>${__("API client secret")} <small>${sec("deliverect_client_secret")}</small></label><input class="rp-input o-csec" type="password" autocomplete="new-password"></div></div>
			<div class="rp-field"><label>${__("Webhook secret (production)")} <small>${sec("deliverect_webhook_secret")}</small></label><input class="rp-input o-wsec" type="password" autocomplete="new-password" placeholder="${__("Production only. Staging uses the location ID.")}"></div>
			<div class="rp-field"><label>${__("Channel names (one per line: number = name)")}</label><textarea class="rp-input o-map" rows="3" placeholder="10 = HungerStation&#10;11 = Jahez">${esc(v.deliverect_channel_map || "")}</textarea></div>
			<label class="rp-check"><input type="checkbox" class="o-auto" ${v.deliverect_auto_accept == null || v.deliverect_auto_accept ? "checked" : ""}> ${__("Accept orders automatically and send them to the kitchen")}</label>
			<div class="rp-toolbar"><button class="rp-btn primary" data-on="save">${icon("check")} ${__("Save online orders")}</button>
				<button class="rp-btn" data-on="test">${icon("refresh")} ${__("Test connection")}</button>
				<button class="rp-btn" data-on="menu">${icon("upload")} ${__("Send menu to Deliverect")}</button>
				<button class="rp-btn gold" data-on="order">${icon("bag")} ${__("Send test order")}</button></div>
			<p class="rp-muted o-msg" style="margin:4px 0 0">${__("{0} online orders today", [d.today])}</p>
			<hr style="margin:18px 0">
			<div class="o-gt"></div>`);
		this.render_grubtech_settings($b.find(".o-gt"));
		const msg = (t, bad) => $b.find(".o-msg").text(t).css("color", bad ? "var(--rp-red)" : "");
		$b.off("click.on").on("click.on", "[data-copy]", (e) => {
			navigator.clipboard && navigator.clipboard.writeText(e.currentTarget.dataset.copy);
			this.toast(__("Copied"));
		});
		$b.on("click.on", "[data-on]", async (e) => {
			const a = e.currentTarget.dataset.on;
			try {
				if (a === "save") {
					await this.call("integrations.save_online_settings", { values: {
						deliverect_enabled: $b.find(".o-en").is(":checked") ? 1 : 0, deliverect_environment: $b.find(".o-env").val(),
						deliverect_payment_mode: $b.find(".o-pm").val(), deliverect_account_id: $b.find(".o-acc").val().trim(),
						deliverect_location_id: $b.find(".o-loc").val().trim(), deliverect_client_id: $b.find(".o-cid").val().trim(),
						deliverect_client_secret: $b.find(".o-csec").val(), deliverect_webhook_secret: $b.find(".o-wsec").val(),
						deliverect_channel_map: $b.find(".o-map").val(), deliverect_auto_accept: $b.find(".o-auto").is(":checked") ? 1 : 0 } });
					this.toast(__("Online order settings saved"));
					await this.load_boot(true);
					return this.render_online_settings($b);
				}
				if (a === "test") msg(await this.call("integrations.test_connection", {}));
				if (a === "menu") msg(await this.call("integrations.push_menu_now", {}));
				if (a === "order") {
					const r = await this.call("integrations.send_test_order", {});
					msg(__("Test {0} order #{1}: {2}. It is on the kitchen display now.", [r.platform, r.number, r.result]));
				}
			} catch (err) {
				msg(__("Did not work. Check the keys and try again."), true);
			}
		});
	},

	// ================================================================== online orders (Grubtech) settings
	async render_grubtech_settings($g) {
		if (!$g.length) return;
		let d;
		try {
			d = await this.call("channels.grubtech.get_settings", {}, false);
		} catch (e) {
			return $g.html(`<p class="rp-muted">${__("Grubtech is not available.")}</p>`);
		}
		const v = d.values;
		const copy = (label, val) => `<div class="rp-field"><label>${label}</label><div class="rp-copy"><input class="rp-input" value="${esc(val)}" readonly><button class="rp-btn sm" data-copy="${esc(val)}">${__("Copy")}</button></div></div>`;
		$g.html(`
			<h4 style="margin:0 0 6px">${__("Grubtech")}</h4>
			<p class="rp-muted" style="margin-top:0">${__("Use Grubtech instead of Deliverect for this outlet. Only one of them can be on at a time.")}</p>
			<div class="rp-steps-box"><b>${__("Setup")}</b><ol>
				<li>${__("In the Grubtech developer portal, activate the POS Suite and copy your API key, Service ID and Integration ID.")}</li>
				<li>${__("Ask Grubtech support for this branch's Store ID and enter it below.")}</li>
				<li>${__("Give Grubtech the webhook base URL and the webhook key below (they send it in the X-API-KEY header).")}</li>
				<li>${__("Save, press Send menu, then build the menu in Grub Center.")}</li></ol></div>
			${d.deliverect_on ? `<p style="color:var(--rp-red)">${__("Deliverect is on for this outlet. Turn it off above before turning Grubtech on.")}</p>` : ""}
			${copy(__("Webhook base URL (give this to Grubtech)"), d.urls.base)}
			${d.webhook_key ? copy(__("Webhook key (X-API-KEY that Grubtech sends us)"), d.webhook_key) : `<p class="rp-muted">${__("A webhook key is created when you save.")}</p>`}
			<label class="rp-check"><input type="checkbox" class="g-en" ${v.grubtech_enabled ? "checked" : ""}> ${__("Receive Grubtech orders for this outlet")}</label>
			<div class="rp-field"><label>${__("Grubtech API URL")}</label><input class="rp-input g-url" value="${esc(v.grubtech_base_url || "https://api.staging.grubtech.io")}"></div>
			<div class="rp-grid2"><div class="rp-field"><label>${__("Store ID")}</label><input class="rp-input g-store" value="${esc(v.grubtech_store_id || "")}"></div>
				<div class="rp-field"><label>${__("Service ID")}</label><input class="rp-input g-svc" value="${esc(v.grubtech_service_id || "")}"></div></div>
			<div class="rp-grid2"><div class="rp-field"><label>${__("Integration ID")}</label><input class="rp-input g-int" value="${esc(v.grubtech_integration_id || "")}"></div>
				<div class="rp-field"><label>${__("Order Status API key")} <small>${d.api_key_set ? __("Saved. Leave empty to keep it.") : __("Not set")}</small></label><input class="rp-input g-key" type="password" autocomplete="new-password" placeholder="${d.api_key_set ? __("•••••••• saved") : ""}"></div></div>
			<div class="rp-field"><label>${__("Menu Item API key")} <small>${d.menu_key_set ? __("Saved. Leave empty to keep it.") : __("Not set (the Order Status key is used)")}</small></label><input class="rp-input g-mkey" type="password" autocomplete="new-password" placeholder="${d.menu_key_set ? __("•••••••• saved") : ""}"></div>
			<label class="rp-check"><input type="checkbox" class="g-auto" ${v.grubtech_auto_accept == null || v.grubtech_auto_accept ? "checked" : ""}> ${__("Accept orders automatically and send them to the kitchen")}</label>
			<div class="rp-toolbar"><button class="rp-btn primary" data-gt="save">${icon("check")} ${__("Save Grubtech")}</button>
				<button class="rp-btn" data-gt="menu">${icon("upload")} ${__("Send menu to Grubtech")}</button>
				<button class="rp-btn gold" data-gt="order">${icon("bag")} ${__("Send test order")}</button>
				<button class="rp-btn" data-gt="test">${icon("check")} ${__("Test connection")}</button>
				<button class="rp-btn" data-gt="replay">${icon("refresh")} ${__("Replay an order")}</button>
				<button class="rp-btn" data-gt="newkey">${icon("refresh")} ${__("New webhook key")}</button>
				${(v.grubtech_base_url || "staging").includes("staging") ? `<button class="rp-btn" data-gt="sandbox">${icon("plus")} ${__("Add or update sandbox test dishes")}</button>` : ""}
				${d.failed ? `<button class="rp-btn" data-gt="retry">${icon("refresh")} ${__("Retry {0} failed calls", [d.failed])}</button>` : ""}</div>
			<p class="rp-muted g-msg" style="margin:4px 0 0">${__("{0} Grubtech orders today", [d.today])}</p>`);
		const msg = (t, bad) => $g.find(".g-msg").text(t).css("color", bad ? "var(--rp-red)" : "");
		$g.off("click.gt").on("click.gt", "[data-copy]", (e) => {
			e.stopPropagation();
			navigator.clipboard && navigator.clipboard.writeText(e.currentTarget.dataset.copy);
			this.toast(__("Copied"));
		});
		$g.on("click.gt", "[data-gt]", async (e) => {
			const a = e.currentTarget.dataset.gt;
			try {
				if (a === "save" || a === "newkey") {
					if (a === "newkey" && !window.confirm(__("Grubtech must then be given the new key. Continue?"))) return;
					await this.call("channels.grubtech.save_settings", { values: {
						grubtech_enabled: $g.find(".g-en").is(":checked") ? 1 : 0, grubtech_base_url: $g.find(".g-url").val().trim(),
						grubtech_store_id: $g.find(".g-store").val().trim(), grubtech_service_id: $g.find(".g-svc").val().trim(),
						grubtech_integration_id: $g.find(".g-int").val().trim(), grubtech_api_key: $g.find(".g-key").val(), grubtech_menu_api_key: $g.find(".g-mkey").val(),
						grubtech_auto_accept: $g.find(".g-auto").is(":checked") ? 1 : 0, new_webhook_key: a === "newkey" ? 1 : 0 } });
					this.toast(__("Grubtech settings saved"));
					return this.render_grubtech_settings($g);
				}
				if (a === "menu") msg(await this.call("channels.grubtech.push_menu_now", {}));
				if (a === "retry") msg(await this.call("channels.grubtech.retry_failed", {}));
				if (a === "sandbox") msg(await this.call("channels.grubtech.add_sandbox_dishes", {}));
				if (a === "test" && this.grubtech_test) return this.grubtech_test();
				if (a === "replay" && this.replay_modal) return this.replay_modal();
				if (a === "order") {
					const r = await this.call("channels.grubtech.send_test_order", {});
					msg(__("Test {0} order #{1}: {2}. It is on the kitchen display now.", [r.platform, r.number, r.result]));
				}
			} catch (err) {
				msg(server_error(err) || __("Did not work. Check the settings and try again."), true);
			}
		});
	},

	// ================================================================== settings: section list + one form at a time
	enhance_settings($c) {
		const $grid = $c.find(".rp-setgrid");
		if (!$grid.length) return;
		const meta = [ // [title starts with, group, description]
			["Outlet", __("Restaurant"), __("Name, address, VAT number, location")],
			["Billing", __("Restaurant"), __("Receipt printer and bill rules")],
			["POS rules", __("Restaurant"), __("Shifts, approvals, kitchen timing")],
			["Prayer", __("Operations"), __("Prep mode, held delivery, rush")],
			["Purchasing", __("Operations"), __("Purchase VAT and stock updates")],
			["Delivery", __("Operations"), __("Platform commission and promo terms")],
			["Workforce", __("Operations"), __("GOSI and expat levy rates")],
			["Saudi", __("Setup"), __("Company, VAT, menu, floors")],
			["Demo", __("Setup"), __("Sample data for client demos")],
			["Online orders", __("Operations"), __("HungerStation, Jahez, Keeta via Deliverect or Grubtech")],
			["Reservations", __("Operations"), __("Eat App and Wddk bookings, table sync")],
		];
		const cards = $grid.children(".rp-card").toArray().map((el, i) => {
			const $h = $(el).find(".rp-card-h h3").first();
			const title = $h.text().trim();
			const m = meta.find(([k]) => title.startsWith(k)) || ["", __("Other"), ""];
			return { el, i, title, ic: $h.find("svg").prop("outerHTML") || icon("sliders"), group: m[1], desc: m[2] };
		});
		const groups = [...new Set(cards.map((c) => c.group))];
		const $scroll = $grid.parent();
		const $save = $scroll.children().last();
		const $wrap = $(`<div class="rp-msplit rp-setwrap"><aside class="rp-msub">
			<div class="rp-msub-h"><span class="ic">${icon("sliders")}</span><span><b>${__("Settings")}</b><small>${esc(this.boot.outlet.outlet_name)}</small></span></div>
			${groups.map((g) => `<div class="rp-msub-g">${esc(g)}</div>${cards.filter((c) => c.group === g).map((c) => `<button class="rp-msub-i" data-sec="${c.i}"><span class="ic">${c.ic}</span>
				<span class="grow"><b>${esc(c.title)}</b><small>${esc(c.desc)}</small></span>${icon("chevron", "chev")}</button>`).join("")}`).join("")}
			</aside><section class="rp-setpane"><div class="rp-setbody"></div><div class="rp-setsave"><span class="rp-muted">${__("Changes apply to this outlet after you save.")}</span></div></section></div>`);
		cards.forEach((c) => {
			$(c.el).attr("data-sec", c.i).find(".rp-card-h").append(c.desc ? `<small class="rp-muted rp-sec-desc">${esc(c.desc)}</small>` : "");
			$wrap.find(".rp-setbody").append(c.el);
		});
		$wrap.find(".rp-setsave").append($save.find("[data-st=save]"));
		$scroll.replaceWith($wrap);
		const show = (i) => {
			this._set_sec = i;
			$wrap.find(".rp-msub-i").each((n, el) => { el.classList.toggle("on", Number(el.dataset.sec) === i); });
			$wrap.find(".rp-setbody > .rp-card").each((n, el) => $(el).toggle(Number(el.dataset.sec) === i));
			$wrap.find(".rp-setbody").scrollTop(0);
		};
		$wrap.on("click", ".rp-msub-i", (e) => show(Number(e.currentTarget.dataset.sec)));
		show(cards.some((c) => c.i === this._set_sec) ? this._set_sec : 0);
	},

	// ================================================================== masters (second sidebar + inline lists)
	masters_nav() {
		const admin = this.is_admin();
		return this.masters_extend([
			[__("Menu"), [
				["dishes", "book", __("Dishes"), __("Items, prices, photos")],
				["categories", "layers", __("Categories"), __("Groups, order, colours")],
				["modifiers", "sliders", __("Modifiers"), __("Rice choice, spice, sides")],
				["stations", "monitor", __("Kitchen stations"), __("Where dishes are cooked")],
			]],
			[__("Floor & service"), [
				["floors", "layout", __("Floors & tables"), __("Floor plans and seats")],
				["reasons", "percent", __("Discount reasons"), __("Picked on discounts")],
				["payments", "card", __("Payment methods"), __("Cash, Mada, cards")],
				["cardpay", "check", __("Card payments"), __("Terminal batch, payment links")],
				["qr", "grid", __("Table QR codes"), __("QR menu and ordering from the table")],
			]],
			[__("Customers"), [
				["customers", "star", __("Customers & loyalty"), __("Profiles, history, points")],
				["coupons", "gift", __("Coupons & vouchers"), __("Codes guests give at payment")],
				["campaigns", "send", __("Campaigns"), __("Birthday, anniversary, win-back offers")],
				["feedback", "star", __("Feedback & complaints"), __("Ratings and complaints to resolve")],
			]],
			[__("Organisation"), [
				admin ? ["branches", "home", __("Branches"), __("Restaurants / outlets")] : null,
				["users", "users", __("Users"), __("Admin, Manager, Staff")],
			].filter(Boolean)],
			[__("Purchasing"), [
				["suppliers", "truck", __("Suppliers"), __("Who you buy from")],
				["materials", "package", __("Raw materials"), __("Stock items and par levels")],
				["wastage", "trash", __("Wastage"), __("Spoiled or expired stock")],
				["stockuse", "package", __("Ingredient stock"), __("Recipe stock used by sales")],
				["stockcount", "clipboard", __("Stock count"), __("Count the store, approve variances")],
				["lots", "clock", __("Lots & expiry"), __("What expires soon, write off")],
				["issues", "users", __("Staff meals & comps"), __("Food out of stock without a sale")],
				["proccontrols", "check", __("Approvals & budgets"), __("Who approves what, monthly budgets")],
				["quotes", "send", __("Quotations"), __("Ask suppliers, compare, order")],
				["templates", "clipboard", __("Order templates"), __("Repeat orders in one tap")],
				["supinvoices", "receipt", __("Supplier invoices"), __("Match invoice, order and delivery")],
			]],
			...(admin ? [[__("Accounts"), [
				["opening", "clipboard", __("Opening balance"), __("Every balance on day one")],
				["monthend", "clock", __("Month-end"), __("GOSI, end of service, VAT, Zakat, payouts")],
				["platforms", "truck", __("Platform statements"), __("Commission check, order replay, Grubtech test")],
			]]] : []),
			...(admin ? [[__("Setup"), [["import", "upload", __("Import data"), __("Excel / CSV templates")]]]] : []),
		]);
	},
	// Screens added by other files: window.RP_MASTERS.push({ group, items: (ctx) => [[key, icon, title, desc] | null], before? })
	// Each key opens this["master_" + key]($body). A group that already exists gets the items added to its end.
	masters_extend(nav) {
		(window.RP_MASTERS || []).forEach((g) => {
			const items = (typeof g.items === "function" ? g.items(this) : g.items).filter(Boolean);
			if (!items.length) return;
			const have = nav.find(([name]) => name === g.group);
			if (have) return have[1].push(...items);
			const at = g.before ? nav.findIndex(([name]) => name === g.before) : -1;
			nav.splice(at < 0 ? nav.length : at, 0, [g.group, items]);
		});
		return nav;
	},
	async go_masters(key) {
		const $c = this.shell("masters", __("Masters"), __("Master data for {0}", [this.boot.outlet.outlet_name]));
		const nav = this.masters_nav();
		$c.html(`<div class="rp-msplit"><aside class="rp-msub">
			<div class="rp-msub-h"><span class="ic">${icon("grid")}</span><span><b>${__("Master data")}</b><small>${__("Configuration & staff")}</small></span></div>
			${nav.map(([g, items]) => `<div class="rp-msub-g">${esc(g)}</div>${items.map(([k, ic, t, d]) => `<button class="rp-msub-i" data-mk="${k}"><span class="ic">${icon(ic)}</span>
				<span class="grow"><b>${t}</b><small>${esc(d)}</small></span><span class="cnt" data-cnt="${k}"></span>${icon("chevron", "chev")}</button>`).join("")}`).join("")}
			</aside><section class="rp-mpane"></section></div>`);
		$c.on("click", "[data-mk]", (e) => this.open_master(e.currentTarget.dataset.mk));
		this.open_master(key || this._mkey || "dishes");
		this.masters_counts();
	},
	masters_counts() {
		const $c = this.$root;
		this.call("backoffice.get_masters_summary", {}, false).then((r) => {
			const n = r.counts;
			const map = { dishes: n.dishes, categories: n.categories, modifiers: n.modifiers, stations: n.stations, floors: n.tables,
				reasons: n.reasons, payments: n.payments, branches: n.branches, users: n.users, suppliers: n.suppliers, materials: n.materials };
			Object.entries(map).forEach(([k, v]) => $c.find(`[data-cnt="${k}"]`).text(v));
		});
	},
	back_to(key, fallback) {
		if (this.screen === "masters") this.open_master(key);
		else fallback();
	},
	open_master(key) {
		this._mkey = key;
		const item = this.masters_nav().flatMap(([, items]) => items).find((x) => x[0] === key);
		if (!item) return;
		this.$root.find(".rp-msub-i").each((i, el) => { el.classList.toggle("on", el.dataset.mk === key); });
		// a fresh element every time, so handlers from the previous list never stack up
		const $pane = this.$root.find(".rp-mpane");
		$pane.html(`<div class="rp-mpane-h"><b>${item[2]}</b><small>${esc(item[3])}</small><span class="grow"></span>${this.import_button(key)}</div>`);
		$pane.find("[data-imp-open]").on("click", (e) => {
			this._imp_open = e.currentTarget.dataset.impOpen;
			this.open_master("import");
		});
		const $body = $(`<div class="rp-mpane-b"></div>`).appendTo($pane);
		const fn = {
			dishes: () => this.go_menu($body),
			users: () => this.go_users($body),
			categories: () => this.master_categories($body),
			modifiers: () => this.master_modifiers($body),
			stations: () => this.master_stations($body),
			floors: () => this.master_floors($body),
			reasons: () => this.master_reasons($body),
			payments: () => this.master_payments($body),
			cardpay: () => this.master_cardpay($body),
			branches: () => this.master_branches($body),
			suppliers: () => this.master_suppliers($body),
			materials: () => this.master_materials($body),
			opening: () => this.master_opening($body),
			monthend: () => this.master_monthend($body),
			wastage: () => this.master_wastage($body),
			qr: () => this.master_qr && this.master_qr($body),
			customers: () => this.master_customers && this.master_customers($body),
			coupons: () => this.master_coupons && this.master_coupons($body),
			campaigns: () => this.master_campaigns && this.master_campaigns($body),
			feedback: () => this.master_feedback && this.master_feedback($body),
			platforms: () => this.master_platforms && this.master_platforms($body),
			stockuse: () => this.master_stockuse($body),
			stockcount: () => this.master_stockcount && this.master_stockcount($body),
			lots: () => this.master_lots && this.master_lots($body),
			issues: () => this.master_issues && this.master_issues($body),
			proccontrols: () => this.master_proccontrols && this.master_proccontrols($body),
			quotes: () => this.master_quotes && this.master_quotes($body),
			templates: () => this.master_templates && this.master_templates($body),
			supinvoices: () => this.master_supinvoices && this.master_supinvoices($body),
			import: () => this.master_import($body),
		}[key] || (typeof this[`master_${key}`] === "function" ? () => this[`master_${key}`]($body) : null);
		fn && fn();
	},
	m_wrap($b, tools, body) {
		$b.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-toolbar">${tools || ""}</div><div class="rp-card">${body}</div></div>`);
	},
	async master_categories($b) {
		const data = (this._menu = await this.call("backoffice.get_menu_admin", {}, false));
		const admin = this.is_admin();
		this.m_wrap($b, admin ? `<input class="rp-input c-new" placeholder="${__("New category name")}" style="max-width:240px"><input class="rp-input c-new-ar ar" placeholder="${__("Arabic name")}" style="max-width:200px"><button class="rp-btn primary" data-add>${icon("plus")} ${__("Add")}</button>` : "",
			`<table class="rp-tbl"><thead><tr><th>${__("Order")}</th><th>${__("Name")}</th><th>${__("Arabic")}</th>${data.menu_rules ? `<th>${__("Inside")}</th>` : ""}<th>${__("Station")}</th><th>${__("Colour")}</th>${data.menu_rules ? `<th>${__("Served (days, from, until)")}</th>` : ""}<th></th></tr></thead><tbody>
			${data.categories.map((c) => `<tr data-c="${esc(c.name)}"><td><input class="c-ord" type="number" value="${esc(c.sort_order || 0)}" style="width:64px" ${admin ? "" : "disabled"}></td><td><b>${esc(c.category_name)}</b></td>
				<td><input class="c-ar ar" value="${esc(c.category_name_ar || "")}" style="width:150px;text-align:right" ${admin ? "" : "disabled"}></td>
				${data.menu_rules ? `<td>${this.cat_parent_select(data, c, !admin)}</td>` : ""}
				<td><select class="c-st" ${admin ? "" : "disabled"}>${["", ...data.stations].map((st) => `<option value="${esc(st)}" ${c.default_station === st ? "selected" : ""}>${esc(st || "-")}</option>`).join("")}</select></td>
				<td><input class="c-col" type="color" value="${esc(c.color || "#0e5a4a")}" style="width:48px;padding:2px" ${admin ? "" : "disabled"}></td>
				${data.menu_rules ? `<td style="white-space:nowrap">${this.cat_sched_cell(c, !admin)}</td>` : ""}
				<td class="r">${admin ? `<button class="rp-btn sm" data-save="${esc(c.name)}">${__("Save")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`);
		$b.on("click", "[data-save]", async (e) => {
			const $r = $(e.currentTarget).closest("tr");
			const c = data.categories.find((x) => x.name === e.currentTarget.dataset.save);
			await this.call("backoffice.save_category", { data: { name: c.name, category_name: c.category_name, category_name_ar: $r.find(".c-ar").val(), sort_order: $r.find(".c-ord").val(), default_station: $r.find(".c-st").val(), color: $r.find(".c-col").val(), ...this.cat_rule_values($r, data) } });
			this.toast(__("Saved"));
			this.open_master("categories"); // a new parent changes which categories can sit where
		});
		$b.on("click", "[data-add]", async () => {
			const name = $b.find(".c-new").val().trim();
			if (!name) return;
			await this.call("backoffice.save_category", { data: { category_name: name, category_name_ar: $b.find(".c-new-ar").val(), sort_order: data.categories.length + 1 } });
			this.open_master("categories");
		});
	},
	async master_modifiers($b) {
		const rows = await this.call("backoffice.list_modifier_groups", {}, false);
		const admin = this.is_admin();
		this.m_wrap($b, admin ? `<span class="grow"></span><button class="rp-btn primary" data-new>${icon("plus")} ${__("New group")}</button>` : "",
			rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Group")}</th><th>${__("Choose")}</th><th>${__("Options")}</th></tr></thead><tbody>
				${rows.map((g) => `<tr class="${admin ? "click" : ""}" data-g="${esc(g.name)}"><td><b>${esc(g.name)}</b></td><td>${g.min_select ? __("required") : __("optional")}${g.max_select ? " · " + __("max {0}", [g.max_select]) : ""}</td>
					<td>${g.options.map((o) => esc(o.name) + (o.price ? ` (${o.price > 0 ? "+" : ""}${this.fmt(o.price)})` : "")).join(", ")}</td></tr>`).join("")}</tbody></table>`
				: `<div class="rp-empty">${__("No modifier groups yet")}</div>`);
		$b.on("click", "[data-new]", () => this.modifier_form({ options: [{ name: "", price: 0 }] }));
		if (admin) $b.on("click", "tr[data-g]", (e) => this.modifier_form(rows.find((g) => g.name === e.currentTarget.dataset.g)));
	},
	async master_stations($b) {
		const rows = await this.call("backoffice.list_stations", {}, false);
		const admin = this.is_admin();
		const types = ["Kitchen", "Bar", "Tandoor", "Dessert", "Other"];
		this.m_wrap($b, admin ? `<input class="rp-input s-new" placeholder="${__("New station name")}" style="max-width:240px">
				<select class="rp-input s-newt" style="width:auto">${types.map((t) => `<option>${t}</option>`).join("")}</select><button class="rp-btn primary" data-add>${icon("plus")} ${__("Add")}</button>` : "",
			`<table class="rp-tbl"><thead><tr><th>${__("Station")}</th><th>${__("Type")}</th><th>${__("Colour")}</th><th></th></tr></thead><tbody>
			${rows.map((r) => `<tr><td><b>${esc(r.name)}</b></td><td><select class="s-t" ${admin ? "" : "disabled"}>${types.map((t) => `<option ${r.station_type === t ? "selected" : ""}>${t}</option>`).join("")}</select></td>
				<td><input type="color" class="s-c" value="${esc(r.color || "#0e5a4a")}" ${admin ? "" : "disabled"} style="width:48px;padding:2px"></td>
				<td class="r">${admin ? `<button class="rp-btn sm" data-save="${esc(r.name)}">${__("Save")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`);
		$b.on("click", "[data-save]", async (e) => {
			const $r = $(e.currentTarget).closest("tr");
			await this.call("backoffice.save_station", { data: { name: e.currentTarget.dataset.save, station_type: $r.find(".s-t").val(), color: $r.find(".s-c").val() } });
			this.toast(__("Saved"));
		});
		$b.on("click", "[data-add]", async () => {
			const name = $b.find(".s-new").val().trim();
			if (!name) return;
			await this.call("backoffice.save_station", { data: { station_name: name, station_type: $b.find(".s-newt").val() } });
			this.open_master("stations");
		});
	},
	async master_floors($b) {
		const tables = await this.call("get_tables", {}, false);
		const floors = this.boot.floors || [];
		this.m_wrap($b, `<span class="grow"></span><button class="rp-btn" data-newf>${icon("layers")} ${__("New floor")}</button><button class="rp-btn primary" data-plan>${icon("move")} ${__("Open floor editor")}</button>`,
			`<table class="rp-tbl"><thead><tr><th>${__("Floor")}</th><th>${__("Section")}</th><th class="r">${__("Tables")}</th><th class="r">${__("Seats")}</th><th>${__("Tables on this floor")}</th><th></th></tr></thead><tbody>
			${floors.map((f) => {
				const t = tables.filter((x) => x.floor === f.name);
				return `<tr><td><b>${esc(f.floor_name)}</b>${f.floor_name_ar ? ` <span class="ar rp-muted">${esc(f.floor_name_ar)}</span>` : ""}</td><td class="rp-muted">${esc(f.section || "")}</td>
					<td class="r">${t.length}</td><td class="r">${t.reduce((s, x) => s + (x.capacity || 0), 0)}</td>
					<td class="rp-muted">${t.slice(0, 18).map((x) => esc(x.table_name)).join(", ")}${t.length > 18 ? " ..." : ""}</td>
					<td class="r"><button class="rp-btn sm" data-ef="${esc(f.name)}">${icon("edit")}</button> <button class="rp-btn sm" data-lay="${esc(f.name)}">${icon("move")} ${__("Layout")}</button></td></tr>`;
			}).join("") || `<tr><td colspan="6" class="rp-empty">${__("No floors yet")}</td></tr>`}</tbody></table>`);
		$b.on("click", "[data-newf]", () => this.floor_form(null));
		$b.on("click", "[data-ef]", (e) => this.floor_form(floors.find((f) => f.name === e.currentTarget.dataset.ef)));
		$b.on("click", "[data-plan], [data-lay]", (e) => {
			if (e.currentTarget.dataset.lay) this.floor = e.currentTarget.dataset.lay;
			this.go_tables().then(() => this.a_edit_layout());
		});
	},
	async master_reasons($b) {
		const rows = await this.call("backoffice.list_reasons", {}, false);
		const admin = this.is_admin();
		this.m_wrap($b, admin ? `<input class="rp-input r-new" placeholder="${__("New reason")}" style="max-width:320px"><button class="rp-btn primary" data-add>${icon("plus")} ${__("Add")}</button>` : "",
			rows.map((r) => `<div class="rp-list-row"><span class="grow">${esc(r)}</span>${admin ? `<button class="rp-btn sm ghost" data-del="${esc(r)}">${icon("trash")}</button>` : ""}</div>`).join("") || `<div class="rp-empty">${__("No reasons yet")}</div>`);
		$b.on("click", "[data-add]", async () => {
			const v = $b.find(".r-new").val().trim();
			if (!v) return;
			await this.call("backoffice.save_reason", { reason: v });
			await this.load_boot(true);
			this.open_master("reasons");
		});
		$b.on("click", "[data-del]", async (e) => {
			if (!(await this.confirm(__("Delete reason {0}?", [e.currentTarget.dataset.del])))) return;
			await this.call("backoffice.delete_reason", { reason: e.currentTarget.dataset.del });
			await this.load_boot(true);
			this.open_master("reasons");
		});
	},
	// master_payments (with the card terminal of each method) and master_cardpay live in rpos_cash.js
	async master_branches($b) {
		const res = await this.call("backoffice.list_branches", {}, false);
		this.m_wrap($b, `<span class="grow"></span><button class="rp-btn primary" data-new>${icon("plus")} ${__("New branch")}</button>`,
			`<table class="rp-tbl"><thead><tr><th>${__("Branch")}</th><th>${__("Company")}</th><th>${__("Address")}</th><th>${__("VAT No")}</th><th class="r">${__("Tables")}</th><th>${__("Status")}</th></tr></thead><tbody>
			${res.rows.map((r) => `<tr class="click" data-b="${esc(r.name)}"><td><b>${esc(r.outlet_name)}</b>${r.outlet_name_ar ? `<div class="ar rp-muted rp-al">${esc(r.outlet_name_ar)}</div>` : ""}</td>
				<td>${esc(r.company)}</td><td class="rp-muted">${esc(r.address || "")}</td><td>${esc(r.vat_number || "")}</td><td class="r">${r.tables}</td>
				<td>${r.disabled ? `<span class="rp-badge">${__("Closed")}</span>` : `<span class="rp-badge ok">${__("Open")}</span>`}${r.name === res.default ? ` <span class="rp-badge info">${__("Default")}</span>` : ""}</td></tr>`).join("")}</tbody></table>`);
		$b.on("click", "[data-new]", () => this.branch_form({}, res.companies));
		$b.on("click", "tr[data-b]", (e) => this.branch_form(res.rows.find((r) => r.name === e.currentTarget.dataset.b), res.companies));
	},
	async master_suppliers($b) {
		const rows = await this.call("purchasing.list_suppliers", {}, false);
		const admin = this.is_admin();
		this.m_wrap($b, `<div class="rp-searchbox" style="width:260px">${icon("search")}<input class="rp-input m-q" placeholder="${__("Search suppliers")}"></div><span class="grow"></span>${admin ? `<button class="rp-btn primary" data-new>${icon("plus")} ${__("Add supplier")}</button>` : ""}`, `<div class="m-list"></div>`);
		const draw = (q = "") => $b.find(".m-list").html(`<table class="rp-tbl"><thead><tr><th>${__("Supplier")}</th><th>${__("Group")}</th><th>${__("Mobile")}</th><th>${__("Email")}</th><th>${__("VAT number")}</th></tr></thead><tbody>
			${rows.filter((r) => !q || r.supplier_name.toLowerCase().includes(q.toLowerCase())).map((r) => `<tr class="${admin ? "click" : ""}" data-sup="${esc(r.name)}"><td><b>${esc(r.supplier_name)}</b></td><td>${esc(r.supplier_group || "")}</td><td>${esc(r.mobile_no || "")}</td><td>${esc(r.email_id || "")}</td><td>${esc(r.tax_id || "")}</td></tr>`).join("")}</tbody></table>`);
		draw();
		$b.on("input", ".m-q", (e) => draw(e.target.value));
		$b.on("click", "[data-new]", () => this.supplier_form({}));
		if (admin) $b.on("click", "tr[data-sup]", (e) => this.supplier_form(rows.find((r) => r.name === e.currentTarget.dataset.sup)));
	},
	async master_materials($b) {
		const rows = await this.call("purchasing.list_materials", {}, false);
		const admin = this.is_admin();
		this.m_wrap($b, `<div class="rp-searchbox" style="width:260px">${icon("search")}<input class="rp-input m-q" placeholder="${__("Search materials")}"></div><span class="grow"></span>${admin ? `<button class="rp-btn primary" data-new>${icon("plus")} ${__("Add material")}</button>` : ""}`, `<div class="m-list"></div>`);
		const draw = (q = "") => $b.find(".m-list").html(`<table class="rp-tbl"><thead><tr><th>${__("Material")}</th><th>${__("Category")}</th><th>${__("Unit")}</th><th class="r">${__("On hand")}</th><th class="r">${__("Par level")}</th><th class="r">${__("Last rate")}</th><th>${__("Supplier")}</th><th></th></tr></thead><tbody>
			${rows.filter((r) => !q || `${r.item_name} ${r.item_name_ar || ""} ${r.category || ""}`.toLowerCase().includes(q.toLowerCase())).map((r) => `<tr class="${admin ? "click" : ""}" data-mat="${esc(r.name)}"><td><b>${esc(r.item_name)}</b>${r.item_name_ar ? ` <span class="ar rp-muted">${esc(r.item_name_ar)}</span>` : ""}
					${r.is_prepared ? ` <span class="rp-badge warn">${__("Prepared")}</span>` : ""}${Number(r.yield_percent) > 0 && Number(r.yield_percent) < 100 ? ` <small class="rp-muted">${__("{0}% usable", [this.num(r.yield_percent, 0)])}</small>` : ""}</td>
				<td>${esc(r.category || "")}</td><td>${esc(r.uom || "")}</td><td class="r">${r.low ? `<span class="rp-badge bad">${this.num(r.on_hand, 2)}</span>` : this.num(r.on_hand, 2)}</td><td class="r">${this.num(r.par_level, 2)}</td><td class="r">${this.fmt(r.last_rate)}</td><td class="rp-muted">${esc(r.supplier_name || "")}</td>
				<td class="r">${r.is_prepared ? `<button class="rp-btn sm" data-batch="${esc(r.name)}">${icon("plus")} ${__("Make batch")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`);
		draw();
		$b.on("input", ".m-q", (e) => draw(e.target.value));
		// cook a batch of a prepared item: Manufacture Stock Entry (ingredients out, prepared item in), menu_rules.produce
		$b.on("click", "[data-batch]", async (e) => {
			e.stopPropagation();
			const r = rows.find((x) => x.name === e.currentTarget.dataset.batch);
			const n = await this.text_prompt(__("How many batches of {0} were made? One batch = {1} {2}", [r.item_name, this.num(r.batch_qty, 3), r.uom || ""]), "1");
			if (!n || !(Number(n) > 0)) return;
			const res = await this.call("menu_rules.produce", { material: r.name, batches: Number(n) });
			this.toast(__("{0} {1} of {2} added to stock ({3})", [this.num(res.qty, 3), r.uom || "", r.item_name, res.stock_entry]));
			this.open_master("materials");
		});
		$b.on("click", "[data-new]", () => this.material_form({}));
		if (admin) $b.on("click", "tr[data-mat]", (e) => this.material_form(rows.find((r) => r.name === e.currentTarget.dataset.mat)));
	},
	modifier_form(g) {
		const opts = g.options.map((o) => ({ ...o }));
		const rows = () => opts.map((o, i) => `<tr><td><input class="rp-input" data-on="${i}" value="${esc(o.name)}" style="width:100%;text-align:start"></td>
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
			this.back_to("modifiers", () => this.go_masters("modifiers"));
		});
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
			this.back_to("branches", () => this.go_masters("branches"));
		});
	},
};
})();
