// Restaurant POS portal: staff and outlet operations (blueprint 5.3).
// Service > Tasks (everyone): today's checklists, time clock, report a broken item or an incident, my shifts and leave.
// Masters > Staff operations (managers): checklist templates, weekly roster, attendance, leave, equipment, maintenance, incidents.
// Mixed into the RPOS class (page/rpos/rpos.js). Server: staffops.py, staffops_core.py. Workflows: MODULE_WORKFLOWS.md (M9).
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const NOT_READY = () => `<p class="rp-muted">${__("Run bench migrate to finish installing staff operations.")}</p>`;
const KINDS = ["Opening", "Closing", "Cleaning", "Hygiene", "Food safety", "Equipment", "Other"];
const INC_TYPES = ["Injury", "Food safety", "Guest complaint", "Security", "Theft / loss", "Property damage", "Equipment", "Fire / gas", "Other"];
const LEAVE_TYPES = ["Annual", "Sick", "Emergency", "Unpaid", "Hajj", "Other"];
const BADGE = { Done: "ok", "Done with Issues": "warn", Missed: "bad", Open: "", Present: "ok", Late: "warn", Absent: "bad", "On Leave": "", "Half Day": "warn",
	Pending: "warn", Approved: "ok", Rejected: "bad", Cancelled: "", Reported: "warn", "In Progress": "", Working: "ok", "Needs Repair": "warn",
	"Out of Service": "bad", Investigating: "warn", Closed: "ok", Low: "", Medium: "warn", High: "bad", Critical: "bad", Urgent: "bad", Draft: "", Published: "ok" };
const badge = (s) => `<span class="rp-badge ${BADGE[s] || ""}">${esc(__(s || ""))}</span>`;
const opts = (list, cur) => list.map((x) => `<option value="${esc(x)}" ${x === cur ? "selected" : ""}>${esc(__(x || "-"))}</option>`).join("");
const hm = (t) => (t ? String(t).slice(11, 16) : "");
const dataurl = (file) => (file ? new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(file); }) : Promise.resolve(null));
const today = () => frappe.datetime.get_today();

function style_once() {
	if (document.getElementById("rp-ops9-css")) return;
	const st = document.createElement("style");
	st.id = "rp-ops9-css";
	st.textContent = `
		.rp-o9-tabs { display: flex; gap: 6px; flex-wrap: wrap; margin-block-end: 12px; }
		.rp-o9-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 10px; }
		.rp-o9-card { border: 1px solid var(--rp-line, #e5d9cc); border-radius: 12px; padding: 12px; background: var(--rp-card, #fff); cursor: pointer; }
		.rp-o9-card.over { box-shadow: inset 3px 0 0 var(--rp-red, #9e2a2b); }
		.rp-o9-task { border-block-end: 1px solid var(--rp-line, #e5d9cc); padding: 8px 0; }
		.rp-o9-task .r { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; margin-block-start: 4px; }
		.rp-o9-task .r button.on { outline: 2px solid currentColor; }
		.rp-o9-roster td, .rp-o9-roster th { min-width: 96px; vertical-align: top; }
		.rp-o9-shift { display: block; border-radius: 8px; padding: 3px 6px; margin-block-end: 3px; background: var(--rp-beige, #f3ebe1); font-size: 12px; cursor: pointer; }
		.rp-o9-shift.draft { border: 1px dashed var(--rp-muted, #7a6a5c); background: transparent; }
		.rp-o9-leave { display: block; font-size: 11px; color: var(--rp-red, #9e2a2b); }
	`;
	document.head.appendChild(st);
}

window.RP_NAV_EXTRA = window.RP_NAV_EXTRA || [];
window.RP_NAV_EXTRA.push({ group: __("Service"), item: ["tasks", __("Tasks & time clock"), "check", "any"] });
window.RP_MASTERS = window.RP_MASTERS || [];
window.RP_MASTERS.push({
	group: __("Staff operations"),
	before: __("Cash & day end"),
	items: [
		["cktemplates", "clipboard", __("Checklists"), __("Opening, closing, cleaning, hygiene tasks")],
		["roster", "clock", __("Roster"), __("Weekly shifts per staff")],
		["attendance", "user", __("Attendance"), __("Clock-ins, late, absent, corrections")],
		["leave", "moon", __("Leave"), __("Requests and approvals")],
		["equipment", "package", __("Equipment"), __("Register and planned service")],
		["maintenance", "alert", __("Maintenance"), __("Breakdowns and repairs")],
		["incidents", "flame", __("Incidents"), __("Injuries, food safety, security")],
	],
});
window.RP_RT = window.RP_RT || [];
window.RP_RT.push(function (d, mine) {
	if (d.event === "ops_alert" && this.is_manager()) {
		frappe.show_alert({ message: esc(d.subject || __("Operations alert")), indicator: "red" }, 12);
		return true;
	}
	if (["checklists", "leave", "roster"].includes(d.event)) {
		if (this.screen === "tasks" && !mine) this.load_tasks && this.load_tasks();
		return true;
	}
	return false;
});

window.RP_SETTINGS = window.RP_SETTINGS || [];
window.RP_SETTINGS.push({
	key: "late_grace_minutes", title: __("Staff operations"), icon: "users",
	html: (st, inp, chk) => `<div class="rp-grid2">${inp("s-lgm", st.late_grace_minutes ?? 10, __("Late after (minutes past the shift start)"), "number", 'min="0"')}
		${inp("s-oam", st.overtime_after_minutes ?? 15, __("Overtime counts after (minutes past the shift end)"), "number", 'min="0"')}
		${inp("s-mwd", st.maintenance_warn_days ?? 7, __("Raise planned service jobs (days ahead)"), "number", 'min="0"')}</div>
		${chk("s-cnr", st.clock_in_needs_roster, __("Warn on clock-in without a rostered shift"))}
		${chk("s-cac", st.checklist_alert_critical ?? 1, __("Alert the manager when a critical checklist task fails"))}
		<div class="rp-field"><label>${__("Send failed checks, urgent breakdowns and serious incidents to (emails)")}</label><input class="rp-input s-opr" value="${esc(st.ops_recipients || "")}"></div>`,
	read: (c, v) => ({ late_grace_minutes: v(".s-lgm"), overtime_after_minutes: v(".s-oam"), maintenance_warn_days: v(".s-mwd"),
		clock_in_needs_roster: c(".s-cnr"), checklist_alert_critical: c(".s-cac"), ops_recipients: v(".s-opr") }),
});

window.RPOSStaffOps = {
	// ========================================================================= Service > Tasks
	async go_tasks(tab) {
		style_once();
		this.order = null;
		this._o9_tab = tab || this._o9_tab || "checklists";
		const $c = this.shell("tasks", __("Tasks & time clock"), this.boot.outlet.outlet_name);
		const tabs = [["checklists", "clipboard", __("Checklists")], ["clock", "clock", __("Time clock")], ["problem", "alert", __("Report a problem")],
			["incident", "flame", __("Incident")], ["mine", "user", __("My shifts & leave")]];
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1"><div class="rp-o9-tabs">${tabs.map(([k, ic, l]) => `<button class="rp-btn ${k === this._o9_tab ? "primary" : ""}" data-t="${k}">${icon(ic)} ${l}</button>`).join("")}</div><div class="rp-o9"></div></div>`);
		$c.on("click", "[data-t]", (e) => this.go_tasks(e.currentTarget.dataset.t));
		await this.load_tasks();
	},

	async load_tasks() {
		const $w = this.$root.find(".rp-o9");
		if (!$w.length) return;
		$w.off();
		const t = this._o9_tab;
		if (t === "checklists") return this.o9_checklists($w);
		if (t === "clock") return this.o9_clock($w);
		if (t === "problem") return this.o9_problem($w);
		if (t === "incident") return this.o9_incident($w);
		return this.o9_mine($w);
	},

	async o9_checklists($w) {
		const d = await this.call("staffops.today", {}, false);
		if (!d.ready) return $w.html(NOT_READY());
		$w.html(d.runs.length ? `<div class="rp-o9-cards">${d.runs.map((r) => `<div class="rp-o9-card ${r.overdue ? "over" : ""}" data-run="${esc(r.name)}">
			<div style="display:flex;justify-content:space-between;gap:6px"><b>${esc(r.title)}</b>${badge(r.status)}</div>
			<small class="rp-muted">${esc(__(r.kind || ""))}${r.due_at ? ` · ${__("due {0}", [hm(r.due_at)])}` : ""}${r.overdue ? ` · <b>${__("overdue")}</b>` : ""}</small>
			${r.completed_at ? `<div><small>${esc(r.completed_by_name || "")} ${hm(r.completed_at)}${r.late ? ` · ${__("late")}` : ""} · ${Number(r.score) || 0}%${r.issues ? ` · ${__("{0} issue(s)", [r.issues])}` : ""}</small></div>` : ""}
			${r.needs_verification && r.completed_at ? `<div><small>${r.verified_by ? `${icon("check")} ${__("verified")}` : __("waiting for manager check")}</small></div>` : ""}</div>`).join("")}</div>`
			: `<p class="rp-muted">${__("No checklists due today.")} ${d.is_manager ? __("Set them up in Masters > Staff operations > Checklists.") : ""}</p>`);
		$w.on("click", "[data-run]", (e) => this.o9_run(e.currentTarget.dataset.run, d.is_manager));
	},

	async o9_run(name, is_manager) {
		const r = await this.call("staffops.get_run", { name });
		const done = r.status !== "Open" && r.status !== "Missed";
		const m = this.modal({ title: `${r.title} · ${r.run_date}`, wide: true,
			body: `${done ? `<p>${badge(r.status)} ${Number(r.score) || 0}%</p>` : ""}${r.items.map((it) => `<div class="rp-o9-task" data-i="${it.idx}">
				<div><b>${esc(it.task)}</b> ${it.critical ? `<span class="rp-badge bad">${__("critical")}</span>` : ""}
					${it.needs_value ? `<small class="rp-muted">${__("reading")}${it.min_value || it.max_value ? ` ${it.min_value}${it.max_value > it.min_value ? "-" + it.max_value : "+"}` : ""} ${esc(it.unit || "")}</small>` : ""}
					${it.photo ? ` <a href="${esc(it.photo)}" target="_blank">${icon("image")}</a>` : ""}</div>
				<div class="r">${["Yes", "No", "N/A"].map((x) => `<button class="rp-btn sm ${x === "Yes" ? "green" : x === "No" ? "danger" : ""} ${it.result === x ? "on" : ""}" data-res="${x}" ${done && !is_manager ? "disabled" : ""}>${__(x)}</button>`).join("")}
					${it.needs_value ? `<input class="rp-input f-v" type="number" step="0.1" style="width:90px" value="${it.value ?? ""}" placeholder="${esc(it.unit || "")}">` : ""}
					${it.needs_photo ? `<input class="f-p" type="file" accept="image/*" capture="environment" style="max-width:190px">` : ""}
					<input class="rp-input f-n" style="flex:1;min-width:140px" placeholder="${__("Note (needed for a No)")}" value="${esc(it.note || "")}"></div></div>`).join("")}
				<div class="rp-field"><label>${__("Remarks")}</label><input class="rp-input f-rem" value="${esc(r.remarks || "")}"></div>`,
			footer: `${!done || is_manager ? `<button class="rp-btn" data-save>${__("Save for later")}</button><button class="rp-btn primary" data-fin>${icon("check")} ${__("Finish")}</button>` : ""}
				${is_manager && done && r.needs_verification && !r.verified_by ? `<button class="rp-btn green" data-ver>${__("Verify")}</button>` : ""}` });
		m.$.on("click", "[data-res]", (e) => { const $r = $(e.currentTarget).closest(".r"); $r.find("[data-res]").removeClass("on"); $(e.currentTarget).addClass("on"); });
		const collect = async () => Promise.all(m.$.find("[data-i]").toArray().map(async (el) => {
			const $t = $(el);
			const f = $t.find(".f-p")[0];
			return { idx: Number($t.data("i")), result: $t.find("[data-res].on").data("res") || "", value: $t.find(".f-v").val(), note: $t.find(".f-n").val(),
				photo: f && f.files[0] ? await dataurl(f.files[0]) : null };
		}));
		const save = async (finish) => {
			const res = await this.call("staffops.save_run", { name, items: JSON.stringify(await collect()), finish: finish ? 1 : 0, remarks: m.$.find(".f-rem").val() });
			m.close(true);
			if (finish) this.toast(res.issues ? __("Done with {0} issue(s): the manager has been told", [res.issues]) : __("Checklist done"));
			this.load_tasks();
		};
		m.$.on("click", "[data-save]", () => save(false));
		m.$.on("click", "[data-fin]", () => save(true));
		m.$.on("click", "[data-ver]", async () => { await this.call("staffops.verify_run", { name }); m.close(true); this.load_tasks(); });
	},

	async o9_clock($w) {
		const d = await this.call("staffops.clock_status", {}, false);
		if (!d.ready) return $w.html(NOT_READY());
		$w.html(`<div class="rp-card rp-pad" style="max-width:520px">
			<h3 style="margin-top:0">${d.me_in ? __("You are clocked in") : __("You are clocked out")}</h3>
			${d.my_shift ? `<p class="rp-muted">${__("Your shift: {0} to {1}", [d.my_shift.start.slice(11, 16), d.my_shift.end.slice(11, 16)])}</p>` : `<p class="rp-muted">${__("No rostered shift for now.")}</p>`}
			<button class="rp-btn big ${d.me_in ? "danger" : "green"}" data-me="${d.me_in ? "out" : "in"}">${icon("clock")} ${d.me_in ? __("Clock out") : __("Clock in")}</button>
			<hr><h4>${__("Someone else on this device")}</h4>
			<div class="rp-grid2"><div class="rp-field"><label>${__("Staff")}</label><select class="rp-input f-s">${d.staff.filter((s) => s.name !== d.me).map((s) => `<option value="${esc(s.name)}">${esc(s.staff_name)}</option>`).join("")}</select></div>
			<div class="rp-field"><label>${__("Their PIN")}</label><input class="rp-input f-pin" type="password" inputmode="numeric" autocomplete="off"></div></div>
			<button class="rp-btn green" data-other="in">${__("Clock in")}</button> <button class="rp-btn" data-other="out">${__("Clock out")}</button></div>
			<h4>${__("On duty now")} (${d.on_duty.length})</h4>
			${d.on_duty.length ? `<table class="rp-tbl"><tbody>${d.on_duty.map((a) => `<tr><td>${esc(a.staff_name || a.staff)}</td><td>${__("since {0}", [hm(a.clock_in)])}</td><td>${badge(a.status)}</td></tr>`).join("")}</tbody></table>` : `<p class="rp-muted">${__("Nobody is clocked in.")}</p>`}`);
		const done = (r) => {
			this.toast(r.worked_minutes != null ? __("{0} clocked out: {1} h worked", [r.staff_name, (r.worked_minutes / 60).toFixed(1)])
				: r.late_minutes ? __("{0} clocked in, {1} min late", [r.staff_name, r.late_minutes]) : __("{0} clocked in", [r.staff_name]));
			if (r.warning) frappe.show_alert({ message: r.warning, indicator: "orange" });
			this.load_tasks();
		};
		$w.on("click", "[data-me]", async (e) => done(await this.call("staffops.clock", { action: e.currentTarget.dataset.me })));
		$w.on("click", "[data-other]", async (e) => {
			const r = await this.call("staffops.clock", { action: e.currentTarget.dataset.other, staff: $w.find(".f-s").val(), pin: $w.find(".f-pin").val() });
			$w.find(".f-pin").val("");
			done(r);
		});
	},

	async o9_problem($w) {
		const d = await this.call("staffops.list_equipment", {}, false);
		if (!d.ready) return $w.html(NOT_READY());
		const open = await this.call("staffops.list_maintenance", { status: "open" }, false);
		$w.html(`<div class="rp-card rp-pad" style="max-width:620px">
			${d.rows.length ? `<div class="rp-grid2"><div class="rp-field"><label>${__("What is broken")}</label><select class="rp-input f-e">${d.rows.map((e) => `<option value="${esc(e.name)}">${esc(e.equipment_name)}${e.location ? " · " + esc(e.location) : ""}</option>`).join("")}</select></div>
			<div class="rp-field"><label>${__("How urgent")}</label><select class="rp-input f-pr">${opts(["Normal", "High", "Urgent", "Low"])}</select></div></div>
			<div class="rp-field"><label>${__("What is wrong")}</label><textarea class="rp-input f-i" rows="3"></textarea></div>
			<div class="rp-field"><label>${__("Photo")}</label><input type="file" class="f-ph" accept="image/*" capture="environment"></div>
			<label class="rp-check"><input type="checkbox" class="f-oos"> ${__("Out of use: do not use it")}</label>
			<div style="margin-top:10px"><button class="rp-btn primary" data-go>${icon("send")} ${__("Report")}</button></div>`
			: `<p class="rp-muted">${__("No equipment registered yet. A manager adds it in Masters > Staff operations > Equipment.")}</p>`}</div>
			<h4>${__("Open jobs")}</h4>${open.length ? `<table class="rp-tbl"><tbody>${open.map((j) => `<tr><td><b>${esc(j.equipment_name || j.equipment)}</b><br><small>${esc(j.issue)}</small></td><td>${badge(j.priority)}</td><td>${badge(j.status)}</td><td><small>${esc(j.reported_by_name || "")} ${this.d_dt ? this.d_dt(j.reported_on) : esc(j.reported_on)}</small></td></tr>`).join("")}</tbody></table>` : `<p class="rp-muted">${__("Nothing open.")}</p>`}`);
		$w.on("click", "[data-go]", async () => {
			await this.call("staffops.report_issue", { equipment: $w.find(".f-e").val(), issue: $w.find(".f-i").val(), priority: $w.find(".f-pr").val(),
				out_of_service: $w.find(".f-oos").is(":checked") ? 1 : 0, photo: await dataurl($w.find(".f-ph")[0].files[0]) });
			this.toast(__("Reported to the manager"));
			this.load_tasks();
		});
	},

	async o9_incident($w) {
		$w.html(`<div class="rp-card rp-pad" style="max-width:640px">
			<div class="rp-grid2"><div class="rp-field"><label>${__("Type")}</label><select class="rp-input f-t">${opts(INC_TYPES)}</select></div>
			<div class="rp-field"><label>${__("Severity")}</label><select class="rp-input f-sv">${opts(["Low", "Medium", "High", "Critical"])}</select></div></div>
			<div class="rp-grid2"><div class="rp-field"><label>${__("When")}</label><input class="rp-input f-w" type="datetime-local" value="${frappe.datetime.now_datetime().slice(0, 16).replace(" ", "T")}"></div>
			<div class="rp-field"><label>${__("Where")}</label><input class="rp-input f-l" placeholder="${__("Kitchen, table 4, store room...")}"></div></div>
			<div class="rp-field"><label>${__("What happened")}</label><textarea class="rp-input f-d" rows="4"></textarea></div>
			<div class="rp-field"><label>${__("People involved")}</label><input class="rp-input f-pp"></div>
			<div class="rp-field"><label>${__("What was done at once")}</label><textarea class="rp-input f-a" rows="2"></textarea></div>
			<div class="rp-grid2"><div class="rp-field"><label>${__("Order (if a guest was involved)")}</label><input class="rp-input f-o" value="${esc((this.order && this.order.name) || "")}"></div>
			<div class="rp-field"><label>${__("Photo")}</label><input type="file" class="f-ph" accept="image/*" capture="environment"></div></div>
			<p class="rp-muted">${__("High and critical incidents alert the manager at once.")}</p>
			<button class="rp-btn primary" data-go>${icon("send")} ${__("Report incident")}</button></div>`);
		$w.on("click", "[data-go]", async () => {
			await this.call("staffops.report_incident", { data: JSON.stringify({ incident_type: $w.find(".f-t").val(), severity: $w.find(".f-sv").val(),
				occurred_at: ($w.find(".f-w").val() || "").replace("T", " ") || null, location: $w.find(".f-l").val(), description: $w.find(".f-d").val(),
				people_involved: $w.find(".f-pp").val(), action_taken: $w.find(".f-a").val(), order: $w.find(".f-o").val() || null,
				photo: await dataurl($w.find(".f-ph")[0].files[0]) }) });
			this.toast(__("Incident reported"));
			this.load_tasks();
		});
	},

	async o9_mine($w) {
		const [w, lv] = await Promise.all([this.call("staffops.roster_week", { day: this._o9_week || today() }, false), this.call("staffops.list_leave", { mine: 1 }, false)]);
		const mine = w.shifts.filter((s) => s.staff === w.me);
		$w.html(`<div style="display:flex;gap:6px;align-items:center;margin-bottom:8px"><button class="rp-btn sm" data-wk="-7">${icon("back")}</button><b>${this.d ? this.d(w.days[0]) : w.days[0]} - ${this.d ? this.d(w.days[6]) : w.days[6]}</b><button class="rp-btn sm" data-wk="7">${icon("chevron")}</button></div>
			<table class="rp-tbl"><tbody>${w.days.map((d) => { const s = mine.filter((x) => x.shift_date === d); return `<tr><td>${esc(frappe.datetime.str_to_user(d))}</td><td>${s.length ? s.map((x) => `${x.start_time}-${x.end_time}${x.station ? " · " + esc(x.station) : ""}`).join("<br>") : `<span class="rp-muted">${__("Off")}</span>`}</td></tr>`; }).join("")}</tbody></table>
			<h4 style="display:flex;justify-content:space-between">${__("My leave")} <button class="rp-btn sm primary" data-req>${icon("plus")} ${__("Request leave")}</button></h4>
			${lv.length ? `<table class="rp-tbl"><tbody>${lv.map((l) => `<tr><td>${esc(__(l.leave_type))}</td><td>${esc(l.from_date)} - ${esc(l.to_date)}</td><td>${l.days}</td><td>${badge(l.status)}${l.decision_note ? `<br><small>${esc(l.decision_note)}</small>` : ""}</td><td>${l.status === "Pending" ? `<button class="rp-btn sm" data-cl="${esc(l.name)}">${__("Cancel")}</button>` : ""}</td></tr>`).join("")}</tbody></table>` : `<p class="rp-muted">${__("No leave requests.")}</p>`}`);
		$w.on("click", "[data-wk]", (e) => { this._o9_week = frappe.datetime.add_days(w.days[0], Number(e.currentTarget.dataset.wk)); this.load_tasks(); });
		$w.on("click", "[data-req]", () => this.o9_leave_form());
		$w.on("click", "[data-cl]", async (e) => { await this.call("staffops.cancel_leave", { name: e.currentTarget.dataset.cl }); this.load_tasks(); });
	},

	o9_leave_form(staff_list, after) {
		const m = this.modal({ title: __("Request leave"),
			body: `${staff_list ? `<div class="rp-field"><label>${__("Staff")}</label><select class="f-s">${staff_list.map((s) => `<option value="${esc(s.name)}">${esc(s.staff_name)}</option>`).join("")}</select></div>` : ""}
				<div class="rp-field"><label>${__("Type")}</label><select class="f-t">${opts(LEAVE_TYPES)}</select></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("From")}</label><input type="date" class="f-f" value="${today()}"></div><div class="rp-field"><label>${__("To")}</label><input type="date" class="f-to" value="${today()}"></div></div>
				<div class="rp-field"><label>${__("Reason")}</label><textarea class="f-r" rows="2"></textarea></div>`,
			footer: `<button class="rp-btn primary" data-go>${__("Send request")}</button>` });
		m.$.on("click", "[data-go]", async () => {
			await this.call("staffops.request_leave", { leave_type: m.$.find(".f-t").val(), from_date: m.$.find(".f-f").val(), to_date: m.$.find(".f-to").val(),
				reason: m.$.find(".f-r").val(), staff: m.$.find(".f-s").val() || null });
			m.close(true);
			this.toast(__("Leave requested"));
			after ? after() : this.load_tasks();
		});
	},

	// ========================================================================= Masters > Staff operations
	async master_cktemplates($b) {
		const key = this._mkey;
		let rows;
		try {
			rows = await this.call("staffops.list_templates", {}, false);
		} catch (e) {
			return this.m_wrap($b, "", NOT_READY());
		}
		if (this._mkey !== key) return;
		this.m_wrap($b, `<button class="rp-btn primary" data-new>${icon("plus")} ${__("Checklist")}</button>`,
			`<p class="rp-muted">${__("Each day the checklists due appear under Service > Tasks for the role chosen. A No needs a note; a failed critical task or a reading out of range alerts the manager. Not done by the due time: late; not done by the next day: missed.")}</p>
			${rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Checklist")}</th><th>${__("Kind")}</th><th>${__("Done by")}</th><th>${__("How often")}</th><th>${__("Due by")}</th><th class="r">${__("Tasks")}</th><th></th></tr></thead><tbody>
				${rows.map((r) => `<tr style="${r.enabled ? "" : "opacity:.5"}"><td><b>${esc(r.title)}</b>${r.outlet ? "" : ` <small class="rp-muted">${__("all outlets")}</small>`}</td><td>${esc(__(r.kind))}</td><td>${esc(__(r.role_type || "Anyone"))}</td>
					<td>${esc(__(r.frequency))}${r.frequency === "Weekly" ? " · " + esc(__(r.weekday || "Monday")) : r.frequency === "Monthly" ? " · " + (r.month_day || 1) : ""}</td><td>${esc((r.due_time || "").slice(0, 5))}</td><td class="r">${r.items.length}</td>
					<td class="r"><button class="rp-btn sm" data-ed="${esc(r.name)}">${icon("edit")}</button></td></tr>`).join("")}</tbody></table>` : `<p class="rp-muted">${__("No checklists yet.")}</p>`}`);
		const form = (r = { items: [], enabled: 1, frequency: "Daily", kind: "Opening" }) => {
			const row = (it = {}) => `<tr><td><input class="t-task" value="${esc(it.task || "")}"></td><td><input type="checkbox" class="t-c" ${it.critical ? "checked" : ""}></td>
				<td><input type="checkbox" class="t-p" ${it.needs_photo ? "checked" : ""}></td><td><input type="checkbox" class="t-v" ${it.needs_value ? "checked" : ""}></td>
				<td><input class="t-u" style="width:50px" value="${esc(it.unit || "")}"></td><td><input class="t-lo" type="number" step="0.1" style="width:60px" value="${it.min_value ?? ""}"></td>
				<td><input class="t-hi" type="number" step="0.1" style="width:60px" value="${it.max_value ?? ""}"></td><td><button class="rp-btn sm ghost" data-rm>${icon("x")}</button></td></tr>`;
			const m = this.modal({ title: r.name ? __("Edit checklist") : __("New checklist"), wide: true,
				body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Name")}</label><input class="f-t" value="${esc(r.title || "")}"></div>
					<div class="rp-field"><label>${__("Kind")}</label><select class="f-k">${opts(KINDS, r.kind)}</select></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Done by")}</label><select class="f-r">${opts(["", "Manager", "Cashier", "Waiter", "Kitchen"], r.role_type || "")}</select></div>
					<div class="rp-field"><label>${__("Due by")}</label><input type="time" class="f-due" value="${esc((r.due_time || "").slice(0, 5))}"></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("How often")}</label><select class="f-fq">${opts(["Daily", "Weekly", "Monthly"], r.frequency)}</select></div>
					<div class="rp-field"><label>${__("Weekday / day of month")}</label><div style="display:flex;gap:6px"><select class="f-wd">${opts(["", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"], r.weekday || "")}</select><input type="number" class="f-md" min="1" max="31" style="width:70px" value="${r.month_day || ""}"></div></div></div>
					<label class="rp-check"><input type="checkbox" class="f-nv" ${r.needs_verification ? "checked" : ""}> ${__("A manager verifies it after")}</label>
					<label class="rp-check"><input type="checkbox" class="f-ao" ${r.name && !r.outlet ? "checked" : ""}> ${__("Use at every outlet")}</label>
					<label class="rp-check"><input type="checkbox" class="f-en" ${r.enabled ? "checked" : ""}> ${__("Enabled")}</label>
					<table class="rp-tbl"><thead><tr><th>${__("Task")}</th><th>${__("Critical")}</th><th>${__("Photo")}</th><th>${__("Reading")}</th><th>${__("Unit")}</th><th>${__("Min")}</th><th>${__("Max")}</th><th></th></tr></thead>
					<tbody class="f-items">${(r.items.length ? r.items : [{}]).map(row).join("")}</tbody></table>
					<button class="rp-btn sm" data-add>${icon("plus")} ${__("Task")}</button>`,
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-add]", () => m.$.find(".f-items").append(row()));
			m.$.on("click", "[data-rm]", (e) => $(e.currentTarget).closest("tr").remove());
			m.$.on("click", "[data-go]", async () => {
				const items = m.$.find(".f-items tr").toArray().map((tr) => { const $t = $(tr); return { task: $t.find(".t-task").val(), critical: $t.find(".t-c").is(":checked") ? 1 : 0,
					needs_photo: $t.find(".t-p").is(":checked") ? 1 : 0, needs_value: $t.find(".t-v").is(":checked") ? 1 : 0, unit: $t.find(".t-u").val(),
					min_value: $t.find(".t-lo").val() || 0, max_value: $t.find(".t-hi").val() || 0 }; });
				await this.call("staffops.save_template", { data: JSON.stringify({ name: r.name || null, title: m.$.find(".f-t").val(), kind: m.$.find(".f-k").val(),
					role_type: m.$.find(".f-r").val(), due_time: m.$.find(".f-due").val() || null, frequency: m.$.find(".f-fq").val(), weekday: m.$.find(".f-wd").val(),
					month_day: m.$.find(".f-md").val() || 0, needs_verification: m.$.find(".f-nv").is(":checked") ? 1 : 0, all_outlets: m.$.find(".f-ao").is(":checked") ? 1 : 0,
					enabled: m.$.find(".f-en").is(":checked") ? 1 : 0, items }) });
				m.close(true);
				this.master_cktemplates($b.off());
			});
		};
		$b.on("click", "[data-new]", () => form());
		$b.on("click", "[data-ed]", (e) => form(rows.find((x) => x.name === e.currentTarget.dataset.ed)));
	},

	async master_roster($b) {
		style_once();
		const key = this._mkey;
		let w;
		try {
			w = await this.call("staffops.roster_week", { day: this._o9_rweek || today() }, false);
		} catch (e) {
			return this.m_wrap($b, "", NOT_READY());
		}
		if (this._mkey !== key) return;
		const drafts = w.shifts.filter((s) => s.status === "Draft").length;
		const hours = (sid) => (w.shifts.filter((s) => s.staff === sid).reduce((a, s) => a + s.minutes, 0) / 60).toFixed(1);
		this.m_wrap($b, `<button class="rp-btn sm" data-wk="-7">${icon("back")}</button><b style="align-self:center">${esc(frappe.datetime.str_to_user(w.days[0]))} - ${esc(frappe.datetime.str_to_user(w.days[6]))}</b><button class="rp-btn sm" data-wk="7">${icon("chevron")}</button>
			<button class="rp-btn" data-copy>${icon("layers")} ${__("Copy to next week")}</button><button class="rp-btn primary" data-pub ${drafts ? "" : "disabled"}>${icon("send")} ${__("Publish {0} draft shift(s)", [drafts])}</button>`,
			`<p class="rp-muted">${__("Click a day to add a shift, a shift to change it. Dashed = draft (staff do not see it yet). Attendance is measured against published shifts.")}</p>
			<div style="overflow-x:auto"><table class="rp-tbl rp-o9-roster"><thead><tr><th>${__("Staff")}</th>${w.days.map((d) => `<th>${esc(moment(d).format("ddd D"))}</th>`).join("")}<th class="r">${__("Hours")}</th></tr></thead><tbody>
			${w.staff.map((p) => `<tr><td><b>${esc(p.staff_name)}</b><br><small class="rp-muted">${esc(__(p.role_type))}</small></td>${w.days.map((d) => {
				const lv = w.leave.find((l) => l.staff === p.name && l.from_date <= d && l.to_date >= d);
				return `<td data-add="${esc(p.name)}|${d}">${lv ? `<span class="rp-o9-leave">${esc(__(lv.leave_type))} ${__("leave")}</span>` : ""}${w.shifts.filter((s) => s.staff === p.name && s.shift_date === d).map((s) => `<span class="rp-o9-shift ${s.status === "Draft" ? "draft" : ""}" data-sh="${esc(s.name)}">${s.start_time}-${s.end_time}${s.station ? `<br>${esc(s.station)}` : ""}</span>`).join("")}</td>`; }).join("")}
				<td class="r">${hours(p.name)}</td></tr>`).join("")}</tbody></table></div>`);
		const reload = () => this.master_roster($b.off());
		const form = (s) => {
			const m = this.modal({ title: s.name ? __("Edit shift") : __("New shift"),
				body: `<div class="rp-field"><label>${__("Staff")}</label><select class="f-s">${w.staff.map((p) => `<option value="${esc(p.name)}" ${p.name === s.staff ? "selected" : ""}>${esc(p.staff_name)}</option>`).join("")}</select></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Date")}</label><input type="date" class="f-d" value="${esc(s.shift_date)}"></div><div class="rp-field"><label>${__("Station / section")}</label><input class="f-st" value="${esc(s.station || "")}"></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("From")}</label><input type="time" class="f-a" value="${esc(s.start_time || "09:00")}"></div><div class="rp-field"><label>${__("To")}</label><input type="time" class="f-b" value="${esc(s.end_time || "17:00")}"></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Break (minutes)")}</label><input type="number" class="f-br" value="${s.break_minutes || 0}"></div><div class="rp-field"><label>${__("Note")}</label><input class="f-n" value="${esc(s.note || "")}"></div></div>`,
				footer: `${s.name ? `<button class="rp-btn danger" data-del>${icon("trash")}</button>` : ""}<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			const save = async (force) => {
				const r = await this.call("staffops.save_shift", { data: JSON.stringify({ name: s.name || null, staff: m.$.find(".f-s").val(), shift_date: m.$.find(".f-d").val(), start_time: m.$.find(".f-a").val(),
					end_time: m.$.find(".f-b").val(), station: m.$.find(".f-st").val(), break_minutes: m.$.find(".f-br").val() || 0, note: m.$.find(".f-n").val() }), force: force ? 1 : 0 });
				if (r.warnings) {
					if (await this.confirm(`${__("This shift")}: ${r.warnings.map(esc).join("; ")}. ${__("Save anyway?")}`)) return save(true);
					return;
				}
				m.close(true);
				reload();
			};
			m.$.on("click", "[data-go]", () => save(false));
			m.$.on("click", "[data-del]", async () => { await this.call("staffops.delete_shift", { name: s.name }); m.close(true); reload(); });
		};
		$b.on("click", "[data-sh]", (e) => { e.stopPropagation(); form(w.shifts.find((x) => x.name === e.currentTarget.dataset.sh)); });
		$b.on("click", "[data-add]", (e) => { const [staff, d] = e.currentTarget.dataset.add.split("|"); form({ staff, shift_date: d }); });
		$b.on("click", "[data-wk]", (e) => { this._o9_rweek = frappe.datetime.add_days(w.days[0], Number(e.currentTarget.dataset.wk)); reload(); });
		$b.on("click", "[data-copy]", async () => { const n = await this.call("staffops.copy_week", { day: w.days[0], to_day: frappe.datetime.add_days(w.days[0], 7) }); this.toast(__("{0} shift(s) copied as drafts", [n])); this._o9_rweek = frappe.datetime.add_days(w.days[0], 7); reload(); });
		$b.on("click", "[data-pub]", async () => { const n = await this.call("staffops.publish_week", { day: w.days[0] }); this.toast(__("{0} shift(s) published", [n])); reload(); });
	},

	async master_attendance($b) {
		const key = this._mkey;
		const f = this._o9_af || { from_date: frappe.datetime.add_days(today(), -6), to_date: today() };
		let rows;
		try {
			rows = await this.call("staffops.list_attendance", f, false);
		} catch (e) {
			return this.m_wrap($b, "", NOT_READY());
		}
		if (this._mkey !== key) return;
		this.m_wrap($b, `<input type="date" class="rp-input a-f" value="${f.from_date}"><input type="date" class="rp-input a-t" value="${f.to_date}"><button class="rp-btn" data-go>${icon("refresh")}</button><button class="rp-btn primary" data-new>${icon("plus")} ${__("Add record")}</button>`,
			rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Date")}</th><th>${__("Staff")}</th><th>${__("Status")}</th><th>${__("In")}</th><th>${__("Out")}</th><th class="r">${__("Worked h")}</th><th class="r">${__("Late min")}</th><th class="r">${__("Overtime min")}</th><th>${__("Note")}</th><th></th></tr></thead><tbody>
				${rows.map((a) => `<tr><td>${esc(frappe.datetime.str_to_user(a.att_date))}</td><td>${esc(a.staff_name || a.staff)}</td><td>${badge(a.status)}${a.source === "Manual" ? ` <small class="rp-muted">${__("corrected")}</small>` : ""}</td><td>${hm(a.clock_in)}</td><td>${hm(a.clock_out) || (a.clock_in ? `<span class="rp-badge warn">${__("open")}</span>` : "")}</td>
					<td class="r">${((a.worked_minutes || 0) / 60).toFixed(1)}</td><td class="r">${a.late_minutes || ""}</td><td class="r">${a.overtime_minutes || ""}</td><td><small>${esc(a.note || "")}</small></td><td class="r"><button class="rp-btn sm" data-ed="${esc(a.name)}">${icon("edit")}</button></td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No attendance in these dates.")}</p>`);
		const reload = () => this.master_attendance($b.off());
		const dtl = (v) => (v ? String(v).slice(0, 16).replace(" ", "T") : "");
		const form = async (a = {}) => {
			const staff = a.name ? null : (await this.call("staffops.clock_status", {}, false)).staff;
			const m = this.modal({ title: a.name ? `${__("Correct attendance")} · ${a.staff_name}` : __("Add attendance"),
				body: `${staff ? `<div class="rp-grid2"><div class="rp-field"><label>${__("Staff")}</label><select class="f-s">${staff.map((s) => `<option value="${esc(s.name)}">${esc(s.staff_name)}</option>`).join("")}</select></div><div class="rp-field"><label>${__("Date")}</label><input type="date" class="f-d" value="${today()}"></div></div>` : ""}
					<div class="rp-grid2"><div class="rp-field"><label>${__("Clock in")}</label><input type="datetime-local" class="f-i" value="${dtl(a.clock_in)}"></div><div class="rp-field"><label>${__("Clock out")}</label><input type="datetime-local" class="f-o" value="${dtl(a.clock_out)}"></div></div>
					<div class="rp-field"><label>${__("Status")}</label><select class="f-st">${opts(["", "Present", "Late", "Half Day", "Absent", "On Leave"], "")}</select><small class="rp-muted">${__("Empty = worked out from the times and the roster")}</small></div>
					<div class="rp-field"><label>${__("Why (required)")}</label><input class="f-n"></div>`,
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				await this.call("staffops.edit_attendance", { name: a.name || null, staff: m.$.find(".f-s").val() || null, att_date: m.$.find(".f-d").val() || null,
					clock_in: (m.$.find(".f-i").val() || "").replace("T", " ") || null, clock_out: (m.$.find(".f-o").val() || "").replace("T", " ") || null,
					status: m.$.find(".f-st").val() || null, note: m.$.find(".f-n").val() });
				m.close(true);
				reload();
			});
		};
		$b.on("click", "[data-go]", () => { this._o9_af = { from_date: $b.find(".a-f").val(), to_date: $b.find(".a-t").val() }; reload(); });
		$b.on("click", "[data-new]", () => form());
		$b.on("click", "[data-ed]", (e) => form(rows.find((x) => x.name === e.currentTarget.dataset.ed)));
	},

	async master_leave($b) {
		const key = this._mkey;
		let rows;
		try {
			rows = await this.call("staffops.list_leave", {}, false);
		} catch (e) {
			return this.m_wrap($b, "", NOT_READY());
		}
		if (this._mkey !== key) return;
		this.m_wrap($b, `<button class="rp-btn primary" data-new>${icon("plus")} ${__("Leave for a staff member")}</button>`,
			rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Staff")}</th><th>${__("Type")}</th><th>${__("Dates")}</th><th class="r">${__("Days")}</th><th>${__("Reason")}</th><th>${__("Status")}</th><th></th></tr></thead><tbody>
				${rows.map((l) => `<tr><td>${esc(l.staff_name || l.staff)}</td><td>${esc(__(l.leave_type))}</td><td>${esc(l.from_date)} - ${esc(l.to_date)}</td><td class="r">${l.days}</td><td><small>${esc(l.reason || "")}</small></td>
					<td>${badge(l.status)}${l.shifts_inside ? `<br><small class="rp-muted">${__("{0} rostered shift(s) inside: approving cancels them", [l.shifts_inside])}</small>` : ""}</td>
					<td class="r">${l.status === "Pending" ? `<button class="rp-btn sm green" data-ok="${esc(l.name)}">${__("Approve")}</button><button class="rp-btn sm danger" data-no="${esc(l.name)}">${__("Reject")}</button>` : l.status === "Approved" ? `<button class="rp-btn sm" data-cl="${esc(l.name)}">${__("Cancel")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No leave requests.")}</p>`);
		const reload = () => this.master_leave($b.off());
		$b.on("click", "[data-ok]", async (e) => { await this.call("staffops.decide_leave", { name: e.currentTarget.dataset.ok, approve: 1 }); reload(); });
		$b.on("click", "[data-no]", async (e) => { const note = await this.text_prompt(__("Why is it rejected?"), ""); if (!note) return; await this.call("staffops.decide_leave", { name: e.currentTarget.dataset.no, approve: 0, note }); reload(); });
		$b.on("click", "[data-cl]", async (e) => { await this.call("staffops.cancel_leave", { name: e.currentTarget.dataset.cl }); reload(); });
		$b.on("click", "[data-new]", async () => this.o9_leave_form((await this.call("staffops.clock_status", {}, false)).staff, reload));
	},

	async master_equipment($b) {
		const key = this._mkey;
		const d = await this.call("staffops.list_equipment", {}, false);
		if (this._mkey !== key) return;
		if (!d.ready) return this.m_wrap($b, "", NOT_READY());
		const CATS = ["Cooking", "Refrigeration", "Dishwashing", "Coffee & bar", "POS & IT", "HVAC", "Electrical", "Plumbing", "Furniture", "Vehicle", "Other"];
		this.m_wrap($b, `<button class="rp-btn primary" data-new>${icon("plus")} ${__("Equipment")}</button>`,
			d.rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Equipment")}</th><th>${__("Category")}</th><th>${__("Where")}</th><th>${__("Status")}</th><th>${__("Next service")}</th><th>${__("Warranty")}</th><th class="r">${__("Open jobs")}</th><th></th></tr></thead><tbody>
				${d.rows.map((e) => `<tr><td><b>${esc(e.equipment_name)}</b>${e.serial_no ? `<br><small class="rp-muted">${esc(e.serial_no)}</small>` : ""}</td><td>${esc(__(e.category || ""))}</td><td>${esc(e.location || "")}</td><td>${badge(e.status)}</td>
					<td>${esc(e.next_service ? frappe.datetime.str_to_user(e.next_service) : "")} ${e.service_state ? `<span class="rp-badge ${e.service_state === "overdue" ? "bad" : "warn"}">${esc(__(e.service_state))}</span>` : ""}</td>
					<td>${esc(e.warranty_until ? frappe.datetime.str_to_user(e.warranty_until) : "")}</td><td class="r">${e.open_jobs || ""}</td><td class="r"><button class="rp-btn sm" data-ed="${esc(e.name)}">${icon("edit")}</button></td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("No equipment yet.")}</p>`);
		const form = (e = { status: "Working" }) => {
			const m = this.modal({ title: e.name ? __("Edit equipment") : __("New equipment"),
				body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Name")}</label><input class="f-n" value="${esc(e.equipment_name || "")}"></div><div class="rp-field"><label>${__("Category")}</label><select class="f-c">${opts(CATS, e.category)}</select></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Where")}</label><input class="f-l" value="${esc(e.location || "")}"></div><div class="rp-field"><label>${__("Status")}</label><select class="f-s">${opts(["Working", "Needs Repair", "Out of Service", "Retired"], e.status)}</select></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Serial no.")}</label><input class="f-sn" value="${esc(e.serial_no || "")}"></div><div class="rp-field"><label>${__("Bought on")}</label><input type="date" class="f-pd" value="${esc(e.purchase_date || "")}"></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Warranty until")}</label><input type="date" class="f-w" value="${esc(e.warranty_until || "")}"></div><div class="rp-field"><label>${__("Service every (days)")}</label><input type="number" class="f-se" value="${e.service_every_days || 0}"></div></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Last service")}</label><input type="date" class="f-ls" value="${esc(e.last_service || "")}"></div><div class="rp-field"><label>${__("Notes")}</label><input class="f-no" value="${esc(e.notes || "")}"></div></div>`,
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				await this.call("staffops.save_equipment", { data: JSON.stringify({ name: e.name || null, equipment_name: m.$.find(".f-n").val(), category: m.$.find(".f-c").val(), location: m.$.find(".f-l").val(),
					status: m.$.find(".f-s").val(), serial_no: m.$.find(".f-sn").val(), purchase_date: m.$.find(".f-pd").val() || null, warranty_until: m.$.find(".f-w").val() || null,
					service_every_days: m.$.find(".f-se").val() || 0, last_service: m.$.find(".f-ls").val() || null, notes: m.$.find(".f-no").val() }) });
				m.close(true);
				this.master_equipment($b.off());
			});
		};
		$b.on("click", "[data-new]", () => form());
		$b.on("click", "[data-ed]", (ev) => form(d.rows.find((x) => x.name === ev.currentTarget.dataset.ed)));
	},

	async master_maintenance($b) {
		const key = this._mkey;
		const st = this._o9_ms || "open";
		let rows;
		try {
			rows = await this.call("staffops.list_maintenance", { status: st === "all" ? null : st }, false);
		} catch (e) {
			return this.m_wrap($b, "", NOT_READY());
		}
		if (this._mkey !== key) return;
		this.m_wrap($b, `<select class="rp-input m-s">${[["open", __("Open")], ["Done", __("Done")], ["all", __("All")]].map(([v, l]) => `<option value="${v}" ${v === st ? "selected" : ""}>${l}</option>`).join("")}</select>
			<button class="rp-btn" data-rep>${icon("alert")} ${__("Report a problem")}</button>`,
			rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("Equipment")}</th><th>${__("Kind")}</th><th>${__("Priority")}</th><th>${__("Status")}</th><th>${__("Reported")}</th><th>${__("Problem")}</th><th class="r">${__("Cost")}</th><th></th></tr></thead><tbody>
				${rows.map((j) => `<tr><td><b>${esc(j.equipment_name || j.equipment)}</b></td><td>${esc(__(j.kind))}</td><td>${badge(j.priority)}</td><td>${badge(j.status)}</td><td><small>${esc(j.reported_by_name || "")} ${esc(String(j.reported_on || "").slice(0, 16))}</small></td>
					<td><small>${esc(j.issue)}${j.work_done ? `<br><b>${__("Done")}:</b> ${esc(j.work_done)}` : ""}</small>${j.photo ? ` <a href="${esc(j.photo)}" target="_blank">${icon("image")}</a>` : ""}</td><td class="r">${j.cost ? this.fmt(j.cost) : ""}</td>
					<td class="r">${["Reported", "In Progress"].includes(j.status) ? `<button class="rp-btn sm" data-up="${esc(j.name)}">${icon("edit")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("Nothing here.")}</p>`);
		const reload = () => this.master_maintenance($b.off());
		$b.on("change", ".m-s", (e) => { this._o9_ms = e.currentTarget.value; reload(); });
		$b.on("click", "[data-rep]", () => this.go_tasks("problem"));
		$b.on("click", "[data-up]", (e) => {
			const j = rows.find((x) => x.name === e.currentTarget.dataset.up);
			const m = this.modal({ title: `${j.equipment_name} · ${__(j.kind)}`,
				body: `<p>${esc(j.issue)}</p><div class="rp-grid2"><div class="rp-field"><label>${__("Status")}</label><select class="f-s">${opts(["In Progress", "Done", "Cancelled", "Reported"], j.status === "Reported" ? "In Progress" : j.status)}</select></div>
					<div class="rp-field"><label>${__("Technician / vendor")}</label><input class="f-a" value="${esc(j.assigned_to || "")}"></div></div>
					<div class="rp-field"><label>${__("Work done")}</label><textarea class="f-w" rows="2">${esc(j.work_done || "")}</textarea></div>
					<div class="rp-grid2"><div class="rp-field"><label>${__("Cost")}</label><input type="number" step="0.01" class="f-c" value="${j.cost || ""}"></div>
					<label class="rp-check" style="align-self:end"><input type="checkbox" class="f-pc"> ${__("Paid now from petty cash")}</label></div>`,
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				await this.call("staffops.update_maintenance", { name: j.name, status: m.$.find(".f-s").val(), work_done: m.$.find(".f-w").val(), cost: m.$.find(".f-c").val() || 0,
					assigned_to: m.$.find(".f-a").val(), pay_from_petty: m.$.find(".f-pc").is(":checked") ? 1 : 0 });
				m.close(true);
				reload();
			});
		});
	},

	async master_incidents($b) {
		const key = this._mkey;
		const st = this._o9_is || "open";
		let rows;
		try {
			rows = await this.call("staffops.list_incidents", { status: st === "all" ? null : st }, false);
		} catch (e) {
			return this.m_wrap($b, "", NOT_READY());
		}
		if (this._mkey !== key) return;
		this.m_wrap($b, `<select class="rp-input i-s">${[["open", __("Open")], ["Closed", __("Closed")], ["all", __("All")]].map(([v, l]) => `<option value="${v}" ${v === st ? "selected" : ""}>${l}</option>`).join("")}</select>
			<button class="rp-btn" data-rep>${icon("flame")} ${__("Report incident")}</button>`,
			rows.length ? `<table class="rp-tbl"><thead><tr><th>${__("When")}</th><th>${__("Type")}</th><th>${__("Severity")}</th><th>${__("Status")}</th><th>${__("What happened")}</th><th>${__("By")}</th><th></th></tr></thead><tbody>
				${rows.map((i) => `<tr><td>${esc(String(i.occurred_at).slice(0, 16))}</td><td>${esc(__(i.incident_type))}</td><td>${badge(i.severity)}</td><td>${badge(i.status)}</td>
					<td><small>${esc(i.description)}${i.action_taken ? `<br><b>${__("Action")}:</b> ${esc(i.action_taken)}` : ""}${i.corrective_action ? `<br><b>${__("Prevention")}:</b> ${esc(i.corrective_action)}` : ""}</small>${i.photo ? ` <a href="${esc(i.photo)}" target="_blank">${icon("image")}</a>` : ""}</td>
					<td><small>${esc(i.reported_by_name || "")}</small></td><td class="r">${i.status !== "Closed" ? `<button class="rp-btn sm" data-up="${esc(i.name)}">${icon("edit")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<p class="rp-muted">${__("Nothing here.")}</p>`);
		const reload = () => this.master_incidents($b.off());
		$b.on("change", ".i-s", (e) => { this._o9_is = e.currentTarget.value; reload(); });
		$b.on("click", "[data-rep]", () => this.go_tasks("incident"));
		$b.on("click", "[data-up]", (e) => {
			const i = rows.find((x) => x.name === e.currentTarget.dataset.up);
			const m = this.modal({ title: `${__(i.incident_type)} · ${__(i.severity)}`,
				body: `<p>${esc(i.description)}</p><div class="rp-field"><label>${__("Status")}</label><select class="f-s">${opts(["Investigating", "Closed", "Open"], i.status === "Open" ? "Investigating" : i.status)}</select></div>
					<div class="rp-field"><label>${__("Root cause")}</label><textarea class="f-r" rows="2">${esc(i.root_cause || "")}</textarea></div>
					<div class="rp-field"><label>${__("To stop it happening again")}</label><textarea class="f-c" rows="2">${esc(i.corrective_action || "")}</textarea></div>
					${["High", "Critical"].includes(i.severity) ? `<p class="rp-muted">${__("Closing a high or critical incident needs both.")}</p>` : ""}`,
				footer: `<button class="rp-btn primary" data-go>${__("Save")}</button>` });
			m.$.on("click", "[data-go]", async () => {
				await this.call("staffops.update_incident", { name: i.name, status: m.$.find(".f-s").val(), root_cause: m.$.find(".f-r").val(), corrective_action: m.$.find(".f-c").val() });
				m.close(true);
				reload();
			});
		});
	},
};
})();
