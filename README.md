# Restaurant POS for ERPNext v16

A touch-friendly restaurant POS that installs as a normal Frappe app. It never modifies ERPNext or Frappe code.
It creates **standard Sales Invoices and Payment Entries** through the public API, so your accounts, GST and
reports keep working exactly as before.

**What it does:** floor and table view · dine-in / takeaway / delivery · KOT by kitchen station · Kitchen Display ·
portions and modifiers · item void and order cancel with manager PIN · discounts with approval · GST, service charge,
packaging, tips, round-off · split bill (by item / equal) · multiple payment modes · thermal 80/58 mm printing ·
shift open/close with cash count · Day End and Sales Analysis reports · full audit log.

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

### One screen, role-based access

Everything runs on **/app/rpos**. What a person sees depends on the access chosen for them:

| Access | Can do |
|---|---|
| Waiter | tables, take orders, send to kitchen, print pre-bill, mark food served |
| Cashier | everything a waiter does + take payment, split bill, bills, open/close shift |
| Kitchen | kitchen screen (tickets) and sold-out items only |
| Manager | everything + staff & PINs, approvals (void, cancel, big discounts), reports |

The server checks the same rules on every action, so hiding a button is not the only protection.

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
| Sold-out items | top bar → **Menu** (managers) |
| Close shift | top bar → **Shift open** → enter counted amounts → prints a shift report |
| Reports | *RPOS Day End*, *RPOS Sales Analysis* (by item / category / waiter / table / hour / type / date) |

Printing uses the browser print dialog, so it works with any thermal printer that has a driver. Set the receipt
width (80/58 mm) on the outlet. For silent printing, set the thermal printer as the default printer and start
Chrome with `--kiosk-printing`.

## 4. How it posts to ERPNext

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

## 5. Tests

```bash
bench --site test-site set-config allow_tests true
bench --site test-site run-tests --app restaurant_pos
```

The tests cover server pricing, KOT creation, the stale-version guard, discount, split bill, short payment,
and that a retried settlement does not create a duplicate invoice.

## 6. Upgrade / uninstall

```bash
bench update --apps restaurant_pos     # or git pull in apps/restaurant_pos
bench --site your-site migrate && bench build --app restaurant_pos
```

`bench --site your-site uninstall-app restaurant_pos` removes all RPOS DocTypes and data. Sales Invoices and
Payment Entries remain as normal accounting documents, and nothing standard is left broken.

## 7. Not included yet (roadmap)

Recipe-based ingredient consumption (Stock Entry), wastage, reservations calendar, loyalty/wallet, QR table
ordering, Swiggy/Zomato integration, offline mode, ESC/POS raw printing via QZ Tray. The data model already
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
