"""ZATCA Phase 2 (Fatoora) onboarding from the POS back office, on top of the KSA Compliance app.

The steps are ZATCA's, done with the KSA Compliance app's own functions (no copy of its logic):

	1. Seller details   company VAT number, CR, national address -> Address + "ZATCA Business Settings" (not enabled yet)
	2. ZATCA CLI        downloads ZATCA's signing tool and a Java runtime into sites/zatca (once per server)
	3. Compliance CSID  CSR + the one-time password (OTP) from the Fatoora portal -> compliance certificate
	4. Compliance check simplified and standard invoice, credit note and debit note sent to ZATCA's compliance API
	5. Production CSID  the same OTP flow again -> production certificate
	6. Enable           from now on every Sales Invoice is signed on submit; B2C (simplified) invoices are REPORTED
	                    and B2B (standard) invoices are CLEARED by ZATCA, live, with an hourly retry of anything pending
	                    (ZATCA allows reporting up to 24 hours after the sale)

Servers: "Sandbox" (developer portal, OTP 123345, any well-formed VAT number), "Simulation" (the real Fatoora
simulation portal, real VAT number) and "Production". Onboard a new EGS unit on each.
"""

import uuid
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime

from restaurant_pos.api import ADMIN, _as_system, _json, _log, _outlet, _staff
from restaurant_pos.ksa import coa, receipt

ZBS = "ZATCA Business Settings"
TEST_BUYER = "ZATCA Compliance Test Buyer"
CACHE = "rpos_zatca_compliance_result"


def installed():
	return bool(frappe.db.exists("DocType", ZBS))


def settings_name(company):
	if not installed():
		return None
	return frappe.db.get_value(ZBS, {"company": company, "status": ["!=", "Revoked"]}, "name", order_by="creation desc")


def _settings(company):
	name = settings_name(company)
	return frappe.get_doc(ZBS, name) if name else None


# --------------------------------------------------------------------------- state
def zatca_state(company):
	s = _settings(company)
	if not s:
		return {"installed": installed(), "settings": None, "step": 1}
	result = frappe.cache.hget(CACHE, s.name)
	steps = {
		"details": bool(s.vat_registration_number and s.company_address),
		"cli": bool(s.zatca_cli_path and s.java_home),
		"compliance_csid": bool(s.compliance_request_id),
		"compliance_check": bool(result and result.get("ok")),
		"production_csid": bool(s.production_request_id),
		"enabled": bool(s.enable_zatca_integration),
	}
	step = next((i + 1 for i, (k, v) in enumerate(steps.items()) if not v), 7)
	since = add_to_date(now_datetime(), hours=-24)
	counts = {}
	if frappe.db.exists("DocType", "Sales Invoice Additional Fields"):
		for r in frappe.db.sql("""select f.integration_status st, count(*) n from `tabSales Invoice Additional Fields` f
			join `tabSales Invoice` si on si.name=f.sales_invoice where si.company=%s and f.is_latest=1 group by f.integration_status""",
							   company, as_dict=True):
			counts[r.st or "-"] = r.n
		late = frappe.db.sql("""select count(*) from `tabSales Invoice Additional Fields` f join `tabSales Invoice` si on si.name=f.sales_invoice
			where si.company=%s and f.is_latest=1 and f.integration_status in ('Ready For Batch','Resend','Rejected')
			and f.creation < %s""", (company, since))[0][0]
	else:
		late = 0
	return {
		"installed": True,
		"settings": s.name,
		"server": s.fatoora_server,
		"mode": s.type_of_business_transactions,
		"sync": s.sync_with_zatca,
		"seller_name": s.seller_name,
		"vat": s.vat_registration_number,
		"cr": next((r.value for r in s.other_ids if r.type_code == "CRN"), None),
		"address": {"building": s.building_number, "street": s.street, "district": s.district, "city": s.city,
					"postal": s.postal_code, "additional": s.additional_street},
		"unit": s.company_unit,
		"serial": s.company_unit_serial,
		"steps": steps,
		"step": step,
		"compliance_result": result,
		"invoices": counts,
		"late_24h": late,
	}


# --------------------------------------------------------------------------- 1. seller details
def save_details(company, d, outlet=None):
	"""Create or update the company address and ZATCA Business Settings (integration stays off until step 6)."""
	vat = receipt.validate_vat(d.get("vat"))
	if not vat:
		frappe.throw(_("Enter the company's VAT number"))
	a = frappe._dict(d.get("address") or {})
	for key, label in (("building", _("building number")), ("street", _("street")), ("district", _("district")),
					   ("city", _("city")), ("postal", _("postal code"))):
		if not (a.get(key) or "").strip():
			frappe.throw(_("Enter the {0} of the national address").format(label))
	if len(a.building.strip()) != 4 or not a.building.strip().isdigit():
		frappe.throw(_("The building number has 4 digits"))
	if len(a.postal.strip()) != 5 or not a.postal.strip().isdigit():
		frappe.throw(_("The postal code has 5 digits"))
	cr = (d.get("cr") or "").strip()
	if not cr:
		frappe.throw(_("Enter the Commercial Registration (CR) number"))
	seller_name = (d.get("seller_name") or company).strip()
	server = d.get("server") or "Sandbox"
	if server not in ("Sandbox", "Simulation", "Production"):
		frappe.throw(_("Choose the ZATCA server"))

	address = _company_address(company, seller_name, a)
	frappe.db.set_value("Company", company, "tax_id", vat)
	for name in frappe.get_all("RPOS Outlet", filters={"company": company}, pluck="name"):
		frappe.db.set_value("RPOS Outlet", name, {"vat_number": vat, "cr_number": cr})

	s = _settings(company)
	if s and s.production_request_id and (s.fatoora_server != server or s.vat_registration_number != vat):
		frappe.throw(_("This unit is already onboarded on {0}. Revoke it in the ZATCA app (desk) to onboard again").format(s.fatoora_server))
	s = s or frappe.new_doc(ZBS)
	s.update({
		"company": company, "company_address": address, "currency": frappe.get_cached_value("Company", company, "default_currency"),
		"country": "Saudi Arabia", "country_code": "SA", "seller_name": seller_name, "vat_registration_number": vat,
		"building_number": a.building.strip(), "street": a.street.strip(), "district": a.district.strip(), "city": a.city.strip(),
		"postal_code": a.postal.strip(), "additional_street": (a.get("additional") or "").strip() or None,
		"type_of_business_transactions": d.get("mode") or "Let the system decide (both)",
		"sync_with_zatca": "Live", "fatoora_server": server, "cli_setup": s.cli_setup or "Automatic",
		"company_unit": (d.get("unit") or outlet or "Main Branch").strip()[:60],
		"company_unit_serial": s.company_unit_serial or f"1-RestaurantPOS|2-ERPNext16|3-{uuid.uuid4()}",
		"company_category": (d.get("category") or "Restaurant").strip(),
		"validate_generated_xml": 1, "automatic_vat_account_configuration": 0, "enable_branch_configuration": 0,
	})
	s.set("other_ids", [r for r in s.other_ids if r.type_code != "CRN"])
	s.append("other_ids", {"type_name": "Commercial Registration Number", "type_code": "CRN", "value": cr})
	if not s.zatca_cli_path:
		_reuse_cli(s)
	s.flags.ignore_permissions = True
	s.save()
	coa.ensure(company)  # the tax category ZATCA needs on the sales template
	return s.name


def _company_address(company, title, a):
	name = frappe.db.get_value("Dynamic Link", {"link_doctype": "Company", "link_name": company, "parenttype": "Address"}, "parent")
	doc = frappe.get_doc("Address", name) if name else frappe.new_doc("Address")
	doc.update({"address_title": title, "address_type": "Billing", "address_line1": a.street.strip(),
				"address_line2": (a.get("additional") or "").strip() or None, "city": a.city.strip(), "pincode": a.postal.strip(),
				"country": "Saudi Arabia", "is_your_company_address": 1})
	meta = frappe.get_meta("Address")
	if meta.has_field("custom_building_number"):
		doc.custom_building_number = a.building.strip()
	if meta.has_field("custom_area"):
		doc.custom_area = a.district.strip()
	if not name:
		doc.append("links", {"link_doctype": "Company", "link_name": company})
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


def _reuse_cli(s):
	"""Another company on this site already has the CLI: use the same install."""
	other = frappe.db.get_value(ZBS, {"zatca_cli_path": ["is", "set"], "java_home": ["is", "set"]}, ["zatca_cli_path", "java_home"], as_dict=True)
	if other:
		s.zatca_cli_path, s.java_home = other.zatca_cli_path, other.java_home


# --------------------------------------------------------------------------- 2-6
def setup_cli(company):
	from ksa_compliance import zatca_cli

	s = _settings(company)
	if not s:
		frappe.throw(_("Save the seller details first"))
	res = zatca_cli.setup(s.override_cli_download_url or None, s.override_jre_download_url or None)
	s.zatca_cli_path, s.java_home = res["cli_path"], res["jre_path"]
	s.flags.ignore_permissions = True
	s.save()
	return res


def onboard(company, otp):
	s = _settings(company)
	if not s:
		frappe.throw(_("Save the seller details first"))
	if not (otp or "").strip():
		frappe.throw(_("Enter the OTP from the Fatoora portal"))
	s.onboard(otp.strip())
	return True


def _test_buyer(company):
	"""A B2B customer for ZATCA's standard-invoice compliance check (ZATCA's own test VAT number)."""
	name = frappe.db.get_value("Customer", {"customer_name": TEST_BUYER}, "name")
	if name:
		return name
	from restaurant_pos.api import _leaf

	c = frappe.get_doc({"doctype": "Customer", "customer_name": TEST_BUYER, "customer_type": "Company",
						"customer_group": _leaf("Customer Group", frappe.db.get_single_value("Selling Settings", "customer_group")),
						"territory": _leaf("Territory", frappe.db.get_single_value("Selling Settings", "territory"))}).insert(ignore_permissions=True)
	receipt.make_business_customer(c, "399999999800003", "1010010000", "1234", "King Fahd Road", "Al Olaya", "Riyadh", "12211")
	return c.name


def run_compliance(company):
	"""ZATCA's compliance checks (invoice, credit note, debit note; simplified and standard). The test documents are
	rolled back; the results are kept for the setup screen."""
	from ksa_compliance.standard_doctypes.sales_invoice import clear_additional_fields_ignore_list

	s = _settings(company)
	if not s or not s.compliance_request_id:
		frappe.throw(_("Get the compliance CSID first"))
	o = frappe.get_doc("RPOS Outlet", frappe.db.get_value("RPOS Outlet", {"company": company, "disabled": 0}, "name"))
	item = coa.charge_item("service")  # not a stock item: no stock bins get locked while ZATCA answers
	simplified = o.customer
	standard = _test_buyer(company) if s.type_of_business_transactions != "Simplified Tax Invoices" else None
	if s.type_of_business_transactions == "Standard Tax Invoices":
		simplified = None
	frappe.db.commit()  # the test buyer stays; everything after the savepoint is rolled back
	out = {"at": str(now_datetime()), "server": s.fatoora_server, "results": {}}
	frappe.db.savepoint("rpos_zatca_compliance")
	try:
		with _no_series_locks(), _patient_zatca():
			_compliance_docs(out, s, item, simplified, standard)
	except Exception as e:
		out["error"] = str(e)[:500]
		frappe.log_error(title="Restaurant POS: ZATCA compliance check")
	finally:
		frappe.db.rollback(save_point="rpos_zatca_compliance")
		clear_additional_fields_ignore_list()
	return _compliance_result(s, out)


def _compliance_docs(out, s, item, simplified, standard):
	from ksa_compliance.compliance_checks import _perform_compliance_for_invoice_type

	for label, customer in (("Simplified", simplified), ("Standard", standard)):
		if not customer:
			continue
		r = _perform_compliance_for_invoice_type(0, 0, label, customer, s, item, coa.TAX_CATEGORY)
		out["results"][label] = {"invoice": r.invoice_result, "credit_note": r.credit_note_result, "debit_note": r.debit_note_result,
								 "log": r.error_log.name if r.error_log else None}


@contextmanager
def _no_series_locks():
	"""The compliance documents live in one transaction that waits on ZATCA for minutes and is rolled back at the end.
	Numbering them from tabSeries would lock the naming-series rows (and with them every new bill, KOT and invoice on
	the site) all that time, so they get throw-away numbers instead..."""
	from erpnext.accounts.doctype.sales_invoice import sales_invoice
	from frappe.model import naming

	real, real_sales = naming.getseries, sales_invoice.update_company_current_month_sales
	naming.getseries = lambda key, digits: "ZT" + frappe.generate_hash(length=10).upper()
	# ...and the company's "sales this month" figure, which every invoice rewrites on the Company row
	sales_invoice.update_company_current_month_sales = lambda company: None
	try:
		yield
	finally:
		naming.getseries, sales_invoice.update_company_current_month_sales = real, real_sales


@contextmanager
def _patient_zatca():
	"""ZATCA's gateway sometimes answers HTTP 429 (rate limit) when the test documents go in quick succession. The
	checks run in one open database transaction (rolled back at the end), and on a live site an open transaction
	blocks other users, so this only spaces the calls a little and retries once: a failed check is run again later
	rather than held open for minutes."""
	import time

	from ksa_compliance import zatca_api

	real = zatca_api.requests

	def post(*a, **k):
		time.sleep(2)
		r = real.post(*a, **k)
		if r.status_code == 429:
			time.sleep(5)
			r = real.post(*a, **k)
		return r

	zatca_api.requests = type("PatientRequests", (), {"post": staticmethod(post), "exceptions": real.exceptions,
													  "Response": real.Response, "get": staticmethod(real.get)})
	try:
		yield
	finally:
		zatca_api.requests = real


def _compliance_result(s, out):
	ok_words = ("accepted", "reported", "cleared", "success")
	out["ok"] = bool(out["results"]) and not out.get("error") and all(
		any(w in str(v).lower() for w in ok_words) for res in out["results"].values() for k, v in res.items() if k != "log")
	frappe.cache.hset(CACHE, s.name, out)
	frappe.get_doc({"doctype": "Comment", "comment_type": "Comment", "reference_doctype": ZBS, "reference_name": s.name,
					"content": f"Restaurant POS compliance check: {frappe.as_json(out)}"}).insert(ignore_permissions=True)
	frappe.db.commit()
	return out


def production_csid(company, otp):
	s = _settings(company)
	if not s:
		frappe.throw(_("Save the seller details first"))
	s.get_production_csid((otp or "").strip())
	return True


def enable(company, on=1):
	s = _settings(company)
	if not s:
		frappe.throw(_("Save the seller details first"))
	if cint(on) and not s.production_request_id:
		frappe.throw(_("Get the production CSID first"))
	s.enable_zatca_integration = cint(on)
	s.sync_with_zatca = "Live"
	s.flags.ignore_permissions = True
	s.save()
	return True


# --------------------------------------------------------------------------- POS endpoints (Admins)
def _company():
	return _outlet().company


@frappe.whitelist()
def get_state():
	_staff(None, ADMIN)
	o = _outlet()
	return {"company": o.company, "outlet": o.name, "zatca": zatca_state(o.company), "checklist": checklist(o.company)}


@frappe.whitelist(methods=["POST"])
def run_setup_accounts():
	staff = _staff(None, ADMIN)
	o = _outlet()
	log = _as_system(coa.ensure, o.company)
	_log("Accounting", o.name, staff.name, details=("Saudi chart of accounts: " + "; ".join(log))[:1000])
	return {"log": log, "checklist": checklist(o.company)}


@frappe.whitelist(methods=["POST"])
def zatca_action(action, data=None, otp=None):
	"""One onboarding step: details | cli | onboard | compliance | production | enable | disable."""
	staff = _staff(None, ADMIN)
	o = _outlet()
	fn = {
		"details": lambda: save_details(o.company, _json(data, {}), o.outlet_name),
		"cli": lambda: frappe.enqueue("restaurant_pos.ksa.zatca_setup.cli_job", queue="long", timeout=1800, company=o.company,
									  job_id=f"rpos-zatca-cli-{o.company}", deduplicate=True) and "queued",
		"onboard": lambda: onboard(o.company, otp),
		"compliance": lambda: frappe.enqueue("restaurant_pos.ksa.zatca_setup.compliance_job", queue="long", timeout=1800,
											 company=o.company, job_id=f"rpos-zatca-cc-{o.company}", deduplicate=True) and "queued",
		"production": lambda: production_csid(o.company, otp),
		"enable": lambda: enable(o.company, 1),
		"disable": lambda: enable(o.company, 0),
	}.get(action)
	if not fn:
		frappe.throw(_("Unknown step"))
	result = _as_system(fn)
	_log("Accounting", o.name, staff.name, details=f"ZATCA onboarding step: {action}")
	return {"result": result if isinstance(result, (str, bool, dict)) else True, "zatca": zatca_state(o.company)}


def cli_job(company):
	frappe.set_user("Administrator")
	setup_cli(company)
	frappe.db.commit()


def compliance_job(company):
	frappe.set_user("Administrator")
	run_compliance(company)


# --------------------------------------------------------------------------- the whole Saudi checklist
def checklist(company):
	"""Each requirement with ok / warn / todo, for Masters > Saudi setup."""
	from restaurant_pos.api import _settings as pos_settings

	items = []

	def add(area, label, state, detail=""):
		items.append({"area": area, "label": label, "state": state, "detail": detail})

	z = zatca_state(company) if installed() else {"installed": False}
	st = z.get("steps") or {}
	add("zatca", _("KSA Compliance app installed"), "ok" if z.get("installed") else "todo")
	for key, label in (("details", _("Seller VAT, CR and national address")), ("cli", _("ZATCA CLI installed")),
					   ("compliance_csid", _("Compliance CSID (OTP)")), ("compliance_check", _("Compliance checks passed")),
					   ("production_csid", _("Production CSID (OTP)")), ("enabled", _("E-invoicing enabled"))):
		add("zatca", label, "ok" if st.get(key) else "todo", z.get("server") or "")
	if z.get("late_24h"):
		add("zatca", _("Invoices not reported within 24 hours"), "warn", str(z["late_24h"]))
	outlets = frappe.get_all("RPOS Outlet", filters={"company": company}, fields=["name", "vat_number", "cr_number", "print_width", "taxes_and_charges"])
	add("receipt", _("Outlet VAT and CR numbers on the receipt"), "ok" if outlets and all(o.vat_number and o.cr_number for o in outlets) else "todo",
		", ".join(o.name for o in outlets if not (o.vat_number and o.cr_number)))
	add("receipt", _("QR code on the receipt"), "ok" if st.get("enabled") else "warn",
		_("Phase 2 signed QR") if st.get("enabled") else _("Phase 1 QR until e-invoicing is enabled"))
	rows = coa.status(company)
	missing = [r["label"] for r in rows if not r["account"]]
	add("accounts", _("Saudi restaurant chart of accounts"), "ok" if not missing else "todo", ", ".join(missing[:8]))
	add("accounts", _("Sales tax template has a ZATCA tax category"),
		"ok" if all(o.taxes_and_charges and frappe.db.get_value("Sales Taxes and Charges Template", o.taxes_and_charges, "tax_category") for o in outlets) else "todo")
	modes = {m: frappe.db.get_value("Mode of Payment Account", {"parent": m, "company": company}, "default_account") for m in coa.CARD_MODES}
	add("accounts", _("Mada / Visa / wallet clearing accounts"), "ok" if all(modes.values()) else "todo",
		", ".join(m for m, a in modes.items() if not a))
	add("accounts", _("Delivery platforms with own receivable"),
		"ok" if all(coa.account(company, f"platform:{p}", False) for p in coa.PLATFORMS) else "todo")
	ob = frappe.db.get_value("Journal Entry", {"company": company, "voucher_type": "Opening Entry", "docstatus": 1,
											   "user_remark": ["like", "Restaurant POS opening balance%"]}, "name")
	add("opening", _("Opening balances posted"), "ok" if ob else "todo", ob or "")
	s = pos_settings()
	add("posting", _("Discounts to the Sales Discounts account"), "ok" if frappe.db.get_single_value("Selling Settings", "enable_discount_accounting") else "todo")
	recipes = frappe.db.count("BOM", {"is_default": 1, "is_active": 1, "docstatus": 1})
	add("posting", _("Wastage on voids after the kitchen"), "ok" if cint(s.get("void_wastage_entry")) and recipes else "warn",
		_("Turned off in Settings") if not cint(s.get("void_wastage_entry")) else
		_("No dish recipes yet: a voided dish can only be costed from its recipe (BOM)") if not recipes else _("{0} recipes").format(recipes))
	add("posting", _("Purchase invoices on receiving"),
		"ok" if all(cint(frappe.db.get_value("RPOS Outlet", o.name, "post_purchase_invoice")) for o in outlets) else "warn")
	add("posting", _("GOSI rates set"), "ok" if s.get("gosi_saudi_percent") and s.get("gosi_expat_percent") else "warn",
		_("Saudi {0}%, expat {1}%").format(s.get("gosi_saudi_percent") or 0, s.get("gosi_expat_percent") or 0))
	add("posting", _("Posting map reviewed by a Saudi accountant"), "warn", _("See docs/SAUDI_COMPLIANCE.md, section 5"))
	return items
