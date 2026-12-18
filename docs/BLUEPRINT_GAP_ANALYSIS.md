# Blueprint gap analysis (Restaurant ERP Workflow & Advanced Module Blueprint)

Every sub-point of the blueprint PDF, checked against the code on branch `theme/step3` (commit `39c41c5`, 17 Dec 2026),
updated 18 Dec 2026 after modules M2, M2b, M4, M5, M6, M8, M9, M10 and M11 were built. Only §9 (AI, M12) is still open.
Status was decided by reading the code, not the README (the README's "Not included yet" list is out of date:
recipe consumption, wastage, loyalty and QR ordering already exist).

Legend: **✅ exists** · **🟡 partial** (what is missing is named) · **❌ missing** · the `M#` column is the build module.

## 1-2. Ecosystem and master pipeline

Covered by the sections below; every system area in §1 maps to a module here.

## 3.1 Head office and multi-outlet

| # | Point | Status | Evidence / gap | M |
|---|---|---|---|---|
| 1 | Company, brand, regions, zones, outlets | ✅ M10 | RPOS Brand, RPOS Region, RPOS Area Zone; outlet carries brand / region / zone; reports filter by brand:/region:/zone: (`reports_ops.outlet_filter`) | M10 |
| 2 | Outlet managers, role-based permissions | ✅ | RPOS Staff role_type + outlet, server checks in `api._staff` | |
| 3 | Centrally managed menus and pricing rules | ✅ M10 | setting *Central menu*: shared dishes (no outlet) are sold where published; outlet price / availability via RPOS Outlet Menu (`multioutlet.filter_items`, `outlet_price`, used by POS, QR, platforms) | M10 |
| 4 | Publish menu to selected outlets, track success/failure | ✅ M10 | RPOS Menu Publication: items × outlets, effective date (hourly `publish_due`), status per outlet Published / Failed with the error, retry, optional platform push | M10 |
| 5 | Outlet-specific overrides where authorised | ✅ M10 | outlet *Allow menu override*; request price / unavailable, limit `override_max_percent`, head-office approve / reject (`request_override`, `decide_override`) | M10 |
| 6 | Monitor sales, stock, discounts, purchases, profit by outlet | ✅ | Outlet league table, P&L (all outlets), dashboard | |
| 7 | Inter-outlet transfers, central kitchen supply | ✅ M10 | RPOS Stock Transfer: request → approve → dispatch to transit warehouse → receive with variance log; central kitchen outlets, `central_demand` / `central_order` / `supply_from_kitchen` | M10 |
| 8 | Consolidated reports and audit history | ✅ M10 | consolidated P&L, Outlet roll-up by brand/region/zone; master-data change audit on menu, prices, recipes, suppliers, outlets (`multioutlet.audit_change`, Master data changes report) | M10 |
| A | Approval matrix, central procurement, outlet comparison, change audit trail | ✅ M4/M10 | RPOS Approval Rule (value and category limits), central RFQ / order across outlets, Outlet league table, master-data audit | M4/M10 |

## 3.2 Menu and recipes

| # | Point | Status | Evidence / gap | M |
|---|---|---|---|---|
| 1 | Categories and **subcategories** | ✅ M1 | `parent_category` (any depth, loops refused); POS shows sub-pills under the top category | M1 |
| 2 | Items with description, image, code | ✅ | RPOS Menu Item | |
| 3 | Variants, portions, modifier groups | ✅ | variants + modifier groups | |
| 4 | Mandatory / optional add-ons | ✅ | `min_select` / `max_select` | |
| 5 | Combos, meal deals, bundles | ✅ M1 | `is_combo` + RPOS Combo Item rows: one bill line at the combo price, a KOT line at each dish's station, stock used = the dishes' recipes, cost = sum of dish costs. Choices inside a meal deal use modifier groups; combos inside combos are refused | M1 |
| 6 | Recipes incl. **preparation / batch recipes** | ✅ M1 | raw material ticked *Prepared* gets a batch recipe (BOM for `batch_qty`); **Make batch** posts a Manufacture Stock Entry (`menu_rules.produce`) | M1 |
| 7 | Prices, taxes, **channel-specific prices** | ✅ M1 | RPOS Menu Item Channel rows (Dine-in/Takeaway/Delivery/QR/Online): fixed price or mark-up %, priced on the server for POS, QR and platform pushes | M1 |
| 8 | Menu schedule by outlet/day/time/meal period | ✅ M1 | days + from/to time on dish and category (overnight windows allowed); a category with hours is the meal period (e.g. Breakfast 07:00–11:30); outlet via the existing dish `outlet` | M1 |
| 9 | Availability by **stock** or manual 86 | ✅ M1 | manual 86 ✅; setting *Hide dishes when stock runs out* counts plates left from the recipe and the outlet warehouse, greys the dish at 0 and shows "N left" under the low-stock limit | M1 |
| 10 | Item sales, food cost, contribution margin | ✅ | Menu engineering, Recipe cost reports | |
| A | Recipe versioning | ✅ | changed recipe → new BOM, old kept (`recipes.py`) | |
| A | Yield and wastage factors | ✅ M1 | `yield_percent` on raw materials: the recipe editor takes the usable (net) quantity and stores the gross quantity in the BOM | M1 |
| A | Channel availability, automated menu sync | ✅ M1 | channel row *Not sold here*; platform pushes use the Online price and leave out dishes not sold online | M1 |

## 3.3 POS and orders

| Point | Status | Evidence / gap | M |
|---|---|---|---|
| Dine-in, Takeaway, Delivery | ✅ | `RPOS Order.order_type` | |
| QR order | ✅ | `qr_order.py` | |
| Website / aggregator | ✅ M11 | aggregators via Deliverect/Grubtech; own website `/order` and self-order kiosk `/kiosk` (EN/AR, hours, lead time, throttle, delivery zone quote, tracking; `webshop.py`) | M11 |
| Split bill, merge/shift tables, split tender, hold/resume | ✅ | `api.merge_orders`, `transfer_table`, `hold_order` | |
| Item cancellation, discount approval, refunds, audit log | ✅ | `void_item`, manager PIN, `ksa.posting.refund_bill`, RPOS Audit Log | |
| Customer credit controls | ✅ M7 | credit mode ✅; payment refused when the house-account part takes the guest over the ERPNext credit limit (`crm.check_credit`) | M7 |
| Offline billing and sync | ✅ M2b | offline till on the saved menu and tables: dine-in / takeaway, kitchen ticket and provisional receipt printed locally, allowed offline payment modes, time limit; tickets kept on the till and replayed on reconnect through the normal order → KOT → bill → invoice steps, once per ticket id; price gaps closed and flagged for review; service worker reopens the till after a reload (`offline.py`, `offline_core.py`, `rpos_offline.js`) | M2b |
| Multi-printer routing | ✅ M2 | RPOS Printer + RPOS Printer Route (document, station, order type, copies): network ESC/POS from the server, till printer through QZ Tray, else the browser dialog; print job log and test print (`kds.py`) | M2 |

## 3.4 KOT / KDS

| # | Point | Status | Evidence / gap | M |
|---|---|---|---|---|
| 1-3 | KOT engine, station routing, printed/KDS ticket | ✅ | `_make_kots`, `get_kds` | |
| 4 | Accept / start | ✅ | status Preparing | |
| 5 | **Item-level** status (queued/preparing/ready/cancelled) | ✅ M2 | RPOS KOT Item `item_status` with start / ready times; kitchen taps each dish; the ticket follows its dishes (`kds.set_item_status`) | M2 |
| 6 | Elapsed time, delay flag | ✅ | `kot_delay_minutes` | |
| 7 | Ready notification | ✅ | realtime toast "Food ready" (`rpos.js`) | |
| 8-9 | Serve/pack/dispatch; reprints logged | ✅ | `kot_printed` reprint audit | |
| A | Priority orders | ✅ M2 | Rush with reason on the order, copied to its tickets, sorted first and bannered on the KDS and paper (`kds.set_priority`) | M2 |
| A | Token display (customer-facing) | ✅ M2 | daily token per outlet, signed `/token` display page with chime, collect token (`kds.token_board`) | M2 |
| A | Kitchen performance analytics | ✅ | Kitchen ticket times report | |

## 4.1 Inventory

| Point | Status | Evidence / gap | M |
|---|---|---|---|
| Raw material / finished goods masters with UOM | ✅ | RPOS Raw Material → Item | |
| Recipe deduction on sale | ✅ | `consumption.py` | |
| Multi-stage / batch recipes (production) | ✅ M1 | prepared items + Make batch (Manufacture entry); dish recipes may use prepared items | M1 |
| Batch/lot and expiry tracking | ✅ M3 | RPOS Stock Lot from deliveries (lot no / expiry, or shelf life) and prepared batches; FIFO estimate of what is left; expiry alerts, write-off to wastage; Lots & expiry report. ERPNext batch numbers deliberately not used (see MODULE_WORKFLOWS.md 3.2) | M3 |
| Min stock, reorder, suggested replenishment | ✅ | `par_level`, "Low stock" on material request | |
| Outlet transfers, central kitchen dispatch | ✅ M10 | RPOS Stock Transfer with transit warehouse and variance; central kitchen supply | M10 |
| Wastage, spoilage, **staff meals, complimentary** reasons | ✅ M3 | wastage ✅; `inventory.issue_stock`: staff meal / complimentary by dish (recipe) or material, own Stock Entry types and expense accounts (5120 / 5130) | M3 |
| Physical stock count, variance approval, valuation | ✅ M3 | RPOS Stock Count: snapshot, blind option, re-snapshot on submit, variance at cost, Manager limit / Admin approval, Stock Reconciliation at the count time | M3 |
| Theoretical vs actual food cost | ✅ | Recipe vs actual usage report | |
| Quality check on receipt | ✅ M3 | RPOS Receiving Check: rejected qty + reason, temperature limit, days of life on arrival; rejected goods stay open on the order | M3 |

## 4.2 Procurement

| # | Point | Status | Evidence / gap | M |
|---|---|---|---|---|
| 1-2 | Suggested quantities, requisition | ✅ | RPOS Material Request | |
| 3 | Approval by **value and category limits** | ✅ M4 | RPOS Approval Rule per document / category / outlet; manager approves up to the limit, above goes to Admin (`procurement_core.approval_problem`) | M4 |
| 4 | Supplier quotations and comparison | ✅ M4 | RPOS Quotation Request: quotes per supplier, comparison by price / lead time, award per line → purchase orders (`compare_quotes`, `award_rfq`) | M4 |
| 5 | Purchase order | ✅ | RPOS Purchase | |
| 6 | Receive and verify qty, **quality, batch, expiry** | ✅ M3 | qty and partial receipts; RPOS Receiving Check (rejects, temperature, shelf life) and RPOS Stock Lot (lot no, expiry) | M3/M4 |
| 7 | Goods receipt updates stock | ✅ | Purchase Receipt | |
| 8 | Match supplier invoice with PO and receipt | ✅ M4 | 3-way match of invoice lines to order and receipt with qty / rate tolerance, hold for approval (`match_invoice`, `enter_invoice`, `decide_invoice`) | M4 |
| 9 | Payable and payment | ✅ | `ksa.posting.pay_supplier` | |
| 10 | Supplier performance, price variation | ✅ M4 | price index; Supplier performance report: on time, fill rate, QC passed, invoices matched, score | M4 |
| A | Price history, quotation comparison, repeat-order templates, budget, OCR, duplicate invoice check, price anomaly alerts | ✅ M4 (OCR → M12) | RPOS Order Template, RPOS Purchase Budget with block / override, duplicate invoice check, price anomaly warning, Pending orders & purchase trend report. Invoice OCR is AI (M12) | M4 |

## 4.3 Online ordering / aggregators

All 8 steps ✅ (Deliverect + Grubtech: dedupe on `external_order_id`, accept/reject, status sync, fees, settlement import
and reconcile, retry queue, RPOS Channel Log). Own website `/order` and kiosk `/kiosk` ordering ✅ **M11** (`webshop.py`).

## 4.4 Delivery

| Point | Status | M |
|---|---|---|
| Address, locality, contact | ✅ (`customers.save_address`) | |
| Delivery charges and serviceability | ✅ M6 — RPOS Delivery Zone: area / radius, fee, free above, minimum order, ETA (`delivery.check_address`) | M6 |
| Assign in-house rider / partner | ✅ M6 — RPOS Rider (own or partner), on-shift, Deliveries screen (`operations.assign_rider`) | M6 |
| Track assignment, pickup, dispatch, delivery | ✅ M6 — status Assigned → Picked up → Delivered / Failed / Returned with times; rider page by signed link (`rider_view`) | M6 |
| Proof of delivery | ✅ M6 — delivered with OTP / photo / name, cash handed in by the rider (`set_status`, `hand_in_cash`) | M6 |
| Delivery time, failed deliveries, rider workload, complaints | ✅ M6 — Deliveries report: minutes order to door, on time, failed / returned, rider workload and cash, zones, complaints | M6 |

## 5.1 CRM and loyalty

| Point | Status | M |
|---|---|---|
| Unified profile and order history | ✅ (`customers.profile`) | |
| Labels, preferences, consent | ✅ M7 — RPOS Guest Profile: tags, preferences, allergies (alert when the guest is put on an order), birthday, anniversary, SMS / WhatsApp / email consent with time and who recorded it | M7 |
| Points wallet, tiers | ✅ (ERPNext Loyalty Program) | |
| Coupons, vouchers | ✅ M7 — RPOS Coupon: % or amount, cap, minimum bill, dates, uses, uses per guest, guest- or outlet-only; personal one-use vouchers; applied on the pay screen, used when paid, re-checked under lock at payment | M7 |
| Birthday/anniversary campaigns, targeted offers | ✅ M7 — RPOS Campaign (birthday, anniversary, win-back, one-off; tag / visits / outlet filters), daily job, consent only, once per occasion, personal voucher per message; email + SMS (ERPNext SMS Settings). WhatsApp sending needs a provider (consent is stored) | M7 |
| Feedback and complaints | ✅ M7 — RPOS Feedback from staff or the guest QR on the receipt (signed link, one per bill, ≤2★ = complaint); resolve with a sorry voucher; Feedback & complaints report | M7 |
| Repeat visit, average spend | ✅ (Customer spend, Guest retention) | |
| Lifetime value, churn risk, segmentation | ✅ M7 — `crm_core.guest_metrics` / `segment`: New / Active / At risk / Lapsed, VIP / Loyal / Regular, yearly value, CLV; on the profile and in the Guest value & churn risk report | M7 |

## 5.2 Reservations and tables

Floor plan/live status ✅ · walk-in queue ✅ (RPOS Waitlist) · shift/merge/turnover ✅ · no-show status ✅ ·
deposits ✅ M8 (taken as a customer advance, used on the bill, refunded or kept on no-show with a journal entry: `reservations.py`) ·
estimated wait time ✅ M8 (table turn time and queue: `reservations.estimates`) · no-show & conversion report ✅ M8 (Reservations report).

## 5.3 Staff and outlet operations

Employee master/role/outlet ✅ · cashier drawer and shift handover ✅ · waiter mobile layout ✅ · staff performance ✅ ·
attendance / leave / roster ✅ M9 (RPOS Roster Shift, time clock with PIN → RPOS Attendance + HRMS Employee Checkin, late / overtime,
RPOS Leave Request) · checklists ✅ M9 (templates, daily runs, critical-task alerts, photo / reading checks) · maintenance and incident
logs ✅ M9 (RPOS Equipment, RPOS Maintenance Log with service due, RPOS Incident with root cause) — `staffops.py`.

## 6. Payments and accounting

Cash/card/wallet/gateway ✅ · split and partial ✅ · refunds ✅ · Moyasar failure handling ✅ · denominations and shift
cash ✅ · card terminal reconciliation ✅ (`terminals.reconcile`) · aggregator payouts ✅ ·
bank deposits / unmatched queue ✅ M5 (statement import, auto-match, book or ignore: `finance.bank_queue`) · petty cash and
expenses from the POS ✅ M5 (RPOS Cash Movement with PIN limit, posted to GL) · budget vs actual ✅ M5 (RPOS Outlet Budget, report).
GL/AR/AP/tax/fixed assets/statements are ERPNext's own and reachable from Reports (✅).

## 7. Day-end closing

Sales review ✅ (Day End report) · cash ✅ (shift close) · card ✅ · aggregator ✅ ·
inventory closing ✅ · supplier closing ✅ · one day-end document (RPOS Day Close) that blocks closing with unresolved
exceptions unless an authorised override (reason, user, time) ✅ · head-office daily summary ✅ (`finance.close_day`,
`send_consolidated`, Day-end close report) — **M5**.

## 8. Reports

All blueprint reports exist in the portal: deliveries (M6), supplier performance and pending POs (M4), expiry (M3),
feedback / churn / CLV (M7), attendance, checklists and maintenance (M9), reservations (M8), budget vs actual, petty cash,
bank reconciliation, day close (M5), outlet roll-up, transfers, master-data changes (M10).

## 9. AI

Sales forecasting ✅ (dashboard + demand calendar) · fraud/anomaly score ✅ (Loss prevention) · purchase price index ✅.
**Natural-language assistant, inventory assistant, upsell, automated daily summary, invoice OCR, wastage prediction,
anomaly push alerts ❌** → **M12**.

## 10. Architecture

Idempotency, audit history, role checks, integrations kept apart ✅. The blueprint's split into nine Frappe apps is
**not** recommended here: it would be a rewrite of a working app; modules are kept as packages inside `restaurant_pos`.
Offline POS ✅ (M2b: `offline.py`, service worker `/rpos-sw.js`).

## Build order

| M | Module | Blueprint sections |
|---|---|---|
| M1 | Menu & recipes — **done** (static checks; needs `bench migrate` + bench tests) | 3.2, 4.1 (prep recipes) |
| M2 | KDS & printing (item status, priority, token display, printer routing) — **done** | 3.3, 3.4 |
| M3 | Inventory (stock count + approval, batch/expiry, QC on receipt, staff-meal/comp issue) — **done** (static checks; needs `bench migrate` + bench tests) | 4.1 |
| M4 | Procurement (approval matrix, quotations, 3-way match, templates, budget, duplicate check, anomalies, supplier performance) — **done** | 4.2 |
| M5 | Day-end closing, bank deposits, petty cash, budgets — **done** | 6, 7 |
| M6 | Delivery management — **done** | 4.4 |
| M7 | CRM (tags, consent, coupons, campaigns, feedback, CLV/churn, credit limit) — **done** (static checks; needs `bench migrate` + bench tests) | 5.1, 3.3 |
| M8 | Reservations gaps — **done** | 5.2 |
| M9 | Staff operations (checklists, maintenance, incidents, attendance) — **done** | 5.3 |
| M10 | Multi-outlet (brand/region, central menu publish + overrides, transfers, central kitchen, master audit) — **done** | 3.1 |
| M11 | Website and kiosk ordering — **done** | 3.3, 4.3 |
| M12 | AI and automation — **not started** (left out of this release) | 9 |
| M2b | Offline POS — **done** | 3.3, 10 |

Every module was checked statically (unit tests of the `*_core.py` rules, lint, JS syntax) on a machine without Frappe;
each site needs `bench migrate`, then the bench tests, before use.
