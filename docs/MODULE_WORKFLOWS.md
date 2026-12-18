# Restaurant POS: module workflows

How each blueprint module works day to day: who does what, on which screen, what gets recorded or posted in
ERPNext, who approves, and what happens when something goes wrong. Modules M1–M11 and M2b are covered here (M12 AI is not built); the status
of every blueprint point is in [BLUEPRINT_GAP_ANALYSIS.md](BLUEPRINT_GAP_ANALYSIS.md).

Roles, as they appear in the POS: **Waiter**, **Cashier**, **Kitchen**, **Manager**, **Admin**.
"Masters" means the Masters screen of the POS (`/app/rpos`). It has nine main menus, named after ERPNext's
modules: **Company**, **Menu**, **Selling**, **Customers**, **Buying**, **Stock**, **Staff & equipment**, **Accounts** and **Head office** (only for
several branches). The sub-menus of a menu are tabs on its page, in the order the work is done; the bar on top (Previous / Next) leads from one to
the next.

The sidebar has nine entries: **Home** (Workflow, Command center), **Tables** (Floors & tables, Reservations), **Orders** (Live orders, Point of
sale, Deliveries, Order register), **Kitchen** (Kitchen display, Item on / off), **Accounts** (Bills, Cash book, Due payments, Day end), **Buying &
stock** (Requests, Purchasing, Stock count, What to order), **Menu**, **Reports** and **Setup** (Masters, Settings, Tasks & time clock). The screens
of an entry are tabs on top of its page; each user sees only what their role may open. Quick search (Ctrl K) finds every screen by name.

What the sidebar already opens is not repeated in Masters: **dishes** are under *Menu*, **floors and tables** under *Floors & tables > Edit floor*,
**suppliers** and **raw materials** under *Purchasing*. Previous / Next passes through these screens at the right point.

---

## Guided flow (the 12-stage pipeline)

Screen: **Guided flow**, first in the menu, for Managers and Admins. It opens by itself after the first-time setup.

| Phase | Stages |
|---|---|
| Set up once | 1 Head office, 2 Outlet setup, 3 Menu and pricing |
| Every order | 4 Order acquisition, 5 POS processing, 6 Kitchen execution, 7 Fulfilment |
| Money and stock | 8 Financial settlement, 9 Inventory and procurement, 10 Accounting |
| Grow | 11 Customer retention, 12 Business intelligence |

- The stages can be opened in any order. Each lists its steps, and every step opens the real screen.
- *To do* = needed before opening (counted in the setup progress). *Optional* = the restaurant works without it.
  *Waiting* / *late* = work for somebody now.
- A bar on the opened screen leads to the next step, the previous one, or back to the flow. It disappears when the
  user picks something else from the menu.
- A step the user's role may not open is not shown.

---

## M3 Inventory control

Settings (Settings > POS rules): *Quality check when receiving goods*, *Blind stock counts*, *Stock count variance a
Manager can approve*, *Warn about expiry (days ahead)*.
Per raw material (Purchasing > Materials & stock): *Shelf life (days)*, *Days of life required on arrival*,
*Check the temperature on arrival* + *Highest temperature allowed*.

### 3.1 Receiving goods with a quality check

| Step | Who | Screen | What happens |
|---|---|---|---|
| 1 | Manager | Purchasing > order > **Receive goods** | Enter what the driver brought per line ("Receiving now") and the rate if it changed. |
| 2 | Manager | same, *Quality check, lots and expiry* (always open when the setting is on) | Per line: **Rejected** qty and **Why**, **°C** (only materials marked for a temperature check), **Lot no**, **Expiry**. |
| 3 | System | — | Every line is checked (`inventory_core.qc_line`): a rejection needs a reason and cannot exceed what was delivered. With the setting on, a chilled or frozen material needs a reading at or below its limit, and the expiry must leave at least the required days. A failed rule stops the whole receipt with the reason, so nothing is half-posted. |
| 4 | System | — | **Accepted = delivered - rejected** goes into stock: one ERPNext **Purchase Receipt** (and Purchase Invoice when the outlet posts invoices) for accepted quantities only. |
| 5 | System | — | One **RPOS Receiving Check** per checked line (Pass / Partial / Fail, rejected value at the order rate). One **RPOS Stock Lot** per accepted line with a lot number or expiry; without an expiry date, the material's shelf life sets it. |
| 6 | System | — | Rejected goods stay **open on the purchase** (status Partly Received or Ordered) and can be delivered again or closed short. An audit line "Goods Rejected" records what went back and its value. |

**Exceptions**
- *Everything rejected*: no stock posting. The checks are kept, the order stays open, and the screen says so.
- *Too warm / too close to expiry*: the receiver must reject that quantity. The rule cannot be overridden on the screen, by design.
- *Purchase Receipt fails in ERPNext* (an account is missing, for example): the receipt is kept in the POS with the error in the stock note, as before M3.

Report: **Receiving quality checks** (pass rate and rejected value per supplier).

### 3.2 Lots and expiry

| Step | Who | Screen | What happens |
|---|---|---|---|
| 1 | System | — | Lots are created by receiving (3.1, when a lot number, an expiry or a shelf life is known) and by **Make batch** of a prepared material that has a shelf life (M1). Stock with neither is not a lot. |
| 2 | Manager | Masters > **Lots & expiry** > *Add a lot* | Stock already on the shelf (opening stock, older deliveries) can be given a lot and expiry by hand. |
| 3 | Kitchen / Manager | Masters > **Lots & expiry** | Shows expired and expiring lots (within the warning days); tick to see every lot. *Left* is an estimate: the stock on hand is taken to be the newest lots (oldest used first). |
| 4 | Manager | same, **Write off** | Posts the quantity as **Wastage** (reason Expired, or Spoiled if not expired yet). It uses the same Stock Entry as the Wastage screen, booked to Food Wastage, and closes the lot when nothing is left. |
| 5 | System | — | A lot whose estimated quantity reaches 0 is closed automatically the next time the list is opened. |

Lots are a POS record, not ERPNext batch numbers. ERPNext batches would make every recipe consumption, void and
wastage entry pick a batch. ERPNext also refuses to switch batches on for items that already have stock movements.

Report: **Lots & expiry** (today's lots, value expired, what was written off as expired in the period).

### 3.3 Physical stock count and variance approval

| Step | Who | Screen | What happens |
|---|---|---|---|
| 1 | Manager | **Stock count** > *Full stock counts* > *Start a count* | Choose all raw materials or one category, blind or not. The system quantity and valuation rate of each stock material in the outlet warehouse are recorded. Only one count per outlet can be open. |
| 2 | Kitchen / Manager | same > open the count | Enter the counted quantity (search box for long lists). An empty line means "not counted" and keeps its system quantity. **Save** as you go: several people and several sessions are fine. A **blind** count hides the system quantity from everyone but Admins until it is submitted. |
| 3 | Kitchen / Manager | **Submit for approval** | The system quantities are taken **again at this moment** (sales kept consuming stock during counting). Variance = counted - system, valued at the valuation rate, giving shortage, excess, net and total (shortage + excess). The count is stamped *Counted at* now and becomes **Pending Approval**. |
| 4 | Manager or Admin | same, **Approve and adjust stock** / **Reject** | **Admin** can always approve. A **Manager** can approve only a count someone else submitted, and only when the total variance is within the setting's limit (0 = Admin only). Rejecting needs a reason and changes nothing in stock. |
| 5 | System | — | On approval: one ERPNext **Stock Reconciliation** dated at *Counted at*, for the counted lines whose quantity changed. Differences go to the company's **Stock Adjustment Account** and the outlet's cost centre. ERPNext reposts anything that moved after that moment. Audit line "Stock Count" (who counted, who approved, net value). |

**Exceptions**
- *No differences*: approved, nothing posted ("No differences").
- *An item is batch- or serial-numbered in ERPNext*: left out of the reconciliation and named in the posting note, to be adjusted in ERPNext.
- *Company has no Stock Adjustment Account*: approval stops with that message and the count stays pending.
- *Wrong count*: reject with a reason, then start a new count.

Report: **Stock counts & variance** (counts, shortage / excess / net, and the materials that go missing most).
The existing **Recipe vs actual usage** report shows how much of a shortage recipes do not explain.

### 3.4 Staff meals and complimentary food

| Step | Who | Screen | What happens |
|---|---|---|---|
| 1 | Manager | Masters > **Staff meals & comps** | Choose **Staff meal** or **Complimentary**. Add dishes (they take out their recipe) and/or raw materials, *For whom* and a note. |
| 2 | System | — | One **Material Issue** Stock Entry from the outlet warehouse, type *Staff Meal* or *Complimentary* (created on first use), booked to **Staff Meals** (5120) or **Complimentary Food** (5130). The account is created under Indirect Expenses if missing. Audit line "Stock Issue". |
| 3 | System | — | A dish without a recipe is refused: issue its raw materials instead. |

Complimentary **bills** in the POS (100% discount) already take their stock out through recipe consumption and are in
the *Complimentary bills* report. This screen is for food that never goes on a bill: tastings, owner's guests,
samples. Spoiled or expired stock goes through **Wastage** (Food Wastage, 5110).

Report: **Staff meals & complimentary food** (cost and share of net sales).

---

## M7 CRM (blueprint 5.1)

| Workflow | Who | Steps | Recorded / posted |
|---|---|---|---|
| Guest details & consent | Waiter and up | Order > customer > profile > **Guest details & consent**: tags, allergies, preferences, birthday, anniversary, notes, SMS / WhatsApp / email consent | RPOS Guest Profile; consent changes stamped with time and staff. A guest with allergies raises a red alert when put on an order. |
| Coupon on a bill | Cashier | Pay screen > **Coupon** > code | Checked: dates, outlet, guest, minimum bill, uses, uses per guest. It becomes the bill's discount (reason *Coupon*, no manager approval). Used only when the bill is paid, and checked again under lock at payment. |
| Goodwill voucher | Manager | Profile > **Give a voucher** | Personal one-use code (RPOS Coupon, type Voucher), audit "Coupon Issued". |
| Campaigns | Manager | Masters > **Campaigns**: birthday / anniversary (days before), win-back (not seen for N days), one-off (date); tag, minimum visits, outlet; optional offer | A daily job sends only to guests who consented to that channel, once per occasion, each with a personal voucher. RPOS Campaign Send per message. *Preview* and *Send now* available. |
| Feedback | Waiter and up / guest | Profile > **Log feedback / complaint**; guest scans the receipt QR (setting) | RPOS Feedback. A guest rating of 2 stars or less becomes a complaint. Each link is signed, works once per bill, for 30 days. |
| Complaint follow-up | Manager | Masters > **Feedback & complaints** > **Resolve** | Resolution, optional sorry voucher, audit "Complaint Resolved". |
| Credit limit | Cashier | Paying on the house account | Refused when it takes the guest over their ERPNext credit limit. |

Reports: Guest value & churn risk, Feedback & complaints, Coupons & campaigns.

---

## M1 Menu and recipes (blueprint 3.2)

| Workflow | Who | Steps | Recorded / posted |
|---|---|---|---|
| Subcategories | Admin | Masters > Categories: parent | POS shows the top categories, with subcategory pills under them. |
| Schedules | Admin | Dish or category: days + from/to (overnight allowed) | Outside its hours a dish is greyed on the POS and refused by the server. |
| Channel prices | Admin | Dish: per channel (Dine-in, Takeaway, Delivery, QR, Online) a fixed price, a mark-up %, or *not sold here* | Priced on the server for POS, QR and platform menu pushes. |
| Combos | Admin | Dish *is combo* + its dishes | One bill line; a kitchen ticket line at each dish's station; stock from the dishes' recipes. |
| Prepared items | Admin / Manager | Raw material *Prepared* + batch recipe; Purchasing > Materials & stock > **Make batch** | ERPNext Manufacture Stock Entry; the batch becomes a lot (M3). |
| Yield | Admin | Raw material usable yield % | The recipe editor takes the net quantity; the BOM stores the gross. |
| Stock-based sold out | Admin (setting) | *Hide dishes when stock runs out* | Plates left are worked out from the recipe and the store; 0 greys the dish. |

---

## M4 Procurement (blueprint 4.2)

| Step | Who | Screen | What happens |
|---|---|---|---|
| 1 | Admin | Masters > Approvals & budgets | Approval rules per document (request / order / invoice), category and outlet: up to an amount a Manager approves, above it only an Admin. Monthly purchase budgets per category. |
| 2 | Any buyer | Masters > **Quotations** | Items and quantities sent to several suppliers; each supplier's quote (price, lead time) is entered; the comparison shows the cheapest and fastest per line. **Award** turns the chosen lines into purchase orders. In ERPNext: a Request for Quotation per request, a Supplier Quotation per supplier's prices, and the Purchase Order tied to the chosen quotation. No email is sent to suppliers. |
| 3 | Any buyer | Purchasing > order / **Templates** | Repeat orders start from an order template (Masters > Order templates, or *Save as template* on an order). Before saving, the order is checked: approval limit, budget (blocked unless an Admin overrides with a reason) and price anomaly against recent prices. |
| 4 | Manager | Purchasing > receive | Receiving with quality check, lots and expiry (M3 3.1). The Purchase Invoice is posted only with the supplier's invoice number and date; without them the goods still go into stock and the delivery waits under Supplier invoices. |
| 5 | Manager | Masters > **Supplier invoices** | The supplier invoice is entered against the receipt. A duplicate number / amount from the same supplier is refused. Lines are matched to order and receipt (3-way) within the tolerances; a mismatch holds the invoice for an Admin to approve or reject. |
| 6 | Manager | Reports | Supplier performance (on time, fill rate, QC passed, invoices matched, score); Pending orders & purchase trend. |

## M5 Finance, day-end and budgets (blueprint 6, 7)

- **Cash book** (Cash book screen): expense, withdrawal and top-up as before, plus *Expense with VAT* (the VAT is claimed back) and *Bank deposit*. A cashier's expense above the limit in Settings needs a Manager PIN. *Expense with VAT* and *Bank deposit* are posted to the GL at once; a failed posting is retried with *Post again*; a wrong entry is cancelled by an Admin with a reason, never deleted.
- **Bank reconciliation** (Masters > Bank reconciliation): the bank statement (CSV) is imported; lines are matched automatically to deposits, card settlements, aggregator payouts and payments (`finance_core.match_bank`). What is left sits in the unmatched queue: match by hand, book to an account, or ignore with a reason.
- **Budgets**: monthly budget per outlet for sales, food cost, labour, other expenses and petty cash; the Budget vs actual report compares.
- **Day end** (Day end screen): one checklist. The money and stock checks (card batches, aggregator orders, supplier invoices, unsent postings, expired lots, bank lines) are rows in it, each with a *Look* button. Closing with open points needs a reason, stored with user and time. A closed day can be reopened with a reason. The head-office summary of all outlets is emailed daily (`send_consolidated`).

## M6 Delivery (blueprint 4.4)

| Step | Who | Screen | What happens |
|---|---|---|---|
| 1 | Manager | Masters > Delivery zones; Deliveries > Riders | Zones by locality or distance: fee, free above, minimum order, estimated minutes. Riders: own staff or partner, on shift. |
| 2 | Cashier | Order (Delivery) | The address is checked against the zones; out of area is refused, the zone's fee is added. |
| 3 | Cashier / Manager | Deliveries | The order is assigned to a rider (or partner). The link button gives the rider's signed page, to copy or send by WhatsApp. |
| 4 | Rider | Rider page | Picked up → Delivered (proof: code from the guest, photo or name) or Failed / Returned with a reason. Cash collected is recorded. |
| 5 | Cashier | Deliveries | The rider hands in the cash; it is recorded against the shift. |
| 6 | Manager | Reports > Deliveries | Minutes order to door, on time, failed / returned, rider workload and cash, zones, complaints. |

## M8 Reservations (blueprint 5.2)

- **Deposit**: on a booking, *Take deposit* records a customer advance (Payment Entry) in any outlet payment mode; the suggested amount is per cover from Settings. At payment the deposit appears as its own payment line and is allocated to the invoice. A cancellation at least *refund hours* before the booking refunds it (Payment Entry), later it is kept (journal to *Forfeited Deposits*); a no-show keeps it when the setting says so. A Manager can also settle a deposit by hand (refund or keep).
- **Waitlist**: each waiting party sees an estimated wait from table turn times and the queue; the quoted minutes are stored and compared with the real wait in the Reservations report (conversion, no-shows, cancellations, deposits).

## M9 Staff operations (blueprint 5.3)

- **Checklists** (Tasks & time clock > Checklists): templates per kind and role, run daily; tasks can need a photo or a reading with limits. A failed critical task alerts the managers immediately (screen and email). Finished runs are scored and can be verified by a Manager.
- **Time clock**: clock in / out with own login or another staff member's PIN; late after the grace minutes, overtime after the set minutes; also written to HRMS Employee Checkin. A Manager edits attendance with a reason (logged). Missing shifts are marked absent daily.
- **Roster**: weekly shifts with overlap, rest-time and leave warnings; copy week; publish.
- **Leave**: staff request; a Manager approves or rejects; approval removes rostered shifts in the leave.
- **Equipment, maintenance, incidents**: equipment with service interval (due warnings); a problem is reported from the floor; repairs can be paid from petty cash; incidents with severity, and High / Critical ones close only with root cause and corrective action.

## M10 Head office and multi-outlet (blueprint 3.1)

- **Hierarchy**: Brand → Region → Area zone → Outlet; reports can be filtered by any level.
- **Central menu** (Masters > Menu publishing): with *Central menu* on, shared dishes are sold only where a menu publication has published them. A publication picks dishes and outlets, can take effect at a future date (published hourly), and records Published / Failed per outlet with the error; failed outlets can be retried.
- **Outlet overrides** (Masters > Outlet menu & prices): where the outlet allows it, the outlet manager requests a different price (within the allowed % ) or marks a dish unavailable; head office approves or rejects. Approved overrides apply to POS, QR and platform prices.
- **Stock transfers**: request → approval (when required) → dispatch (stock moves to the transit warehouse) → receive (differences logged as transfer variance). A central kitchen supplies outlets from their combined demand; central buying raises one RFQ or order for several outlets.
- **Audit**: changes to menu, prices, recipes, suppliers and outlets are logged (who, when, what changed) and listed in Masters > Change history.

## M2 Kitchen display and printing (blueprint 3.3, 3.4)

- **Dish status**: with *tick each dish ready* on, the kitchen taps each dish Queued → Preparing → Ready; the ticket follows its dishes.
- **Rush**: Order options > Rush, with a reason; the tickets go to the top of the KDS with a banner and print "RUSH".
- **Tokens**: takeaway / pickup orders (or all orders) get a daily token number; the customer display (`/token`, signed link) shows Preparing and Ready with a chime; the cashier marks a token collected.
- **Printers**: Masters > Printers & display. Routes send each document (KOT per station / order type, bill, receipt, token) to a printer: a network printer from the server (ESC/POS), the till's printer through QZ Tray, else the browser dialog. Failed prints are logged; a test print checks a printer.

## M11 Website and kiosk ordering (blueprint 3.3, 4.3)

| Step | Who | Screen | What happens |
|---|---|---|---|
| 1 | Admin | Settings > Website and kiosk ordering | Switch on `/order` and / or `/kiosk`; order types, payment choice, hours, earliest pickup, orders per 15 minutes. Links: Masters > Printers & display > Website & kiosk links (the kiosk link is signed). |
| 2 | Guest | `/order` (EN / AR) | Menu at website prices, portions and add-ons, cart, takeaway time or delivery address (zone fee and minimum from M6), name and mobile. Rate limited. |
| 3 | Staff | POS (waiting orders) | With *staff accept* on, the order waits like a QR order; accepted → kitchen. A payment link (Moyasar) can be sent after accepting. |
| 4 | Guest | tracking page | Received → Accepted → Preparing → Ready / Out for delivery. |
| 5 | Guest | `/kiosk` | Same menu on a counter screen; resets after the idle time; the order waits at the counter for payment. |

## M2b Offline billing and sync (blueprint 3.3, 10)

Settings > Offline billing: on / off, payment modes allowed offline (empty = cash only), hours after which offline billing
stops, price difference accepted without review.

| Step | Who | Screen | What happens |
|---|---|---|---|
| 1 | System | every POS load | The till keeps the menu, tables and offline settings; a service worker keeps the POS page and files so the till can be reopened without internet. |
| 2 | Waiter / Cashier | red bar "No connection" > **Open offline till** (opens by itself when the POS is loaded offline) | Takeaway or dine-in (table, guests), dishes with portions and add-ons, notes. **Send to kitchen** prints the kitchen ticket on the till's printer. |
| 3 | Cashier | offline till > **Pay** | Only the allowed modes; a card needs the approval code from a stand-alone terminal. A **provisional receipt** is printed (not a tax invoice; the number is `OFF-<till>-<n>`). |
| 4 | System | — | Every ticket is kept on the till. When the server answers again, waiting tickets are sent (`offline.sync`); each is replayed once (by its ticket id) as a normal order → kitchen ticket (already marked served) → bill → payment → tax invoice. Server prices win: a higher server total is closed with an "Offline price difference" discount, extra cash collected is noted. |
| 5 | Manager | Masters > Selling > **Offline tickets** | Tickets with a difference above the tolerance, or whose table had another order, show *Needs review*; failed ones (e.g. waiter without cashier rights, table missing) can be **sent again** after fixing the cause, or marked **Resolved** with what was done. |

Limits: only orders started offline can be worked on offline (orders opened before the outage are on the server);
no service charge, coupons or loyalty offline; the offline till stops after the set number of hours.
