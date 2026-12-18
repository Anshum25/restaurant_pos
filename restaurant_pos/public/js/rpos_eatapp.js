// Restaurant POS: reservations host screen and Settings > Reservations (Eat App). Mixed into the RPOS class.
// Server side: restaurant_pos/eatapp/api.py. Text uses __() so Arabic (RTL) comes from translations/ar.csv.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const ST_BADGE = { Booked: "", Confirmed: "info", Arrived: "warn", Seated: "ok", Completed: "dark", Cancelled: "bad", "No-show": "bad", Waitlist: "" };
const hm = (d) => (d ? moment(d).format("HH:mm") : "");

window.RPOSEatApp = {
	// ================================================================== host screen
	async go_reservations(day) {
		const $c = this.shell("reservations", __("Reservations"), this.outlet_sub(),
			`<button class="rp-btn" data-rs="new">${icon("plus")} ${__("New booking")}</button>`);
		this._res_day = day || this._res_day || null;
		const $b = $c; // shell() returns the content area itself
		$b.html(`<p class="rp-muted">${__("Loading...")}</p>`);
		let d;
		try {
			d = await this.call("eatapp.api.get_reservations", { day: this._res_day }, false);
		} catch (e) {
			return $b.html(`<p class="rp-muted">${__("Reservations are not available.")}</p>`);
		}
		this._res = d;
		const counts = {};
		d.rows.forEach((r) => (counts[r.status] = (counts[r.status] || 0) + 1));
		const covers = d.rows.filter((r) => !["Cancelled", "No-show"].includes(r.status)).reduce((a, r) => a + (r.party_size || 0), 0);
		const isToday = d.day === this.today();
		const filter = this._res_filter || "active";
		const rows = d.rows.filter((r) => filter === "all" || (filter === "active" ? !["Completed", "Cancelled", "No-show"].includes(r.status) : r.status === filter));
		const act = (r) => {
			const b = [];
			if (["Booked", "Confirmed", "Arrived", "Waitlist"].includes(r.status)) {
				b.push(`<button class="rp-btn sm" data-ra="edit">${icon("edit")} ${__("Edit")}</button>`);
				if (r.status !== "Arrived") b.push(`<button class="rp-btn sm" data-ra="arrive">${__("Arrived")}</button>`);
				b.push(`<button class="rp-btn sm primary" data-ra="seat">${icon("check")} ${__("Seat")}</button>`);
				b.push(`<button class="rp-btn sm" data-ra="no_show">${__("No-show")}</button>`);
				b.push(`<button class="rp-btn sm danger" data-ra="cancel">${__("Cancel")}</button>`);
			} else if (r.status === "Seated") {
				if (r.order && ["Open", "On Hold", "Billed"].includes(r.order_status)) b.push(`<button class="rp-btn sm primary" data-ro="${esc(r.order)}">${icon("bag")} ${__("Open ticket")}</button>`);
				else b.push(`<button class="rp-btn sm" data-ra="complete">${__("Complete")}</button>`);
			}
			// deposits (reservations.py): take one on an open booking; a manager refunds or forfeits a held one
			if ("deposit_status" in r) {
				if (r.deposit_status === "Held" && this.is_manager()) b.push(`<button class="rp-btn sm ghost" data-dep="refund">${__("Refund deposit")}</button><button class="rp-btn sm ghost" data-dep="forfeit">${__("Keep deposit")}</button>`);
				else if (!r.deposit_status && ["Booked", "Confirmed", "Arrived", "Waitlist"].includes(r.status)) b.push(`<button class="rp-btn sm" data-dep="take">${icon("card")} ${__("Deposit")}</button>`);
			}
			return b.join("");
		};
		$b.html(`
			${d.enabled ? "" : `<div class="rp-steps-box">${__("Eat App sync is off. Bookings made here stay in the POS. An Admin can switch it on in Settings > Reservations (Eat App).")}</div>`}
			<div class="rp-toolbar rp-res-bar">
				<button class="rp-btn icon" data-rd="${esc(d.prev)}" title="${__("Previous day")}">${icon("chevron", "flip-x")}</button>
				<b class="rp-res-day">${esc(moment(d.day).format("dddd D MMMM"))}</b>
				<button class="rp-btn icon" data-rd="${esc(d.next)}" title="${__("Next day")}">${icon("chevron")}</button>
				${isToday ? "" : `<button class="rp-btn sm" data-rd="">${__("Today")}</button>`}
				<span class="grow"></span>
				<span class="rp-badge info">${__("{0} bookings", [d.rows.length])}</span><span class="rp-badge">${__("{0} covers", [covers])}</span>
			</div>
			<div class="rp-opts rp-res-f">${[["active", __("Upcoming & seated")], ["Seated", __("Seated")], ["Completed", __("Completed")], ["Cancelled", __("Cancelled")], ["No-show", __("No-show")], ["all", __("All")]]
				.map(([k, l]) => `<button class="rp-opt ${filter === k ? "on" : ""}" data-rf="${k}">${l}${k !== "active" && k !== "all" && counts[k] ? ` · ${counts[k]}` : ""}</button>`).join("")}</div>
			${rows.length ? `<div class="rp-res-list">${rows.map((r) => `
				<div class="rp-res-row ${r.status === "Seated" ? "seated" : ""}" data-r="${esc(r.name)}">
					<div class="rp-res-time"><b>${hm(r.start_time)}</b><small>${hm(r.end_time)}</small></div>
					<div class="grow rp-res-main">
						<div><b>${esc(r.guest_name || __("Guest"))}</b> <span class="rp-badge">${icon("users")} ${r.party_size || 0}</span>
							<span class="rp-badge ${ST_BADGE[r.status] || ""}">${esc(__(r.status))}</span>
							<span class="rp-badge warn rp-chan">${esc(r.channel || "POS")}</span>
							${r.sync_state === "Error" ? `<span class="rp-badge bad" title="${__("Not synced with Eat App")}">${__("Sync error")}</span>` : r.sync_state === "Pending" ? `<span class="rp-badge">${__("Syncing")}</span>` : ""}
							${d.deposits && r.prepaid_amount ? `<span class="rp-badge ok">${__("Pre-paid {0}", [format_currency(r.prepaid_amount)])}</span>` : ""}
							${r.deposit_status ? `<span class="rp-badge ${r.deposit_status === "Held" ? "ok" : r.deposit_status === "Forfeited" ? "warn" : ""}">${__("Deposit {0}: {1}", [format_currency(r.deposit_amount), __(r.deposit_status)])}</span>` : ""}</div>
						<small class="rp-muted">${r.table_names.length ? `${__("Table")} ${esc(r.table_names.join(", "))}` : __("No table yet")}${r.phone ? ` · <span dir="ltr">${esc(r.phone)}</span>` : ""}${r.notes ? ` · ${esc(r.notes)}` : ""}</small>
					</div>
					<div class="rp-res-act">${act(r)}</div>
				</div>`).join("")}</div>` : `<p class="rp-muted rp-pempty">${__("No reservations")}</p>`}`);

		$b.off("click.res");
		$b.on("click.res", "[data-rd]", (e) => this.go_reservations(e.currentTarget.dataset.rd || null));
		$b.on("click.res", "[data-rf]", (e) => { this._res_filter = e.currentTarget.dataset.rf; this.go_reservations(this._res_day); });
		$b.on("click.res", "[data-ro]", (e) => this.load_order && this.load_order(e.currentTarget.dataset.ro));
		$b.on("click.res", "[data-dep]", async (e) => {
			e.stopPropagation();
			const r = d.rows.find((x) => x.name === $(e.currentTarget).closest("[data-r]").data("r"));
			const what = e.currentTarget.dataset.dep;
			if (what === "take") {
				const m = this.modal({ title: __("Deposit for {0}", [r.guest_name || ""]),
					body: `<div class="rp-field"><label>${__("Amount")}</label><input class="f-a" type="number" step="0.01" min="0" value="${esc(r.prepaid_amount || (d.deposit_per_cover ? d.deposit_per_cover * (r.party_size || 1) : ""))}"></div>
						<div class="rp-field"><label>${__("Paid by")}</label><select class="f-m">${(d.pay_modes || []).map((x) => `<option>${esc(x)}</option>`).join("")}</select></div>
						<div class="rp-field"><label>${__("Reference (card slip, transfer)")}</label><input class="f-r"></div>
						<p class="rp-muted">${__("Kept as the guest's advance and taken off their bill. Cancelled in time: refunded; late or no-show: kept, as set in Settings.")}</p>`,
					footer: `<button class="rp-btn primary" data-go>${__("Take deposit")}</button>` });
				m.$.on("click", "[data-go]", async () => {
					await this.call("reservations.take_deposit", { reservation: r.name, amount: Number(m.$.find(".f-a").val()) || 0, mode_of_payment: m.$.find(".f-m").val(), reference: m.$.find(".f-r").val() });
					m.close(true);
					this.toast(__("Deposit taken"));
					this.go_reservations(this._res_day);
				});
				return;
			}
			const reason = await this.text_prompt(what === "refund" ? __("Why refund the deposit?") : __("Why keep the deposit?"), "");
			if (!reason) return;
			await this.call("reservations.settle_deposit", { reservation: r.name, outcome: what === "refund" ? "Refund" : "Forfeit", reason });
			this.go_reservations(this._res_day);
		});
		$b.on("click.res", "[data-ra]", async (e) => {
			e.stopPropagation();
			const name = $(e.currentTarget).closest("[data-r]").data("r");
			const a = e.currentTarget.dataset.ra;
			const r = d.rows.find((x) => x.name === name);
			if (a === "seat") return this.res_seat(r);
			if (a === "edit") return this.res_new(r);
			if ((a === "cancel" || a === "no_show") && !(await this.confirm(a === "cancel" ? __("Cancel the booking of {0}?", [r.guest_name]) : __("Mark {0} as no-show?", [r.guest_name])))) return;
			try {
				await this.call("eatapp.api.reservation_action", { name, action: a });
				this.toast(__("Saved"));
			} catch (err) { /* message shown by frappe */ }
			this.go_reservations(this._res_day);
		});
		this.$root.find(".rp-head [data-rs=new]").off("click").on("click", () => this.res_new());
	},

	// The host chooses the table (and how many came): nothing is picked for them. The table on the
	// booking is only marked "booked for this guest".
	async res_seat(r) {
		const booked = (r.tables || "").split(",").filter(Boolean);
		let list = [];
		try {
			list = await this.call("eatapp.api.booking_tables", { start_time: moment().format("YYYY-MM-DD HH:mm:ss"), party_size: r.party_size || 1, exclude: r.name });
		} catch (e) {
			return;
		}
		const free = list.filter((t) => !t.occupied && !t.busy);
		free.sort((a, b) => (booked.includes(b.name) - booked.includes(a.name)) || (b.fits - a.fits) || (a.capacity - b.capacity));
		const m = this.modal({
			title: __("Seat {0}", [r.guest_name || __("Guest")]),
			wide: true,
			body: `<div class="rp-field"><label>${__("Number of guests")}</label>
					<div class="rp-qty rp-res-size"><button type="button" data-sz="-1">${icon("minus")}</button><input class="rp-input s-size" type="number" min="1" value="${r.party_size || 1}"><button type="button" data-sz="1">${icon("plus")}</button></div></div>
				<div class="rp-field"><label>${__("Choose the table")}</label>
				<div class="rp-opts rp-res-tables">${free.map((t) => `<button class="rp-opt ${t.fits ? "" : "dim"}" data-t="${esc(t.name)}">${esc(t.table_name)} <small>· ${t.capacity} ${__("seats")}${t.floor_name ? " · " + esc(t.floor_name) : ""}</small>${booked.includes(t.name) ? ` <span class="rp-badge info">${__("Booked for this guest")}</span>` : ""}</button>`).join("") || `<p class="rp-muted">${__("No free tables")}</p>`}</div></div>`,
			footer: `<button class="rp-btn primary" data-ok disabled>${icon("check")} ${__("Seat and open ticket")}</button>`,
		});
		let pick = null;
		const size = () => Math.max(1, parseInt(m.$.find(".s-size").val(), 10) || 1);
		m.$.on("click", "[data-sz]", (e) => m.$.find(".s-size").val(Math.max(1, size() + Number(e.currentTarget.dataset.sz))));
		m.$.on("click", "[data-t]", (e) => {
			pick = e.currentTarget.dataset.t;
			m.$.find("[data-t]").each((i, el) => { el.classList.toggle("on", el.dataset.t === pick); });
			m.$.find("[data-ok]").prop("disabled", false);
		});
		m.$.on("click", "[data-ok]", async () => {
			if (!pick) return this.toast(__("Choose a table"));
			const t = free.find((x) => x.name === pick);
			if (t && t.capacity < size() && !(await this.confirm(__("{0} has {1} seats for {2} guests. Seat them there anyway?", [t.table_name, t.capacity, size()])))) return;
			try {
				const res = await this.call("eatapp.api.reservation_action", { name: r.name, action: "seat", table: pick, guests: size() });
				m.close(true);
				if (res.order) return res.order.name ? this.load_order(res.order.name) : this.show_order(res.order);
				this.go_reservations(this._res_day);
			} catch (err) { /* shown */ }
		});
	},

	// new booking, or (with r) change one: guests, date and time, table, contact, notes
	res_new(r = null) {
		const day = r ? moment(r.start_time).format("YYYY-MM-DD") : (this._res && this._res.day) || this.today();
		const time = r ? moment(r.start_time).format("HH:mm") : "20:00";
		const m = this.modal({
			title: r ? __("Change booking") : __("New booking"),
			wide: true,
			body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Guest name")}</label><input class="rp-input n-name" value="${esc((r && r.guest_name) || "")}"></div>
					<div class="rp-field"><label>${__("Phone")}</label><input class="rp-input n-phone" dir="ltr" placeholder="+9665..." value="${esc((r && r.phone) || "")}"></div></div>
				<div class="rp-grid3"><div class="rp-field"><label>${__("Number of guests")}</label>
						<div class="rp-qty rp-res-size"><button type="button" data-sz="-1">${icon("minus")}</button><input class="rp-input n-size" type="number" min="1" value="${(r && r.party_size) || 2}"><button type="button" data-sz="1">${icon("plus")}</button></div></div>
					<div class="rp-field"><label>${__("Date")}</label><input class="rp-input n-day" type="date" value="${esc(day)}"></div>
					<div class="rp-field"><label>${__("Time")}</label><input class="rp-input n-time" type="time" value="${esc(time)}"></div></div>
				<div class="rp-field"><label>${__("Table")} <small class="rp-muted">${__("optional: tap a table to choose it. Tables too small for the party (faded) or already booked (dashed) cannot be chosen")}</small></label>
					<div class="rp-res-picked n-picked"></div>
					<div class="rp-opts rp-res-tables n-tables"><p class="rp-muted">${__("Loading...")}</p></div></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("E-mail (optional)")}</label><input class="rp-input n-mail" type="email" dir="ltr" value="${esc((r && r.email) || "")}"></div>
					<div class="rp-field"><label>${__("Notes")}</label><input class="rp-input n-notes" placeholder="${__("Birthday, high chair, window seat...")}" value="${esc((r && r.notes) || "")}"></div></div>`,
			footer: `<button class="rp-btn primary" data-ok>${icon("check")} ${r ? __("Save changes") : __("Book")}</button>`,
		});
		const v = (c) => (m.$.find(c).val() || "").trim();
		let table = r ? (r.tables || "").split(",").filter(Boolean)[0] || null : null;
		let seq = 0;
		let shown = []; // the tables last listed
		const seats = (n) => `${n} ${Number(n) === 1 ? __("seat") : __("seats")}`;
		let listed = ""; // date, time and size of the list on screen: an unchanged list is not drawn again
		// the chosen table, shown in words under the label as well as on its button
		const mark = () => {
			m.$.find(".n-tables [data-t]").each((i, el) => { el.classList.toggle("on", (el.dataset.t || null) === table); });
			const t = table && shown.find((x) => x.name === table);
			m.$.find(".n-picked").html(t ? `${__("Selected")}: <b>${esc(t.table_name)}</b> · ${seats(t.capacity)}` : __("No table chosen yet"));
		};
		const load_tables = async () => {
			const size = Math.max(1, parseInt(v(".n-size"), 10) || 1);
			const key = `${v(".n-day")} ${v(".n-time")} ${size}`;
			const my = ++seq; // also drops a list still loading for a date / time / size typed in between
			if (key === listed) return;
			let list = [];
			try {
				list = await this.call("eatapp.api.booking_tables", { start_time: `${v(".n-day")} ${v(".n-time") || "20:00"}:00`, party_size: size, exclude: r ? r.name : "" }, false);
			} catch (e) {
				return;
			}
			if (my !== seq) return; // a newer date / time / size was typed meanwhile
			// a table too small for the party, or booked meanwhile, cannot stay chosen
			const was = table && list.find((t) => t.name === table);
			if (was && (was.busy || !was.fits)) {
				table = null;
				this.toast(was.busy ? __("{0} is booked at that time. Choose another table.", [was.table_name])
					: __("{0} seats only {1}. Choose a bigger table.", [was.table_name, was.capacity]));
			}
			list.sort((a, b) => (b.fits - a.fits) || (a.capacity - b.capacity));
			shown = list;
			listed = key;
			m.$.find(".n-tables").html(`<button class="rp-opt ${table ? "" : "on"}" data-t="">${__("No table yet")}</button>`
				+ list.map((t) => `<button class="rp-opt ${t.name === table ? "on" : ""} ${t.fits ? "" : "dim"} ${t.busy ? "busy" : ""}" data-t="${esc(t.name)}" ${t.busy ? `disabled title="${esc(__("Booked {0}", [t.busy]))}"`
					: t.fits ? "" : `disabled title="${esc(__("Too small for {0} guests", [size]))}"`}>
					${esc(t.table_name)} <small>· ${t.capacity}${t.floor_name ? " · " + esc(t.floor_name) : ""}${t.busy ? " · " + esc(__("booked {0}", [t.busy])) : t.fits ? "" : " · " + esc(__("too small"))}</small></button>`).join(""));
			mark();
		};
		load_tables();
		let tmr;
		const reload = () => { clearTimeout(tmr); tmr = setTimeout(load_tables, 250); };
		m.$.on("input change", ".n-size, .n-day, .n-time", reload);
		m.$.on("click", "[data-sz]", (e) => {
			const n = Math.max(1, (parseInt(v(".n-size"), 10) || 1) + Number(e.currentTarget.dataset.sz));
			m.$.find(".n-size").val(n);
			reload();
		});
		// taken when the finger or mouse is lifted, not only on "click": leaving the time box redraws the list, and a
		// click whose press began on the old button and ended on the new one never fires, so the tap looked ignored.
		// A scroll that starts on a table sends pointercancel, not pointerup, so scrolling does not pick.
		m.$.on("pointerup click", ".n-tables [data-t]", (e) => {
			if (e.currentTarget.disabled) return;
			const pick = e.currentTarget.dataset.t || null;
			table = pick;
			mark();
		});
		m.$.on("click", "[data-ok]", async () => {
			if (!v(".n-name")) return this.toast(__("Enter the guest name"));
			const size = parseInt(v(".n-size"), 10);
			if (!(size >= 1)) return this.toast(__("Enter how many guests"));
			if (!v(".n-day") || !v(".n-time")) return this.toast(__("Choose the date and time"));
			const args = { guest_name: v(".n-name"), phone: v(".n-phone"), email: v(".n-mail"), party_size: size,
				start_time: `${v(".n-day")} ${v(".n-time")}:00`, notes: v(".n-notes"), table: table || "" };
			try {
				if (r) await this.call("eatapp.api.update_reservation", Object.assign({ name: r.name }, args));
				else await this.call("eatapp.api.create_reservation", args);
				m.close(true);
				this.toast(r ? __("Booking changed") : __("Booked"));
				this.go_reservations(v(".n-day"));
			} catch (err) { /* shown */ }
		});
	},

	// a free table on the floor with a booking soon: seat that party, or take a walk-in anyway
	table_booking(t) {
		const b = t.booking;
		const m = this.modal({
			title: t.table_name,
			body: `<p>${__("Booked at {0} for {1}, party of {2}.", [`<b>${hm(b.start_time)}</b>`, `<b>${esc(b.guest_name || __("Guest"))}</b>`, b.party_size || 1])}</p>`,
			footer: `<button class="rp-btn" data-walk>${__("Walk-in instead")}</button>
				<button class="rp-btn primary" data-seat>${icon("check")} ${__("Seat {0}", [esc(b.guest_name || __("Guest"))])}</button>`,
		});
		m.$.on("click", "[data-walk]", () => { m.close(true); this.start_dine_in(t); });
		m.$.on("click", "[data-seat]", async () => {
			try {
				const res = await this.call("eatapp.api.reservation_action", { name: b.name, action: "seat", table: t.name });
				m.close(true);
				if (res.order) return res.order.name ? this.load_order(res.order.name) : this.show_order(res.order);
				this.load_tables();
			} catch (err) { /* shown */ }
		});
	},

	on_eatapp_event(d) {
		if (d.event === "eatapp_alert") {
			if (this.can("manage")) this.toast(d.message || __("Eat App needs attention"));
			return true;
		}
		if (d.event === "reservations") {
			if (this.screen === "reservations") {
				clearTimeout(this._rt);
				this._rt = setTimeout(() => this.go_reservations(this._res_day), 500);
			}
			return true;
		}
		return false;
	},

	// ================================================================== Settings > Reservations (Eat App)
	async render_eatapp_settings($b) {
		if (!$b.length) return;
		let d;
		try {
			d = await this.call("eatapp.api.get_settings", {}, false);
		} catch (e) {
			return $b.html(`<p class="rp-muted">${__("Eat App settings are not available. Run bench migrate.")}</p>`);
		}
		const v = d.values;
		const sec = (f) => (d.secrets_set[f] ? __("Saved. Leave empty to keep it.") : __("Not set"));
		const inp = (cls, val, label, type = "text", extra = "") => `<div class="rp-field"><label>${label}</label><input class="rp-input ${cls}" type="${type}" value="${esc(val == null ? "" : val)}" ${extra}></div>`;
		const chk = (cls, on, label) => `<label class="rp-check"><input type="checkbox" class="${cls}" ${on ? "checked" : ""}> ${label}</label>`;
		const q = d.state.queue || {};
		$b.html(`
			<p class="rp-muted" style="margin-top:0">${__("Bookings appear on the Reservations screen. Seating a guest opens a ticket on the mapped table.")}</p>
			<div class="rp-steps-box"><b>${__("Setup")}</b><ol>
				<li>${__("Paste the Eat App API token, press Test connection and pick the restaurant for each outlet.")}</li>
				<li>${__("Give Eat App the webhook URL below and the webhook secret.")}</li>
				<li>${__("Enter the Eat App table ID next to each table, then save.")}</li></ol></div>
			<div class="rp-field"><label>${__("Webhook URL (give this to Eat App)")}</label><div class="rp-copy"><input class="rp-input" value="${esc(d.webhook_url)}" readonly><button class="rp-btn sm" data-copy="${esc(d.webhook_url)}">${__("Copy")}</button></div></div>
			${chk("e-en", v.enabled, __("Sync reservations with Eat App"))}
			<div class="rp-grid2"><div class="rp-field"><label>${__("Environment")}</label><select class="rp-input e-env">${["Sandbox", "Production"].map((x) => `<option value="${x}" ${v.environment === x ? "selected" : ""}>${__(x)}</option>`).join("")}</select></div>
				${inp("e-host", v.api_host, __("API host override (testing only)"), "text", 'dir="ltr" placeholder="https://api.eat-sandbox.co"')}</div>
			<div class="rp-grid2"><div class="rp-field"><label>${__("Concierge API token")} <small>${sec("api_token")}</small></label><input class="rp-input e-tok" type="password" autocomplete="new-password"></div>
				${inp("e-grp", v.group_id, __("Group ID"), "text", 'dir="ltr"')}</div>
			<div class="rp-grid3"><div class="rp-field"><label>${__("Webhook secret")} <small>${sec("webhook_secret")}</small></label><input class="rp-input e-wsec" type="password" autocomplete="new-password"></div>
				<div class="rp-field"><label>${__("Webhook verification")}</label><select class="rp-input e-smode">${["HMAC-SHA256", "Shared Secret Header", "Shared Secret Query", "None (development only)"].map((x) => `<option ${v.signature_mode === x ? "selected" : ""}>${x}</option>`).join("")}</select></div>
				${inp("e-shdr", v.signature_header || "X-Eat-Signature", __("Signature header"), "text", 'dir="ltr"')}</div>
			<div class="rp-toolbar"><button class="rp-btn" data-ea="test">${icon("refresh")} ${__("Test connection")}</button><span class="e-test rp-muted"></span></div>

			<h4 class="rp-sub-h">${__("Outlets")}</h4>
			<table class="rp-tbl e-outlets"><thead><tr><th>${__("POS outlet")}</th><th>${__("Eat App restaurant")}</th><th>${__("On")}</th><th></th></tr></thead><tbody>
				${(d.outlets.length ? d.outlets : [{ outlet: d.outlet, restaurant_id: "", enabled: 1 }]).map((r) => this.ea_outlet_row(d, r)).join("")}</tbody></table>
			<button class="rp-btn sm" data-ea="add-outlet">${icon("plus")} ${__("Add outlet")}</button>

			<h4 class="rp-sub-h">${__("Tables of {0}", [esc(d.outlet)])}</h4>
			<div class="rp-scroll-x"><table class="rp-tbl e-tables"><thead><tr><th>${__("POS table")}</th><th>${__("Eat App table ID")}</th><th>${__("Eat App table name")}</th></tr></thead><tbody>
				${d.tables.map((t) => `<tr data-t="${esc(t.name)}"><td><b>${esc(t.table_name)}</b> <small class="rp-muted">${esc(t.floor || "")}</small></td>
					<td><input class="rp-input t-id" dir="ltr" value="${esc(t.eatapp_table_id || "")}"></td><td><input class="rp-input t-nm" value="${esc(t.eatapp_table_name || "")}"></td></tr>`).join("")}</tbody></table></div>

			<h4 class="rp-sub-h">${__("Status mapping")}</h4>
			<p class="rp-muted">${__("Each Eat App status becomes a POS status. Tick 'send' on the row used when the POS sets that status.")}</p>
			<table class="rp-tbl e-status"><thead><tr><th>${__("Eat App status")}</th><th>${__("POS status")}</th><th>${__("Send")}</th><th></th></tr></thead><tbody>
				${d.status_map.map((r) => this.ea_status_row(d, r)).join("")}</tbody></table>
			<div class="rp-toolbar"><button class="rp-btn sm" data-ea="add-status">${icon("plus")} ${__("Add status")}</button>
				<button class="rp-btn sm" data-ea="load-status">${icon("download")} ${__("Load statuses from Eat App")}</button></div>

			<details class="rp-adv"><summary>${__("Ticket sync (POS Open API) and advanced")}</summary>
				<p class="rp-muted">${__("Eat App gives these values when the POS is onboarded. Leave the base URL empty to sync reservation status only.")}</p>
				<div class="rp-grid2">${inp("e-pbase", v.pos_api_base, __("POS API base URL"), "text", 'dir="ltr"')}
					<div class="rp-field"><label>${__("POS API token")} <small>${sec("pos_api_token")}</small></label><input class="rp-input e-ptok" type="password" autocomplete="new-password"></div></div>
				<div class="rp-grid3">${inp("e-ppath", v.pos_ticket_path || "/tickets", __("Ticket path"), "text", 'dir="ltr"')}${inp("e-pmove", v.pos_table_move_path || "/tickets/{ticket_id}/move", __("Table move path"), "text", 'dir="ltr"')}${inp("e-psvc", v.pos_service_id, __("POS service ID"), "text", 'dir="ltr"')}</div>
				${chk("e-auto", v.auto_open_ticket_on_seat, __("Open a ticket when Eat App seats a booking"))}
				${chk("e-walk", v.push_walk_ins, __("Also send walk-in tickets (needs Eat App's OK)"))}
				${chk("e-dep", v.deposits_enabled, __("Show pre-paid amounts (display only)"))}
				<div class="rp-grid3">${inp("e-dur", v.default_duration || 90, __("Default duration (min)"), "number", 'min="15"')}${inp("e-poll", v.poll_interval_minutes || 5, __("Check Eat App every (min)"), "number", 'min="1"')}${inp("e-days", v.poll_days_ahead ?? 1, __("Days ahead to check"), "number", 'min="0"')}</div>
				<div class="rp-grid3">${inp("e-rate", v.rate_limit_per_minute || 60, __("Requests per minute"), "number", 'min="1"')}${inp("e-max", v.max_attempts || 8, __("Send attempts before giving up"), "number", 'min="1"')}${inp("e-ret", v.pii_retention_days || 180, __("Keep guest details (days)"), "number", 'min="1"')}</div>
				${inp("e-evh", v.event_id_header, __("Event ID header (optional)"), "text", 'dir="ltr"')}
			</details>

			<div class="rp-toolbar"><button class="rp-btn primary" data-ea="save">${icon("check")} ${__("Save Eat App settings")}</button>
				<button class="rp-btn" data-ea="sync">${icon("refresh")} ${__("Sync now")}</button>
				<button class="rp-btn" data-ea="logs">${icon("list")} ${__("Sync log")}</button></div>
			<p class="rp-muted e-msg">${__("Last check: {0}", [d.state.last_sync_at ? moment(d.state.last_sync_at).fromNow() : __("never")])}${d.state.last_poll_result ? ` · ${esc(d.state.last_poll_result)}` : ""}
				${d.state.last_webhook_at ? ` · ${__("last webhook {0}", [moment(d.state.last_webhook_at).fromNow()])}` : ""}
				· ${__("queue: {0} waiting, {1} failed, {2} gave up", [(q.Pending || 0) + (q.Processing || 0), q.Failed || 0, q.Dead || 0])}</p>`);
		const msg = (t, bad) => $b.find(".e-msg").text(t).css("color", bad ? "var(--rp-red)" : "");
		this._ea_restaurants = this._ea_restaurants || [];
		$b.off("click.ea").on("click.ea", "[data-copy]", (e) => {
			navigator.clipboard && navigator.clipboard.writeText(e.currentTarget.dataset.copy);
			this.toast(__("Copied"));
		});
		$b.on("click.ea", "[data-del-row]", (e) => $(e.currentTarget).closest("tr").remove());
		$b.on("click.ea", "[data-ea]", async (e) => {
			const a = e.currentTarget.dataset.ea;
			try {
				if (a === "add-outlet") return $b.find(".e-outlets tbody").append(this.ea_outlet_row(d, { enabled: 1 }));
				if (a === "add-status") return $b.find(".e-status tbody").append(this.ea_status_row(d, { pos_status: "Booked" }));
				if (a === "logs") return this.ea_logs();
				if (a === "test") {
					// what is typed now, so the token can be tried before saving
					$b.find(".e-test").text(__("Connecting...")).css("color", "");
					let r;
					try {
						r = await this.call("eatapp.api.test_connection", { api_token: $b.find(".e-tok").val(), environment: $b.find(".e-env").val(),
							api_host: $b.find(".e-host").val(), group_id: $b.find(".e-grp").val() });
					} catch (err) {
						$b.find(".e-test").text(this.server_error ? this.server_error(err) : __("Did not work")).css("color", "var(--rp-red)");
						return;
					}
					this._ea_restaurants = r.restaurants;
					$b.find(".e-test").text(__("Connected to {0}: {1} group(s), {2} restaurant(s)", [r.host, r.groups.length, r.restaurants.length])).css("color", "var(--rp-green)");
					if (!$b.find(".e-grp").val() && r.group_id) $b.find(".e-grp").val(r.group_id);
					$b.find(".e-outlets select.o-rid").each((i, el) => {
						const cur = $(el).val();
						$(el).html(`<option value="">${__("Choose")}</option>` + r.restaurants.map((x) => `<option value="${esc(x.id)}" data-n="${esc(x.name)}" ${x.id == cur ? "selected" : ""}>${esc(x.name)} (${esc(x.id)})</option>`).join("")
							+ (cur && !r.restaurants.some((x) => x.id == cur) ? `<option selected value="${esc(cur)}">${esc(cur)}</option>` : ""));
					});
					return;
				}
				if (a === "load-status") {
					const r = await this.call("eatapp.api.load_statuses", {});
					this.toast(r.note || __("{0} statuses found, {1} added", [r.found, r.added]));
					return this.render_eatapp_settings($b);
				}
				if (a === "sync") return msg(await this.call("eatapp.api.sync_now", {}));
				if (a === "save") {
					const val = (c) => $b.find(c).val();
					const on = (c) => ($b.find(c).is(":checked") ? 1 : 0);
					const outlets = $b.find(".e-outlets tbody tr").toArray().map((tr) => {
						const $s = $(tr).find(".o-rid");
						return { outlet: $(tr).find(".o-out").val(), restaurant_id: ($s.val() || "").trim(), restaurant_name: $s.find("option:selected").data("n") || $(tr).find(".o-rnm").val() || "", enabled: $(tr).find(".o-en").is(":checked") ? 1 : 0 };
					});
					const status_map = $b.find(".e-status tbody tr").toArray().map((tr) => ({ eat_status: $(tr).find(".s-eat").val().trim(), eat_label: $(tr).find(".s-eat").data("l") || "", pos_status: $(tr).find(".s-pos").val(), use_for_outbound: $(tr).find(".s-out").is(":checked") ? 1 : 0 }));
					const tables = $b.find(".e-tables tbody tr").toArray().map((tr) => ({ name: tr.dataset.t, eatapp_table_id: $(tr).find(".t-id").val(), eatapp_table_name: $(tr).find(".t-nm").val() }));
					await this.call("eatapp.api.save_settings", {
						values: {
							enabled: on(".e-en"), environment: val(".e-env"), api_host: val(".e-host").trim(), api_token: val(".e-tok"), group_id: val(".e-grp").trim(),
							webhook_secret: val(".e-wsec"), signature_mode: val(".e-smode"), signature_header: val(".e-shdr").trim(), event_id_header: val(".e-evh").trim(),
							pos_api_base: val(".e-pbase").trim(), pos_api_token: val(".e-ptok"), pos_ticket_path: val(".e-ppath").trim(), pos_table_move_path: val(".e-pmove").trim(),
							pos_service_id: val(".e-psvc").trim(), auto_open_ticket_on_seat: on(".e-auto"), push_walk_ins: on(".e-walk"), deposits_enabled: on(".e-dep"),
							default_duration: val(".e-dur"), poll_interval_minutes: val(".e-poll"), poll_days_ahead: val(".e-days"), rate_limit_per_minute: val(".e-rate"),
							max_attempts: val(".e-max"), pii_retention_days: val(".e-ret"),
						}, outlets, status_map, tables });
					this.toast(__("Eat App settings saved"));
					return this.render_eatapp_settings($b);
				}
			} catch (err) {
				msg(__("Did not work. Check the token and try again."), true);
			}
		});
	},

	ea_outlet_row(d, r) {
		const rs = this._ea_restaurants || [];
		return `<tr><td><select class="rp-input o-out">${d.all_outlets.map((o) => `<option ${o === r.outlet ? "selected" : ""}>${esc(o)}</option>`).join("")}</select></td>
			<td><select class="rp-input o-rid" dir="ltr"><option value="">${__("Press Test connection")}</option>${rs.map((x) => `<option value="${esc(x.id)}" data-n="${esc(x.name)}" ${x.id == r.restaurant_id ? "selected" : ""}>${esc(x.name)}</option>`).join("")}
				${r.restaurant_id && !rs.some((x) => x.id == r.restaurant_id) ? `<option selected value="${esc(r.restaurant_id)}" data-n="${esc(r.restaurant_name || "")}">${esc(r.restaurant_name || r.restaurant_id)}</option>` : ""}</select></td>
			<td><input type="checkbox" class="o-en" ${r.enabled ? "checked" : ""}></td><td><button class="rp-btn sm ghost" data-del-row>${icon("trash")}</button></td></tr>`;
	},

	ea_status_row(d, r) {
		return `<tr><td><input class="rp-input s-eat" dir="ltr" value="${esc(r.eat_status || "")}" data-l="${esc(r.eat_label || "")}" placeholder="seated"></td>
			<td><select class="rp-input s-pos">${d.pos_statuses.map((s) => `<option value="${s}" ${s === r.pos_status ? "selected" : ""}>${__(s)}</option>`).join("")}</select></td>
			<td><input type="checkbox" class="s-out" ${r.use_for_outbound ? "checked" : ""}></td><td><button class="rp-btn sm ghost" data-del-row>${icon("trash")}</button></td></tr>`;
	},

	async ea_logs(status) {
		const rows = await this.call("eatapp.api.list_logs", { status: status || "" }, false);
		const badge = { Done: "ok", Ignored: "", Pending: "info", Processing: "info", Failed: "warn", Dead: "bad" };
		const m = this.modal({
			title: __("Eat App sync log"), xwide: true,
			body: `<div class="rp-opts">${["", "Pending", "Failed", "Dead", "Done"].map((s) => `<button class="rp-opt ${s === (status || "") ? "on" : ""}" data-ls="${s}">${s ? __(s) : __("All")}</button>`).join("")}</div>
				<div class="rp-scroll-x"><table class="rp-tbl"><thead><tr><th>${__("Time")}</th><th>${__("Direction")}</th><th>${__("Event")}</th><th>${__("For")}</th><th>${__("Status")}</th><th class="r">${__("Tries")}</th><th>${__("Error")}</th><th></th></tr></thead><tbody>
				${rows.map((r) => `<tr><td>${esc(this.d_dt(r.creation))}</td><td>${esc(__(r.direction))}</td><td dir="ltr">${esc(r.event_type || "")}</td>
					<td dir="ltr">${esc(r.reservation || r.order || r.entity_id || "")}</td><td><span class="rp-badge ${badge[r.status] || ""}">${esc(__(r.status))}</span></td>
					<td class="r">${r.attempts || 0}</td><td class="rp-muted" style="max-width:320px">${esc((r.error || "").slice(0, 160))}</td>
					<td>${["Failed", "Dead"].includes(r.status) ? `<button class="rp-btn sm" data-lr="${esc(r.name)}">${icon("refresh")} ${__("Retry")}</button>` : ""}
						<button class="rp-btn sm ghost" data-lv="${esc(r.name)}">${__("View")}</button></td></tr>`).join("") || `<tr><td colspan="8" class="rp-muted">${__("Nothing here")}</td></tr>`}</tbody></table></div>`,
			footer: `<button class="rp-btn" data-lall>${icon("refresh")} ${__("Retry all failed")}</button>`,
		});
		m.$.on("click", "[data-ls]", (e) => { m.close(true); this.ea_logs(e.currentTarget.dataset.ls); });
		m.$.on("click", "[data-lr]", async (e) => {
			await this.call("eatapp.api.retry_log", { name: e.currentTarget.dataset.lr });
			this.toast(__("Queued again"));
			m.close(true);
			this.ea_logs(status);
		});
		m.$.on("click", "[data-lall]", async () => {
			const n = await this.call("eatapp.api.retry_log", { all_dead: 1 });
			this.toast(__("{0} queued again", [n]));
			m.close(true);
			this.ea_logs(status);
		});
		m.$.on("click", "[data-lv]", async (e) => {
			const l = await this.call("eatapp.api.get_log", { name: e.currentTarget.dataset.lv }, false);
			this.modal({ title: `${l.direction} · ${l.event_type}`, xwide: true,
				body: `<p class="rp-muted" dir="ltr">${esc(l.method || "")} ${esc(l.endpoint || "")} ${l.http_status ? "· HTTP " + l.http_status : ""} · ${esc(l.idempotency_key)}</p>
					${l.error ? `<pre class="rp-log">${esc(l.error)}</pre>` : ""}<b>${__("Request (guest details masked)")}</b><pre class="rp-log" dir="ltr">${esc(l.request || "")}</pre>
					<b>${__("Response")}</b><pre class="rp-log" dir="ltr">${esc(l.response || "")}</pre>` });
		});
	},
};
// Settings > Reservations: deposits and the waitlist's table time (reservations.py)
window.RP_SETTINGS = window.RP_SETTINGS || [];
window.RP_SETTINGS.push({
	key: "deposit_refund_hours", title: __("Reservations"), icon: "clock",
	html: (st, inp, chk) => `<div class="rp-grid2">${inp("s-dpc", st.deposit_per_cover || "", __("Suggested deposit per guest"), "number", 'min="0" step="0.01"')}
		${inp("s-drh", st.deposit_refund_hours ?? 24, __("Refund the deposit when cancelled at least (hours before)"), "number", 'min="0"')}
		${inp("s-ttm", st.table_turn_minutes ?? 75, __("Table time for wait estimates until there is history (minutes)"), "number", 'min="10"')}</div>
		${chk("s-fns", st.forfeit_no_show ?? 1, __("Keep the deposit of a no-show"))}`,
	read: (c, v) => ({ deposit_per_cover: v(".s-dpc"), deposit_refund_hours: v(".s-drh"), table_turn_minutes: v(".s-ttm"), forfeit_no_show: c(".s-fns") }),
});
})();
