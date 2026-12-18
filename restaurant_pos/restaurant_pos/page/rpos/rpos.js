// Restaurant POS portal (/app/rpos). Full-screen app for Admin, Manager and Staff. Vanilla JS, no build step.
// Back-office screens (floor editor, menu, purchasing, requests, reports, users, settings) live in
// /assets/restaurant_pos/js/rpos_back.js and are mixed into the RPOS class.
const RPOS_V = "2.2.0";

// Phones (and the Flutter WebView app): lay out at the device width, no accidental zoom, draw under notches
function rp_viewport() {
	let m = document.querySelector('meta[name="viewport"]');
	if (!m) {
		m = document.createElement("meta");
		m.name = "viewport";
		document.head.appendChild(m);
	}
	m.content = "width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover";
}

// "Ember & Cream" theme: visual layer only, loaded after rpos.css. Remove these lines to go back to the old look.
const RP_THEME_CSS = ["tokens", "base", "surfaces", "components", "motion", "frappe-overrides", "counter", "office"].map((f) => `/assets/restaurant_pos/css/rpos-theme/${f}.css`);
window.RP_THEME_CSS = RP_THEME_CSS;

frappe.pages["rpos"].on_page_load = function (wrapper) {
	rp_viewport();
	// frappe.require adds ?v=<build version> to these URLs, which changes only on `bench build`, and nginx lets
	// browsers keep /assets for a year: a till kept old screens after an update. A stamp of the POS's own files
	// (api.extend_bootinfo; the hour until that hook is loaded) is added to it for this one call. require()
	// reads the version synchronously, so it is put back right after.
	const rp_build = window._version_number;
	window._version_number = `${rp_build}-${frappe.boot.rpos_asset_v || moment().format("YYYYMMDDHH")}`;
	frappe.require(
		["/assets/restaurant_pos/css/rpos.css", ...RP_THEME_CSS, "/assets/restaurant_pos/js/rpos_menu_rules.js", "/assets/restaurant_pos/js/rpos_back.js", "/assets/restaurant_pos/js/rpos_ops.js", "/assets/restaurant_pos/js/rpos_import.js", "/assets/restaurant_pos/js/rpos_opening.js", "/assets/restaurant_pos/js/rpos_eatapp.js", "/assets/restaurant_pos/js/rpos_moyasar.js", "/assets/restaurant_pos/js/rpos_ksa.js", "/assets/restaurant_pos/js/rpos_stock.js", "/assets/restaurant_pos/js/rpos_cash.js", "/assets/restaurant_pos/js/rpos_guest.js", "/assets/restaurant_pos/js/rpos_crm.js", "/assets/restaurant_pos/js/rpos_daily.js", "/assets/restaurant_pos/js/rpos_inv.js", "/assets/restaurant_pos/js/rpos_proc.js", "/assets/restaurant_pos/js/rpos_fin.js", "/assets/restaurant_pos/js/rpos_dlv.js", "/assets/restaurant_pos/js/rpos_staffops.js", "/assets/restaurant_pos/js/rpos_ho.js", "/assets/restaurant_pos/js/rpos_kds.js", "/assets/restaurant_pos/js/rpos_offline.js", "/assets/restaurant_pos/js/rpos_office.js", "/assets/restaurant_pos/js/rpos-fx.js"],
		() => {
			Object.assign(RPOS.prototype, window.RPOSBack || {}, window.RPOSOps || {}, window.RPOSImport || {}, window.RPOSOpening || {}, window.RPOSEatApp || {}, window.RPOSMoyasar || {}, window.RPOSKsa || {}, window.RPOSStock || {}, window.RPOSCash || {}, window.RPOSGuest || {}, window.RPOSCrm || {}, window.RPOSDaily || {}, window.RPOSInv || {}, window.RPOSProc || {}, window.RPOSFin || {}, window.RPOSDlv || {}, window.RPOSStaffOps || {}, window.RPOSHO || {}, window.RPOSKds || {}, window.RPOSOffline || {}, window.RPOSOffice || {});
			wrapper.rpos = new RPOS(wrapper);
		}
	);
	window._version_number = rp_build;
};
frappe.pages["rpos"].on_page_show = function (wrapper) {
	if (wrapper.rpos) wrapper.rpos.on_show();
};

const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
// One date format for the whole app. The month is spelled, never a number: "12/07/2026" reads as
// two different days either side of the Gulf, and the screens are read by people used to both.
const RP_DATE = "DD MMM YYYY";
const RP_TIME = "HH:mm";
window.RP_TIME = RP_TIME; // rpos_ops.js reads it: Frappe runs this file in its own scope
const RP_DATETIME = RP_DATE + " " + RP_TIME;
// Gregorian month names for the Arabic screen (see fmt_moment)
const RP_AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"];
// item placeholders and unknown delivery apps (white initials on these: each is AA for large text)
const RP_COLORS = ["#43342f", "#a86a05", "#1e40af", "#166534", "#5b21b6", "#92400e", "#0f766e", "#7a6660"];

// Delivery apps. Staff must see which app sent an order before they touch it, so every online order
// carries its brand mark: the app's colour and its initials. An app we do not know still gets a mark,
// built from its name with a colour that stays the same for that name.
const RP_CHANNELS = [
	[/hunger\s*station|hungerstation/i, "HS", "#ff7a00", "HungerStation"],
	[/jahez/i, "JZ", "#d81e4e", "Jahez"],
	[/keeta/i, "KT", "#ffc700", "Keeta"],
	[/talabat/i, "TB", "#ff5a00", "Talabat"],
	[/deliveroo/i, "DL", "#00ccbc", "Deliveroo"],
	[/careem/i, "CM", "#3bb54a", "Careem"],
	[/noon/i, "NN", "#feee00", "Noon Food"],
	[/uber/i, "UE", "#06c167", "Uber Eats"],
	[/mrsool/i, "MR", "#00a1e0", "Mrsool"],
	[/chefz/i, "CZ", "#1f1f1f", "The Chefz"],
	[/to\s*you|toyou/i, "TY", "#e5322d", "ToYou"],
	[/grubtech/i, "GT", "#2f4a86", "Grubtech"],
	[/deliverect/i, "DR", "#6a3d7a", "Deliverect"],
	[/eat\s*app/i, "EA", "#0e5a4a", "Eat App"],
];
// dark text on a light brand colour, white on a dark one
function rp_on_color(hex) {
	const n = parseInt(String(hex).replace("#", ""), 16);
	const l = (0.299 * ((n >> 16) & 255) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255;
	return l > 0.62 ? "#1f1f1f" : "#fff";
}
function rp_channel(name) {
	const s = String(name || "").trim();
	const hit = RP_CHANNELS.find(([re]) => re.test(s));
	if (hit) return { ini: hit[1], bg: hit[2], label: hit[3] };
	let h = 0;
	for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
	const ini = s.split(/[^0-9A-Za-z؀-ۿ]+/).filter(Boolean).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
	return { ini: ini || "ON", bg: s ? RP_COLORS[h % RP_COLORS.length] : "#5a6b63", label: s };
}
// brand mark for a delivery app. size: "sm" | "" | "lg"
function channel_logo(name, size = "") {
	const c = rp_channel(name);
	const label = c.label || "Online";
	return `<span class="rp-chlogo ${size}" style="--cbg:${c.bg};--cfg:${rp_on_color(c.bg)}" title="${esc(label)}" aria-label="${esc(label)}">${esc(c.ini)}</span>`;
}

// Feather-style line icons (MIT), drawn with currentColor.
const RP_ICONS = {
	layout: '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="9" y1="21" x2="9" y2="9"/>',
	list: '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>',
	monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/>',
	receipt: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/>',
	book: '<path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/>',
	truck: '<rect x="1" y="3" width="15" height="13"/><polygon points="16 8 20 8 23 11 23 16 16 16 16 8"/><circle cx="5.5" cy="18.5" r="2.5"/><circle cx="18.5" cy="18.5" r="2.5"/>',
	clipboard: '<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1"/>',
	chart: '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
	users: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
	sliders: '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
	logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/>',
	plus: '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
	minus: '<line x1="5" y1="12" x2="19" y2="12"/>',
	search: '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
	edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/>',
	trash: '<polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
	printer: '<polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/>',
	clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
	user: '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
	check: '<polyline points="20 6 9 17 4 12"/>',
	x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
	back: '<line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/>',
	move: '<polyline points="5 9 2 12 5 15"/><polyline points="9 5 12 2 15 5"/><polyline points="15 19 12 22 9 19"/><polyline points="19 9 22 12 19 15"/><line x1="2" y1="12" x2="22" y2="12"/><line x1="12" y1="2" x2="12" y2="22"/>',
	download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
	upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>',
	image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/>',
	alert: '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
	bag: '<path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z"/><line x1="3" y1="6" x2="21" y2="6"/><path d="M16 10a4 4 0 0 1-8 0"/>',
	link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
	scissors: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><line x1="20" y1="4" x2="8.12" y2="15.88"/><line x1="14.47" y1="14.48" x2="20" y2="20"/><line x1="8.12" y1="8.12" x2="12" y2="12"/>',
	percent: '<line x1="19" y1="5" x2="5" y2="19"/><circle cx="6.5" cy="6.5" r="2.5"/><circle cx="17.5" cy="17.5" r="2.5"/>',
	card: '<rect x="1" y="4" width="22" height="16" rx="2"/><line x1="1" y1="10" x2="23" y2="10"/>',
	send: '<line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/>',
	more: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
	refresh: '<polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>',
	lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
	package: '<line x1="16.5" y1="9.4" x2="7.5" y2="4.21"/><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/>',
	home: '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/>',
	map: '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
	info: '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
	restaurant: '<path d="M3 2v7a2 2 0 0 0 2 2h4a2 2 0 0 0 2-2V2"/><line x1="7" y1="2" x2="7" y2="22"/><path d="M21 15V2a5 5 0 0 0-5 5v6a2 2 0 0 0 2 2z"/><line x1="21" y1="15" x2="21" y2="22"/>',
	star: '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
	flame: '<path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.07-2.14-.22-4.05 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.15.43-2.29 1-3a2.5 2.5 0 0 0 2.5 2.5z"/>',
	swap: '<polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/>',
	pause: '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>',
	slash: '<circle cx="12" cy="12" r="10"/><line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/>',
	gift: '<polyline points="20 12 20 22 4 22 4 12"/><rect x="2" y="7" width="20" height="5"/><line x1="12" y1="22" x2="12" y2="7"/><path d="M12 7H7.5a2.5 2.5 0 0 1 0-5C11 2 12 7 12 7z"/><path d="M12 7h4.5a2.5 2.5 0 0 0 0-5C13 2 12 7 12 7z"/>',
	bell: '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
	layers: '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
	grid: '<rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/>',
	chevron: '<polyline points="9 18 15 12 9 6"/>',
	flow: '<circle cx="5" cy="5" r="2.5"/><circle cx="19" cy="19" r="2.5"/><path d="M7.5 5H15a3.5 3.5 0 0 1 0 7H9a3.5 3.5 0 0 0 0 7h7.5"/>',
	moon: '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>',
};
const icon = (n, cls = "") => `<svg class="rp-ic rp-i-${n} ${cls}" viewBox="0 0 24 24" aria-hidden="true">${RP_ICONS[n] || ""}</svg>`;
// shared with /assets/restaurant_pos/js/rpos_back.js
window.rp_esc = esc;
window.rp_icon = icon;
window.rp_channel_logo = channel_logo;
window.RPOS_V = RPOS_V;

// Back-office sidebar, laid out like the office of a counter POS: a few top entries, then folding groups.
// A leaf is {s: screen, l: label, ic: icon, p: permission, k: section key (Masters list or report), b: badge key}.
// A group is {g: id, l: label, ic: icon, items: [leaf]}.
const RP_L = (s, l, ic, p, extra) => Object.assign({ s, l, ic, p }, extra || {});
const RP_NAV = [
	RP_L("home", __("Dashboard"), "home", "manage"),
	RP_L("dashboard", __("Command center"), "grid", "manage", { tag: __("Live") }),
	{ g: "ops", l: __("Daily operations"), ic: "flame", items: [
		RP_L("live", __("Live orders"), "flame", "order"),
		RP_L("orders", __("All orders"), "list", "pay"),
		RP_L("online", __("Online orders"), "truck", "order"),
		RP_L("kitchen", __("KOT"), "monitor", "kitchen", { b: "kitchen" }),
		RP_L("dues", __("Due payment settlement"), "user", "pay"),
		RP_L("bills", __("Bills"), "receipt", "pay"),
		RP_L("floor", __("Floors & tables"), "layout", "order", { b: "waitlist" }),
		RP_L("reservations", __("Reservations"), "clock", "order"),
		RP_L("deliveries", __("Deliveries"), "truck", "order"),
	] },
	{ g: "menu", l: __("Menu"), ic: "book", items: [
		RP_L("menu", __("Menu & dishes"), "book", "manage"),
		RP_L("masters", __("Categories"), "layers", "manage", { k: "categories" }),
		RP_L("masters", __("Add-ons & modifiers"), "sliders", "manage", { k: "modifiers" }),
		RP_L("masters", __("Kitchen stations"), "monitor", "manage", { k: "stations" }),
		RP_L("itemswitch", __("Item on / off"), "slash", "kitchen"),
		RP_L("masters", __("Table QR codes"), "grid", "manage", { k: "qr" }),
	] },
	{ g: "inv", l: __("Inventory"), ic: "package", items: [
		RP_L("invhome", __("Inventory dashboard"), "chart", "manage"),
		RP_L("stockcount", __("Available stock (closing)"), "layers", "manage"),
		RP_L("fullcounts", __("Full stock counts"), "clipboard", "manage"),
		RP_L("reorder", __("Smart purchase orders"), "refresh", "manage"),
		RP_L("purchasing", __("Purchases"), "bag", "manage"),
		RP_L("requests", __("Requests"), "clipboard", "manage", { b: "requests" }),
		RP_L("purchasing", __("Raw materials"), "package", "manage", { k: "stock" }),
		RP_L("purchasing", __("Suppliers"), "truck", "manage", { k: "suppliers" }),
		RP_L("masters", __("Quotations"), "send", "manage", { k: "quotes" }),
		RP_L("masters", __("Supplier invoices"), "receipt", "manage", { k: "supinvoices" }),
		RP_L("masters", __("Order templates"), "clipboard", "manage", { k: "templates" }),
		RP_L("masters", __("Approvals & budgets"), "check", "manage", { k: "proccontrols" }),
		RP_L("masters", __("Wastage"), "trash", "manage", { k: "wastage" }),
		RP_L("masters", __("Lots & expiry"), "clock", "manage", { k: "lots" }),
		RP_L("masters", __("Ingredient stock"), "package", "manage", { k: "stockuse" }),
		RP_L("masters", __("Staff meals & comps"), "users", "manage", { k: "issues" }),
		RP_L("reports", __("Recipe costing"), "percent", "admin", { k: "recipe_cost" }),
	] },
	{ g: "mkt", l: __("Marketing automation"), ic: "send", tag: __("New"), items: [
		RP_L("campaigns", __("Campaigns"), "send", "manage"),
		RP_L("coupons", __("Coupons & vouchers"), "gift", "manage"),
		RP_L("feedback", __("Feedback & complaints"), "star", "manage"),
	] },
	{ g: "fin", l: __("Finance"), ic: "card", tag: __("New"), items: [
		RP_L("cashbook", __("Expenses & cash book"), "package", "pay"),
		RP_L("dayend", __("Day end"), "lock", "manage"),
		RP_L("masters", __("Payment methods"), "card", "manage", { k: "payments" }),
		RP_L("masters", __("Card payments"), "check", "manage", { k: "cardpay" }),
		RP_L("masters", __("Bank reconciliation"), "home", "manage", { k: "bank" }),
		RP_L("masters", __("Budgets"), "chart", "manage", { k: "obudgets" }),
		RP_L("masters", __("Opening balance"), "clipboard", "admin", { k: "opening" }),
		RP_L("reports", __("Profit & loss"), "chart", "admin", { k: "pnl" }),
		RP_L("reports", __("VAT"), "percent", "admin", { k: "vat" }),
		RP_L("masters", __("Month-end"), "clock", "admin", { k: "monthend" }),
	] },
	{ g: "rep", l: __("Reports"), ic: "chart", items: [
		RP_L("dayend", __("Day end summary"), "lock", "manage", { alias: 1 }),
		RP_L("reportlist", __("All reports"), "chart", "manage"),
		RP_L("reportlist", __("Favourite reports"), "star", "manage", { k: "fav" }),
		RP_L("reportlist", __("Sales"), "chart", "manage", { k: "sales" }),
		RP_L("reportlist", __("Bills & payments"), "receipt", "manage", { k: "billing" }),
		RP_L("reportlist", __("Online & delivery"), "truck", "manage", { k: "online" }),
		RP_L("reportlist", __("Kitchen & staff"), "users", "manage", { k: "kitchen" }),
		RP_L("reportlist", __("Inventory & purchasing"), "package", "manage", { k: "inventory" }),
		RP_L("reportlist", __("Accounting & tax"), "percent", "manage", { k: "accounting" }),
		RP_L("reportlist", __("Audit & control"), "alert", "manage", { k: "audit" }),
		RP_L("reportlist", __("Customers & outlets"), "user", "manage", { k: "customers" }),
		RP_L("reportlist", __("ERPNext reports"), "layers", "admin", { k: "erp" }), // reports.report_list adds them for Admins only
	] },
	{ g: "staff", l: __("Staff & equipment"), ic: "users", items: [
		RP_L("tasks", __("Checklists"), "check", "any", { k: "checklists" }),
		RP_L("tasks", __("Time clock"), "clock", "any", { k: "clock" }),
		RP_L("tasks", __("My shifts & leave"), "user", "any", { k: "mine" }),
		RP_L("tasks", __("Report a problem"), "alert", "any", { k: "problem" }),
		RP_L("tasks", __("Report an incident"), "flame", "any", { k: "incident" }),
		RP_L("masters", __("Roster"), "clock", "manage", { k: "roster" }),
		RP_L("masters", __("Attendance"), "user", "manage", { k: "attendance" }),
		RP_L("masters", __("Leave"), "moon", "manage", { k: "leave" }),
		RP_L("masters", __("Checklist templates"), "clipboard", "manage", { k: "cktemplates" }),
		RP_L("masters", __("Equipment"), "package", "manage", { k: "equipment" }),
		RP_L("masters", __("Maintenance"), "alert", "manage", { k: "maintenance" }),
		RP_L("masters", __("Incidents"), "flame", "manage", { k: "incidents" }),
	] },
	{ g: "mgmt", l: __("Management"), ic: "sliders", items: [
		RP_L("masters", __("Users & staff"), "users", "manage", { k: "users" }),
		RP_L("flooredit", __("Floor plan editor"), "layout", "manage"),
		RP_L("masters", __("Discount reasons"), "percent", "manage", { k: "reasons" }),
		RP_L("masters", __("Delivery zones"), "map", "manage", { k: "dzones" }),
		RP_L("masters", __("Printers & display"), "printer", "manage", { k: "printers" }),
		RP_L("masters", __("Offline tickets"), "refresh", "manage", { k: "offline" }),
		RP_L("masters", __("Branches"), "home", "admin", { k: "branches" }),
		RP_L("masters", __("Change history"), "clock", "manage", { k: "mdchanges" }),
		RP_L("masters", __("Import data"), "upload", "admin", { k: "import" }),
	] },
	// one entry per section of the settings form (enhance_settings, rpos_ops.js); sections from other files are added below
	{ g: "set", l: __("Settings"), ic: "sliders", items: [
		RP_L("settings", __("Outlet"), "home", "admin", { k: "outlet" }),
		RP_L("settings", __("Billing and printing"), "receipt", "admin", { k: "billing" }),
		RP_L("settings", __("POS rules"), "lock", "admin", { k: "rules" }),
		RP_L("settings", __("Purchasing"), "truck", "admin", { k: "purchasing" }),
		RP_L("settings", __("Delivery platforms"), "bag", "admin", { k: "platforms" }),
		RP_L("settings", __("Online orders"), "truck", "admin", { k: "online" }),
		RP_L("settings", __("Reservations (Eat App)"), "clock", "admin", { k: "eatapp" }),
		RP_L("settings", __("Workforce cost"), "users", "admin", { k: "workforce" }),
		RP_L("settings", __("Prayer times"), "moon", "admin", { k: "prayer" }),
		RP_L("settings", __("Saudi restaurant setup"), "star", "admin", { k: "saudi" }),
		RP_L("settings", __("Demo data"), "chart", "admin", { k: "demo" }),
	] },
	{ g: "ho", l: __("Head office"), ic: "layers", items: [
		RP_L("masters", __("Brands, regions & zones"), "layers", "manage", { k: "hierarchy" }),
		RP_L("masters", __("Outlet menu & prices"), "book", "manage", { k: "omenu" }),
		RP_L("masters", __("Menu publishing"), "send", "manage", { k: "publications" }),
		RP_L("masters", __("Central buying"), "truck", "manage", { k: "centralbuy" }),
		RP_L("masters", __("Stock transfers"), "swap", "manage", { k: "transfers" }),
	] },
	{ g: "crm", l: __("CRM"), ic: "users", items: [
		RP_L("customers", __("Customers & loyalty"), "user", "manage"),
		RP_L("reports", __("Guest value"), "star", "manage", { k: "guest_value" }),
		RP_L("reports", __("Customer report"), "users", "manage", { k: "customers" }),
		RP_L("reports", __("Returning guests"), "refresh", "manage", { k: "cohorts" }),
	] },
	{ g: "agg", l: __("Aggregator center"), ic: "truck", items: [
		RP_L("reports", __("Online orders report"), "chart", "manage", { k: "online" }),
		RP_L("reports", __("Platform reconciliation"), "check", "admin", { k: "platform_reconciliation" }),
		RP_L("masters", __("Platform statements"), "receipt", "admin", { k: "platforms" }),
		RP_L("deliveries", __("Delivery riders"), "truck", "order", { alias: 1 }),
	] },
	RP_L("hub", __("All tools"), "more", "order"),
];
// Screens added by other files: window.RP_NAV_EXTRA.push({ main, item: [screen, label, icon, permission, badge key] }).
// Each one not already in the menu goes into the group named by `main` (the old main-entry keys map to these groups).
const RP_EXTRA_GROUP = { home: "ops", tables: "ops", orders: "ops", kitchen: "ops", accounts: "fin", buying: "inv", menu: "menu", reports: "rep", setup: "mgmt" };
const rp_nav_tree = () => {
	const tree = RP_NAV.map((x) => (x.items ? Object.assign({}, x, { items: x.items.slice() }) : x));
	(window.RP_NAV_EXTRA || []).forEach(({ main, item }) => {
		if (tree.some((x) => (x.items || [x]).some((i) => i.s === item[0]))) return;
		const g = tree.find((x) => x.g === (RP_EXTRA_GROUP[main] || main)) || tree.find((x) => x.g === "mgmt");
		g.items.push(RP_L(item[0], item[1], item[2], item[3], item[4] ? { b: item[4] } : {}));
	});
	const set = tree.find((x) => x.g === "set");
	(window.RP_SETTINGS || []).forEach((x) => set.items.some((i) => i.k === x.key) || set.items.push(RP_L("settings", x.title, x.icon || "sliders", "admin", { k: x.key })));
	return tree;
};
const RP_LEAVES = () => rp_nav_tree().flatMap((x) => (x.items ? x.items : [x]));
const RP_LEAF_ID = (x) => (x.k ? `${x.s}:${x.k}` : x.s);

const RP_COUNTER = ["order", "floor", "live", "itemswitch", "kitchen", "deliveries", "orders", "bills", "cashbook", "dues", "hub"];
// every sidebar entry, flattened (used by quick search): [screen or "screen:key", label, icon, permission]
const RP_SCREENS = () => RP_LEAVES().filter((x) => !x.alias).map((x) => [RP_LEAF_ID(x), x.l, x.ic, x.p, x]);
window.RP_SCREENS = RP_SCREENS;

class RPOS {
	constructor(wrapper) {
		this.wrapper = wrapper;
		this.$root = $(`<div class="rpos"></div>`).appendTo($(wrapper).empty());
		this.watch_phone();
		this.watch_dates();
		this.cart = [];
		this.dirty = false;
		this.floor = null;
		// a floor plan is too small to tap on a phone: start with table cards there
		this.view = "grid";
		this.cat = "__all";
		this.search = "";
		this.session = null;
		try {
			this.collapsed = !!localStorage.getItem("rpos_collapsed");
		} catch (e) {
			this.collapsed = false;
		}
		this.bind_events();
		this.bind_realtime();
		this.load_boot();
	}

	// The header clock. Restarted rather than stacked, so a re-opened page cannot leave an old
	// ticker writing into a detached header while the visible one stands still.
	start_clock() {
		clearInterval(this._clock);
		const tick = () => {
			const $c = this.$root.find(".rp-clock");
			if ($c.length) $c.text($c.closest(".rp-chead").length ? this.at(this.now()).format("HH:mm") : this.clock_text(true));
			this.render_head_prayer();
			// past midnight on the restaurant's clock: fetch the new Hijri date and today's prayer windows
			// (not in the middle of taking an order: it happens on the next screen)
			if (this._boot_day && this._boot_day !== this.today() && this.screen !== "order") {
				this._boot_day = null; // load_boot sets it again
				this.load_boot(true);
			}
		};
		this._clock = setInterval(tick, 10000);
		tick();
	}

	// ------------------------------------------------------------ date fields
	// A native date field shows the browser's own format (12/07/2026 on an English-US till). Every date
	// field in the POS keeps its native calendar but shows the app's one format ("08 Dec 2026") on top.
	watch_dates() {
		const desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
		const dress = (inp) => {
			inp.setAttribute("data-rpd", "1");
			const box = document.createElement("span");
			box.className = "rp-date";
			const shown = document.createElement("span");
			shown.className = "rp-date-v";
			inp.parentNode.insertBefore(box, inp);
			box.appendChild(inp);
			box.appendChild(shown);
			const sync = () => (shown.textContent = inp.value ? this.d(inp.value) : __("Pick a date"));
			// values set from code (jQuery .val(), presets) update the shown date too
			Object.defineProperty(inp, "value", {
				configurable: true,
				get: () => desc.get.call(inp),
				set: (v) => (desc.set.call(inp, v), sync()),
			});
			inp.addEventListener("input", sync);
			inp.addEventListener("change", sync);
			// the whole field opens the calendar, not only its small icon
			inp.addEventListener("click", () => {
				try {
					inp.showPicker && inp.showPicker();
				} catch (e) {
					/* not allowed here (e.g. disabled): the native behaviour stays */
				}
			});
			sync();
		};
		const scan = () => {
			this._dw = null;
			this.$root[0].querySelectorAll('input[type="date"]:not([data-rpd])').forEach(dress);
		};
		new MutationObserver(() => {
			if (!this._dw) this._dw = requestAnimationFrame(scan);
		}).observe(this.$root[0], { childList: true, subtree: true });
	}

	// ------------------------------------------------------------ phone layout
	// "rp-phone" on the root switches rpos.css to the phone layout: sidebar becomes a slide-out menu,
	// the order cart a full-screen sheet, dialogs bottom sheets. Re-checked on rotation.
	watch_phone() {
		this._mq = window.matchMedia("(max-width: 767px), (max-height: 500px) and (pointer: coarse)");
		const apply = () => {
			this.$root.toggleClass("rp-phone", this._mq.matches);
			if (!this._mq.matches) this.$root.removeClass("rp-navopen");
		};
		apply();
		if (this._mq.addEventListener) this._mq.addEventListener("change", apply);
		else this._mq.addListener(apply);
		// wide data tables scroll sideways inside their card instead of stretching the screen
		const wrap = () => {
			this._tw = null;
			if (!this.is_phone()) return;
			this.$root[0].querySelectorAll("table.rp-tbl:not([data-rpw])").forEach((t) => {
				t.setAttribute("data-rpw", "1");
				const p = t.parentElement;
				if (!p) return;
				const ox = getComputedStyle(p).overflowX;
				if (ox === "auto" || ox === "scroll") return;
				const w = document.createElement("div");
				w.className = "rp-tscroll";
				p.insertBefore(w, t);
				w.appendChild(t);
			});
		};
		new MutationObserver(() => {
			if (!this._tw) this._tw = requestAnimationFrame(wrap);
		}).observe(this.$root[0], { childList: true, subtree: true });
	}
	is_phone() {
		return !!(this._mq && this._mq.matches);
	}
	a_close_nav() {
		this.$root.removeClass("rp-navopen");
	}
	a_cart_toggle() {
		this.$root.find(".rp-order").toggleClass("cart-open");
	}

	// ------------------------------------------------------------ infra
	call(method, args = {}, freeze = true) {
		const full = method.includes(".") ? "restaurant_pos." + method : "restaurant_pos.api." + method;
		return new Promise((resolve, reject) => {
			const req = frappe.call({
				method: full,
				args,
				freeze,
				callback: (r) => {
					// ERPNext's own notes from the documents posted behind the till ("Credit Note is made
					// against…", "Saved", "Submitted") mean nothing to the staff. On success they are dropped
					// here, before frappe shows them (same response object); the documents are still saved in
					// ERPNext. A failed call is untouched and still shows its error.
					if (r) delete r._server_messages;
					resolve(r && r.message);
				},
				error: (r) => {
					// no answer at all: the network is down (rpos_offline.js offers the offline till)
					if ((!r || !r.status) && this.offline_net_error) this.offline_net_error(r);
					const type = r && r.exc_type;
					if (type === "RPOSStale" && this.order && this.order.name) this.load_order(this.order.name);
					reject(r);
				},
			});
			// frappe may handle a dropped connection itself without calling `error`: still settle here
			if (req && req.fail) req.fail((xhr) => {
				if (xhr && xhr.status) return;
				if (this.offline_net_error) this.offline_net_error(xhr);
				reject(xhr || {});
			});
		});
	}
	fmt(v) {
		return format_currency(v || 0, (this.boot && this.boot.outlet.currency) || frappe.defaults.get_default("currency"));
	}
	fmt0(v) {
		return format_currency(v || 0, (this.boot && this.boot.outlet.currency) || frappe.defaults.get_default("currency"), 0);
	}
	num(v, d = 0) {
		return format_number(v || 0, null, d);
	}

	// ---------------------------------------------------------------- one clock, one date format
	// Nothing on screen is allowed to depend on the till's own clock. A till may sit in another
	// country, or just be wrong, and the staff must still read the restaurant's time: boot sends
	// the server's time and the restaurant's UTC offset, and every date and time goes through here.
	clock() {
		return (this.boot && this.boot.clock) || {};
	}
	// minutes east of UTC for the restaurant, falling back to the till's own zone if boot failed
	out_off() {
		const v = this.clock().outlet_offset;
		return v == null ? 180 : v; // Asia/Riyadh is UTC+3 all year; never the till's own zone
	}
	// minutes east of UTC for the site, which is the clock bills are recorded in
	srv_off() {
		const v = this.clock().server_offset;
		return v == null ? this.out_off() : v;
	}
	// how wrong this till's clock is, measured once at boot
	skew() {
		return this._skew || 0;
	}
	// the real instant now, whatever the till believes
	now() {
		return Date.now() + this.skew();
	}
	// an instant, as a moment reading the restaurant's clock
	at(ms) {
		return moment.utc(ms + this.out_off() * 60000);
	}
	// a naive server datetime string ("YYYY-MM-DD HH:mm:ss") as a true instant
	srv_ms(v) {
		return moment.utc(v).valueOf() - this.srv_off() * 60000;
	}
	// a Date or Datetime field from the server, on the restaurant's clock.
	// A Date is a calendar day, not an instant, so it is never shifted between zones.
	d(v, fmt) {
		if (v == null || v === "") return "-";
		const str = String(v).trim();
		if (str.length <= 10) {
			const day = moment(str, "YYYY-MM-DD", true);
			return day.isValid() ? this.fmt_moment(day, RP_DATE) : str;
		}
		const m = this.at(this.srv_ms(str));
		return m.isValid() ? this.fmt_moment(m, fmt || RP_DATE) : str;
	}
	// moment.format with the month spelled in the screen's language. Frappe keeps moment on "en", and
	// moment's "ar" locale would also switch to Arabic-Indic digits: only the month name changes.
	fmt_moment(m, fmt) {
		if (frappe.boot.lang === "ar") fmt = fmt.replace(/M{3,4}/g, `[${RP_AR_MONTHS[m.month()]}]`);
		return m.format(fmt);
	}
	d_dt(v) {
		return this.d(v, RP_DATETIME);
	}
	// the time of day of a server Datetime, on the restaurant's clock ("" for a bare Date)
	d_time(v) {
		if (v == null || v === "") return "-";
		const str = String(v).trim();
		if (str.length <= 10) return "";
		const m = this.at(this.srv_ms(str));
		return m.isValid() ? m.format(RP_TIME) : str;
	}
	// today, on the restaurant's calendar
	today() {
		return this.at(this.now()).format("YYYY-MM-DD");
	}
	// the date the server books on (nowdate in the site's zone), for filters on posting dates
	srv_today() {
		return moment.utc(this.now() + this.srv_off() * 60000).format("YYYY-MM-DD");
	}
	clock_text(long) {
		return this.at(this.now()).format(long ? "dddd D MMMM · HH:mm" : "ddd D MMM · HH:mm");
	}
	// The next adhan for the header, from the prayer windows (epoch ms) and the corrected clock, so it
	// moves on by itself instead of freezing at what boot said ("Dhuhr · in 0 min" all afternoon).
	head_prayer() {
		const wins = ((this.boot && this.boot.prayer) || {}).windows || [];
		const now = this.now();
		const w = wins.find((x) => x.at > now);
		if (w) return { label: w.label, at: w.adhan, mins: Math.max(0, Math.ceil((w.at - now) / 60000)) };
		const t = (this.boot && this.boot.today) || {};
		return t.prayer ? { label: __(t.prayer), at: t.prayer_at, mins: null } : null;
	}
	render_head_prayer() {
		const $p = this.$root && this.$root.find(".rp-prayer");
		if (!$p || !$p.length || !this.boot) return;
		const n = this.head_prayer();
		// "" rather than show(): the max-width 1100px rule in rpos.css must still be able to hide it
		$p.css("display", n ? "" : "none").html(n ? `${icon("moon")}<span><b>${esc(n.label)} ${esc(n.at)}</b>${n.mins == null ? "" : `<small>${__("in {0} min", [n.mins])}</small>`}</span>` : "");
	}
	toast(msg) {
		this.$root.find(".rp-toast").remove();
		const $t = $(`<div class="rp-toast">${esc(msg)}</div>`).appendTo(this.$root);
		setTimeout(() => $t.fadeOut(300, () => $t.remove()), 2600);
	}
	tok() {
		return this.session && this.session.token;
	}
	role() {
		return (this.session && this.session.role_type) || "";
	}
	user_type() {
		return (this.session && this.session.user_type) || "";
	}
	is_manager() {
		return ["Manager", "Admin"].includes(this.role());
	}
	is_admin() {
		return this.role() === "Admin";
	}
	can(what) {
		const rules = {
			order: ["Waiter", "Cashier", "Manager", "Admin"],
			pay: ["Cashier", "Manager", "Admin"],
			kitchen: ["Kitchen", "Manager", "Admin"],
			manage: ["Manager", "Admin"],
			staff: ["Manager", "Admin"],
			admin: ["Admin"],
			any: ["Waiter", "Cashier", "Kitchen", "Manager", "Admin"],
		};
		return (rules[what] || []).includes(this.role());
	}
	home() {
		if (this.can("manage")) return this.go_home ? this.go_home() : this.go_dashboard();
		return this.can("order") ? this.go_tables() : this.go_kitchen();
	}
	on_show() {
		if (this.screen === "floor") this.load_tables();
		if (this.screen === "kitchen") this.load_kitchen();
	}
	stop_timers() {
		clearInterval(this._kint);
		clearInterval(this._ktick);
		clearInterval(this._tint);
	}

	bind_events() {
		this.$root.on("click", "[data-a]", (e) => {
			const el = e.currentTarget;
			const fn = this["a_" + el.dataset.a];
			if (fn) fn.call(this, el.dataset, el, e);
		});
		$(document).off("keydown.rpqs").on("keydown.rpqs", (e) => {
			if ((e.ctrlKey || e.metaKey) && (e.key === "k" || e.key === "K") && this.boot && !this.boot.needs_setup) {
				e.preventDefault();
				this.a_quick_search();
			}
		});
		this.$root.on("keydown", ".rp-cfind-in", (e) => e.key === "Enter" && this.find_number(e.target.value));
		this.$root.on("input", ".rp-search-in", (e) => {
			this.search = e.target.value;
			this.render_items();
		});
	}

	bind_realtime() {
		frappe.realtime.on("rpos_update", (d) => {
			if (!this.boot || !this.boot.outlet || d.outlet !== this.boot.outlet.name) return;
			const mine = this.session && d.by === this.session.staff;
			if (d.event === "menu") return this.load_boot(true);
			if (d.event === "demo" && d.status === "failed") {
				frappe.msgprint({ title: __("Demo data could not be loaded"), message: esc(d.error || __("See Error Log")), indicator: "red" });
				return;
			}
			if (d.event === "demo") {
				this.toast({ loaded: __("Demo data is ready ({0} bills)", [d.bills || 0]), failed: __("Loading demo data failed: {0}", [d.error || __("see Error Log")]), cleared: __("Demo data removed") }[d.status] || "");
				return this.load_boot(true).then(() => this.screen === "dashboard" && this.go_dashboard());
			}
			clearTimeout(this._bt);
			this._bt = setTimeout(() => this.load_badges && this.load_badges(), 1500);
			// handlers added by other files: window.RP_RT.push(function (d, mine) {...}); return true to stop here
			if ((window.RP_RT || []).some((fn) => fn.call(this, d, mine) === true)) return;
			if (d.event === "purchasing") return this.on_purchasing_event && this.on_purchasing_event(d, mine);
			if (this.screen === "floor" && this.load_panel) {
				clearTimeout(this._pt);
				this._pt = setTimeout(() => this.load_panel(), 400);
			}
			if (d.event === "waitlist") return;
			if (this.on_daily_event && this.on_daily_event(d)) return;
			if (this.on_eatapp_event && this.on_eatapp_event(d)) return;
			if (d.event === "qr_order" && this.on_qr_order) this.on_qr_order(d); // guest ordered from the table QR (rpos_guest.js)
			if (d.event === "online_order") {
				// a new order from HungerStation / Jahez / Keeta... (via Deliverect or Grubtech)
				if (d.cancelled) this.toast(__("An online order was cancelled by the platform"));
				else if (d.kots && d.kots.length) {
					frappe.utils.play_sound && frappe.utils.play_sound("incoming-call");
					this.toast(__("New {0} order #{1} sent to the kitchen", [d.channel || __("online"), d.display || ""]));
				} else if (d.order && (this.can("order") || this.can("kitchen"))) this.online_order_prompt(d); // "accept automatically" is off
				return;
			}
			if (this.screen === "floor" && !this.editing) {
				clearTimeout(this._tt);
				this._tt = setTimeout(() => this.load_tables(), 300);
			}
			if (this.screen === "order" && this.order && this.order.name && d.order === this.order.name && !mine) {
				if (this.dirty) this.toast(__("This order was updated on another device"));
				else this.load_order(this.order.name, false);
			}
			if (this.screen === "kitchen" && (d.event === "kot" || d.event === "tables")) {
				clearTimeout(this._kt);
				this._kt = setTimeout(() => this.load_kitchen(true), 300);
			}
			if (d.event === "kot" && d.status === "Ready" && this.can("order")) {
				frappe.utils.play_sound && frappe.utils.play_sound("alert");
				this.toast(__("Food ready for {0}", [d.table || ""]));
			}
		});
	}

	// ------------------------------------------------------------ boot
	async load_boot(silent) {
		try {
			this.boot = await this.call("get_boot", {}, !silent);
		} catch (e) {
			// no connection: open the offline till on the menu this till saved last time (rpos_offline.js)
			if (this.offline_start && this.offline_start(e)) return;
			throw e;
		}
		if (this.offline_saved) this.offline_saved();
		if (this.boot.needs_setup) return this.render_setup();
		// how far this till's clock is from the server's, so every time on screen can correct for it
		const st = (this.boot.clock || {}).server_time;
		this._skew = st ? moment.utc(st).valueOf() - this.srv_off() * 60000 - Date.now() : 0;
		this._boot_day = this.today();
		this.$root.find(".rp-hijri").text((this.boot.today || {}).hijri || ""); // a silent reload keeps the header
		this.start_clock();
		this.session = Object.assign({ token: "user" }, this.boot.me);
		if (silent && this.screen === "order") {
			// in place: a menu change must not wipe an open payment or options dialog
			this.render_items();
			this.render_cart();
			return this.render_side();
		}
		if (silent && this.screen) return this.render_side();
		this.home();
		// back from Moyasar 3-D Secure (/app/rpos?moyasar_payment=...): verify the card payment
		if (this.moyasar_resume) this.moyasar_resume();
	}

	render_setup() {
		this.screen = "setup";
		const b = this.boot;
		this.$root.css("grid-template-columns", "1fr");
		if (!b.is_manager) {
			this.$root.html(`<div class="rp-center"><h2>${__("Restaurant POS is not set up yet")}</h2>
				<p class="rp-muted">${__("Ask your Admin to open this screen once to finish setup.")}</p>
				<button class="rp-btn" data-a="logout">${icon("logout")} ${__("Log out")}</button></div>`);
			return;
		}
		this.$root.html(`<div class="rp-scroll" style="height:100%"><div class="rp-card" style="max-width:540px;margin:48px auto">
			<div class="rp-card-h"><h3>${__("Set up your restaurant")}</h3></div><div class="rp-card-b rp-modal" style="box-shadow:none;max-width:none;border-radius:0">
			<div class="rp-field"><label>${__("Company")}</label><select id="rs-company">${b.companies.map((c) => `<option>${esc(c)}</option>`).join("")}</select></div>
			<div class="rp-field"><label>${__("Restaurant / outlet name")}</label><input id="rs-name" value="${esc(__("Main Restaurant"))}"></div>
			<div class="rp-field"><label>${__("Number of tables")}</label><input id="rs-tables" type="number" value="10" min="0"></div>
			<label class="rp-check"><input type="checkbox" id="rs-import" checked> ${__("Import my existing sellable Items as the menu")}</label>
			<div class="rp-field"><label>${__("Only from Item Group (optional)")}</label><select id="rs-group"><option value="">${__("All item groups")}</option>${b.item_groups.map((g) => `<option>${esc(g)}</option>`).join("")}</select></div>
			<button class="rp-btn primary big block" data-a="do_setup">${__("Finish setup")}</button>
		</div></div></div>`);
	}
	async a_do_setup() {
		await this.call("quick_setup", {
			company: $("#rs-company").val(),
			outlet_name: $("#rs-name").val() || __("Main Restaurant"),
			tables: $("#rs-tables").val(),
			import_items: $("#rs-import").is(":checked") ? 1 : 0,
			item_group: $("#rs-group").val(),
		});
		this.toast(__("Setup complete"));
		this.$root.css("grid-template-columns", "");
		this.load_boot();
	}

	// ------------------------------------------------------------ shell
	shell(screen, title, sub, acts = "") {
		this.stop_timers();
		this.screen = screen;
		this.screen_seq = (this.screen_seq || 0) + 1; // the menu works out which Masters lists exist once per screen
		this.editing = false;
		const t = this.boot.today || {};
		// till screens use the full width: shortcuts on top, the menu in a drawer
		const counter = !this.is_phone() && RP_COUNTER.includes(screen);
		this.$root.toggleClass("rp-collapsed", !!this.collapsed && !counter).toggleClass("rp-counter", counter).removeClass("rp-navopen");
		const page_icon = { dashboard: "grid", floor: "layout", order: "bag", kitchen: "monitor", bills: "receipt", menu: "book", requests: "clipboard",
			purchasing: "truck", reports: "chart", masters: "layers", users: "users", settings: "sliders", reservations: "clock",
			hub: "more", live: "flame", deliveries: "truck", itemswitch: "slash", orders: "list", cashbook: "package", dues: "user", dayend: "lock",
			stockcount: "layers", reorder: "refresh", home: "home", invhome: "package", reportlist: "chart", fullcounts: "clipboard", tasks: "check" }[screen] || "grid";
		this.$root.html(`<nav class="rp-side"></nav><div class="rp-side-bg" data-a="close_nav"></div><div class="rp-main">
			${counter ? this.counter_head(title, acts) : this.office_head(page_icon, title, sub, acts)}
			<div class="rp-prayerbar"></div><section class="rp-content"></section></div>`);
		this.render_side();
		this.render_head_status();
		this.render_head_prayer();
		this.render_prayer_bar && this.render_prayer_bar();
		if (!this._prayer_timer && this.render_prayer_bar) this._prayer_timer = setInterval(() => this.render_prayer_bar(), 30000);
		return this.$root.find(".rp-content");
	}
	counter_head(title, acts) {
		const b = this.badges || {};
		const o = this.boot.outlet;
		const short = [
			["floor", "layout", __("Tables"), "order"], ["live", "flame", __("Live view"), "order"], ["itemswitch", "slash", __("Item on/off"), "kitchen"],
			["orders", "list", __("Orders"), "pay"], ["kitchen", "monitor", __("Kitchen"), "kitchen", b.kitchen], ["deliveries", "truck", __("Delivery"), "order"],
			["cashbook", "package", __("Cash book"), "pay"], ["hub", "grid", __("All tools"), "order"],
		].filter((x) => this.can(x[3]));
		return `<header class="rp-chead"><button class="rp-btn ghost icon" data-a="collapse" title="${__("Menu")}">${icon("list")}</button>
			<span class="rp-logo" aria-hidden="true">${icon("restaurant")}</span><div class="who"><b>${esc(title)}</b><small>${esc(o.outlet_name)}</small></div>
			${this.can("order") ? `<button class="rp-btn primary" data-a="new_takeaway" data-t="Takeaway">${icon("plus")} ${__("New order")}</button>` : ""}
			${this.can("pay") ? `<label class="rp-cfind">${icon("search")}<input class="rp-cfind-in" placeholder="${__("Bill, order or KOT no.")}"></label>` : ""}
			<button class="rp-btn ghost icon rp-cmd" data-a="quick_search" title="${__("Search tables, orders, dishes...")} (Ctrl K)">${icon("search")}</button>
			<span class="grow"></span><div class="rp-hstat"></div><div class="acts">${acts}</div>
			<div class="rp-cshort">${short.map(([s, ic, l, , n]) => `<button class="${this.screen === s ? "on" : ""}" data-a="nav" data-s="${s}" title="${l}">${icon(ic)}<span>${l}</span>${n ? `<span class="n">${n}</span>` : ""}</button>`).join("")}
				${this.can("order") ? `<button data-a="active_orders" title="${__("Open orders")}">${icon("pause")}<span>${__("Open / hold")}</span></button>` : ""}</div>
			<span class="rp-today"><b class="rp-clock">${esc(this.at(this.now()).format("HH:mm"))}</b><small>${esc(this.at(this.now()).format("ddd D MMM"))}</small></span><span class="rp-today rp-prayer"></span></header>`;
	}
	// the number box in the top bar: opens the order register on what was typed
	async find_number(txt) {
		txt = (txt || "").trim();
		if (!txt) return;
		this.reg = { from_date: frappe.datetime.add_days(this.srv_today(), -90), to_date: this.srv_today(), order_type: "", status: "", txt };
		await this.a_nav({ s: "orders" });
	}
	outlet_sub() {
		const o = this.boot.outlet;
		return `${esc(o.outlet_name)}${o.outlet_name_ar ? ` · <span class="ar">${esc(o.outlet_name_ar)}</span>` : ""}`;
	}
	me_chip() {
		const n = this.session.staff_name || "";
		const ini = n.split(" ").map((x) => x[0] || "").join("").slice(0, 2).toUpperCase();
		const type = this.user_type() === "Staff" ? `${__("Staff")} · ${__(this.role())}` : __(this.user_type());
		return `<div class="rp-me"><span class="av">${esc(ini)}</span><span><b>${esc(n)}</b><small>${esc(type)}</small></span></div>`;
	}
	// the office top bar: menu, page title, search pages, then billing, alerts and settings like a counter POS back office
	office_head(page_icon, title, sub, acts) {
		const t = this.boot.today || {};
		return `<header class="rp-head rp-ohead">
			<div class="rp-head-l"><button class="rp-btn ghost icon rp-burger" data-a="collapse" title="${__("Menu")}">${icon("list")}</button>
				<span class="rp-pageic">${icon(page_icon)}</span>
				<div class="titles"><h1>${esc(title)}</h1><div class="sub">${sub || ""}</div></div></div>
			<button class="rp-qsearch" data-a="quick_search">${icon("search")}<span>${__("Search pages, tables, orders...")}</span><kbd>Ctrl K</kbd></button>
			<div class="rp-head-r">
				<div class="acts">${acts}</div>
				<div class="rp-hstat"></div>
				${this.can("order") ? `<button class="rp-btn primary rp-billbtn" data-a="nav" data-s="pos" title="${__("Billing screen")}">${icon("receipt")}<span>${__("Billing")}</span></button>` : ""}
				<button class="rp-btn ghost icon rp-bell" data-a="alerts" title="${__("Notifications")}">${icon("bell")}<span class="n"></span></button>
				${this.can("admin") ? `<button class="rp-btn ghost icon" data-a="nav" data-s="settings" title="${__("Settings")}">${icon("sliders")}</button>` : ""}
				<span class="rp-today"><b class="rp-clock">${esc(this.clock_text(true))}</b><small class="rp-hijri">${esc(t.hijri || "")}</small></span>
				<span class="rp-today rp-prayer"></span>
			</div>
		</header>`;
	}
	// which sidebar entry is the open screen: the one with the same section (Masters list or report) if any
	nav_current() {
		const order_tab = this.order && this.order.order_type && this.order.order_type !== "Dine-in" ? "live" : "floor";
		let sc = { order: order_tab, users: "masters" }[this.screen] || this.screen;
		// the CRM lists open inside Masters but have their own menu entries
		if (sc === "masters" && ["customers", "coupons", "campaigns", "feedback"].includes(this._mkey)) sc = this._mkey;
		const key = { masters: this._mkey, reports: this._rp && this._rp.key, purchasing: this._pur_tab, tasks: this._o9_tab,
			settings: this._set_key, reportlist: this._rl && this._rl.cat }[sc] || null;
		const leaves = RP_LEAVES().filter((x) => x.s === sc && !x.alias && this.nav_ok(x));
		let hit = leaves.find((x) => key && x.k === key) || leaves.find((x) => !x.k);
		if (!hit && sc === "reports") {
			// a report with no entry of its own is marked under the catalogue page it was opened from, else its category
			const g = this.report_home ? this.report_home() : "";
			hit = RP_LEAVES().find((x) => x.s === "reportlist" && (x.k || "") === g && this.nav_ok(x)) || RP_LEAVES().find((x) => x.s === "reportlist" && !x.k);
		}
		hit = hit || leaves[0];
		return hit ? RP_LEAF_ID(hit) : null;
	}
	// a menu entry this user may open: its permission, and a Masters list only if that list is there for them
	// (some lists come from other files, for some roles or for several branches only)
	nav_ok(x) {
		if (!this.can(x.p)) return false;
		if (x.s !== "masters" || !x.k || !this.masters_nav) return true;
		if (!this._mkeys || this._mkeys_at !== this.screen_seq) {
			try {
				this._mkeys = new Set(this.masters_nav().flatMap(([, items]) => items).map((i) => i[0]));
			} catch (e) {
				this._mkeys = null;
			}
			this._mkeys_at = this.screen_seq;
		}
		return !this._mkeys || this._mkeys.has(x.k);
	}
	nav_pref(key, fallback) {
		try {
			const v = JSON.parse(localStorage.getItem(key) || "null");
			return Array.isArray(v) ? v : fallback;
		} catch (e) {
			return fallback;
		}
	}
	nav_save(key, v) {
		try {
			localStorage.setItem(key, JSON.stringify(v));
		} catch (e) {
			/* private mode */
		}
	}
	render_side() {
		const $s = this.$root.find(".rp-side");
		if (!$s.length) return;
		const cur = this.nav_current();
		const b = this.badges || {};
		const badge = (k) => {
			const v = k === "requests" ? b.requests ?? this.boot.pending_requests : b[k];
			return v ? `<span class="rp-dotn ${k === "kitchen" && b.late ? "bad" : ""}">${v}</span>` : "";
		};
		const open = new Set(this.nav_pref("rpos_navopen", ["ops"]));
		const closed = new Set(this.nav_pref("rpos_navclosed", []));
		const leaf = (x, sub) => `<button class="rp-nav ${sub ? "sub" : ""} ${cur === RP_LEAF_ID(x) && !x.alias ? "on" : ""}" data-a="nav" data-s="${x.s}" ${x.k ? `data-k="${x.k}"` : ""} title="${esc(x.l)}">
			${icon(x.ic)}<span class="t">${x.l}</span>${x.tag ? `<span class="rp-ntag">${x.tag}</span>` : ""}${x.b ? badge(x.b) : ""}</button>`;
		const quick = this.nav_pref("rpos_qlinks", []).map((id) => RP_LEAVES().find((x) => RP_LEAF_ID(x) === id)).filter((x) => x && this.nav_ok(x));
		const o = this.boot.outlet;
		const scroll = $s.find(".rp-navtree").scrollTop() || 0; // the badges redraw this every 20 s: keep the menu where it was
		$s.html(`<div class="rp-brand"><div class="rp-logo" aria-hidden="true" title="${esc(o.outlet_name || "")}">${icon("restaurant")}</div>
				<div class="bt"><b>${esc((o.outlet_name || "").split(" - ")[0])}</b><small>${esc((o.outlet_name || "").split(" - ")[1] || o.outlet_name_ar || "")}</small></div></div>
			<div class="rp-navtree">
			${rp_nav_tree().map((x) => {
				if (!x.items) return this.nav_ok(x) ? leaf(x) : "";
				const vis = x.items.filter((i) => this.nav_ok(i));
				if (!vis.length) return "";
				const here = vis.some((i) => cur === RP_LEAF_ID(i) && !i.alias);
				const is_open = (here && !closed.has(x.g)) || open.has(x.g);
				const n = vis.map((i) => (i.b ? Number(i.b === "requests" ? b.requests ?? this.boot.pending_requests : b[i.b]) || 0 : 0)).reduce((p, q) => p + q, 0);
				return `<div class="rp-navg ${is_open ? "open" : ""} ${here ? "here" : ""}" data-g="${x.g}">
					<button class="rp-nav rp-navgh" data-a="navgrp" data-g="${x.g}" aria-expanded="${is_open}" title="${esc(x.l)}">${icon(x.ic)}<span class="t">${x.l}</span>
						${x.tag ? `<span class="rp-ntag">${x.tag}</span>` : ""}${n && !is_open ? `<span class="rp-dotn">${n}</span>` : ""}${icon("chevron", "chev")}</button>
					<div class="rp-navsub">${vis.map((i) => leaf(i, true)).join("")}</div></div>`;
			}).join("")}
			<div class="rp-nav-g rp-qlh"><span>${__("Quick links")}</span><button class="rp-qladd" data-a="quick_links" title="${__("Add quick links")}">${icon("plus")} ${__("Add")}</button></div>
			${quick.map((x) => leaf(x, true)).join("")}
			</div>
			<div class="rp-side-me">${this.me_chip()}${this.lang_btn()}<button class="rp-btn ghost icon" data-a="logout" title="${__("Log out")}">${icon("logout")}</button></div>`);
		$s.find(".rp-navtree").scrollTop(scroll);
		const nalert = this.alert_lines().reduce((t, x) => t + (Number(x[0]) || 0), 0);
		this.$root.find(".rp-bell .n").text(nalert || "").toggle(!!nalert);
		if (!this._badge_timer) {
			this._badge_timer = setInterval(() => this.load_badges(), 20000); // also catches online orders waiting to be accepted
			this.load_badges();
		}
	}
	a_navgrp(d) {
		const open = new Set(this.nav_pref("rpos_navopen", ["ops"]));
		const closed = new Set(this.nav_pref("rpos_navclosed", []));
		// with the sidebar folded to icons, a group opens the sidebar first
		if (this.collapsed && !this.is_phone() && !this.$root.hasClass("rp-counter")) {
			this.a_collapse();
			open.add(d.g);
			closed.delete(d.g);
		} else if (this.$root.find(`.rp-navg[data-g="${d.g}"]`).hasClass("open")) {
			open.delete(d.g);
			closed.add(d.g);
		} else {
			open.add(d.g);
			closed.delete(d.g);
		}
		this.nav_save("rpos_navopen", [...open]);
		this.nav_save("rpos_navclosed", [...closed]);
		this.$root.find(`.rp-navg[data-g="${d.g}"]`).toggleClass("open", open.has(d.g)).find(".rp-navgh").attr("aria-expanded", open.has(d.g));
	}
	// pin any sidebar entry under "Quick links"
	a_quick_links() {
		const have = new Set(this.nav_pref("rpos_qlinks", []));
		const rows = rp_nav_tree().map((x) => {
			const vis = (x.items || [x]).filter((i) => this.nav_ok(i) && !i.alias);
			return vis.length ? `${x.items ? `<div class="qs-g">${x.l}</div>` : ""}${vis.map((i) => `<label class="rp-check"><input type="checkbox" value="${RP_LEAF_ID(i)}" ${have.has(RP_LEAF_ID(i)) ? "checked" : ""}> ${icon(i.ic)} ${i.l}</label>`).join("")}` : "";
		}).join("");
		const m = this.modal({
			title: __("Quick links"),
			body: `<p class="rp-muted">${__("Pick the pages you open most. They stay at the bottom of the menu.")}</p><div class="rp-qlpick">${rows}</div>`,
			footer: `<button class="rp-btn" data-m="cancel">${__("Cancel")}</button><button class="rp-btn primary" data-m="ok">${__("Save")}</button>`,
		});
		m.$.on("click", "[data-m=cancel]", () => m.close(true));
		m.$.on("click", "[data-m=ok]", () => {
			this.nav_save("rpos_qlinks", m.$.find("input:checked").map((i, el) => el.value).get().slice(0, 12));
			m.close(true);
			this.render_side();
		});
	}
	// the bell: everything waiting for someone, each line opens its screen
	// what the bell counts and lists, for this user's role: [count, icon, text, where it leads]
	alert_lines() {
		const b = this.badges || {};
		const req = Number(b.requests ?? this.boot.pending_requests) || 0;
		return [
			this.can("order") || this.can("kitchen") ? [(b.online_waiting || []).length, "truck", __("Online orders to accept"), "online"] : null,
			this.can("kitchen") ? [b.late, "monitor", __("Late kitchen tickets"), "kitchen"] : null,
			this.can("manage") ? [req, "clipboard", __("Requests to approve"), "requests"] : null,
			this.can("order") ? [b.waitlist, "users", __("Guests waiting for a table"), "floor"] : null,
			this.boot.shift || !this.can("pay") ? null : [1, "lock", __("No shift is open"), "shift"],
		].filter((x) => x && Number(x[0]));
	}
	a_alerts() {
		const body = this.alert_lines().map(([n, ic, text, k]) => `<button class="rp-list-row" data-al="${k}">${icon(ic)}<span class="grow"><b>${text}</b></span><span class="rp-badge bad">${n}</span></button>`).join("");
		const m = this.modal({ title: __("Notifications"), body: body || `<div class="rp-empty">${__("Nothing is waiting")}</div>` });
		m.$.on("click", "[data-al]", (e) => {
			const k = e.currentTarget.dataset.al;
			m.close(true);
			if (k === "online") this.online_panel();
			else if (k === "shift") this.a_shift();
			else this.a_nav({ s: k });
		});
	}
	// live status pills in the top bar: shift, late kitchen tickets, waiting guests (each opens its screen)
	render_head_status() {
		const $h = this.$root.find(".rp-hstat");
		if (!$h.length) return;
		const b = this.badges || {};
		const pills = [];
		if (this.can("pay")) pills.push(`<button class="rp-hpill ${this.boot.shift ? "ok" : "warn"}" data-a="shift" title="${__("Shift")}">${icon("lock")}<span>${this.boot.shift ? __("Shift open") : __("No shift")}</span></button>`);
		if (this.can("kitchen") && b.kitchen) pills.push(`<button class="rp-hpill ${b.late ? "bad" : ""}" data-a="nav" data-s="kitchen" title="${__("Kitchen tickets")}">${icon("monitor")}<span>${b.late ? __("{0} late", [b.late]) : __("{0} in kitchen", [b.kitchen])}</span></button>`);
		const waiting = ((this.can("order") || this.can("kitchen")) && b.online_waiting) || [];
		if (waiting.length) pills.push(`<button class="rp-hpill bad" data-a="online_next" title="${__("Online orders to accept")}">${icon("truck")}<span>${__("{0} to accept", [waiting.length])}</span></button>`);
		if (this.can("order") && b.waitlist) pills.push(`<button class="rp-hpill info" data-a="nav" data-s="floor" title="${__("Waiting list")}">${icon("users")}<span>${__("{0} waiting", [b.waitlist])}</span></button>`);
		$h.html(pills.join(""));
		const $k = this.$root.find('.rp-cshort [data-s="kitchen"]');
		$k.find(".n").remove();
		if (b.kitchen) $k.append(`<span class="n">${b.kitchen}</span>`);
	}
	async load_badges() {
		try {
			this.badges = await this.call("dashboard.get_badges", {}, false);
			this.render_head_status();
			this.render_side();
			this.render_kds_waiting();
			if (this._online_modal) this.online_panel_load();
			// an online order nobody has seen yet (POS was closed, or the live message was missed): ask now
			this._prompted = this._prompted || new Set();
			const fresh = (this.badges.online_waiting || []).find((w) => !this._prompted.has(w.order));
			if (fresh) this.online_order_prompt(fresh);
		} catch (e) {
			/* offline or no access: keep the old numbers */
		}
	}
	a_collapse() {
		// on a phone the burger opens the slide-out menu instead of shrinking the sidebar
		if (this.is_phone() || this.$root.hasClass("rp-counter")) return this.$root.toggleClass("rp-navopen");
		this.collapsed = !this.collapsed;
		this.$root.toggleClass("rp-collapsed", this.collapsed);
		try {
			localStorage.setItem("rpos_collapsed", this.collapsed ? "1" : "");
		} catch (e) {
			/* private mode */
		}
	}
	async a_nav(d) {
		this.$root.removeClass("rp-navopen");
		if (d.s && d.s.includes(":")) d = { s: d.s.split(":")[0], k: d.s.split(":")[1] }; // quick search sends "screen:key"
		if (d.s !== "hub") this.nav_recent(d);
		if (this.screen === "order" && this.dirty && (this.cart.length || this.order.name)) await this.save(false);
		const go = {
			floor: () => this.go_tables(),
			reservations: () => this.go_reservations(),
			kitchen: () => this.go_kitchen(),
			bills: () => this.go_bills(),
			menu: () => this.go_menu(),
			requests: () => this.go_requests(),
			reports: () => {
				if (d.k) {
					this._rp = this._rp || { key: null, period: "7", from: null, to: null };
					this._rp.key = d.k;
					// the catalogue page it was opened from (Favourites, a category, all): Back and the sidebar mark go there
					this._rp_from = d.from !== undefined ? d.from : null;
					this._rp_from_key = d.k;
					this.rp_pref && this.rp_pref("rpos_rrecent", [d.k, ...this.rp_pref("rpos_rrecent", []).filter((k) => k !== d.k)].slice(0, 8), true);
				}
				return this.go_reports();
			},
			reportlist: () => this.go_reportlist(d.k || ""),
			home: () => (this.go_home ? this.go_home() : this.go_dashboard()),
			invhome: () => (this.go_invhome ? this.go_invhome() : this.go_stockcount()),
			online: () => this.online_panel(),
			users: () => this.go_users(),
			settings: () => {
				if (d.k) this._set_key = d.k;
				return this.go_settings();
			},
			tasks: () => this.go_tasks(d.k),
			masters: () => this.go_masters(d.k),
			customers: () => this.go_masters("customers"),
			coupons: () => this.go_masters("coupons"),
			campaigns: () => this.go_masters("campaigns"),
			feedback: () => this.go_masters("feedback"),
			dashboard: () => this.go_dashboard(),
			live: () => this.go_live(),
			deliveries: () => this.go_deliveries(),
			itemswitch: () => this.go_itemswitch(),
			orders: () => this.go_orders(),
			cashbook: () => this.go_cashbook(),
			dues: () => this.go_dues(),
			dayend: () => this.go_dayend(),
			stockcount: () => this.go_stockcount(),
			reorder: () => this.go_reorder(),
			pos: () => this.a_new_takeaway({ t: "Takeaway" }),
			purchasing: () => this.go_purchasing(d.k || "orders"),
			flooredit: async () => {
				await this.go_tables();
				this.a_edit_layout && this.a_edit_layout();
			},
		}[d.s] || (typeof this[`go_${d.s}`] === "function" ? () => this[`go_${d.s}`]() : null);
		if (go) go();
	}
	// the last pages opened, for "Recently used" on the tools page
	nav_recent(d) {
		const id = d.k ? `${d.s}:${d.k}` : d.s;
		if (!RP_LEAVES().some((x) => RP_LEAF_ID(x) === id)) return;
		this.nav_save("rpos_navrecent", [id, ...this.nav_pref("rpos_navrecent", []).filter((x) => x !== id)].slice(0, 8));
	}
	// English <-> Arabic. The button names the other language in that language, so anyone can find it.
	lang_btn() {
		const ar = frappe.boot.lang === "ar";
		return `<button class="rp-btn ghost icon rp-langbtn" data-a="lang" title="${ar ? "English" : "العربية"}" lang="${ar ? "en" : "ar"}">${ar ? "EN" : "ع"}</button>`;
	}
	async a_lang() {
		if (this.screen === "order" && this.dirty && (this.cart.length || this.order.name)) await this.save(false);
		await this.call("set_language", { lang: frappe.boot.lang === "ar" ? "en" : "ar" });
		window.location.reload();
	}
	a_logout() {
		frappe.confirm(__("Log out of the POS?"), () => {
			if (this.offline_forget) this.offline_forget(); // the saved menu and page copy; unsent tickets stay
			frappe.call({ method: "logout", callback: () => (window.location.href = "/login") });
		});
	}
	a_home() {
		this.home();
	}

	// ------------------------------------------------------------ dialogs
	modal({ title, body, footer = "", wide = false, xwide = false, on_close }) {
		const $bg = $(`<div class="rp-modal-bg"><div class="rp-modal ${wide ? "wide" : ""} ${xwide ? "xwide" : ""}">
			<div class="rp-modal-h"><h3>${esc(title)}</h3><button class="rp-x" data-x>${icon("x")}</button></div>
			<div class="rp-modal-b">${body}</div>${footer ? `<div class="rp-modal-f">${footer}</div>` : ""}</div></div>`).appendTo(this.$root);
		const api = {
			$: $bg,
			close: (silent) => {
				$(document).off("keydown.rppin");
				$bg.remove();
				if (!silent && on_close) on_close();
			},
		};
		$bg.on("click", "[data-x]", () => api.close());
		$bg.on("mousedown", (e) => {
			if (e.target === $bg[0]) api.close();
		});
		return api;
	}
	ask_reason(title, extra_reasons = []) {
		return new Promise((resolve) => {
			const presets = extra_reasons.length ? extra_reasons : [__("Customer changed mind"), __("Wrong item entered"), __("Item not available"), __("Quality issue")];
			const m = this.modal({
				title,
				body: `<div class="rp-opts">${presets.map((r) => `<button class="rp-opt" data-r="${esc(r)}">${esc(r)}</button>`).join("")}</div>
					<input class="rp-reason" placeholder="${__("Or type a reason")}">`,
				footer: `<button class="rp-btn primary" data-ok>${__("Continue")}</button>`,
				on_close: () => resolve(null),
			});
			m.$.on("click", ".rp-opt", (e) => m.$.find(".rp-reason").val(e.currentTarget.dataset.r));
			m.$.on("click", "[data-ok]", () => {
				const v = (m.$.find(".rp-reason").val() || "").trim();
				if (!v) return this.toast(__("Please enter a reason"));
				m.close(true);
				resolve(v);
			});
		});
	}
	// Admins and managers approve themselves; others enter a manager or admin password
	async manager_pin(why) {
		if (this.is_manager()) return "";
		const pwd = await new Promise((resolve) => {
			const m = this.modal({
				title: __("Approval needed: {0}", [why]),
				body: `<p class="rp-muted">${__("A manager or admin enters their login password to approve.")}</p>
					<input class="rp-mp" type="password" autocomplete="off" placeholder="${__("Manager password")}">`,
				footer: `<button class="rp-btn primary" data-ok>${__("Approve")}</button>`,
				on_close: () => resolve(null),
			});
			m.$.find(".rp-mp").trigger("focus");
			const ok = () => {
				const v = m.$.find(".rp-mp").val();
				if (!v) return;
				m.close(true);
				resolve(v);
			};
			m.$.on("click", "[data-ok]", ok);
			m.$.on("keydown", ".rp-mp", (e) => {
				if (e.key === "Enter") ok();
			});
		});
		if (pwd == null) throw new Error("cancelled");
		return pwd;
	}
	number_prompt(title, value) {
		return new Promise((resolve) => {
			const m = this.modal({
				title,
				body: `<input type="number" class="rp-numin" value="${esc(value || "")}" inputmode="decimal" style="font-size:22px">`,
				footer: `<button class="rp-btn primary" data-ok>${__("OK")}</button>`,
				on_close: () => resolve(null),
			});
			m.$.find(".rp-numin").trigger("focus");
			const ok = () => {
				const v = Number(m.$.find(".rp-numin").val());
				m.close(true);
				resolve(isNaN(v) ? null : v);
			};
			m.$.on("click", "[data-ok]", ok);
			m.$.on("keydown", ".rp-numin", (e) => {
				if (e.key === "Enter") ok();
			});
		});
	}
	confirm(msg) {
		return new Promise((res) => frappe.confirm(msg, () => res(true), () => res(false)));
	}

	// ------------------------------------------------------------ kitchen (Kitchen, Manager, Admin)
	go_kitchen() {
		if (!this.can("kitchen")) return this.go_tables();
		this.order = null;
		this.cart = [];
		this.dirty = false;
		try {
			this.station = localStorage.getItem("rpos_kds_station") || "";
		} catch (e) {
			this.station = "";
		}
		const $c = this.shell("kitchen", __("Kitchen display"), this.outlet_sub(),
			`<button class="rp-btn" data-a="availability">${icon("slash")} ${__("Sold out items")}</button>`);
		$c.html(`<div class="rp-floorbar rp-kdsbar"><div class="rp-seg rp-st"></div>
			<button class="rp-btn gold sm rp-kwait" data-a="online_next" style="display:none">${icon("truck")} <span></span></button>
			<div class="rp-legend"><span><i style="background:var(--rp-reserved)"></i>${__("New")}</span>
			<span><i style="background:var(--rp-billed)"></i>${__("Cooking")}</span><span><i style="background:var(--rp-free)"></i>${__("Ready")}</span>
			<span><i style="background:var(--rp-busy)"></i>${__("Late")}</span></div></div>
			<div class="rp-scroll" style="flex:1"><div class="rp-kds"></div></div>`);
		$c.on("click", "[data-st]", (e) => {
			this.station = e.currentTarget.dataset.st;
			try {
				localStorage.setItem("rpos_kds_station", this.station);
			} catch (err) {
				/* private mode */
			}
			this.load_kitchen();
		});
		$c.on("click", "[data-fire]", async (e) => {
			await this.call("prayer.fire_now", { kot: e.currentTarget.dataset.fire });
			this.load_kitchen();
		});
		$c.on("click", "[data-k]", async (e) => {
			const d = e.currentTarget.dataset;
			await this.call("set_kot_status", { token: this.tok(), kot: d.k, status: d.next });
			this.load_kitchen();
		});
		// one dish at a time (kds.py): Queued -> Preparing -> Ready; the ticket follows its dishes
		$c.on("click", "[data-ki]", async (e) => {
			const d = e.currentTarget.dataset;
			const nx = { Queued: "Preparing", Preparing: "Ready", Ready: "Preparing" }[d.st || "Queued"];
			if (!nx) return;
			await this.call("kds.set_item_status", { kot: d.kot, row: d.ki, status: nx }, false);
			this.load_kitchen();
		});
		this._kint = setInterval(() => this.screen === "kitchen" && this.load_kitchen(true), 30000);
		this._ktick = setInterval(() => this.kitchen_tick(), 15000);
		this.load_kitchen();
	}
	async load_kitchen(from_event) {
		if (this.screen !== "kitchen") return;
		const data = await this.call("get_kds", { token: this.tok(), station: this.station || null }, false);
		this.k_delay = data.delay;
		this.k_item_bump = !!data.item_bump;
		this.k_offset = this.srv_ms(data.server_time) - Date.now();
		const before = new Map((this.kots || []).map((k) => [k.name, k.status]));
		this.kots = data.kots;
		// new tickets, and held (prayer) tickets that just fired, beep; fired ones print if auto-print is on
		const fired = this.kots.filter((k) => k.status === "New" && before.get(k.name) === "Held");
		if (from_event && this.kots.some((k) => k.status === "New" && (!before.has(k.name) || before.get(k.name) === "Held"))) {
			frappe.utils.play_sound && frappe.utils.play_sound("incoming-call");
		}
		if (fired.length && this.boot.outlet.auto_print_kot) {
			fired.forEach((k) => this.call("get_kot", { kot: k.name }, false).then((full) => this.print_kot(full)));
		}
		const stations = (this.boot.stations || []).map((s) => s.name);
		this.$root.find(".rp-st").html(
			["", ...stations].map((s) => `<button class="${this.station === s ? "on" : ""}" data-st="${esc(s)}">${esc(s || __("All stations"))}</button>`).join("")
		);
		const next = { New: ["Preparing", __("Start cooking")], Preparing: ["Ready", __("Mark ready")], Ready: ["Served", __("Served")] };
		const done_label = (k) => (k.order_type === "Delivery" ? __("Handed to driver") : ["Takeaway", "Pickup"].includes(k.order_type) ? __("Handed over") : __("Served"));
		const held = this.kots.filter((k) => k.status === "Held");
		const live = this.kots.filter((k) => k.status !== "Held");
		this.$root.find(".rp-heldlane").remove();
		if (held.length) {
			// delivery tickets held during prayer: they fire by themselves in batches after the prayer window
			this.$root.find(".rp-kds").before(`<div class="rp-heldlane"><div class="h">${icon("moon")} <b>${__("Held for prayer")}</b>
				<span class="rp-muted">${__("Delivery tickets fire automatically in batches after the prayer window")}</span></div>
				<div class="l">${held.map((k) => `<div class="rp-held"><b>${esc(k.table_name || k.order_type)}</b><small>${esc(k.name)} · ${k.items.length} ${__("items")}</small>
				<small>${esc(k.held_for || "")} · ${__("fires")} ${esc(k.fire_at_ms ? this.ptime(k.fire_at_ms) : String(k.fire_at || "").slice(11, 16))}</small>
				<button class="rp-btn sm" data-fire="${esc(k.name)}">${__("Fire now")}</button></div>`).join("")}</div></div>`);
		}
		this.render_kds_waiting();
		this.$root.find(".rp-kds").html(
			(live.length
				? live
						.map((k) => {
							const [n, base] = next[k.status];
							const label = k.status === "Ready" ? done_label(k) : base;
							return `<div class="rp-kot ${k.status} ${k.priority ? "rush" : ""}" data-created="${esc(k.creation)}">
							${k.priority ? `<div class="rp-kot-rush">${icon("flame")} ${__("RUSH")}${k.priority_reason ? ` · ${esc(k.priority_reason)}` : ""}</div>` : ""}
							<div class="rp-kot-h"><div class="nm">${k.channel ? channel_logo(k.channel) : ""}<div><b>${esc(k.channel || k.table_name || k.order_type)}</b>${k.token_no ? ` <span class="rp-badge warn">${__("Token")} ${k.token_no}</span>` : ""}<br><small>${esc(k.name)} · ${__("Round")} ${k.round_no} · ${esc(k.waiter_name || "")}</small></div></div>
							<div style="text-align:end"><span class="timer rp-num"></span><br><span class="rp-badge">${esc(k.station || "")}</span></div></div>
							${k.items
								.map(
									(i) => `<div class="rp-kot-i ${i.voided ? "v" : ""} ${i.item_status ? "is-" + esc(i.item_status) : ""}">${this.k_item_bump && !i.voided && i.name && !["Served", "Cancelled"].includes(i.item_status) && k.status !== "Held"
									? `<button class="rp-kot-ib" data-ki="${esc(i.name)}" data-kot="${esc(k.name)}" data-st="${esc(i.item_status || "Queued")}" title="${__("Tap: cooking, then ready")}">${i.item_status === "Ready" ? icon("check") : i.item_status === "Preparing" ? icon("flame") : ""}</button>` : ""}<span class="q">${i.qty}x</span><b>${esc(i.item_name)}</b>${i.variant ? ` (${esc(i.variant)})` : ""}
								${i.modifiers ? `<div class="s">+ ${esc(i.modifiers)}</div>` : ""}${i.notes ? `<div class="nt">${__("Note")}: ${esc(i.notes)}</div>` : ""}</div>`
								)
								.join("")}
							<div class="rp-kot-f"><button class="rp-btn ${k.status === "Preparing" ? "green" : "primary"} big block" data-k="${esc(k.name)}" data-next="${n}">${label}</button></div></div>`;
						})
						.join("")
				: `<div class="rp-empty" style="grid-column:1/-1">${icon("check")}${__("All caught up. No pending tickets.")}</div>`)
		);
		this.kitchen_tick();
	}
	kitchen_tick() {
		if (this.screen !== "kitchen") return;
		const now = moment().add(this.k_offset || 0, "ms");
		// during the prayer window non-urgent timers are paused: no ticket turns "late"
		const paused = this.prayer_now && this.prayer_now().phase === "prayer";
		const wins = ((this.boot.prayer || {}).enabled && (this.boot.prayer || {}).windows) || [];
		const real_now = now.valueOf();
		this.$root.find(".rp-kot").each((i, el) => {
			let mins = Math.floor((real_now - this.srv_ms(el.dataset.created)) / 60000);
			// prayer time does not count towards a ticket's age (timers are paused, not just hidden)
			const created = real_now - mins * 60000;
			const off = wins.reduce((a, w) => a + Math.max(0, Math.min(real_now, w.end) - Math.max(created, w.at)), 0);
			mins = Math.max(0, mins - Math.floor(off / 60000));
			$(el).find(".timer").text(paused ? __("Paused · prayer") : `${mins} ${__("min")}`);
			el.classList.toggle("late", !paused && mins >= (this.k_delay || 15) && !el.classList.contains("Ready"));
		});
	}

	// ------------------------------------------------------------ floor
	async go_tables() {
		if (!this.can("order")) return this.go_kitchen();
		this.order = null;
		this.cart = [];
		this.dirty = false;
		const floors = this.boot.floors || [];
		if (this.floor === null || (this.floor && !floors.find((f) => f.name === this.floor))) this.floor = floors.length === 1 ? floors[0].name : "";
		const $c = this.shell("floor", __("Floor"), this.outlet_sub(),
			"");
		$c.html(`<div class="rp-floorwrap"><div class="rp-floormain">
				<div class="rp-floorbar">
					<div class="rp-pills rp-floor-tabs"></div>
					<div class="rp-seg rp-viewseg"><button data-a="view" data-v="plan" title="${__("Plan")}">${icon("layout")}</button><button data-a="view" data-v="grid" title="${__("Cards")}">${icon("grid")}</button></div>
					<div class="rp-seg rp-zoom"><button data-a="zoom" data-z="-1" title="${__("Zoom out")}">${icon("minus")}</button><button data-a="zoom" data-z="0">${__("Fit")}</button><button data-a="zoom" data-z="1" title="${__("Zoom in")}">${icon("plus")}</button></div>
					${this.can("manage") ? `<button class="rp-btn sm" data-a="edit_layout">${icon("move")} ${__("Edit floor")}</button>` : ""}
					<div class="rp-stats"></div>
				</div>
				<div class="rp-legend rp-legend-bar">
					<span><i class="lg Available"></i>${__("Available")}</span><span><i class="lg Seated"></i>${__("Seated")}</span>
					<span><i class="lg Dining"></i>${__("Dining")}</span><span><i class="lg Billed"></i>${__("Bill requested")}</span>
					<span><i class="lg Cleaning"></i>${__("Needs clearing")}</span><span><i class="lg Reserved"></i>${__("Reserved")}</span>
					<span><i class="lg late"></i>${__("Waiting too long")}</span></div>
				<div class="rp-floor-view"></div></div>
			<aside class="rp-fpanel"></aside></div>`);
		this._tint = setInterval(() => this.screen === "floor" && !this.editing && this.load_tables(), 60000);
		await this.load_tables();
		this.render_panel && this.render_panel();
	}
	a_zoom(d) {
		const z = Number(d.z);
		const cur = this.zoom || (this.$root.find(".rp-plan").outerWidth() || 1000) / 1000;
		this.zoom = z === 0 ? null : Math.min(2.5, Math.max(0.5, cur + z * 0.2));
		this.render_floor();
	}
	a_view(d) {
		this.view = d.v;
		this.render_floor();
	}
	a_floor(d) {
		this.floor = d.f || "";
		this.render_floor();
		this.load_panel && this.load_panel();
	}
	async load_tables() {
		if (this.screen !== "floor") return;
		this.tables = await this.call("get_tables", {}, false);
		this.render_floor();
	}
	floor_tables(floor) {
		return (this.tables || []).filter((t) => (floor ? t.floor === floor : true));
	}
	// Available, Seated (no food sent yet), Dining, Billed (pre-bill printed / bill open), Cleaning, Reserved
	table_state(t) {
		// a booking within the hour shows a free table as reserved (it stays free for the system)
		if (!t.current_order && t.booking && t.booking.soon && t.status !== "Cleaning") return "Reserved";
		if (!t.current_order) return t.status === "Occupied" ? "Available" : t.status;
		if (t.order_status === "Billed" || t.prebill) return "Billed";
		return t.sent ? "Dining" : "Seated";
	}
	render_floor() {
		if (this.screen !== "floor" || this.editing) return;
		const floors = this.boot.floors || [];
		// one card per floor: occupancy ring (seats in use), tables and seats
		const card = (name, label, list) => {
			const seats = list.reduce((a, t) => a + (t.capacity || 0), 0);
			const used = list.reduce((a, t) => a + (t.current_order ? t.guests || 1 : 0), 0);
			const busy = list.filter((t) => t.current_order).length;
			const pct = seats ? Math.min(100, Math.round((used / seats) * 100)) : 0;
			const c = 2 * Math.PI * 16;
			return `<button class="rp-fcard ${this.floor === name ? "on" : ""}" data-a="floor" data-f="${esc(name)}">
				<svg class="ring" viewBox="0 0 40 40"><circle cx="20" cy="20" r="16" class="bg"/><circle cx="20" cy="20" r="16" class="fg" stroke-dasharray="${(pct / 100) * c} ${c}"/><text x="20" y="23.5">${pct}%</text></svg>
				<span><b>${esc(label)}</b><small>${busy}/${list.length} ${__("tables")} · ${used}/${seats} ${__("seats")}</small></span></button>`;
		};
		this.$root.find(".rp-floor-tabs").html(
			floors.map((f) => card(f.name, f.floor_name, this.floor_tables(f.name))).join("") +
				(floors.length > 1 ? card("", __("All floors"), this.tables || []) : "")
		);
		const plan = this.view === "plan" && this.floor;
		this.$root.find(".rp-viewseg button").each((i, el) => { el.classList.toggle("on", el.dataset.v === (plan ? "plan" : "grid")); });
		this.$root.find(".rp-zoom").toggle(!!plan);
		const list = this.floor_tables(this.floor);
		const busy = list.filter((t) => t.current_order);
		const guests = busy.reduce((s, t) => s + (t.guests || 0), 0);
		const seats = list.reduce((s, t) => s + (t.capacity || 0), 0);
		this.$root.find(".rp-stats").html(`<span class="rp-badge ok">${list.length - busy.length} ${__("free")}</span>
			<span class="rp-badge bad">${busy.length} ${__("occupied")}</span><span class="rp-badge">${guests} / ${seats} ${__("seats")}</span>`);
		const $v = this.$root.find(".rp-floor-view");
		if (!list.length) {
			$v.html(`<div class="rp-empty">${icon("layout")}${this.can("manage") ? __("No tables on this floor yet. Use Edit floor to add tables.") : __("No tables yet. Ask a manager to add tables.")}</div>`);
			return;
		}
		if (plan) {
			$v.html(`<div class="rp-plan-wrap"><div class="rp-plan" style="${this.zoom ? `width:${Math.round(1000 * this.zoom)}px` : ""}">${this.decor_html(this.floor)}${this.plan_tables_html(list)}</div></div>`);
		} else {
			const groups = this.floor ? [[null, list]] : floors.map((f) => [f, list.filter((t) => t.floor === f.name)]).concat([[{ floor_name: __("No floor") }, list.filter((t) => !t.floor)]]);
			$v.html(`<div class="rp-scroll" style="flex:1">${groups
				.filter(([, l]) => l.length)
				.map(([f, l]) => `${f ? `<div class="rp-floor-h">${esc(f.floor_name)}</div>` : ""}<div class="rp-tgrid">${l.map((t) => this.table_card_html(t)).join("")}</div>`)
				.join("")}</div>`);
		}
	}
	// "Booked 20:00 · 4p" on a free table with a reservation in the next hours
	booking_line(t) {
		const b = t.booking;
		return `${__("Booked")} ${esc(moment(b.start_time).format("HH:mm"))} · ${b.party_size || 1}p`;
	}
	table_meta(t) {
		// on the corrected clock: frappe.datetime.now_datetime() reads the till's clock and the user's zone
		const mins = t.order_since ? Math.max(0, Math.round((this.now() - this.srv_ms(t.order_since)) / 60000)) : null;
		return { mins, late: mins != null && mins > 90 && t.status !== "Cleaning" };
	}
	table_card_html(t) {
		const st = this.table_state(t);
		const { mins, late } = this.table_meta(t);
		return `<button class="rp-tcard ${st} ${late ? "late" : ""}" data-a="table" data-t="${esc(t.name)}">
			<b>${esc(t.table_name)}</b>
			<span class="m">${t.current_order ? `${icon("users")}${t.guests || 1} · ${this.age(mins)}${t.waiter_name ? " · " + esc(t.waiter_name) : ""}` : t.booking ? `${t.capacity} ${__("seats")} · ${this.booking_line(t)}` : `${t.capacity} ${__("seats")}${st === "Available" ? "" : ` · ${__(st)}`}`}</span>
			<span class="a">${t.current_order ? this.fmt(t.order_total) : ""}</span></button>`;
	}
	// Places tables that were never positioned (x = y = 0) in a tidy grid so the plan is usable at once.
	// On a floor that already has a layout, an unplaced table goes into free space instead of on top of
	// a placed one (that is what made table labels overlap).
	layout_of(list) {
		const unplaced = list.filter((t) => !t.pos_x && !t.pos_y);
		const out = {};
		list.forEach((t) => (out[t.name] = { x: t.pos_x || 0, y: t.pos_y || 0, w: t.width || 100, h: t.height || 100 }));
		if (unplaced.length && unplaced.length < list.length) {
			const taken = list.filter((t) => t.pos_x || t.pos_y).map((t) => out[t.name]);
			unplaced.forEach((t) => {
				const p = this.free_spot(taken, out[t.name].w, out[t.name].h);
				out[t.name] = p;
				taken.push(p);
			});
		} else if (unplaced.length) {
			const cols = Math.max(1, Math.ceil(Math.sqrt(unplaced.length * 1.7)));
			const cw = 1000 / cols;
			const rows = Math.ceil(unplaced.length / cols);
			const ch = 600 / Math.max(rows, 1);
			unplaced.forEach((t, i) => {
				const w = Math.min(t.width || (["Rectangle", "Booth", "Majlis"].includes(t.shape) ? 150 : 100), cw - 30);
				const h = Math.min(t.height || 100, ch - 30);
				out[t.name] = { x: Math.round((i % cols) * cw + (cw - w) / 2), y: Math.round(Math.floor(i / cols) * ch + (ch - h) / 2), w: Math.round(w), h: Math.round(h) };
			});
		}
		return out;
	}
	// the first spot (top-left first, on the 1000 x 600 plan) where a w x h table keeps a gap from every
	// rect in `taken`; the middle of the plan if the floor is full
	free_spot(taken, w, h, gap = 20) {
		const hit = (x, y) => taken.some((r) => x < r.x + r.w + gap && x + w + gap > r.x && y < r.y + r.h + gap && y + h + gap > r.y);
		for (let y = gap; y + h <= 600 - gap; y += 10) {
			for (let x = gap; x + w <= 1000 - gap; x += 10) if (!hit(x, y)) return { x, y, w, h };
		}
		return { x: Math.round((1000 - w) / 2), y: Math.round((600 - h) / 2), w, h };
	}
	// walls, windows, zones (coffee bar, kitchen pass...) stored as JSON on the floor
	decor_html(floor) {
		const f = (this.boot.floors || []).find((x) => x.name === floor);
		let items = [];
		try {
			items = JSON.parse((f && f.decor) || "[]") || [];
		} catch (e) {
			items = [];
		}
		return items
			.map((d) => `<div class="rp-decor ${esc(d.kind || "zone")}" style="left:${(d.x || 0) / 10}%;top:${(d.y || 0) / 6}%;width:${(d.w || 0) / 10}%;height:${(d.h || 0) / 6}%">${d.label && d.kind === "zone" ? `<span>${esc(d.label)}</span>` : ""}</div>`)
			.join("");
	}
	plan_tables_html(list, editing) {
		const pos = this.layout_of(list);
		this._plan_pos = pos;
		return list
			.map((t) => {
				const p = pos[t.name];
				const st = this.table_state(t);
				const { mins, late } = this.table_meta(t);
				const style = `left:${p.x / 10}%;top:${p.y / 6}%;width:${p.w / 10}%;height:${p.h / 6}%`;
				const amt = format_number(t.order_total || 0, null, 0);
				const line = editing ? `${t.capacity} ${__("seats")}`
					: st === "Dining" ? `${mins}m · ${amt}`
					: st === "Seated" ? `${t.guests || 1}p · ${mins}m`
					: st === "Billed" ? `${__("Bill")} ${amt}`
					: st === "Cleaning" ? __("Clear")
					: t.booking && !t.current_order ? this.booking_line(t)
					: st === "Reserved" ? __("Reserved")
					: `${t.capacity} ${t.capacity === 1 ? __("seat") : __("seats")}`;
				return `<button class="rp-pt ${esc(t.shape || "Square")} ${editing ? "Available" : st} ${late && !editing ? "late" : ""}" style="${style}" data-pt="${esc(t.name)}" ${editing ? "" : `data-a="table" data-t="${esc(t.name)}"`}>
					<b>${esc(t.table_name)}</b><span class="m">${line}</span>
					${editing ? `<span class="rp-handle" data-h="${esc(t.name)}"></span>` : ""}</button>`;
			})
			.join("");
	}
	async a_merge_tables() {
		const busy = (t) => !!t.current_order;
		const target = await this.pick_table(__("Merge: choose the table that keeps the order"), busy);
		if (!target) return;
		const source = await this.pick_table(__("Which table joins {0}?", [target.table_name]), (t) => busy(t) && t.current_order !== target.current_order);
		if (!source) return;
		if (!(await this.confirm(__("Move all items of {0} into {1}? Both tables will share one bill.", [source.table_name, target.table_name])))) return;
		await this.call("merge_orders", { token: this.tok(), target_order: target.current_order, source_order: source.current_order });
		this.toast(__("Merged {0} into {1}", [source.table_name, target.table_name]));
		this.load_tables();
	}
	async a_table(d) {
		const t = this.tables.find((x) => x.name === d.t);
		if (!t) return;
		if (!t.current_order && t.booking && t.status !== "Cleaning" && this.table_booking) return this.table_booking(t);
		if (t.status === "Cleaning" || t.status === "Reserved") {
			const m = this.modal({
				title: t.table_name,
				body: `<p>${__("This table is {0}.", [__(t.status)])}</p>`,
				footer: `<button class="rp-btn" data-s="Available">${__("Mark free")}</button>
					${t.status === "Reserved" ? `<button class="rp-btn primary" data-open>${__("Seat guests")}</button>` : ""}`,
			});
			m.$.on("click", "[data-s]", async () => {
				await this.call("set_table_status", { token: this.tok(), table: t.name, status: "Available" });
				m.close(true);
				this.load_tables();
			});
			m.$.on("click", "[data-open]", () => {
				m.close(true);
				this.start_dine_in(t);
			});
			return;
		}
		if (t.current_order) return this.load_order(t.current_order);
		this.start_dine_in(t);
	}
	start_dine_in(t) {
		const cap = Math.max(1, Number(t.capacity) || 4);
		let extra = cap + 1; // starting value of the "more guests" stepper
		const seat = async (n) => {
			m.close(true);
			const o = await this.call("open_order", { token: this.tok(), order_type: "Dine-in", table: t.name, guests: n });
			this.show_order(o);
		};
		const m = this.modal({
			title: __("Table {0}: how many guests?", [t.table_name]),
			body: `<p class="rp-muted">${cap} ${cap === 1 ? __("seat") : __("seats")}${t.zone ? " · " + esc(t.zone) : ""}</p>
				<div class="rp-gpick">${Array.from({ length: cap }, (_, i) => i + 1).map((n) => `<button class="rp-opt" data-g="${n}">${n}</button>`).join("")}</div>
				<div class="rp-gmore"><span><b>${__("More guests")}</b><small>${__("Extra chairs beyond the {0} seats", [cap])}</small></span>
					<div class="rp-qty"><button data-gx="-1">${icon("minus")}</button><span class="gx">${extra}</span><button data-gx="1">${icon("plus")}</button></div>
					<button class="rp-btn primary" data-gseat>${__("Seat")}</button></div>
				<button class="rp-btn block" data-res>${__("Mark as reserved instead")}</button>`,
		});
		m.$.on("click", "[data-g]", (e) => seat(Number(e.currentTarget.dataset.g)));
		m.$.on("click", "[data-gx]", (e) => {
			extra = Math.max(cap + 1, Math.min(cap + 20, extra + Number(e.currentTarget.dataset.gx)));
			m.$.find(".gx").text(extra);
		});
		m.$.on("click", "[data-gseat]", async () => {
			if (!(await this.confirm(__("{0} guests at a {1}-seat table. Add extra chairs and seat them?", [extra, cap])))) return;
			seat(extra);
		});
		m.$.on("click", "[data-res]", async () => {
			m.close(true);
			await this.call("set_table_status", { token: this.tok(), table: t.name, status: "Reserved" });
			this.load_tables();
		});
	}
	// dishes not saved yet go to their own order before another order opens over them
	async keep_cart() {
		for (let i = 0; this._creating && i < 100; i++) await new Promise((r) => setTimeout(r, 100));
		if (this.screen === "order" && this.order && this.dirty && (this.cart.length || this.order.name)) await this.save(false);
	}
	async a_new_takeaway(d) {
		await this.keep_cart();
		let customer = null;
		if (d.t === "Delivery") {
			customer = await this.pick_customer(true);
			if (!customer) return;
		}
		const address = d.t === "Delivery" && this.pick_address ? await this.pick_address(customer) : null;
		// delivery zone, charge and minimum order of the address (delivery.py), before any dish is taken
		if (address) {
			const q = await this.call("delivery.check_address", { address }, false).catch(() => null);
			if (q && q.ready && !q.serviceable) {
				if (!(await this.confirm(__("This address is outside every delivery zone. Take the order anyway?")))) return;
			} else if (q && q.zone) {
				this.toast(__("{0}: delivery {1}, about {2} min", [q.zone_name, q.free ? __("free") : this.fmt(q.charge), q.est_minutes]));
			}
		}
		// a draft: the order is only created on the server with its first dish
		const o = await this.call("open_order", { token: this.tok(), order_type: d.t, customer });
		if (address) o.delivery_address = address;
		this.show_order(o);
	}
	async a_active_orders() {
		await this.keep_cart();
		const rows = await this.call("get_active_orders");
		const m = this.modal({
			title: __("Open orders"),
			wide: true,
			body: rows.length
				? `<table class="rp-tbl"><thead><tr><th>${__("Table / type")}</th><th>${__("Order")}</th><th>${__("Started")}</th><th>${__("Status")}</th><th class="r">${__("Total")}</th></tr></thead><tbody>
					${rows.map((r) => `<tr class="click" data-o="${esc(r.name)}"><td><b>${esc(r.table_name || __(r.order_type))}</b></td><td>${esc(r.name)}</td>
						<td>${frappe.datetime.prettyDate(r.creation)}</td><td><span class="rp-badge ${r.status === "On Hold" ? "warn" : r.status === "Billed" ? "info" : ""}">${__(r.status)}</span></td>
						<td class="r"><b>${this.fmt(r.net_total)}</b></td></tr>`).join("")}</tbody></table>`
				: `<div class="rp-empty">${icon("list")}${__("No open orders")}</div>`,
		});
		m.$.on("click", "[data-o]", (e) => {
			m.close(true);
			this.load_order(e.currentTarget.dataset.o);
		});
	}

	// ------------------------------------------------------------ order screen
	async load_order(name, freeze = true) {
		const o = await this.call("get_order", { order: name }, freeze);
		this.show_order(o);
	}
	show_order(o) {
		const was = this.order;
		// another order (not this one getting its number): title, dish counts and switched-off dishes change too
		const other = !was || (was.name ? was.name !== o.name : was.order_type !== o.order_type || (was.table || "") !== (o.table || ""));
		this.order = o;
		this.cart = o.items
			.filter((r) => r.kot_status === "Pending" && !r.voided && !r.from_qr) // guest (QR) lines: see guest_block
			.map((r) => ({
				menu_item: r.menu_item,
				item_name: r.item_name,
				variant: r.variant,
				modifiers: this.modifier_ids_from_names(r.menu_item, r.modifiers),
				mod_names: r.modifiers,
				qty: r.qty,
				notes: r.notes,
				rate: r.rate,
			}));
		this.dirty = false;
		if (this.screen !== "order" || other) return this.render_order();
		this.render_cart();
		// a draft that just got its order number, or an emptied order that went back to a draft
		this.$root.find(".rp-head .sub").html(`${o.name ? esc(o.name) : __("New order")} · ${this.outlet_sub()}`);
	}
	modifier_ids_from_names(menu_item, names) {
		if (!names) return [];
		const mi = this.boot.items.find((i) => i.name === menu_item);
		if (!mi) return [];
		const wanted = names.split(", ");
		const ids = [];
		mi.modifier_groups.forEach((g) => (this.boot.modifier_groups[g]?.options || []).forEach((o) => wanted.includes(o.name) && ids.push(o.id)));
		return ids;
	}
	render_order() {
		const o = this.order;
		const title = o.table_name ? __("Table {0}", [o.table_name]) : __(o.order_type);
		const $c = this.shell("order", title, `${o.name ? esc(o.name) : __("New order")} · ${this.outlet_sub()}`, this.is_phone() ? `<button class="rp-btn" data-a="back">${icon("back")} ${__("Floor")}</button>` : "");
		const cats = this.boot.categories;
		$c.html(`<div class="rp-order">
			<div class="rp-menu">
				<div class="rp-menu-top">
					<div class="rp-searchbox">${icon("search")}<input class="rp-input rp-search-in" placeholder="${__("Search dishes")}" value="${esc(this.search)}"></div>
					<div class="rp-pills rp-toppills">
						<button class="rp-pill ${this.cat === "__all" ? "on" : ""}" data-a="cat" data-c="__all">${__("All")}<small>${__("Everything")}</small></button>
						${cats.filter((c) => !c.parent_category || !cats.some((p) => p.name === c.parent_category)).map((c) => `<button class="rp-pill ${this.cat_top(this.cat) === c.name ? "on" : ""}" data-a="cat" data-c="${esc(c.name)}">${esc(c.category_name)}${c.category_name_ar ? `<small class="ar">${esc(c.category_name_ar)}</small>` : ""}</button>`).join("")}
					</div>
					<div class="rp-pills rp-subpills"></div>
				</div>
				<div class="rp-scroll" style="flex:1"><div class="rp-items"></div></div>
			</div>
			<button class="rp-mbar" data-a="cart_toggle"></button>
			<div class="rp-cart"></div></div>`);
		this.render_subcats();
		this.render_items();
		this.render_cart();
		this.load_stock_outs();
	}
	a_cat(d) {
		this.cat = d.c;
		const top = this.cat_top(d.c);
		this.$root.find(".rp-toppills .rp-pill").each((i, el) => { el.classList.toggle("on", el.dataset.c === top); });
		this.render_subcats();
		this.render_items();
	}
	// ---- menu rules (public/js/rpos_menu_rules.js, mirrored from menu_core.py; the server re-checks every line)
	cat_parents() {
		const p = {};
		(this.boot.categories || []).forEach((c) => (p[c.name] = c.parent_category || null));
		return p;
	}
	// the top-level category above `name` ("__all" stays "__all")
	cat_top(name) {
		if (!name || name === "__all" || !window.RPMenu) return name;
		const up = RPMenu.ancestors(this.cat_parents(), name).filter((c) => (this.boot.categories || []).some((x) => x.name === c));
		return up.length ? up[up.length - 1] : name;
	}
	// second row of pills: every subcategory under the chosen top-level category
	render_subcats() {
		const $s = this.$root.find(".rp-subpills");
		if (!$s.length) return;
		const top = this.cat_top(this.cat);
		const under = top && top !== "__all" && window.RPMenu ? RPMenu.descendants(this.cat_parents(), top) : new Set();
		const subs = (this.boot.categories || []).filter((c) => c.name !== top && under.has(c.name));
		if (!subs.length) return $s.empty().hide();
		$s.show().html(`<button class="rp-pill ${this.cat === top ? "on" : ""}" data-a="cat" data-c="${esc(top)}">${__("All")}</button>
			${subs.map((c) => `<button class="rp-pill ${this.cat === c.name ? "on" : ""}" data-a="cat" data-c="${esc(c.name)}">${esc(c.category_name)}${c.category_name_ar ? `<small class="ar">${esc(c.category_name_ar)}</small>` : ""}</button>`).join("")}`);
	}
	order_channel() {
		const t = this.order && this.order.order_type;
		return ["Dine-in", "Takeaway", "Delivery"].includes(t) ? t : "Dine-in";
	}
	// [weekday 0 = Monday, minutes after midnight] on the restaurant's clock
	menu_now() {
		const m = this.at(this.now());
		return [m.isoWeekday() - 1, m.hours() * 60 + m.minutes()];
	}
	portion_price(i, rate) {
		return window.RPMenu ? RPMenu.channel_price(rate, i.channel_prices, this.order_channel(), true)[0] : rate;
	}
	// can dish `i` be ordered now on this order? -> {why: "" when it can, price on this channel, low: plates left}
	dish_state(i) {
		const R = window.RPMenu;
		const [price, sold_here] = R ? R.channel_price(i.price, i.channel_prices, this.order_channel(), false) : [i.price, true];
		const stock = this._stock || {};
		if (!i.available || (stock.out || []).includes(i.name)) return { why: __("Sold out"), price, sold_out: true };
		// switched off for this order type only (Item on / off)
		const off = (this.boot.item_off || {})[(this.order || {}).order_type] || [];
		if (off.includes(i.name)) return { why: __("Off for this order type"), price, off: true };
		if (!R) return { why: "", price };
		if (!sold_here) return { why: __("Not for {0}", [__(this.order_channel())]), price };
		const [wd, now] = this.menu_now();
		const cats = Object.fromEntries((this.boot.categories || []).map((c) => [c.name, c]));
		const chain = [i, ...[i.category, ...R.ancestors(this.cat_parents(), i.category)].map((c) => cats[c]).filter(Boolean)];
		for (const x of chain) {
			if ((x.available_days || x.available_from || x.available_to) && !R.in_schedule(x.available_days, x.available_from, x.available_to, wd, now)) {
				return { why: R.schedule_text(x.available_days, x.available_from, x.available_to), price, later: true };
			}
		}
		return { why: "", price, low: stock.low ? stock.low[i.name] : undefined };
	}
	// dishes the store cannot make one more plate of (Settings > sold out by stock), refreshed with each order screen
	load_stock_outs() {
		if (!(this.boot.settings || {}).auto_86_by_stock) return;
		this.call("menu_rules.stock_outs", {}, false).then((r) => {
			this._stock = r;
			if (this.screen === "order") this.render_items();
		}).catch(() => { /* keep the last answer */ });
	}
	item_color(i) {
		const cats = this.boot.categories || [];
		const c = cats.find((x) => x.name === i.category);
		return (c && c.color) || RP_COLORS[Math.abs((i.item_name || "").length) % RP_COLORS.length];
	}
	render_items() {
		const q = (this.search || "").toLowerCase().trim();
		const counts = {};
		this.cart.forEach((l) => (counts[l.menu_item] = (counts[l.menu_item] || 0) + l.qty));
		const in_cat = this.cat === "__all" || !window.RPMenu ? null : RPMenu.descendants(this.cat_parents(), this.cat);
		const list = this.boot.items.filter((i) =>
			q
				? (i.item_name || "").toLowerCase().includes(q) || (i.item || "").toLowerCase().includes(q) || (i.item_name_ar || "").includes(q)
				: !in_cat || in_cat.has(i.category)
		);
		const dot = (t) => (t === "Veg" ? `<span class="rp-dot"></span>` : t === "Non-Veg" ? `<span class="rp-dot nv"></span>` : t === "Egg" ? `<span class="rp-dot egg"></span>` : "");
		this.$root.find(".rp-items").html(
			list.length
				? list
						.map((i) => {
							const st = this.dish_state(i);
							const price = i.variants.length ? __("from") + " " + this.fmt(Math.min(...i.variants.map((v) => this.portion_price(i, v.rate)))) : this.fmt(st.price);
							return `<button class="rp-item ${st.why ? "na" : ""}" data-a="add" data-i="${esc(i.name)}" ${st.why ? `title="${esc(st.why)}"` : ""}>
							${i.image ? `<img class="ph" src="${esc(i.image)}" loading="lazy" alt="">` : `<span class="ph ini" style="--c:${esc(this.item_color(i))}">${esc((i.item_name || "?")[0])}</span>`}
							${i.is_signature ? `<span class="sig">${__("Signature")}</span>` : ""}
							${counts[i.name] ? `<span class="qtyb">${counts[i.name]}</span>` : ""}
							<span class="bd"><span class="nm">${dot(i.food_type)}${esc(i.item_name)}</span>
							${i.item_name_ar ? `<span class="nm-ar ar">${esc(i.item_name_ar)}</span>` : ""}
							<span class="ft"><span class="pr">${st.why ? esc(st.why) : price}</span>${i.is_combo ? `<span class="kc">${icon("layers")}${__("Combo")}</span>` : ""}${st.low !== undefined ? `<span class="kc">${__("{0} left", [st.low])}</span>` : ""}${i.calories ? `<span class="kc">${icon("flame")}${i.calories} ${__("kcal")}</span>` : ""}</span></span></button>`;
						})
						.join("")
				: `<div class="rp-empty" style="grid-column:1/-1">${icon("book")}${__("No dishes found.")}</div>`
		);
	}
	a_add(d) {
		const it = this.boot.items.find((i) => i.name === d.i);
		const st = this.dish_state(it);
		if (st.sold_out) return this.toast(__("{0} is sold out", [it.item_name]));
		if (st.later) return this.toast(__("{0} is served only {1}", [it.item_name, st.why]));
		if (st.off) return this.toast(__("{0} is off for {1} orders", [it.item_name, __(this.order.order_type)]));
		if (st.why) return this.toast(`${it.item_name}: ${st.why}`);
		if (!it.variants.length && !it.modifier_groups.length) {
			const same = this.cart.find((l) => l.menu_item === it.name && !l.variant && !l.modifiers.length && !l.notes);
			if (same) same.qty += 1;
			else this.cart.push({ menu_item: it.name, item_name: it.item_name, variant: null, modifiers: [], mod_names: "", qty: 1, notes: "", rate: st.price });
			this.dirty = true;
			this.render_cart();
			this.render_items();
			this.create_if_draft();
			return;
		}
		this.item_options(it);
	}
	item_options(it, line) {
		const groups = it.modifier_groups.map((g) => this.boot.modifier_groups[g]).filter(Boolean);
		let variant = line ? line.variant : it.variants[0] && it.variants[0].name;
		const mods = new Set(line ? line.modifiers : []);
		let qty = line ? line.qty : 1;
		const body = () => `
			${it.image ? `<img src="${esc(it.image)}" alt="" style="width:100%;aspect-ratio:16/7;object-fit:cover;border-radius:10px;margin-bottom:12px">` : ""}
			${it.item_name_ar ? `<p class="ar" style="margin:-4px 0 10px;text-align:right">${esc(it.item_name_ar)}</p>` : ""}
			${(it.combo || []).length ? `<div class="rp-label">${__("In this combo")}</div><p class="rp-muted" style="margin:0 0 10px">${it.combo.map((c) => `${format_number(c.qty, null, 0)} × ${esc((this.boot.items.find((x) => x.name === c.menu_item) || {}).item_name || c.menu_item)}`).join(" · ")}</p>` : ""}
			${it.variants.length ? `<div class="rp-label">${__("Portion")}</div><div class="rp-opts">${it.variants.map((v) => `<button class="rp-opt ${variant === v.name ? "on" : ""}" data-v="${esc(v.name)}">${esc(v.name)}<small>${this.fmt(this.portion_price(it, v.rate))}</small></button>`).join("")}</div>` : ""}
			${groups
				.map(
					(g) => `<div class="rp-label">${esc(g.name)} <small>${g.min ? __("required") : __("optional")}${g.max ? " · " + __("max {0}", [g.max]) : ""}</small></div>
				<div class="rp-opts">${g.options.map((o) => `<button class="rp-opt ${mods.has(o.id) ? "on" : ""}" data-m="${esc(o.id)}" data-g="${esc(g.name)}">${esc(o.name)}${o.price ? `<small>${o.price > 0 ? "+" : ""}${this.fmt(o.price)}</small>` : ""}</button>`).join("")}</div>`
				)
				.join("")}
			<div class="rp-label">${__("Note for kitchen")}</div><input class="rp-note" value="${esc(line ? line.notes : "")}" placeholder="${__("e.g. less salt, no onion")}">
			<div class="rp-label" style="margin-top:12px">${__("Quantity")}</div><div class="rp-qty"><button data-q="-1">${icon("minus")}</button><span class="rp-q">${qty}</span><button data-q="1">${icon("plus")}</button></div>`;
		const m = this.modal({ title: it.item_name, body: body(), footer: `<button class="rp-btn primary big" data-ok>${line ? __("Update") : __("Add to order")}</button>` });
		const redraw = () => {
			const note = m.$.find(".rp-note").val();
			m.$.find(".rp-modal-b").html(body());
			m.$.find(".rp-note").val(note);
		};
		m.$.on("click", "[data-v]", (e) => {
			variant = e.currentTarget.dataset.v;
			redraw();
		});
		m.$.on("click", "[data-m]", (e) => {
			const id = e.currentTarget.dataset.m;
			const g = groups.find((x) => x.name === e.currentTarget.dataset.g);
			if (mods.has(id)) mods.delete(id);
			else {
				const in_group = g.options.filter((o) => mods.has(o.id));
				if (g.max === 1) in_group.forEach((o) => mods.delete(o.id));
				else if (g.max && in_group.length >= g.max) return this.toast(__("Maximum {0} choices", [g.max]));
				mods.add(id);
			}
			redraw();
		});
		m.$.on("click", "[data-q]", (e) => {
			qty = Math.max(1, qty + Number(e.currentTarget.dataset.q));
			m.$.find(".rp-q").text(qty);
		});
		m.$.on("click", "[data-ok]", () => {
			for (const g of groups) {
				const n = g.options.filter((o) => mods.has(o.id)).length;
				if (g.min && n < g.min) return this.toast(__("Please choose {0}", [g.name]));
			}
			const opts = groups.flatMap((g) => g.options).filter((o) => mods.has(o.id));
			const base = variant ? this.portion_price(it, it.variants.find((v) => v.name === variant).rate) : this.dish_state(it).price;
			const data = {
				menu_item: it.name,
				item_name: it.item_name,
				variant,
				modifiers: opts.map((o) => o.id),
				mod_names: opts.map((o) => o.name).join(", "),
				qty,
				notes: m.$.find(".rp-note").val(),
				rate: base + opts.reduce((s, o) => s + (o.price || 0), 0),
			};
			if (line) Object.assign(line, data);
			else this.cart.push(data);
			this.dirty = true;
			m.close(true);
			this.render_cart();
			this.render_items();
			this.create_if_draft();
		});
	}
	render_cart() {
		const o = this.order;
		if (!o) return;
		const sent = o.items.filter((r) => r.kot_status !== "Pending" || r.voided);
		const sent_total = sent.reduce((s, r) => s + (r.voided ? 0 : r.qty * r.rate), 0);
		const cart_total = this.cart.reduce((s, l) => s + l.qty * l.rate, 0);
		const title = o.table_name ? __("Table {0}", [o.table_name]) : __(o.order_type);
		const st_badge = { Sent: "info", Preparing: "warn", Ready: "ok", Served: "ok" };
		const drafts = (o.bills || []).filter((b) => b.status === "Draft");
		const paid = (o.bills || []).filter((b) => b.status === "Paid");
		const n_new = this.cart.reduce((s, l) => s + l.qty, 0);
		const has = sent.length || this.cart.length;
		this.$root.find(".rp-cart").html(`
			<div class="rp-cart-h"><button class="rp-x rp-cart-x" data-a="cart_toggle" title="${__("Back to menu")}">${icon("back")}</button><h3>${esc(title)}</h3>
				<div class="acts"><button class="rp-btn sm" data-a="guests">${icon("users")} ${o.guests}</button>
				<button class="rp-btn sm" data-a="more">${icon("more")} ${__("More")}</button></div></div>
			<div class="rp-otabs">${[["Dine-in", "layout"], ["Delivery", "truck"], ["Takeaway", "bag"]].map(([t, ic]) => `<button class="${o.order_type === t ? "on" : ""}" data-a="order_type" data-t="${t}">${icon(ic)} ${__(t)}</button>`).join("")}</div>
			<div class="rp-ostrip">${o.table_name ? `<span class="tb"><b>${esc(o.table_name)}</b><span>${__("Table")}</span></span>` : ""}
				<button data-a="guests">${icon("users")}<span>${__("{0} guests", [o.guests || 1])}</span></button>
				<button data-a="order_act" data-m="customer">${icon("user")}<span>${o.customer && o.customer !== this.boot.outlet.customer ? esc(o.customer) : __("Customer")}</span></button>
				${o.order_type === "Dine-in" ? `<button data-a="order_act" data-m="transfer">${icon("swap")}<span>${__("Move")}</span></button>` : ""}
				<button data-a="more">${icon("more")}<span>${__("More")}</span></button>
				<span class="no"><b>${o.name ? esc(o.name) : __("New order")}</b><span>${o.status ? __(o.status) : ""}</span></span></div>
			<div class="rp-lhead"><span>${__("Items")}</span><span>${__("Qty")}</span><span>${__("Price")}</span></div>
			<div class="rp-lines">
				${o.channel_name ? `<div class="rp-online"><span class="rp-chname">${channel_logo(o.channel_name)}<b>${esc(o.channel_name)}</b><span class="rp-num">#${esc(o.channel_display_id || "")}</span></span>
					${o.external_paid ? `<span class="rp-badge ok">${__("Paid online")}</span>` : `<span class="rp-badge warn">${__("Collect payment")}</span>`}
					${o.delivery_address ? `<small>${esc(o.delivery_address).replace(/\n/g, " · ")}</small>` : ""}
					${o.external_note ? `<small class="nt">${__("Note")}: ${esc(o.external_note)}</small>` : ""}
					${o.online_waiting ? `<div class="rp-online-acc"><b>${__("Waiting for you to accept")}</b>
						<button class="rp-btn danger" data-a="online_reject">${icon("x")} ${__("Reject")}</button>
						<button class="rp-btn green" data-a="online_accept">${icon("check")} ${__("Accept and send to kitchen")}</button></div>` : ""}</div>`
				: o.customer && o.customer !== this.boot.outlet.customer ? `<div class="rp-sec" data-a="customer_profile" style="cursor:pointer">${icon("user")} ${esc(o.customer)}</div>` : ""}
				${this.guest_block ? this.guest_block(o) : ""}
				${this.cart.length ? `<div class="rp-sec">${__("New items (not sent)")}</div>` : ""}
				${this.cart
					.map(
						(l, i) => `<div class="rp-line"><button class="lx" data-a="line_x" data-i="${i}" title="${__("Remove")}">${icon("x")}</button><div class="info" data-a="edit_line" data-i="${i}"><div class="n">${esc(l.item_name)}${l.variant ? ` (${esc(l.variant)})` : ""}</div>
						<div class="s">${esc(l.mod_names || "")}${l.notes ? (l.mod_names ? " · " : "") + __("Note") + ": " + esc(l.notes) : ""}</div></div>
						<div class="rp-qty"><button data-a="qty" data-i="${i}" data-d="-1">${icon("minus")}</button><span>${l.qty}</span><button data-a="qty" data-i="${i}" data-d="1">${icon("plus")}</button></div>
						<div class="amt">${this.fmt(l.qty * l.rate)}</div></div>`
					)
					.join("")}
				${sent.length ? `<div class="rp-sec">${__("Sent to kitchen")}</div>` : ""}
				${sent
					.map(
						(r) => `<div class="rp-line ${r.voided ? "void" : ""}" ${r.voided ? "" : `data-a="sent_line" data-r="${esc(r.name)}"`}>
						<div class="info"><div class="n">${r.qty || r.void_qty} x ${esc(r.item_name)}${r.variant ? ` (${esc(r.variant)})` : ""}</div>
						<div class="s">${esc(r.modifiers || "")}${r.notes ? " · " + esc(r.notes) : ""}${r.void_qty ? ` · <span style="color:var(--rp-red)">${__("voided {0}", [r.void_qty])}</span>` : ""}</div></div>
						<span class="rp-badge ${r.voided ? "bad" : st_badge[r.kot_status] || ""}">${r.voided ? __("Void") : __(r.kot_status)}</span>
						<div class="amt">${this.fmt(r.voided ? 0 : r.qty * r.rate)}</div></div>`
					)
					.join("")}
				${!sent.length && !this.cart.length ? `<div class="rp-empty">${icon("plus")}${__("Tap dishes to add them")}</div>` : ""}
				${paid.length ? `<div class="rp-sec">${__("Paid bills")}: ${paid.map((b) => esc(b.name) + " " + this.fmt(b.payable_amount)).join(", ")}</div>` : ""}
			</div>
			<div class="rp-cart-f">
				<div class="rp-frow">${this.can("pay") ? `<button class="rp-btn sm" data-a="order_act" data-m="split" ${o.name ? "" : "disabled"}>${icon("scissors")} ${__("Split")}</button>` : ""}
					${o.order_type !== "Dine-in" ? `<button class="rp-btn sm" data-a="order_act" data-m="hold" ${o.name && o.status === "Open" ? "" : "disabled"}>${icon("pause")} ${__("Hold")}</button>` : ""}
					<div class="rp-total"><span>${__("Total")}</span><b>${this.fmt(sent_total + cart_total)}</b></div></div>
				${this.can("pay") ? `<div class="rp-pquick">${this.boot.outlet.payment_modes.slice(0, 5).map((p) => `<button data-a="pay_by" data-m="${esc(p.mode)}" ${has ? "" : "disabled"}>${icon(p.is_cash ? "package" : p.is_credit ? "user" : "card")}<span>${esc(__(p.mode))}</span></button>`).join("")}</div>` : ""}
				<div class="rp-facts"><button class="rp-btn dark" data-a="send_kot" ${this.cart.length ? "" : "disabled"}>${icon("send")} ${__("Send to kitchen")}${n_new ? ` (${n_new})` : ""}</button>
					${this.boot.outlet.auto_print_kot ? "" : `<button class="rp-btn dark" data-a="kot_print" ${this.cart.length ? "" : "disabled"}>${icon("printer")} ${__("Send & print")}</button>`}
					<button class="rp-btn" data-a="prebill" ${sent.length ? "" : "disabled"}>${icon("receipt")} ${__("Pre-bill")}</button>
					${this.can("pay") ? `<button class="rp-btn primary" data-a="pay" ${has ? "" : "disabled"}>${icon("card")} ${__("Bill & pay")}${drafts.length > 1 ? ` (${drafts.length})` : ""}</button>` : ""}</div>
			</div>`);
		// phone: the bar under the menu that opens the cart sheet
		const n_all = n_new + sent.reduce((s, r) => s + (r.voided ? 0 : r.qty || 0), 0);
		this.$root.find(".rp-mbar").html(`<span class="n">${n_all}</span><span class="l">${__("View order")}${n_new ? ` · ${__("{0} new", [n_new])}` : ""}</span><b>${this.fmt(sent_total + cart_total)}</b>${icon("chevron")}`);
	}
	a_line_x(d) {
		this.cart.splice(d.i, 1);
		this.dirty = true;
		this.render_cart();
		this.render_items();
	}
	// the buttons of the bill panel that "More" also lists
	a_order_act(d) {
		return this["m_" + d.m]();
	}
	// Dine in / Delivery / Takeaway tabs: what is on screen is saved first, then a new order of that type starts
	async a_order_type(d) {
		if (d.t === this.order.order_type) return;
		await this.keep_cart();
		if (d.t === "Dine-in") return this.go_tables();
		return this.a_new_takeaway({ t: d.t });
	}
	async a_kot_print() {
		const o = await this.save(true);
		(o.new_kots || []).forEach((k) => this.print_kot(k));
	}
	// Cash / card buttons under the bill: the payment dialog opens with that method filled in
	async a_pay_by(d) {
		this._pay_mode = d.m;
		try {
			await this.a_pay();
		} finally {
			this._pay_mode = null;
		}
	}
	a_qty(d) {
		const l = this.cart[d.i];
		l.qty += Number(d.d);
		if (l.qty <= 0) this.cart.splice(d.i, 1);
		this.dirty = true;
		this.render_cart();
		this.render_items();
	}
	a_edit_line(d) {
		const l = this.cart[d.i];
		const it = this.boot.items.find((i) => i.name === l.menu_item);
		if (it) this.item_options(it, l);
	}
	cart_payload() {
		return this.cart.map((l) => ({ menu_item: l.menu_item, variant: l.variant, modifiers: l.modifiers, qty: l.qty, notes: l.notes }));
	}
	// A new order lives only on this screen (a draft, no name) until its first dish: that dish creates
	// it on the server, so opening a table or the POS never leaves an empty order behind.
	draft_args() {
		const o = this.order;
		return { order_type: o.order_type, table: o.table, guests: o.guests, customer: o.customer, delivery_address: o.delivery_address, reservation: o.reservation };
	}
	save_args(extra = {}) {
		const args = Object.assign({ token: this.tok(), lines: this.cart_payload() }, extra);
		if (this.order.name) Object.assign(args, { order: this.order.name, version: this.order.version });
		else args.draft = this.draft_args();
		return args;
	}
	async create_if_draft() {
		if (!this.order || this.order.name || !this.cart.length || this._creating) return;
		this._creating = true;
		try {
			await this.save(false);
		} catch (e) {
			// already shown by frappe; the dish stays in the cart and goes with the next save
		} finally {
			this._creating = false;
		}
	}
	async save(send_kot) {
		const o = await this.call("save_order", this.save_args({ send_kot: send_kot ? 1 : 0 }));
		this.show_order(o);
		if (o.joined) this.toast(__("This table was just opened on another device. Your dishes were added to its order."));
		if (o.new_kots && o.new_kots.length) {
			this.toast(__("Sent {0} ticket(s) to the kitchen", [o.new_kots.length]));
			if (this.boot.outlet.auto_print_kot) o.new_kots.forEach((k) => this.print_kot(k));
		}
		return o;
	}
	async a_send_kot() {
		await this.save(true);
	}
	async a_back() {
		// an emptied cart is saved too: an order whose last unsent dish was removed is then deleted
		if (this.dirty && (this.cart.length || this.order.name)) await this.save(false);
		this.go_tables();
	}
	async a_guests() {
		const g = await this.number_prompt(__("Number of guests"), this.order.guests);
		if (g == null) return;
		const o = await this.call("save_order", this.save_args({ guests: g })); // on a draft: only the draft changes
		this.show_order(o);
	}
	async a_sent_line(d) {
		const r = this.order.items.find((x) => x.name === d.r);
		const billed = (this.order.billed_qty || {})[r.name] || 0;
		const m = this.modal({
			title: `${r.item_name}${r.variant ? " (" + r.variant + ")" : ""}`,
			body: `<p class="rp-muted">${__("Already sent to the kitchen")} · ${__(r.kot_status)}${billed ? " · " + __("{0} billed", [billed]) : ""}</p>
				<div class="rp-label">${__("Quantity to void")}</div>
				<div class="rp-opts">${Array.from({ length: Math.max(0, r.qty - billed) }, (_, i) => `<button class="rp-opt" data-q="${i + 1}">${i + 1}</button>`).join("")}</div>`,
			footer: `<button class="rp-btn" data-reprint>${icon("printer")} ${__("Reprint ticket")}</button>`,
		});
		m.$.on("click", "[data-reprint]", () => {
			m.close(true);
			if (r.kot) this.call("get_kot", { kot: r.kot }).then((k) => this.print_kot(k, true));
		});
		m.$.on("click", "[data-q]", async (e) => {
			const qty = e.currentTarget.dataset.q;
			m.close(true);
			const reason = await this.ask_reason(__("Why void {0} x {1}?", [qty, r.item_name]));
			if (!reason) return;
			let pin = "";
			if (this.boot.settings.void_needs_manager_pin) {
				try {
					pin = await this.manager_pin(__("void item"));
				} catch (err) {
					return;
				}
			}
			const o = await this.call("void_item", { token: this.tok(), order: this.order.name, version: this.order.version, row: r.name, qty, reason, manager_pin: pin });
			this.show_order(o);
			this.toast(__("Item voided"));
		});
	}
	// ------------------------------------------------------------ online orders waiting to be accepted
	// A delivery-app order lands here first, behind the delivery pill in the top bar. Nothing reaches the
	// kitchen display until someone accepts it, so the cooks never start on an order that is then rejected.
	a_online_next() {
		return this.online_panel();
	}
	// the "N to accept" button on the kitchen screen (the tickets themselves stay out of the queue)
	render_kds_waiting() {
		const n = ((this.badges || {}).online_waiting || []).length;
		this.$root.find(".rp-kwait").toggle(n > 0).find("span").text(__("{0} to accept", [n]));
	}
	async online_panel() {
		if (this._online_modal) return this.online_panel_load();
		const m = (this._online_modal = this.modal({
			title: __("Incoming delivery orders"),
			wide: true,
			body: `<div class="rp-incs"><div class="rp-empty">${__("Loading...")}</div></div>`,
			on_close: () => (this._online_modal = null),
		}));
		m.$.addClass("rp-incs-modal");
		m.$.on("click", "[data-wacc]", async (e) => {
			const $b = $(e.currentTarget).prop("disabled", true);
			await this.online_accept($b.attr("data-wacc"));
			this.online_panel_load();
		});
		m.$.on("click", "[data-wrej]", async (e) => {
			await this.online_reject(e.currentTarget.dataset.wrej);
			this.online_panel_load();
		});
		return this.online_panel_load();
	}
	async online_panel_load() {
		const m = this._online_modal;
		if (!m) return;
		let list = [];
		try {
			list = (await this.call("get_online_waiting", { token: this.tok() }, false)).waiting || [];
		} catch (e) {
			m.$.find(".rp-incs").html(`<div class="rp-empty">${__("Could not load the incoming orders.")}</div>`);
			return;
		}
		(list || []).forEach((w) => this._prompted && this._prompted.add(w.order));
		if (!list.length) {
			m.$.find(".rp-incs").html(`<div class="rp-empty">${icon("check")}${__("No delivery orders are waiting. Accepted orders are on the kitchen display.")}</div>`);
			if (this.screen === "kitchen") this.load_kitchen();
			return;
		}
		m.$.find(".rp-incs").html(list.map((w) => this.online_card(w)).join(""));
	}
	online_card(w) {
		const total = Number(w.external_total) || Number(w.net_total) || 0;
		const mins = Math.max(0, Math.round((this.now() - this.srv_ms(w.creation)) / 60000));
		const items = (w.items || []);
		const qty = items.reduce((a, i) => a + (Number(i.qty) || 0), 0);
		return `<article class="rp-inc">
			<header class="rp-inc-h">${channel_logo(w.channel || w.channel_source, "lg")}
				<div class="nm"><b>${esc(w.channel || w.channel_source || __("Online"))} <span class="rp-num">#${esc(w.display || "")}</span></b>
					<small>${esc(__(w.order_type || "Delivery"))} · ${__("{0} min ago", [mins])} · ${qty} ${__("items")}</small></div>
				<div class="amt"><b class="rp-num">${this.fmt(total)}</b>
					<span class="rp-badge ${w.external_paid ? "ok" : "warn"}">${w.external_paid ? __("Paid online") : __("Collect on delivery")}</span></div></header>
			<div class="rp-inc-items">${items.map((i) => `<div class="rp-inc-i"><span class="q">${i.qty}x</span><span class="n"><b>${esc(i.item_name)}</b>${i.variant ? ` <em>(${esc(i.variant)})</em>` : ""}
				${i.modifiers ? `<small>+ ${esc(i.modifiers)}</small>` : ""}${i.notes ? `<small class="nt">${__("Note")}: ${esc(i.notes)}</small>` : ""}</span></div>`).join("")
				|| `<div class="rp-empty">${__("No lines on this order")}</div>`}</div>
			${w.delivery_address ? `<p class="rp-inc-n">${icon("map")}${esc(String(w.delivery_address).split("\n").join(" · "))}</p>` : ""}
			${w.note ? `<p class="rp-inc-n warn">${icon("alert")}${esc(w.note)}</p>` : ""}
			<footer class="rp-inc-f"><button class="rp-btn danger big" data-wrej="${esc(w.order)}">${icon("x")} ${__("Reject")}</button>
				<button class="rp-btn green big" data-wacc="${esc(w.order)}">${icon("check")} ${__("Accept and send to kitchen")}</button></footer></article>`;
	}
	online_order_prompt(d) {
		// a delivery-app order nobody has seen yet: ring, and open the panel unless the user is mid-task
		this._prompted = this._prompted || new Set();
		if (this._prompted.has(d.order)) return;
		this._prompted.add(d.order);
		frappe.utils.play_sound && frappe.utils.play_sound("incoming-call");
		const busy = this.dirty || this.editing || this.$root.find(".rp-modal-bg").length;
		if (!busy && ["kitchen", "floor", "dashboard", "bills", "home", "invhome", "live", "hub"].includes(this.screen)) return this.online_panel();
		this.toast(__("New {0} order #{1}. Open the delivery button in the top bar to accept it.", [d.channel || __("online"), d.display || ""]));
	}
	async online_accept(order) {
		try {
			const o = await this.call("accept_online_order", { token: this.tok(), order });
			this.toast(__("Accepted. Sent to the kitchen."));
			this.load_badges();
			if (this.screen === "order" && this.order && this.order.name === order) this.show_order(o);
			return o;
		} catch (e) { /* message shown by frappe */ }
	}
	async online_reject(order) {
		const reason = await this.ask_reason(__("Reject this order?"), [__("Item not available"), __("Kitchen too busy"), __("Closing soon"), __("Cannot deliver to this address")]);
		if (!reason) return;
		try {
			await this.call("reject_online_order", { token: this.tok(), order, reason });
			this.toast(__("Order rejected. The delivery app was told."));
			this.load_badges();
			if (this.screen === "order" && this.order && this.order.name === order) this.go_tables();
		} catch (e) { /* message shown by frappe */ }
	}
	a_online_accept() {
		return this.order && this.online_accept(this.order.name);
	}
	a_online_reject() {
		return this.order && this.online_reject(this.order.name);
	}
	a_more() {
		const o = this.order;
		const draft = !o.name; // a new order nothing has been added to yet: it does not exist on the server
		const acts = [
			["customer", "user", __("Customer")],
			o.order_type === "Dine-in" ? ["transfer", "swap", __("Move to another table")] : null,
			!draft && o.order_type === "Dine-in" ? ["merge", "link", __("Merge another table into this")] : null,
			!draft && this.can("pay") ? ["split", "scissors", __("Split bill by items")] : null,
			!draft && o.order_type !== "Dine-in" && o.status === "Open" ? ["hold", "pause", __("Hold order")] : null,
			!draft ? ["reprint_kots", "printer", __("Reprint all kitchen tickets")] : null,
			// kds.py (rpos_kds.js): rush the kitchen; hand a token order over (off the customer display)
			!draft && this.can("pay") && "priority" in o ? ["rush", "flame", o.priority === "Rush" ? __("Remove rush") : __("Rush this order")] : null,
			!draft && o.token_no && !o.collected_at ? ["collect_token", "check", __("Token {0} collected", [o.token_no])] : null,
			["cancel_order", "trash", draft ? __("Discard new order") : __("Cancel order")],
		].filter(Boolean);
		const m = this.modal({
			title: __("Order options"),
			body: acts.map(([a, ic, l]) => `<button class="rp-btn block big ${a === "cancel_order" ? "danger" : ""}" style="margin-bottom:8px;justify-content:flex-start" data-m="${a}">${icon(ic)} ${l}</button>`).join(""),
		});
		m.$.on("click", "[data-m]", (e) => {
			m.close(true);
			this["m_" + e.currentTarget.dataset.m]();
		});
	}
	async m_customer() {
		const c = await this.pick_customer(false);
		if (!c) return;
		const o = await this.call("save_order", this.save_args({ customer: c }));
		this.show_order(o);
		if (this.guest_alert) this.guest_alert(c); // allergies on the guest profile (rpos_crm.js)
	}
	pick_customer(required) {
		return new Promise((resolve) => {
			const m = this.modal({
				title: required ? __("Delivery customer") : __("Customer"),
				body: `<div class="rp-searchbox">${icon("search")}<input class="rp-cs" placeholder="${__("Search by name or mobile")}"></div><div class="rp-cs-res" style="margin:10px 0"></div>
					<div class="rp-label">${__("New customer")}</div>
					<div class="rp-grid2"><input class="rp-cn" placeholder="${__("Name")}"><input class="rp-cm" placeholder="${__("Mobile")}" inputmode="tel"></div>
					<details style="margin-top:8px"><summary>${__("Business customer (B2B tax invoice with VAT number)")}</summary>
					<p class="rp-muted">${__("ZATCA needs the buyer's VAT number and national address on a standard tax invoice.")}</p>
					<div class="rp-grid2"><input class="rp-cb" data-k="vat_number" placeholder="${__("VAT number (15 digits)")}" inputmode="numeric" maxlength="15"><input class="rp-cb" data-k="cr_number" placeholder="${__("CR number")}">
					<input class="rp-cb" data-k="building_number" placeholder="${__("Building no. (4 digits)")}" maxlength="4"><input class="rp-cb" data-k="street" placeholder="${__("Street")}">
					<input class="rp-cb" data-k="district" placeholder="${__("District")}"><input class="rp-cb" data-k="city" placeholder="${__("City")}">
					<input class="rp-cb" data-k="postal_code" placeholder="${__("Postal code (5 digits)")}" maxlength="5"></div></details>`,
				footer: `<button class="rp-btn primary" data-new>${__("Create and use")}</button>`,
				on_close: () => resolve(null),
			});
			this.live_search(m.$, ".rp-cs", ".rp-cs-res", async (q) => {
				const rows = await this.call("search_customers", { txt: q }, false);
				return rows.map((r) => `<button class="rp-list-row" data-c="${esc(r.name)}"><span class="grow"><b>${esc(r.customer_name)}</b> <small>${esc(r.mobile_no || "")}</small></span></button>`).join("")
					|| `<small class="rp-muted">${q ? __("No match") : __("No customers yet")}</small>`;
			});
			m.$.on("click", "[data-c]", (e) => {
				m.close(true);
				resolve(e.currentTarget.dataset.c);
			});
			m.$.on("click", "[data-new]", async () => {
				const name = m.$.find(".rp-cn").val().trim();
				if (!name) return this.toast(__("Enter a name"));
				const args = { customer_name: name, mobile_no: m.$.find(".rp-cm").val().trim() };
				m.$.find(".rp-cb").each((i, el) => {
					if (el.value.trim()) args[el.dataset.k] = el.value.trim();
				});
				const c = await this.call("create_customer", args);
				m.close(true);
				resolve(c);
			});
		});
	}
	async pick_table(title, filter) {
		const tables = (await this.call("get_tables")).filter(filter);
		return new Promise((resolve) => {
			const m = this.modal({
				title,
				wide: true,
				body: tables.length
					? `<div class="rp-tgrid">${tables.map((t) => `<button class="rp-tcard ${this.table_state(t)}" data-t="${esc(t.name)}"><b>${esc(t.table_name)}</b><span class="m">${t.capacity} ${__("seats")}</span><span class="a">${t.current_order ? this.fmt(t.order_total) : ""}</span></button>`).join("")}</div>`
					: `<div class="rp-empty">${__("No suitable tables")}</div>`,
				on_close: () => resolve(null),
			});
			m.$.on("click", "[data-t]", (e) => {
				m.close(true);
				resolve(tables.find((t) => t.name === e.currentTarget.dataset.t));
			});
		});
	}
	async m_transfer() {
		const t = await this.pick_table(__("Move to which table?"), (x) => !x.current_order && x.status !== "Cleaning");
		if (!t) return;
		if (!this.order.name && !this.cart.length) {
			Object.assign(this.order, { table: t.name, table_name: t.table_name }); // a draft just changes table
			this.render_order();
			return this.toast(__("Moved to {0}", [t.table_name]));
		}
		if (this.dirty && this.cart.length) await this.save(false);
		const o = await this.call("transfer_table", { token: this.tok(), order: this.order.name, version: this.order.version, to_table: t.name });
		this.show_order(o);
		this.toast(__("Moved to {0}", [t.table_name]));
	}
	async m_merge() {
		const t = await this.pick_table(__("Which table's order should join this one?"), (x) => x.current_order && x.current_order !== this.order.name);
		if (!t) return;
		if (this.dirty && this.cart.length) await this.save(false);
		const o = await this.call("merge_orders", { token: this.tok(), target_order: this.order.name, source_order: t.current_order });
		this.show_order(o);
		this.toast(__("Merged table {0}", [t.table_name]));
	}
	async m_hold() {
		if (this.dirty && this.cart.length) await this.save(false);
		await this.call("hold_order", { token: this.tok(), order: this.order.name, version: this.order.version });
		this.toast(__("Order on hold"));
		this.go_tables();
	}
	async m_reprint_kots() {
		const kots = [...new Set(this.order.items.filter((r) => r.kot).map((r) => r.kot))];
		for (const k of kots) this.print_kot(await this.call("get_kot", { kot: k }), true);
	}
	async m_cancel_order() {
		if (!this.order.name) return this.go_tables(); // a draft was never saved: nothing to cancel
		const reason = await this.ask_reason(__("Why cancel this order?"), [__("Guest left"), __("Duplicate order"), __("Wrong table"), __("Test order")]);
		if (!reason) return;
		let pin = "";
		if (this.order.items.some((r) => r.kot_status !== "Pending" && !r.voided)) {
			try {
				pin = await this.manager_pin(__("cancel order"));
			} catch (e) {
				return;
			}
		}
		await this.call("cancel_order", { token: this.tok(), order: this.order.name, version: this.order.version, reason, manager_pin: pin });
		this.toast(__("Order cancelled"));
		this.go_tables();
	}

	// ------------------------------------------------------------ billing
	async ensure_sent() {
		if (!this.cart.length) return true;
		if (!(await this.confirm(__("Send the new items to the kitchen first?")))) return false;
		await this.save(true);
		return true;
	}
	// Pre-bill = a printout for the guest. It does NOT create a bill or invoice; that only happens on Pay.
	async a_prebill() {
		if (!(await this.ensure_sent())) return;
		const preview = await this.call("preview_bill", { token: this.tok(), order: this.order.name });
		this.print_bill(preview);
	}
	async get_or_make_bill(opts = {}) {
		const drafts = (this.order.bills || []).filter((b) => b.status === "Draft");
		if (drafts.length > 1 && !opts.bill) {
			const pick = await new Promise((resolve) => {
				const m = this.modal({
					title: __("Which bill?"),
					body: drafts.map((b) => `<button class="rp-list-row" data-b="${esc(b.name)}"><span class="grow">${esc(b.name)}</span><b>${this.fmt(b.payable_amount)}</b></button>`).join(""),
					on_close: () => resolve(null),
				});
				m.$.on("click", "[data-b]", (e) => {
					m.close(true);
					resolve(e.currentTarget.dataset.b);
				});
			});
			if (!pick) return null;
			opts.bill = pick;
		}
		const args = Object.assign({ token: this.tok(), order: this.order.name }, opts);
		if (!args.bill && drafts.length === 1) args.bill = drafts[0].name;
		if (args.bill) {
			const b = await this.call("get_bill", { bill: args.bill });
			Object.assign(args, {
				rows: b.items.map((i) => ({ row: i.order_item, qty: i.qty })),
				discount_type: b.discount_type,
				discount_value: b.discount_value,
				discount_reason: b.discount_reason,
				tip_amount: b.tip_amount,
				apply_service_charge: b.apply_service_charge,
			});
		}
		return this.call("make_bill", args);
	}
	async a_pay() {
		if (this.boot.settings.require_shift && !this.boot.shift) {
			this.toast(__("Open a shift first"));
			return this.a_shift();
		}
		if (!(await this.ensure_sent())) return;
		const bill = await this.get_or_make_bill();
		if (bill) this.payment_modal(bill);
	}
	async m_split() {
		if (!(await this.ensure_sent())) return;
		const billed = this.order.billed_qty || {};
		const rows = this.order.items.filter((r) => !r.voided && r.qty - (billed[r.name] || 0) > 0);
		if (!rows.length) return this.toast(__("Everything is already billed"));
		const pick = {};
		const body = () =>
			rows
				.map((r) => {
					const free = r.qty - (billed[r.name] || 0);
					return `<div class="rp-line"><div class="info"><div class="n">${esc(r.item_name)}${r.variant ? ` (${esc(r.variant)})` : ""}</div><div class="s">${__("{0} available", [free])} · ${this.fmt(r.rate)}</div></div>
					<div class="rp-qty"><button data-r="${esc(r.name)}" data-d="-1">${icon("minus")}</button><span>${pick[r.name] || 0}</span><button data-r="${esc(r.name)}" data-d="1">${icon("plus")}</button></div></div>`;
				})
				.join("");
		const m = this.modal({ title: __("Choose items for this bill"), wide: true, body: body(), footer: `<button class="rp-btn primary big" data-ok>${__("Create bill")}</button>` });
		m.$.on("click", "[data-r]", (e) => {
			const d = e.currentTarget.dataset;
			const r = rows.find((x) => x.name === d.r);
			const free = r.qty - (billed[r.name] || 0);
			pick[d.r] = Math.min(free, Math.max(0, (pick[d.r] || 0) + Number(d.d)));
			m.$.find(".rp-modal-b").html(body());
		});
		m.$.on("click", "[data-ok]", async () => {
			const sel = Object.entries(pick).filter(([, q]) => q > 0).map(([row, qty]) => ({ row, qty }));
			if (!sel.length) return this.toast(__("Pick at least one item"));
			m.close(true);
			const bill = await this.call("make_bill", { token: this.tok(), order: this.order.name, rows: sel });
			await this.load_order(this.order.name, false);
			this.payment_modal(bill);
		});
	}
	payment_modal(bill) {
		// a reservation deposit held for the guest is one more method, capped at what is left (reservations.py)
		const modes = bill.deposit ? [...this.boot.outlet.payment_modes, { mode: bill.deposit.mode, is_cash: 0, is_credit: 0, max: bill.deposit.available }]
			: this.boot.outlet.payment_modes;
		if (bill.deposit) this.toast(__("This guest has a deposit of {0} to use", [this.fmt(bill.deposit.available)]));
		const key = frappe.utils.get_random(16);
		const paid = {}; // mode -> amount (only the methods the guest uses)
		const refs = {};
		const term = { apr: {}, l4: {} }; // card terminal approval code / last 4 per method (rpos_cash.js)
		let split_n = 0;
		const cash = modes.find((p) => p.is_cash);
		// paid on the delivery app: preselect the "paid online" method for the full amount
		const online = this.order && this.order.name === bill.order && this.order.external_paid ? this.order : null;
		const online_mode = online && modes.find((p) => p.mode === this.boot.outlet.online_payment_mode);
		const first = online_mode || modes.find((p) => p.mode === this._pay_mode);
		if (first) paid[first.mode] = Math.round(bill.payable_amount * 100) / 100;
		const r2 = (v) => Math.round((Number(v) || 0) * 100) / 100;
		const total_paid = () => r2(Object.values(paid).reduce((s, v) => s + (Number(v) || 0), 0));
		const mode_icon = (p) => icon(p.is_cash ? "package" : p.is_credit ? "user" : "card");
		const sum_html = (b) => {
			const qty = b.items.reduce((s, i) => s + (Number(i.qty) || 0), 0);
			return `
			<div class="rp-psum-h"><span class="ic">${icon(b.order_type === "Dine-in" ? "layout" : b.order_type === "Delivery" ? "truck" : "bag")}</span>
				<span><b>${esc(b.table_name || __(b.order_type))}</b><small>${__("{0} items · {1} qty", [b.items.length, format_number(qty, null, 0)])}</small></span></div>
			<div class="rp-psum-items">${b.items.map((i) => `<div><span class="q">${format_number(i.qty, null, Number.isInteger(Number(i.qty)) ? 0 : 2)}</span>
				<span class="n">${esc(i.item_name)}<small>${this.fmt(i.rate)}</small></span><b>${this.fmt(i.amount)}</b></div>`).join("")}</div>
			<div class="rp-psum-tot">
				<div><span>${__("Subtotal")}</span><span>${this.fmt(b.net_total)}</span></div>
				${b.discount_amount ? `<div class="disc"><span>${__("Discount")}${b.discount_reason ? ` · ${esc(b.discount_reason)}` : ""}</span><span>-${this.fmt(b.discount_amount)}</span></div>` : ""}
				${(b.taxes || []).map((t) => `<div class="tax"><span>${esc(t.description)}</span><span>${this.fmt(t.tax_amount)}</span></div>`).join("")}
				${b.rounding_adjustment ? `<div><span>${__("Round off")}</span><span>${this.fmt(b.rounding_adjustment)}</span></div>` : ""}
				<div class="gt"><span>${__("Total")}</span><span>${this.fmt(b.payable_amount)}</span></div>
				${this.loyalty_block ? this.loyalty_block(b) : ""}
			</div>
			<div class="rp-psum-act">
				${b.coupon_code ? "" : `<button class="rp-btn sm ${b.discount_amount ? "on" : ""}" data-disc>${icon("percent")} ${b.discount_amount ? __("Change discount") : __("Discount")}</button>`}
				${this.coupon_btn ? this.coupon_btn(b) : ""}
				${this.boot.outlet.has_tip_account ? `<button class="rp-btn sm ${b.tip_amount ? "on" : ""}" data-tip>${icon("gift")} ${__("Tip")}</button>` : ""}
				${b.order_type === "Dine-in" && this.boot.outlet.service_charge_percent ? `<button class="rp-btn sm ${b.apply_service_charge ? "on" : ""}" data-svc>${__("Service charge")}</button>` : ""}
				<button class="rp-btn sm" data-print>${icon("printer")} ${__("Print bill")}</button>
			</div>`;
		};
		const status_html = (b) => {
			const got = total_paid();
			const bal = r2(b.payable_amount - got);
			return `<div class="rp-pstat ${bal > 0 ? "due" : bal < 0 ? "change" : "ok"}">
				<div><small>${__("Received")}</small><b>${this.fmt(got)}</b></div>
				<div class="big"><small>${bal > 0 ? __("Still to pay") : bal < 0 ? __("Give change") : __("Fully paid")}</small><b>${bal === 0 ? icon("check") : this.fmt(Math.abs(bal))}</b></div></div>`;
		};
		const pay_html = (b) => {
			const due = r2(b.payable_amount);
			// cash shortcuts start from what cash still has to cover after the other methods
			const cash_due = cash ? Math.max(0, r2(due - modes.filter((p) => p !== cash && p.mode in paid).reduce((t, p) => t + (Number(paid[p.mode]) || 0), 0))) : 0;
			const quick = cash ? [cash_due, ...[10, 20, 50, 100, 200, 500].filter((x) => x > cash_due).slice(0, 4)] : [];
			const used = modes.filter((p) => p.mode in paid);
			return `
				<div class="rp-label">${__("How is the guest paying?")}</div>
				<div class="rp-ptiles">${modes.map((p) => `<button class="rp-ptile ${p.mode in paid ? "on" : ""}" data-fill="${esc(p.mode)}">${mode_icon(p)}<span>${esc(p.mode)}</span>
					${p.mode in paid && Number(paid[p.mode]) ? `<em>${this.fmt(paid[p.mode])}</em>` : ""}</button>`).join("")}</div>
				${this.moyasar_buttons ? this.moyasar_buttons(b) : ""}
				<div class="rp-plines">${used.length ? used.map((p) => `<div class="rp-pline"><span class="nm">${mode_icon(p)} ${esc(p.mode)}</span>
					<input class="rp-input amt" type="number" inputmode="decimal" step="0.01" min="0" data-amt="${esc(p.mode)}" value="${esc(paid[p.mode] ?? "")}" placeholder="0.00">
					${p.terminal_provider && this.terminal_inputs ? this.terminal_inputs(p, term)
						: !p.is_cash && !p.is_credit ? `<input class="rp-input ref" data-ref="${esc(p.mode)}" value="${esc(refs[p.mode] || "")}" placeholder="${__("Reference / last 4")}">` : ""}
					<button class="rp-btn sm ghost icon" data-rm="${esc(p.mode)}" title="${__("Remove")}">${icon("x")}</button></div>`).join("")
					: `<p class="rp-phint">${__("Tap a payment method. It fills in the amount still to pay; change it for a split payment.")}</p>`}</div>
				${cash && cash.mode in paid ? `<div class="rp-label">${__("Cash received")}</div><div class="rp-quick">${quick.map((q, i) => `<button class="rp-btn sm" data-cash="${q}">${i === 0 ? __("Exact") + " · " : ""}${this.fmt(q)}</button>`).join("")}</div>` : ""}
				<div class="rp-psplit"><span>${__("Split equally")}</span>${[2, 3, 4, 5, 6].map((n) => `<button class="rp-btn sm ${split_n === n ? "on" : ""}" data-split="${n}">${n}</button>`).join("")}
					${split_n ? `<b>${__("{0} each", [this.fmt(due / split_n)])}</b>` : ""}</div>
				<div class="rp-pstat-w">${status_html(b)}</div>`;
		};
		let b = bill;
		const charge_label = () => {
			const bal = r2(b.payable_amount - total_paid());
			return bal > 0 ? `${__("Still to pay")} ${this.fmt(bal)}` : `${icon("check")} ${__("Charge {0}", [this.fmt(b.payable_amount)])}`;
		};
		const m = this.modal({
			title: __("Payment · {0}", [b.table_name || __(b.order_type)]),
			xwide: true,
			body: `${online ? `<div class="rp-balance ok" style="margin:0 0 14px;font-size:15px">${__("Paid online on {0} (order #{1}). Confirm to close the bill.", [esc(online.channel_name || ""), esc(online.channel_display_id || "")])}</div>` : ""}
				<div class="rp-pay2"><div class="rp-psum">${sum_html(b)}</div><div class="rp-ppay">${pay_html(b)}</div></div>`,
			footer: `<span class="rp-muted grow">${esc(b.name)}</span><button class="rp-btn" data-x>${__("Cancel")}</button>
				<button class="rp-btn green big rp-charge" data-settle style="min-width:260px">${charge_label()}</button>`,
			// closed without paying: throw the draft away so no bill is left behind
			on_close: () => {
				this.call("cancel_draft_bill", { token: this.tok(), bill: b.name }, false)
					.then((o) => this.order && this.order.name === o.name && this.show_order(o))
					.catch(() => {});
			},
		});
		const sync = () => {
			m.$.find(".rp-pstat-w").html(status_html(b));
			const ready = r2(b.payable_amount - total_paid()) <= 0 && total_paid() > 0;
			m.$.find(".rp-charge").html(charge_label()).prop("disabled", !ready);
			m.$.find(".rp-ptile").each((i, el) => {
				const v = paid[el.dataset.fill];
				$(el).find("em").remove();
				if (Number(v)) $(el).append(`<em>${this.fmt(v)}</em>`);
			});
		};
		const redraw = (focus) => {
			m.$.find(".rp-psum").html(sum_html(b));
			m.$.find(".rp-ppay").html(pay_html(b));
			sync();
			if (focus) m.$.find(`[data-amt="${CSS.escape(focus)}"]`).trigger("focus").trigger("select");
		};
		const refresh = async (extra) => {
			const due = r2(b.payable_amount);
			b = await this.call("make_bill", Object.assign({
				token: this.tok(), order: b.order, bill: b.name, discount_type: b.discount_type, discount_value: b.discount_value,
				discount_reason: b.discount_reason, tip_amount: b.tip_amount, apply_service_charge: b.apply_service_charge,
				rows: b.items.map((i) => ({ row: i.order_item, qty: i.qty })),
			}, extra));
			// one method covering the whole bill follows a new discount, tip or service charge
			const [only, ...more] = Object.keys(paid);
			if (only && !more.length && r2(paid[only]) === due) paid[only] = r2(b.payable_amount);
			redraw();
		};
		sync();
		m.$.on("input", "[data-amt]", (e) => {
			paid[e.target.dataset.amt] = e.target.value;
			sync();
		});
		m.$.on("input", "[data-ref]", (e) => (refs[e.target.dataset.ref] = e.target.value));
		m.$.on("input", "[data-apr]", (e) => (term.apr[e.target.dataset.apr] = e.target.value));
		m.$.on("input", "[data-l4]", (e) => (term.l4[e.target.dataset.l4] = e.target.value));
		m.$.on("click", "[data-fill]", (e) => {
			const mode = e.currentTarget.dataset.fill;
			if (!(mode in paid)) {
				const other = Object.entries(paid).filter(([k]) => k !== mode).reduce((s, [, v]) => s + (Number(v) || 0), 0);
				paid[mode] = Math.max(0, r2(b.payable_amount - other));
			}
			redraw(mode);
		});
		m.$.on("click", "[data-rm]", (e) => {
			delete paid[e.currentTarget.dataset.rm];
			delete refs[e.currentTarget.dataset.rm];
			delete term.apr[e.currentTarget.dataset.rm];
			delete term.l4[e.currentTarget.dataset.rm];
			redraw();
		});
		m.$.on("click", "[data-cash]", (e) => {
			// cash tendered: other methods keep their amounts, cash covers the rest (and may give change)
			paid[cash.mode] = Number(e.currentTarget.dataset.cash);
			redraw();
		});
		m.$.on("click", "[data-split]", (e) => {
			split_n = split_n === Number(e.currentTarget.dataset.split) ? 0 : Number(e.currentTarget.dataset.split);
			redraw();
		});
		m.$.on("click", "[data-print]", () => {
			this.print_bill(b);
			this.call("bill_printed", { token: this.tok(), bill: b.name }, false);
		});
		m.$.on("click", "[data-svc]", () => refresh({ apply_service_charge: b.apply_service_charge ? 0 : 1 }));
		m.$.on("click", "[data-tip]", async () => {
			const t = await this.number_prompt(__("Tip amount"), b.tip_amount);
			if (t != null) refresh({ tip_amount: t });
		});
		m.$.on("click", "[data-disc]", () => this.discount_modal(b, (vals) => refresh(vals)));
		// braces matter: returning false from a jQuery handler blocks the key, so only Enter is acted on here
		m.$.on("keydown", "[data-amt], [data-ref], [data-apr], [data-l4]", (e) => {
			if (e.key === "Enter") m.$.find(".rp-charge:not([disabled])").trigger("click");
		});
		m.$.on("click", "[data-settle]", async () => {
			const payments = modes
				.filter((p) => Number(paid[p.mode]) > 0)
				.map((p) => ({ mode_of_payment: p.mode, amount: Number(paid[p.mode]), reference: refs[p.mode] || "",
					approval_code: term.apr[p.mode] || "", card_last4: term.l4[p.mode] || "" }));
			if (!payments.length) return this.toast(__("Choose how the guest is paying"));
			const no_code = this.terminal_missing ? this.terminal_missing(modes, paid, term) : [];
			if (no_code.length) return this.toast(__("Enter the approval code from the terminal slip: {0}", [no_code.join(", ")]));
			const res = await this.call("settle_bill", { token: this.tok(), bill: b.name, payments, idempotency_key: key });
			m.close(true);
			// navigate first: a screen change redraws the app and would remove the receipt dialog
			if (res.order.status === "Paid") await this.go_tables();
			else this.show_order(res.order);
			this.receipt_preview(res.bill, res.change);
		});
		// card gateway (rpos_moyasar.js): hands the draft bill over to the Moyasar card / QR flow
		if (this.loyalty_bind) this.loyalty_bind(m, () => b, refresh); // loyalty points (rpos_guest.js)
		if (this.coupon_bind) this.coupon_bind(m, () => b, refresh); // coupons and vouchers (rpos_crm.js)
		if (this.moyasar_bind) this.moyasar_bind(m, () => b);
	}
	discount_modal(b, apply) {
		let type = b.discount_type || "Percent";
		let reason = b.discount_reason || this.boot.discount_reasons[0];
		const m = this.modal({
			title: __("Discount"),
			body: `<div class="rp-opts"><button class="rp-opt" data-t="Percent">%</button><button class="rp-opt" data-t="Amount">${__("Flat amount")}</button></div>
				<div class="rp-opts">${[5, 10, 15, 20, 25, 50].map((v) => `<button class="rp-opt" data-v="${v}">${v}</button>`).join("")}</div>
				<input type="number" class="rp-dv" value="${b.discount_value || ""}" inputmode="decimal" placeholder="${__("Value")}">
				<div class="rp-label" style="margin-top:12px">${__("Reason")}</div>
				<div class="rp-opts">${this.boot.discount_reasons.map((r) => `<button class="rp-opt" data-r="${esc(r)}">${esc(r)}</button>`).join("")}</div>
				<p class="rp-muted" style="font-size:13px">${__("Discounts above {0}% need manager approval.", [this.boot.settings.max_discount_without_pin || 0])}</p>`,
			footer: `<button class="rp-btn" data-clear>${__("Remove discount")}</button><button class="rp-btn primary" data-ok>${__("Apply")}</button>`,
		});
		const mark = () => {
			m.$.find("[data-t]").each((i, el) => { el.classList.toggle("on", el.dataset.t === type); });
			m.$.find("[data-r]").each((i, el) => { el.classList.toggle("on", el.dataset.r === reason); });
		};
		mark();
		m.$.on("click", "[data-t]", (e) => ((type = e.currentTarget.dataset.t), mark()));
		m.$.on("click", "[data-r]", (e) => ((reason = e.currentTarget.dataset.r), mark()));
		m.$.on("click", "[data-v]", (e) => m.$.find(".rp-dv").val(e.currentTarget.dataset.v));
		m.$.on("click", "[data-clear]", () => {
			m.close(true);
			apply({ discount_type: "", discount_value: 0, discount_reason: "" });
		});
		m.$.on("click", "[data-ok]", async () => {
			const value = Number(m.$.find(".rp-dv").val());
			if (!value) return this.toast(__("Enter a value"));
			const pct = type === "Percent" ? value : (value / b.net_total) * 100;
			let pin = "";
			if (pct > (this.boot.settings.max_discount_without_pin || 0)) {
				try {
					pin = await this.manager_pin(__("discount"));
				} catch (e) {
					return;
				}
			}
			m.close(true);
			apply({ discount_type: type, discount_value: value, discount_reason: reason, manager_pin: pin });
		});
	}

	// ------------------------------------------------------------ bills screen (Cashier, Manager, Admin)
	async go_bills() {
		const $c = this.shell("bills", __("Bills"), this.outlet_sub(),
			"");
		$c.html(`<div class="rp-scroll rp-pad" style="flex:1">
			<div class="rp-card" style="margin-bottom:14px"><div class="rp-card-h"><h3>${__("Pending bills")} <span class="rp-badge warn rp-pn"></span></h3>
				<div class="acts"><div class="rp-searchbox" style="width:240px">${icon("search")}<input class="rp-input rp-pq" placeholder="${__("Filter by order, table")}"></div></div></div>
				<div class="rp-pend"></div></div>
			<div class="rp-card"><div class="rp-card-h"><h3>${__("Recent paid bills")}</h3>
			<div class="acts"><div class="rp-searchbox" style="width:240px">${icon("search")}<input class="rp-input rp-bq" placeholder="${__("Filter by bill, table")}"></div></div></div>
			<div class="rp-bills"></div></div></div>`);
		// unpaid table, takeaway and delivery orders: anything with dishes on it still waits for payment
		const [open, rows] = await Promise.all([this.call("get_active_orders", {}, false), this.call("recent_bills", { limit: 100 }, false)]);
		const pending = (open || []).filter((r) => r.net_total > 0 && !r.external_paid);
		const draw_pending = (q = "") => {
			const f = pending.filter((r) => !q || `${r.name} ${r.table_name || ""} ${r.order_type} ${r.customer || ""}`.toLowerCase().includes(q.toLowerCase()));
			$c.find(".rp-pn").text(pending.length || "").toggle(!!pending.length);
			$c.find(".rp-pend").html(f.length
				? `<table class="rp-tbl"><thead><tr><th>${__("Order")}</th><th>${__("Table / type")}</th><th>${__("Started")}</th><th>${__("Status")}</th><th class="r">${__("Amount")}</th><th></th></tr></thead><tbody>
					${f.map((r) => `<tr><td><b>${esc(r.name)}</b></td><td>${esc(r.table_name || __(r.order_type) || "")}${r.customer ? `<div class="rp-muted">${esc(r.customer)}</div>` : ""}</td>
						<td>${esc(frappe.datetime.prettyDate(r.creation))}</td>
						<td><span class="rp-badge warn">${__("Pending")}</span>${r.status === "Billed" ? ` <span class="rp-badge info">${__("Bill printed")}</span>` : r.status === "On Hold" ? ` <span class="rp-badge">${__("On hold")}</span>` : ""}</td>
						<td class="r"><b>${this.fmt(r.net_total)}</b></td>
						<td class="r"><button class="rp-btn sm" data-po="${esc(r.name)}">${icon("bag")} ${__("Open")}</button>
						<button class="rp-btn sm gold" data-pay="${esc(r.name)}">${icon("card")} ${__("Pay")}</button></td></tr>`).join("")}</tbody></table>`
				: `<div class="rp-empty">${icon("receipt")}${__("No pending bills")}</div>`);
		};
		const draw = (q = "") => {
			const f = rows.filter((r) => !q || `${r.name} ${r.table_name} ${r.sales_invoice}`.toLowerCase().includes(q.toLowerCase()));
			$c.find(".rp-bills").html(f.length
				? `<table class="rp-tbl"><thead><tr><th>${__("Bill")}</th><th>${__("Table / type")}</th><th>${__("Time")}</th><th>${__("Invoice")}</th><th class="r">${__("Amount")}</th><th></th></tr></thead><tbody>
					${f.map((r) => `<tr><td><b>${esc(r.name)}</b></td><td>${esc(r.table_name || r.order_type || "")}</td><td>${esc(this.d(r.posting_date))} ${esc((r.posting_time || "").slice(0, 5))}</td>
						<td class="rp-muted">${esc(r.sales_invoice || "")}</td><td class="r"><b>${this.fmt(r.payable_amount)}</b>${r.refunded_amount ? `<br><span class="rp-badge ${r.status === "Refunded" ? "bad" : "warn"}">${__("Refunded")} ${this.fmt(r.refunded_amount)}</span>` : ""}</td>
						<td class="r"><button class="rp-btn sm" data-b="${esc(r.name)}">${icon("printer")} ${__("Reprint")}</button>
						${r.status === "Paid" && r.sales_invoice ? `<button class="rp-btn sm danger" data-rf="${esc(r.name)}">${icon("back")} ${__("Refund")}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
				: `<div class="rp-empty">${icon("receipt")}${__("No bills yet")}</div>`);
		};
		draw_pending();
		draw();
		$c.on("input", ".rp-pq", (e) => draw_pending(e.target.value));
		$c.on("input", ".rp-bq", (e) => draw(e.target.value));
		$c.on("click", "[data-po]", (e) => this.load_order(e.currentTarget.dataset.po));
		// Pay: open the order (as from the floor) and go straight to the payment screen
		$c.on("click", "[data-pay]", async (e) => {
			await this.load_order(e.currentTarget.dataset.pay);
			this.a_pay();
		});
		$c.on("click", "[data-rf]", (e) => this.refund_dialog(e.currentTarget.dataset.rf, () => this.go_bills()));
		$c.on("click", "[data-b]", async (e) => {
			const name = e.currentTarget.dataset.b;
			let pin = "";
			if (this.boot.settings.reprint_needs_manager_pin) {
				try {
					pin = await this.manager_pin(__("reprint bill"));
				} catch (err) {
					return;
				}
			}
			await this.call("bill_printed", { token: this.tok(), bill: name, reprint: 1, manager_pin: pin });
			this.print_bill(await this.call("get_bill", { bill: name }), true);
		});
	}

	// ------------------------------------------------------------ shift
	// a_shift (shift open / close with drawer count) and shift_html live in rpos_cash.js
	async a_availability() {
		const items = this.boot.items;
		const m = this.modal({
			title: __("Menu availability"),
			wide: true,
			body: `<div class="rp-searchbox" style="margin-bottom:10px">${icon("search")}<input class="rp-af" placeholder="${__("Search")}"></div><div class="rp-al"></div>`,
		});
		const draw = (q = "") =>
			m.$.find(".rp-al").html(
				items
					.filter((i) => i.item_name.toLowerCase().includes(q.toLowerCase()))
					.map((i) => `<button class="rp-list-row" data-i="${esc(i.name)}"><span class="grow">${esc(i.item_name)} ${i.item_name_ar ? `<small class="ar">${esc(i.item_name_ar)}</small>` : ""}</span><span class="rp-badge ${i.available ? "ok" : "bad"}">${i.available ? __("Available") : __("Sold out")}</span></button>`)
					.join("")
			);
		draw();
		m.$.on("input", ".rp-af", (e) => draw(e.target.value));
		m.$.on("click", "[data-i]", async (e) => {
			const it = items.find((i) => i.name === e.currentTarget.dataset.i);
			await this.call("toggle_item_availability", { token: this.tok(), menu_item: it.name, available: it.available ? 0 : 1 }, false);
			it.available = it.available ? 0 : 1;
			draw(m.$.find(".rp-af").val());
		});
	}

	// ------------------------------------------------------------ printing (browser print: works with any thermal printer driver)
	print_html(html, css = "") {
		// rpos_kds.js may send it to the till's printer through QZ Tray instead of the dialog
		return this.print_html_routed ? this.print_html_routed(html, css) : this.print_html_dialog(html, css);
	}
	print_html_dialog(html, css = "") {
		const w = this.boot.outlet.print_width === "58mm" ? "58mm" : "80mm";
		const frame = document.createElement("iframe");
		frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0";
		document.body.appendChild(frame);
		const doc = frame.contentWindow.document;
		doc.open();
		doc.write(`<html><head><meta charset="utf-8"><style>
			@page { size: ${w} auto; margin: 0; }
			body { width: ${w}; margin: 0; padding: 3mm; box-sizing: border-box; font: 12px/1.35 "Courier New", "Tahoma", monospace; color: #000; }
			h1 { font-size: 16px; margin: 0 0 2px; text-align: center; } .c { text-align: center; } .r { text-align: right; } .ar { direction: rtl; font-family: Tahoma, Arial, sans-serif; }
			table { width: 100%; border-collapse: collapse; } td { vertical-align: top; padding: 1px 0; }
			hr { border: 0; border-top: 1px dashed #000; margin: 4px 0; } .big { font-size: 15px; font-weight: bold; }
			.kq { font-size: 16px; font-weight: bold; width: 28px; } .kn { font-size: 15px; font-weight: bold; }
			${css}
		</style></head><body>${html}</body></html>`);
		doc.close();
		setTimeout(() => {
			frame.contentWindow.focus();
			frame.contentWindow.print();
			setTimeout(() => frame.remove(), 1500);
		}, 250);
	}
	print_bill(b, reprint) {
		return this.print_bill_browser(b, reprint);
	}
	print_kot(k, reprint) {
		return this.print_kot_browser(k, reprint);
	}
	print_bill_browser(b, reprint) {
		// same layout as the on-screen receipt (see receipt_html in rpos_ops.js)
		this.print_html(`<div class="rc">${this.receipt_html(b, reprint)}</div>`, window.RP_RECEIPT_CSS || "");
	}
	print_kot_browser(k, reprint) {
		this.print_html(`
			<div class="c big">${__("KITCHEN ORDER")} ${reprint ? "(" + __("REPRINT") + ")" : ""}</div>
			<div class="c">${__("Not a bill")}</div>${k.priority ? `<div class="c big">*** ${__("RUSH")} ***</div>` : ""}${k.token_no ? `<div class="c big">${__("Token")} ${k.token_no}</div>` : ""}
			<div class="c big">${esc(k.station || "")}</div><hr>
			<table><tr><td class="big">${esc(k.table_name || k.order_type)}</td><td class="r">#${esc(k.name)}</td></tr>
			<tr><td>${__("Round")} ${k.round_no} · ${esc(k.waiter_name || "")}</td><td class="r">${esc(String(k.creation || "").slice(11, 16))}</td></tr></table><hr>
			<table>${k.items.map((i) => `<tr><td class="kq">${i.voided ? "X" : i.qty}</td><td><span class="kn">${i.voided ? "<s>" : ""}${esc(i.item_name)}${i.variant ? " (" + esc(i.variant) + ")" : ""}${i.voided ? "</s> " + __("CANCEL") : ""}</span>
				${i.modifiers ? `<br>+ ${esc(i.modifiers)}` : ""}${i.notes ? `<br>** ${esc(i.notes)}` : ""}</td></tr>`).join("")}</table><hr>`);
		this.call("kot_printed", { token: this.tok(), kot: k.name, reprint: reprint ? 1 : 0 }, false).catch(() => {});
	}
}
