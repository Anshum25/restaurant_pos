# Restaurant POS for ERPNext v16

A restaurant management portal and touch POS that installs as a normal Frappe app. It never modifies ERPNext or
Frappe code. It creates **standard Sales Invoices, Payment Entries and Purchase Receipts** through the public API,
so accounts, VAT and stock keep working exactly as before. POS users (Admin, Manager, Staff) work only in the
portal at **/app/rpos** and never see the ERPNext desk.

**What it does:** floor plans per floor with tables drawn to size (drag to arrange) · dine-in / takeaway / delivery ·
menu with dish photos, Arabic names and calories · kitchen tickets by station and kitchen display · portions and
modifiers · void, cancel and discount approvals · VAT (inclusive), tips, round-off · split bill · Mada / card / cash
payments · bilingual simplified tax invoice on 80/58 mm printers · shifts with cash count · material requests
(Manager to Admin) · purchase orders, receiving and stock · suppliers and raw materials with par levels ·
25 in-portal reports with charts, CSV export and print, including a full profit & loss statement and the Sufra RMS analytics (menu engineering, prayer-time
rhythm, revenue per seat-hour, Saudi demand calendar, loss prevention and more) · full audit log.

### Saudi restaurant setup

On the first `bench migrate` after this version, the `saudi_demo_setup` patch builds a ready Saudi restaurant
(the Admin can re-run it from **Settings**; it only adds what is missing):

* company **Sufra Restaurant** in **SAR** with a **15% VAT** template (menu prices include VAT) and no rounding
* payment methods Cash, Mada, Visa / Mastercard, Apple Pay, STC Pay
* outlet **Sufra - Riyadh Olaya**, made the default outlet (Admins can switch outlets in Settings)
* 26 dishes in 6 categories with photos, Arabic names and calories, plus modifiers (rice choice, spice level, sides)
* 3 floors (Ground, Family, Rooftop) with 38 tables at their real position and size
* 9 suppliers, 47 raw materials with par levels, last rates and opening stock
* a recipe for every dish (raw materials per plate), saved as its default BOM; a recipe you already made is kept
* demo user `admin@rpos.local` (its password is printed once in the migrate output)

The previous menu items are hidden (not deleted) the first time it runs. Calorie values are estimates; confirm them
before printing them on a public menu. Dish photos and their licences are listed in
`restaurant_pos/public/images/menu/CREDITS.md`.

---

## 1. Install

```bash
cd ~/frappe-bench
bench get-app https://github.com/<you>/restaurant_pos     # or: bench get-app /path/to/restaurant_pos
bench --site your-site install-app restaurant_pos
bench build --app restaurant_pos
bench restart
```

The installer:

* creates just two desk roles: **RPOS Manager** (back office + POS) and **RPOS User** (the shared POS device login)
* creates the Kitchen and Bar stations and the default discount reasons
* if your site already has a Company, it also creates a ready outlet: **Main Restaurant**, 10 tables, the company's
  warehouse, price list, default tax template, Walk-in Customer, and every Mode of Payment that has an account
  for that company
* if no Staff exists yet, it adds one staff member, **"Manager" with PIN `1234`**. **Change this PIN right away**
  in *RPOS Staff*.

## 2. First run (about 2 minutes)

1. Open **/app/rpos**, or click the *Restaurant POS* tile on the Apps screen or in the sidebar workspace.
   If nothing was set up automatically, a **Setup screen** asks for: company, outlet name, number of tables,
   manager PIN, and whether to import your existing sellable Items as the menu.
2. In **RPOS Outlet**, check the following:
   * *Sales Taxes Template (GST)*: use your CGST/SGST template. Inclusive pricing works if the template rows
     have "Is this Tax included in Basic Rate?" ticked.
   * *Service Charge %* plus its account, *Packaging Charge* plus its account, *Tips Account* (optional).
   * *Payment Modes*: tick **Is Cash** for cash (cash can give change). Tick **Is Credit** for a house account
     (the invoice stays unpaid against the named customer).
     Every mode needs a default account for the company in the standard *Mode of Payment* setup.
   * *Update Stock on Sales Invoice*: tick this only if your menu Items are stock items.
3. Add staff from the POS screen itself (**Staff** button, managers only): name, access and a **4-digit PIN**.
4. In **RPOS Menu Item**, set the category, veg/non-veg, kitchen station, photo, portions (Half/Full) and
   modifier groups (spice level, add-ons).
5. Each tablet/counter logs in once as a desk user with **RPOS User**. Staff then tap their name and enter their PIN.

### Moving from another system (Admins)

**Masters > Import data** brings in the data of the previous POS from Excel (.xlsx) or CSV.

1. **Download a template**: one workbook with a sheet per module, or Excel / CSV per module. Required headings are marked
   with `*`; the Excel files have drop-downs with your existing records, notes on every column and a *Read me* sheet.
   An export of the old system also works: common English and Arabic headings are recognised.
2. **Upload and match**: check which column of the file belongs to which of ours, and correct it if needed.
3. **Check**: runs every rule without saving and lists each refused line with the reason.
4. **Import**: runs in the background (the `long` queue). Refused lines can be downloaded, corrected and uploaded again.

| Section | Templates |
|---|---|
| Organisation | Branches |
| Menu | Kitchen stations, Menu categories, Modifiers, Dishes, Dish portions |
| Purchasing & recipes | Suppliers, Raw materials, Recipes, Opening stock |
| Floor, staff & service | Floors, Tables, Users, Delivery platforms, Discount reasons |
| Guests | Customers, Reservations |
| History | Past sales, Past purchases |

* Importing the same file twice creates nothing twice. Existing records are updated; an empty cell changes nothing.
* A bill or recipe with one bad line is refused as a whole, never saved in half.
* **Opening stock is posted** to ERPNext (Stock Reconciliation). **Past sales and purchases are not**: they only feed the
  POS reports, because the old system's accounts already contain them.
* Limits: 10 MB per file, 20,000 lines per sheet. Split longer histories, for example by month, without cutting a bill in two.
* Not imported: payment methods (set up in ERPNext with their accounts) and unpaid customer or supplier balances (use
  ERPNext's *Opening Invoice Creation Tool*).

Columns, headings and rules live in `restaurant_pos/importer/schema.py`; templates, matching and help all follow from it.

### Three user types

Everything runs on **/app/rpos**. Admins and Managers create logins on the **Users** screen.

| User type | Can do |
|---|---|
| **Admin** | everything: all users, menu and photos, purchasing, approve or reject material requests, settings, all reports |
| **Manager** | runs the floor: orders and payments, floor plan editor, Staff users, approvals (void, cancel, big discounts), raise material requests, receive goods, reports |
| **Staff** - Cashier | tables, orders, payments, bills, shift |
| **Staff** - Waiter | tables, orders, send to kitchen, pre-bill |
| **Staff** - Kitchen | kitchen display and sold-out items |

The server checks the same rules on every action, so hiding a button is not the only protection. Users with any
Restaurant POS role (and no System Manager role) are always sent back to the POS if they try to open the desk.

### Purchasing flow

1. **Manager** raises a material request (search materials, or "Low stock" fills in everything below par).
2. **Admin** gets a live notification, then approves (can change quantities) or rejects with a reason.
3. **Admin** turns the approved request into a purchase order for a supplier.
4. When goods arrive, the **Manager** or **Admin** receives them (actual quantities and rates). The POS posts an
   ERPNext Purchase Receipt into the outlet warehouse, so stock and last purchase rates update.

## 3. Daily use

| Step | Where |
|---|---|
| Open shift (enter cash in drawer) | top bar → **No shift** |
| Seat guests | tap a green table → choose guest count |
| Take order | tap items (a popup opens for portions/modifiers) → **Send to Kitchen** |
| Add more later | open the table again → add → **Send to Kitchen** (new KOT round) |
| Kitchen | kitchen staff log in on the same screen and land on the ticket view: *Start cooking → Mark ready → Served* |
| Pre-bill | **Print Pre-bill** (only a printout; no bill or invoice is created) |
| Payment | **Pay** (cashier/manager) → the bill and Sales Invoice are created only here → discount / tip / service toggle → enter amounts per mode → **Complete payment** |
| Split | *More → Split bill by items*, or "Split equally" on the pay screen |
| Move / merge tables | *More → Move to another table / Merge* |
| Void / cancel | tap a sent item, or *More → Cancel order* (needs a reason and a manager PIN) |
| Sold-out items | **Kitchen > Item on / off**, or **Menu** (managers) |
| Close shift | top bar → **Shift open** → enter counted amounts → prints a shift report |
| Reports | **Reports** in the portal (see below), or *RPOS Day End* / *RPOS Sales Analysis* in the desk |

Printing uses the browser print dialog, so it works with any thermal printer that has a driver. Set the receipt
width (80/58 mm) on the outlet. For silent printing, set the thermal printer as the default printer and start
Chrome with `--kiosk-printing`.

## 4. Reports

Open **Reports** in the portal sidebar (Managers and Admins). Every report is in one searchable list down the left:
type a few letters to find it, star the ones you open every day (they move to **Favourites** at the top), and the last
six you opened stay under **Recently opened**. Drag the list's right edge to set how wide it is (double-click the edge
to put it back to the default). All three - favourites, recents and the width - are kept in that browser. On a narrow
screen the list slides in over the report instead. Pick a period at the top (today, yesterday, 7 / 30 / 90 days, this month or custom); every report
exports to CSV and prints. Amounts in the Sufra reports are net of VAT.

| Group | Report | Reads | Who |
|---|---|---|---|
| Sales & service | Sales summary, Item sales, Floors & tables, Staff performance, Shifts | RPOS Bill, Order, Shift | Manager |
| | **Revenue per seat-hour**: net sales per seat by floor and hour, sitting time, seat turns | RPOS Bill, Order, Table, Floor | Manager |
| | **Kitchen ticket times**: minutes from send to Ready by station and hour, late tickets | RPOS KOT | Manager |
| | **Sales per labor hour** by weekday and hour | RPOS Bill + HRMS Employee Checkin (else the hourly demand map) | Manager |
| Profit | **Profit & loss**: revenue, cost of sales, gross profit, operating expenses and net profit, by day / week / month, with filters for outlet (or all outlets), channel, cost-of-sales basis, comparison period and accounting expenses | RPOS Bill, BOM / Stock Ledger / RPOS Purchase, RPOS Staff, delivery platform terms, GL Entry | Admin |
| | **Menu engineering**: stars / plowhorses / puzzles / dogs with what to do | RPOS Bill Item + default BOM cost | Admin |
| | **Recipe cost & profit per dish**: every raw material in each dish's recipe with quantity and cost per plate and for all plates sold, selling price, profit and margin; pick one dish for its recipe card. Material cost: current (stock value, else last purchase price), average purchase price of the period, or as saved in the recipe | default BOM, RPOS Raw Material, Bin, RPOS Purchase, RPOS Bill Item | Admin |
| | **Recipe vs actual usage**: ingredients used beyond what the recipes explain | BOM, Stock Ledger Entry (outlet warehouse) | Admin |
| | **Delivery profit**: where each riyal goes per platform (food, commission, promo, packaging, profit) | RPOS Bill, BOM cost, Settings > Delivery platforms | Admin |
| | **Prime cost trend**: food + labor as % of net sales by day | BOM cost, Salary Slip (if HRMS) | Admin |
| Saudi operations | **Prayer-time rhythm**: orders 20 min before / after each adhan, and the rebound | RPOS Order + Umm al-Qura times for the outlet | Manager |
| | **Saudi demand calendar**: next 120 days (Ramadan, Eids, paydays, holidays) with a weekly forecast | last 8 weeks of sales | Manager |
| | **VAT & ZATCA**: output / input VAT, plus e-invoice status when the KSA compliance app is installed | RPOS Bill, Purchase, Sales Invoice Additional Fields | Admin |
| | **Workforce cost & Saudization**: payroll, employer GOSI, expat levy, Saudization ratio Qiwa counts, cost by role | RPOS Staff wages, Salary Slip, Settings > Workforce cost | Admin |
| Control | Voids & discounts, Purchases & requests | RPOS Audit Log, Purchase, Material Request | Manager / Admin |
| | **Loss prevention**: voids, discounts, reprints, cancels per person with a risk score against peers | RPOS Audit Log, Bill | Manager |
| | **Waste & write-offs**: dishes voided after the kitchen got them, stock written off | RPOS Order, Stock Entry type *Wastage* | Manager |
| | **Supplier price index** by material category (first month = 100) | RPOS Purchase | Admin |
| Growth | **Daily sales rhythm**, **Guest retention** (cohorts of named guests), **Outlet league table** | RPOS Bill, KOT, Audit Log | Manager / Admin |

To get the most out of them:

* **Recipes**: in **Menu**, edit a dish and add the raw materials of one plate under **Recipe** (quantity in each
  material's own unit, e.g. 0.25 Kg). It is saved as the dish's default **BOM**; a changed recipe becomes a new BOM
  and the old one is switched off. Food cost, margins, menu engineering, recipe variance and the recipe cost report use
  it. Dishes without one count as zero cost and the report says how many.
* **Outlet coordinates**: set latitude / longitude in **Settings** for prayer times (empty = Riyadh).
* **Time and dates**: the site runs on **Asia/Riyadh**. A migrate sets it there once if it is on another zone,
  says so in the log, and clears the prayer-time cache so it is refetched against the right clock. Everything on
  screen is read on the restaurant's clock, never the till's: a till in another country, or with a clock that is
  simply wrong, still shows Riyadh time, the right prayer phase and the right ticket ages, because boot sends the
  server's time and the restaurant's UTC offset and the browser corrects for its own error. Dates are shown in one
  format everywhere, `08 Dec 2026`, with the month spelled rather than numbered: `12/07/2026` reads as two different
  days either side of the Gulf.
* **Waste**: record spoiled stock as a Stock Entry of type **Wastage** (created on install) from the outlet warehouse.
* **Labor and Saudization**: on the **Users** screen an Admin enters each person's job title, monthly wage, GOSI wage,
  Saudi nationality and Qiwa documentation (Admins only see these). Set the GOSI rates and expat levy in **Settings**.
  A submitted Salary Slip of the linked Employee replaces the typed wage. Employee Checkins (HRMS) give sales per labor hour.
* **Profit & loss**: rent, utilities and other running costs come from ERPNext accounting (GL Entries on Expense
  accounts). Give each outlet its own **Cost Center** so they can be told apart; with one outlet per company the whole
  company is used. Cost of goods, stock and round-off accounts are skipped (the POS data already counts them), and so are
  salary accounts when staff wages are entered. *Cost of sales* can be the recipe cost of the dishes sold plus waste, the stock
  that left the outlet warehouse, or the purchases received. With one channel chosen, costs that cannot be traced to a
  channel are shared out by its share of net sales.
* **Delivery platforms**: in **Settings > Delivery platforms**, add each platform customer with its commission %,
  promo co-funding % and packaging / fees per order.
* Hijri dates use the `hijridate` package (Umm al-Qura) when it is installed on the bench
  (`bench pip install hijridate`); otherwise the arithmetic calendar, which can be a day off.
* The demand calendar's event multipliers (Ramadan +18%, Eid al-Fitr +35%, payday +12%, ...) are planning
  assumptions: compare them with your own history.

These reports implement the **Sufra RMS** report designs on the POS's own data.

### ERPNext's own reports (Admins)

Below the restaurant reports the list carries ERPNext's standard reports for the modules an owner actually asks for,
each one tagged `ERP`:

| Department | Where it comes from | Examples |
|---|---|---|
| Financial statements | Accounts | Balance Sheet, Profit and Loss Statement, Trial Balance, General Ledger, Cash Flow, Accounts Receivable / Payable, Gross Profit |
| Accounting | Accounts | Sales / Purchase Register, Item-wise Sales & Purchase Tax, Payment Period, Bank Reconciliation, ... |
| Selling | Selling | Item-wise Sales History, Sales Analytics, Customer Acquisition, Quotation Trends, ... |
| Buying | Buying | Purchase Order Analysis, Item-wise Purchase History, Supplier Quotation Comparison, Purchase Analytics, ... |
| Stock & inventory | Stock | Stock Balance, Stock Ledger, Stock Ageing, Stock Projected Qty, Batch-wise Balance, Item Shortage, ... |

Nothing is hard-coded: the list is read from ERPNext's `Report` records each time, so a report your bench adds (or a
custom report filed under one of these modules) appears by itself, and a disabled one disappears. The POS passes the
company of the outlet and the period chosen at the top of the screen; every other filter keeps the ERPNext default.
Only **Admins** see them - these reports cover the whole company, not one outlet.

**Only the ones that work are listed.** ERPNext ships around 130 reports for these modules, and most of them either
want a filter the POS cannot guess ("Please select Customer") or have nothing to show for a restaurant. Offering all
of them would bury the few that matter, so each report is tried once against this company over the last 365 days and
only those that run **and return rows** are listed. The trial runs happen a couple of seconds at a time while the
report screen is open - the list fills in over the first few seconds, with a line at the foot of it saying how far
the check has got - and the verdict is cached for a day per company. The same line then says how many were left out,
with **Show all** to see them anyway and **Check again** to start over (after loading data for the first time, say).
`bench clear-cache` also forces a fresh check.

## 5. How it posts to ERPNext

| POS action | Standard document | How |
|---|---|---|
| Complete payment | **Sales Invoice** (submitted) | `frappe.new_doc` → `insert()` → `submit()`. Taxes come from your template, service charge / packaging / tip are extra tax rows on your accounts, bill discount uses "Additional Discount on Net Total" |
| Each non-credit payment | **Payment Entry** (Receive) against the invoice | `get_payment_entry()` → `submit()` |
| Credit / house account | nothing extra; the invoice stays outstanding | standard receivables |
| Cancel invoice in desk | the POS bill is marked Cancelled and logged | `doc_events` hook (read-only) |

* **No custom fields** are added to any standard DocType. The bill stores the invoice link, and the invoice
  *Remarks* field says which bill/order it came from.
* **Retry-safe:** settling locks the bill row. If the bill is already paid, the call returns the existing
  invoice instead of creating a second one, and the whole settlement runs in one DB transaction.
* **Concurrent edits:** every order has a version number. If two devices edit the same table, the second one is
  told to reload instead of overwriting the first one's changes.
* Prices are always recalculated on the server (Item Price, portion rate, modifier price). Prices sent by the
  browser are ignored.

## 6. Tests

```bash
bench --site test-site set-config allow_tests true
bench --site test-site run-tests --app restaurant_pos
```

The tests cover server pricing, KOT creation, the stale-version guard, discount, split bill, short payment,
that a retried settlement does not create a duplicate invoice, and that every report runs. Prayer times, Hijri
dates and the risk score have plain unit tests: `python -m unittest restaurant_pos.tests.test_saudi_time`,
and so do the import templates (needs `openpyxl`): `python -m unittest restaurant_pos.tests.test_importer_core`.

## 7. Upgrade / uninstall

```bash
bench update --apps restaurant_pos     # or git pull in apps/restaurant_pos
bench --site your-site migrate && bench build --app restaurant_pos
```

`bench --site your-site uninstall-app restaurant_pos` removes all RPOS DocTypes and data. Sales Invoices and
Payment Entries remain as normal accounting documents, and nothing standard is left broken.

## 8. Not included yet (roadmap)

ZATCA phase 2 e-invoicing and the QR code on receipts (use the KSA compliance app on the ERPNext side),
recipe-based ingredient consumption (Stock Entry), wastage, reservations calendar, loyalty/wallet, QR table
ordering, delivery platform integration, offline mode, ESC/POS raw printing via QZ Tray. The data model already
has `company` and `outlet` on every transaction, so these can be added without changing what exists.

## Security notes

* Staff PINs are stored in a Frappe **Password** field (encrypted at rest, never returned to the browser).
* PIN sessions are random tokens held in Redis for 16 hours. Logging out of the desk does not end them;
  use *Switch user* on the POS.
* All POS methods require a POS role on the logged-in desk user.

---

## CI/CD (push to `main` = deploy to test2)

`.github/workflows/ci-cd.yml` runs on every push and pull request:

1. **Checks**: ruff lint, Python compile, JSON validation, JS syntax.
2. **Sync code** (pushes to `main` only, after checks pass): SSH into the server and run
   `.github/scripts/deploy.sh`, which fast-forwards `apps/restaurant_pos` to the pushed commit.
   It refuses if the server copy has uncommitted changes.

After a sync, run on the server as needed (or set the repo variable `RUN_BENCH_STEPS=1` to automate):

```bash
cd /home/skydot/test2
bench --site test2.itfarmer.in migrate          # DocType / JSON changes
bench build --app restaurant_pos                 # JS / CSS changes
bench --site test2.itfarmer.in clear-cache
sudo supervisorctl restart test2-web: test2-workers:   # Python changes (test2 only, not the whole bench)
```

| Where | Name | Value |
|---|---|---|
| Secret | `SSH_HOST` | server IP |
| Secret | `SSH_PRIVATE_KEY` | key GitHub Actions logs in with |
| Secret | `SSH_USER` / `SSH_PORT` / `SSH_KNOWN_HOSTS` | optional (defaults `skydot` / `22` / keyscan) |
| Variable | `BENCH_PATH` | `/home/skydot/test2` |
| Variable | `SITE_NAME` | `test2.itfarmer.in` |
| Variable | `RUN_BENCH_STEPS` | optional, `1` = also migrate/build/restart |

The server pulls with a read-only deploy key (`git@github-restaurant-pos:...` in `~/.ssh/config`).

---

## Reservations: Eat App integration (dine-in)

Eat App is the reservation and table hub; bookings from Eat App, **Wddk** and other channels reach the POS through it.

**Flow.** Booking → webhook (plus a reconciliation poll as backup) → **RPOS Reservation** → Reservations screen.
Seated in Eat App or with **Seat** on the POS → a dine-in ticket opens on the mapped table carrying
`eat_reservation_id` → items, bill (`cheque_dropped`), payment (`closed`), cancel (`voided`) and table moves go
back to Eat App → ERPNext Sales Invoice and Payment Entry are created by the normal POS flow (the invoice gets a
read-only `Eat App Reservation ID` field for traceability; totals, taxes and ZATCA e-invoicing are untouched).

### Setup (Admin, no code)

1. `bench migrate` (creates the DocTypes, the Sales Invoice field and the default status mapping).
2. **/app/rpos → Settings → Reservations (Eat App)**:
   * paste the **Concierge API token**, pick *Sandbox* first, press **Test connection** (calls `/groups` and `/restaurants`);
   * under **Outlets** choose the Eat App restaurant for each POS outlet;
   * give Eat App the **webhook URL** shown there and agree a **webhook secret** (enter it here);
   * enter the **Eat App table ID** next to each POS table;
   * press **Load statuses from Eat App** and check the **status mapping** (tick *Send* on the row used for each POS action);
   * when Eat App onboards the POS as a provider, fill **Ticket sync (POS Open API)**. Until then only reservation
     status is synced (seat / cancel / no-show / complete via `PATCH /concierge/v2/reservations/:id`).
3. Tick **Sync reservations with Eat App** and save. Switch to *Production* only after the sandbox run below.

Roles: settings and the sync log are **Admin** only; the Reservations screen and its actions are for Waiter,
Cashier, Manager and Admin. Each action is written to the audit log.

### How it behaves

| Topic | Behaviour |
|---|---|
| Duplicates | Each webhook is stored once (unique key: event ID header, delivery `meta.number`, or `type:id:updated_at`); replays answer `duplicate` and change nothing. Reservations are unique on `eat_reservation_id`; guests are matched to Customers by phone, then e-mail. |
| Out of order | An event older than the stored `updated_at` is ignored. |
| Ownership | Eat App owns reservation data; the POS owns tickets and payments. A Paid or Cancelled POS order is never changed by Eat App. |
| Eat App down | POS actions never wait for Eat App: changes are queued in **RPOS Eat App Sync Log** and sent after commit. Failures retry with backoff (30 s, 1, 2, 4 min … max 1 h); after *Max send attempts* the row is **Dead**, the Admin gets an Error Log entry and a POS toast, and can **Retry** from *Sync log*. |
| Rate limit | One shared token bucket (default 60 requests/minute, configurable). When it is empty, rows wait instead of failing. |
| Walk-ins | Not sent unless *Also send walk-in tickets* is ticked. |
| Privacy (PDPL) | Only name, phone, e-mail, party size and notes are kept. Logs store a redacted copy (tokens removed, guest details masked) and the raw payload is cleared once it has been processed. A daily job blanks guest details on reservations older than *Keep guest details (days)* (default 180) and deletes processed logs after 30 days. |

Scheduler: `eatapp.outbound.drain` and `eatapp.inbound.reconcile` run every minute (the poll itself runs every
*Check Eat App every* minutes, for today plus *Days ahead*); `eatapp.inbound.purge_pii` runs daily.

### Development and tests

```bash
# unit tests (no bench needed)
python -m unittest restaurant_pos.tests.test_eatapp_core
# integration tests (bench site, Eat App mocked)
bench --site <test-site> run-tests --module restaurant_pos.tests.test_eatapp
# local mock Eat App (Concierge v2 + POS v3, signed webhooks, outage switch)
python -m restaurant_pos.eatapp.mock_server --port 8765 --secret dev-secret \
    --webhook http://localhost:8000/api/method/restaurant_pos.eatapp.inbound.webhook
#   settings: API host override http://localhost:8765, POS API base http://localhost:8765/pos/v3, secret dev-secret
#   seat a mock booking:  curl -X POST "localhost:8765/_fire/res-mock-1?status=seated"
#   simulate an outage:   curl -X POST "localhost:8765/_down?on=1"
# end-to-end against the Eat App SANDBOX (refuses production)
EATAPP_TOKEN=... python scripts/eatapp_sandbox_e2e.py
```

Code: `restaurant_pos/eatapp/` (`core.py` pure helpers, `client.py` HTTP + rate limit, `provider.py`
`ReservationProvider` interface and `EatAppProvider`, `inbound.py`, `outbound.py`, `api.py`). Another reservation
platform is one new `ReservationProvider` subclass.

### Open items to CONFIRM with Eat App

Everything below is configurable or tolerant in the code and marked `TODO(EATAPP-CONFIRM)`:

1. **Webhook signing**: header name, algorithm (HMAC-SHA256 hex/base64 or shared secret) and whether a delivery/event ID header exists.
2. **POS Open API v3**: onboarding of a custom POS as provider, token issuance, base URL, ticket and table-move paths, exact payload nesting (we send `order_id`, `reservation_id`, `table_name`, `start_time`, `end_time`, `subtotal`, `tax`, `discount`, `total_spend`, `ticket.status`, `service_table_ids`, `metadata.eat_reservation_id`), and the meaning of `pos_service_id`.
3. **Reservation attributes**: names of source/channel (to tell **Wddk** bookings apart), guest fields, table IDs, `updated_at`, and the full status list from `/resources` (only `confirmed`, `seated`, `canceled` appear in the public docs).
4. **Table and floor-plan IDs**: whether they are available by API or only in webhook payloads (today they are entered by hand per table).
5. **Merged tables**: how Eat App wants a POS table merge reported (today: source ticket `voided`, target ticket updated with all tables).
6. **Walk-ins**: whether walk-in tickets without a reservation should be sent.
7. **Pre-paid reservations and deposits**: field names and accounting. Today amounts are only displayed (behind a setting) and never posted to ERPNext.
8. **Rate limit** (about 60/min is a third-party figure) and **pagination** of `GET /reservations`.

## Online orders: Deliverect and Grubtech (delivery apps)

HungerStation, Jahez, Keeta and the other delivery apps reach the POS through **one aggregator per outlet**:
Deliverect or Grubtech (Settings → Online orders). Turning both on for one outlet is refused, so an order can
never arrive twice.

**Code layout** (`restaurant_pos/channels/`)

| File | Role |
|---|---|
| `__init__.py` | `emit(order, ACCEPTED/READY/FINALIZED/CANCELLED/FAILED)` and `availability(item, on)`: the only calls the POS makes |
| `orders.py` | Canonical order → RPOS Order + kitchen tickets (shared by every aggregator), platform cancellation, menu rows |
| `queue.py` | **RPOS Channel Log**: every outbound call is saved, tried at once, then retried by the cron (backoff, 8 tries). Inbound webhooks are logged with names/phones masked |
| `grubtech_core.py` | Pure Grubtech parsing / status steps / menu payload (unit-tested, no bench) |
| `grubtech.py` | Grubtech webhooks, API calls, settings screen |
| `../integrations.py` | Deliverect (webhook URLs unchanged) |

Adding another aggregator = one module with `NAME`, `ready()`, `perform()`, `availability_jobs()` plus an entry in
`channels.PROVIDERS`.

**Accepting an order.** With *Accept orders automatically* off, a new order does **not** reach the kitchen display.
It waits behind the delivery button in the top bar (`N to accept`), which opens **Incoming delivery orders**: the app's
brand mark, the order number, how long it has been waiting, every line with its options and notes, the delivery address,
the amount and whether it was paid online, plus any warning the aggregator raised (a platform total that differs from
POS prices, for example). Only **Accept and send to kitchen** creates the kitchen tickets, so cooks never start on an
order that is then rejected. The button rings and opens by itself when the screen is idle, and the kitchen display shows
the same `N to accept` button next to its station filter. Every online order carries its app's brand mark - on the
incoming panel, on the order screen, in the takeaway / delivery queue and on the kitchen ticket - so staff can tell
at a glance which app sent it.

**Grubtech setup**: give Grubtech the webhook base URL `https://<site>/grubtech` (it posts to `/orders` and
`/orders/{id}/cancelled`) and the webhook key shown on the screen (sent by Grubtech as `X-API-KEY`). Enter the two API keys from the developer portal (Order Status API and Menu Item API;
the menu key may be left empty if one key covers both), Service ID, Integration ID and the branch's Store ID (from Grubtech support), press **Send menu**, then build the menu
in Grub Center. Fallback URLs if path-style webhooks are not possible:
`/api/method/restaurant_pos.channels.grubtech.order` and `...grubtech.cancelled?id=<order id>`.

**Status mapping**

| POS event | Deliverect | Grubtech |
|---|---|---|
| Accepted (auto or manual) | 20 | accept + started |
| All tickets ready | 70 | prepared |
| Served / paid | 90 | (dispatched for delivery) + completed |
| Cancelled in POS | 110 | cancel (or reject before acceptance) |
| Unknown item | 120 | reject `INVALID_ITEMS` |

Grubtech refuses skipped states, so missing steps are sent in order; a `STATE_TRANSITION_NOT_ALLOWED_ERROR` means
Grubtech is already past that step and is treated as done.

**To confirm with Grubtech** (marked `TODO(GRUBTECH-CONFIRM)` in the code): whether item `unitPrice` includes
modifier prices (a wrong guess only shows as "platform total differs" on the order), the meaning of item-level
`maxPermitted`, the production API URL, and whether they send our key in `X-API-KEY` on webhooks.

```bash
python -m unittest restaurant_pos.tests.test_grubtech_core   # no bench needed
```
