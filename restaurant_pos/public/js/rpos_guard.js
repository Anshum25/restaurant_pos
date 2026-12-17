// Keeps Restaurant POS users inside the POS portal: they never see the ERPNext desk.
// System Managers (and Administrator) are not affected.
(function () {
	// A POS update must reach the tills at once. The desk keeps the page script (rpos.js) in localStorage until the
	// next `bench build` or for two days; the boot stamp of the POS files (api.extend_bootinfo) changes with every
	// update, so the kept copy is dropped then and the page is fetched fresh.
	try {
		const v = window.frappe && frappe.boot && frappe.boot.rpos_asset_v;
		if (v && localStorage.getItem("rpos_asset_v") !== v) {
			localStorage.removeItem("_page:rpos");
			localStorage.setItem("rpos_asset_v", v);
		}
	} catch (e) {
		/* private mode: nothing is kept anyway */
	}
	const POS_ROLES = ["RPOS Admin", "RPOS Manager", "RPOS User", "RPOS Cashier", "RPOS Waiter", "RPOS Kitchen"];
	function pos_only() {
		const roles = (frappe.boot && frappe.boot.user && frappe.boot.user.roles) || [];
		return (
			frappe.session &&
			frappe.session.user !== "Administrator" &&
			!roles.includes("System Manager") &&
			roles.some((r) => POS_ROLES.includes(r))
		);
	}
	function guard() {
		if (!window.frappe || !frappe.get_route || !pos_only()) return;
		document.body.classList.add("rpos-only");
		const route = frappe.get_route() || [];
		if (route[0] !== "rpos") frappe.set_route("rpos");
	}
	// Stop other desk pages BEFORE they are drawn. Redirecting only after "page-change" is too late: a list or
	// form that is still loading can be drawn over the POS although the address already says /desk/rpos.
	if (window.frappe && frappe.router && frappe.router.render) {
		const render = frappe.router.render;
		frappe.router.render = function () {
			if (pos_only() && (this.current_route || [])[0] !== "rpos") {
				window.location.replace("/desk/rpos");
				return;
			}
			return render.apply(this, arguments);
		};
	}
	$(document).on("page-change", guard);
	$(document).on("app_ready", guard);
	$(() => setTimeout(guard, 0));
})();
