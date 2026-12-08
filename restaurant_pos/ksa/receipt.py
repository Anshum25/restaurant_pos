"""What a Saudi tax invoice receipt needs beyond the bill: the ZATCA QR code, seller and buyer identity.

Phase 2 (KSA Compliance app configured): the QR is the one ZATCA's tooling signed when the Sales Invoice was submitted
(seller, VAT number, time, totals, invoice hash, signature, public key). Without it, a Phase 1 QR (the five TLV fields)
is drawn from the outlet's data, so a receipt always carries a QR the ZATCA app can read.
"""

import base64
import re

import frappe
from frappe import _
from frappe.utils import flt, get_datetime

VAT_RE = re.compile(r"^3\d{13}3$")


def _tlv(tag, value):
	data = str(value or "").encode("utf-8")
	return bytes([tag, len(data)]) + data


def phase1_qr(seller, vat_number, when, total, vat):
	"""ZATCA Phase 1 QR payload: base64 of TLV(1 seller, 2 VAT number, 3 ISO time, 4 total with VAT, 5 VAT)."""
	stamp = get_datetime(when).strftime("%Y-%m-%dT%H:%M:%S")
	raw = _tlv(1, seller) + _tlv(2, vat_number) + _tlv(3, stamp) + _tlv(4, f"{flt(total):.2f}") + _tlv(5, f"{flt(vat):.2f}")
	return base64.b64encode(raw).decode()


def qr_image(text, scale=3):
	"""A data: URI PNG of a QR code (pyqrcode + pypng, both installed with the KSA compliance app)."""
	if not text:
		return None
	try:
		import pyqrcode

		return "data:image/png;base64," + pyqrcode.create(text, error="M").png_as_base64_str(scale=scale, quiet_zone=2)
	except Exception:
		frappe.log_error(title="Restaurant POS: QR code image")
		return None


def _settings(company):
	if not frappe.db.exists("DocType", "ZATCA Business Settings"):
		return None
	return frappe.db.get_value("ZATCA Business Settings", {"company": company, "status": ["!=", "Revoked"]},
							   ["name", "seller_name", "vat_registration_number", "enable_zatca_integration", "fatoora_server"], as_dict=True)


def seller(company, outlet):
	zs = _settings(company) or {}
	return {
		"name": zs.get("seller_name") or company,
		"vat": zs.get("vat_registration_number") or outlet.get("vat_number") or frappe.get_cached_value("Company", company, "tax_id"),
		"cr": outlet.get("cr_number"),
		"phase2": bool(zs.get("enable_zatca_integration")),
		"server": zs.get("fatoora_server"),
	}


def buyer(customer):
	"""VAT number, CR and national address of a business customer (B2B: standard tax invoice)."""
	if not customer:
		return None
	c = frappe.db.get_value("Customer", customer, ["customer_name", "customer_primary_address"], as_dict=True) or {}
	meta = frappe.get_meta("Customer")
	vat = frappe.db.get_value("Customer", customer, "custom_vat_registration_number") if meta.has_field("custom_vat_registration_number") else None
	if not vat:
		return None
	cr = None
	if meta.has_field("custom_additional_ids"):
		cr = frappe.db.get_value("Additional Buyer IDs", {"parent": customer, "parenttype": "Customer", "type_code": "CRN"}, "value")
	addr = None
	if c.get("customer_primary_address"):
		a = frappe.db.get_value("Address", c.customer_primary_address, ["address_line1", "address_line2", "city", "pincode", "country"], as_dict=True) or {}
		extra = frappe.get_meta("Address")
		building = frappe.db.get_value("Address", c.customer_primary_address, "custom_building_number") if extra.has_field("custom_building_number") else None
		district = frappe.db.get_value("Address", c.customer_primary_address, "custom_area") if extra.has_field("custom_area") else None
		addr = ", ".join(x for x in (building, a.get("address_line1"), district, a.get("city"), a.get("pincode")) if x)
	return {"name": c.get("customer_name"), "vat": vat, "cr": cr, "address": addr}


def zatca_doc(invoice):
	if not invoice or not frappe.db.exists("DocType", "Sales Invoice Additional Fields"):
		return None
	return frappe.db.get_value("Sales Invoice Additional Fields", {"sales_invoice": invoice, "is_latest": 1},
							   ["name", "qr_code", "invoice_type_transaction", "integration_status", "uuid", "invoice_counter"], as_dict=True)


def for_invoice(invoice, company, outlet):
	"""Receipt block for a submitted Sales Invoice (a bill or a credit note)."""
	si = frappe.db.get_value("Sales Invoice", invoice, ["name", "posting_date", "posting_time", "grand_total", "rounded_total",
														"total_taxes_and_charges", "customer", "is_return", "return_against"], as_dict=True)
	if not si:
		return None
	s = seller(company, outlet)
	z = zatca_doc(invoice)
	b = buyer(si.customer)
	standard = bool(z and str(z.invoice_type_transaction or "").startswith("01")) or (not z and bool(b))
	text, phase = (z.qr_code, 2) if z and z.qr_code else (None, 0)
	if not text and s["vat"]:
		total = abs(flt(si.grand_total))
		text, phase = phase1_qr(s["name"], s["vat"], f"{si.posting_date} {si.posting_time}", total, abs(flt(si.total_taxes_and_charges))), 1
	return {
		"invoice": si.name,
		"is_return": int(si.is_return or 0),
		"return_against": si.return_against,
		"standard": int(standard),
		"title": (_("CREDIT NOTE") if si.is_return else _("TAX INVOICE") if standard else _("SIMPLIFIED TAX INVOICE")),
		"title_ar": ("إشعار دائن" if si.is_return else "فاتورة ضريبية" if standard else "فاتورة ضريبية مبسطة"),
		"seller": s,
		"buyer": b,
		"qr": qr_image(text),
		"qr_phase": phase,
		"zatca_status": z.integration_status if z else None,
		"uuid": z.uuid if z else None,
		"icv": z.invoice_counter if z else None,
		"total": abs(flt(si.rounded_total or si.grand_total)),
		"vat": abs(flt(si.total_taxes_and_charges)),
		"when": f"{si.posting_date} {str(si.posting_time or '')[:8]}",
	}


def validate_vat(vat):
	vat = (vat or "").strip()
	if vat and not VAT_RE.match(vat):
		frappe.throw(_("A Saudi VAT number has 15 digits and starts and ends with 3"))
	return vat or None


def make_business_customer(doc, vat=None, cr=None, building=None, street=None, district=None, city=None, postal=None):
	"""Turn a new Customer into a B2B buyer ZATCA accepts: VAT number, CR and the national address."""
	vat = validate_vat(vat)
	if not vat:
		return
	if building and not re.match(r"^\d{4}$", building.strip()):
		frappe.throw(_("The building number has 4 digits"))
	if postal and not re.match(r"^\d{5}$", postal.strip()):
		frappe.throw(_("The postal code has 5 digits"))
	if not (street and city and building and postal and district):
		frappe.throw(_("A business customer needs the national address: building number, street, district, city and postal code"))
	meta = frappe.get_meta("Customer")
	if meta.has_field("custom_vat_registration_number"):
		doc.db_set("custom_vat_registration_number", vat)
	doc.db_set("tax_id", vat)
	doc.db_set("customer_type", "Company")
	if cr and meta.has_field("custom_additional_ids"):
		doc.append("custom_additional_ids", {"type_name": "Commercial Registration Number", "type_code": "CRN", "value": cr.strip()})
		doc.save(ignore_permissions=True)
	address = {
		"doctype": "Address", "address_title": doc.customer_name, "address_type": "Billing", "address_line1": street.strip(),
		"city": city.strip(), "pincode": postal.strip(), "country": "Saudi Arabia", "is_primary_address": 1,
		"links": [{"link_doctype": "Customer", "link_name": doc.name}],
	}
	ameta = frappe.get_meta("Address")
	if ameta.has_field("custom_building_number"):
		address["custom_building_number"] = building.strip()
	if ameta.has_field("custom_area"):
		address["custom_area"] = district.strip()
	a = frappe.get_doc(address).insert(ignore_permissions=True)
	doc.db_set("customer_primary_address", a.name)
