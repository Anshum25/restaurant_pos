// Keeps Restaurant POS users inside the POS portal: they never see the ERPNext desk.
// System Managers (and Administrator) are not affected.
(function () {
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
	$(document).on("page-change", guard);
	$(document).on("app_ready", guard);
	$(() => setTimeout(guard, 0));
})();
