"""Masters > Import data (Admins): templates, upload, check, import in the background, list of problems.

An uploaded file is never saved as a File: it can hold wages and first passwords. Its rows wait in the cache, readable only by the
user who uploaded it, and are removed as soon as the import has finished.
"""

import json
import time

import frappe
from frappe import _
from frappe.utils import cint

from restaurant_pos.api import ADMIN, _json, _log, _outlet, _publish, _staff
from restaurant_pos.importer import core, load
from restaurant_pos.importer.schema import BY_KEY, ENTITIES

MAX_BYTES = 10 * 1024 * 1024
KEEP_FILE = 2 * 3600  # seconds
KEEP_RESULT = 24 * 3600
STALLED = 900  # a running import reports at least once per document; this long without a word means the worker died
SHOW_PROBLEMS = 200


# --------------------------------------------------------------------------- cache
def _key(kind, token):
	return f"rpos_import:{kind}:{frappe.session.user}:{token}"


def _get(kind, token):
	return frappe.cache().get_value(_key(kind, token), expires=True) if token else None


def _set(kind, token, value, seconds):
	frappe.cache().set_value(_key(kind, token), value, expires_in_sec=seconds)


def _file(token):
	data = _get("file", token)
	if not data:
		frappe.throw(_("The uploaded file is no longer available. Upload it again."))
	return data


# --------------------------------------------------------------------------- templates
def _entity(key):
	if key not in BY_KEY:
		frappe.throw(_("Unknown module"))
	return BY_KEY[key]


@frappe.whitelist()
def modules():
	"""Everything that can be imported, with the help text of every column."""
	_staff(None, ADMIN)
	return [{"key": e["key"], "label": e["label"], "icon": e["icon"], "section": e["section"], "help": e["help"],
			 "columns": [{"key": c["key"], "label": c["label"], "req": int(c["req"]), "rule": core.rule(c), "help": c["help"],
						  "ex": core.clean(next((x for x in c["ex"] if x != ""), ""))} for c in e["columns"]]} for e in ENTITIES]


def _download(filename, content):
	frappe.response["filename"] = filename
	frappe.response["filecontent"] = content
	frappe.response["type"] = "binary"


@frappe.whitelist()
def template(module=None, fmt="xlsx"):
	"""Template of one module (xlsx or csv), or of all modules in one workbook."""
	_staff(None, ADMIN)
	if not module:
		return _download("RPOS import - all modules.xlsx", core.template_xlsx(None, load.reference_lists()))
	e = _entity(module)
	if fmt == "csv":
		return _download(f"RPOS import - {e['label']}.csv", core.template_csv(module))
	_download(f"RPOS import - {e['label']}.xlsx", core.template_xlsx(module, load.reference_lists()))


# --------------------------------------------------------------------------- upload and check
@frappe.whitelist(methods=["POST"])
def upload(module=None):
	"""Read the file and match its columns. Nothing is saved."""
	_staff(None, ADMIN)
	f = frappe.request.files.get("file")
	if not f:
		frappe.throw(_("Choose a file"))
	content = f.stream.read(MAX_BYTES + 1)
	if len(content) > MAX_BYTES:
		frappe.throw(_("The file is larger than 10 MB. Split it and import the parts one after the other."))
	if module:
		_entity(module)
	try:
		sheets = core.find_sheets(core.read_file(f.filename, content), module or None)
	except core.FileError as e:
		frappe.throw(_(str(e)))
	if not sheets:
		frappe.throw(_("No data found in the file. Fill in at least one line below the headings.") if module else
					 _("No data found. The whole-restaurant file must be the Excel template with its sheet names unchanged. "
					   "To import another file, choose the module first."))
	token = frappe.generate_hash(length=20)
	_set("file", token, {"outlet": _outlet().name, "name": f.filename, "sheets": sheets}, KEEP_FILE)
	return {"token": token, "sheets": [{
		"entity": s["entity"], "label": BY_KEY[s["entity"]]["label"], "headers": s["headers"], "mapping": s["mapping"], "rows": len(s["rows"]),
		"sample": [[core.clean(v)[:60] for v in r[:len(s["headers"])]] for _no, r in s["rows"][:3]]} for s in sheets]}


def _mapped(sheets, mapping):
	"""Sheets with the columns the user chose. `mapping` = {module: {column: position in the file}}"""
	mapping = _json(mapping, {}) or {}
	out = []
	for s in sheets:
		chosen = mapping.get(s["entity"])
		if chosen is not None:
			keys = {c["key"] for c in BY_KEY[s["entity"]]["columns"]}
			chosen = {k: cint(i) for k, i in chosen.items() if k in keys and i not in (None, "") and 0 <= cint(i) < len(s["headers"])}
			s = {**s, "mapping": chosen}
		out.append(s)
	return out


def _report(results):
	"""Result for the screen: the first problems only, the rest is in the download."""
	return [{**r, "label": BY_KEY[r["entity"]]["label"], "problems": [
		{"rows": f"{p[0][0]}-{p[0][-1]}" if len(p[0]) > 1 else str(p[0][0]), "message": p[1]} for p in r["problems"][:SHOW_PROBLEMS]],
		"more_problems": max(0, len(r["problems"]) - SHOW_PROBLEMS)} for r in results]


def _keep_problems(token, sheets, results):
	"""Remember the lines that were refused, for the download."""
	out = []
	for s, r in zip(sheets, results, strict=True):
		secret = {s["mapping"].get(c["key"]) for c in BY_KEY[s["entity"]]["columns"] if c["type"] == "secret"}
		why = {no: msg for rows, msg in r["problems"] for no in rows}
		if r.get("missing"):
			why = {no: "Missing column: " + ", ".join(r["missing"]) for no, _row in s["rows"]}
		lines = [([None if i in secret else v for i, v in enumerate(row)], why[no]) for no, row in s["rows"] if no in why]
		if lines:
			out.append({"entity": s["entity"], "headers": s["headers"], "mapping": s["mapping"], "rows": lines})
	_set("problems", token, out, KEEP_RESULT)


@frappe.whitelist(methods=["POST"])
def check(token, mapping=None, update=1):
	"""Run every rule of the import without saving anything."""
	me = _staff(None, ADMIN)
	data = _file(token)
	sheets = _mapped(data["sheets"], mapping)
	results, _touched = load.run(sheets, data["outlet"], me.name, dry=True, update=cint(update))
	_keep_problems(token, sheets, results)
	return _report(results)


# --------------------------------------------------------------------------- import
@frappe.whitelist(methods=["POST"])
def start(token, mapping=None, update=1):
	"""Import in the background: lines with a problem are left out, all others are saved."""
	_staff(None, ADMIN)
	data = _file(token)
	if (_get("state", token) or {}).get("status") in ("queued", "running"):
		frappe.throw(_("This import is already running"))
	total = sum(len(s["rows"]) for s in data["sheets"])
	_set("state", token, {"status": "queued", "done": 0, "total": total, "at": time.time()}, KEEP_RESULT)
	frappe.enqueue("restaurant_pos.importer.api.run_job", queue="long", timeout=max(3600, total * 2), enqueue_after_commit=True,
				   job_id=f"rpos-import-{token}", deduplicate=True, token=token, mapping=json.dumps(_json(mapping, {}) or {}), update=cint(update))
	return True


def run_job(token, mapping=None, update=1):
	me = _staff(None, ADMIN)
	data = _file(token)
	sheets = _mapped(data["sheets"], mapping)
	total = sum(len(s["rows"]) for s in sheets)
	last = [0.0]

	def progress(done, _results):
		if time.time() - last[0] > 1:
			last[0] = time.time()
			_set("state", token, {"status": "running", "done": done, "total": total, "at": last[0]}, KEEP_RESULT)

	progress(0, None)
	try:
		results, touched = load.run(sheets, data["outlet"], me.name, dry=False, update=cint(update), progress=progress)
		_keep_problems(token, sheets, results)
		for r in results:
			_log("Staff Change", data["outlet"], me.name, details=f"Imported {BY_KEY[r['entity']]['label']} from {data['name']}: {r['new']} new, "
				 f"{r['updated']} updated, {r['skipped']} skipped, {r['failed']} lines refused")
		_set("state", token, {"status": "done", "done": total, "total": total, "at": time.time(), "results": _report(results)}, KEEP_RESULT)
		frappe.cache().delete_value(_key("file", token))
		for outlet in touched:
			for event in ("menu", "tables", "reservations"):  # once, not per record: every open POS reloads on these
				_publish(outlet, event, by=me.name)
	except Exception as e:
		frappe.db.rollback()
		frappe.log_error(title="Restaurant POS: import failed")
		_set("state", token, {"status": "failed", "total": total, "at": time.time(), "error": frappe.utils.strip_html(str(e))[:300]}, KEEP_RESULT)
		frappe.db.commit()
		raise


@frappe.whitelist()
def status(token):
	_staff(None, ADMIN)
	s = _get("state", token)
	if not s:
		return {"status": "unknown"}
	if s["status"] == "running" and time.time() - s["at"] > STALLED:
		s.update(status="failed", error=_("The import stopped. Upload the file again: lines that are already in are recognised."))
	s["waiting"] = int(time.time() - s["at"]) if s["status"] == "queued" else 0
	return s


@frappe.whitelist()
def problems(token):
	"""Excel file with the refused lines and the reason, to correct and upload again."""
	_staff(None, ADMIN)
	sheets = _get("problems", token)
	if not sheets:
		frappe.throw(_("There are no refused lines, or the list has expired."))
	_download("RPOS import - lines to correct.xlsx", core.problems_xlsx(sheets))
