# Saudi compliance in Restaurant POS: setup and accounting guide

For the restaurant's admin, who sets things up, and the Saudi accountant (or Zakat/VAT advisor), who reviews the postings in section 5 before go-live.

The POS screens below are in the POS portal (`/app/rpos`) under **Masters** and need the Admin role. ZATCA onboarding is done in ERPNext (the POS no longer has a Saudi setup page).

| # | Requirement | Where |
|---|---|---|
| 1 | ZATCA Phase 2 e-invoicing (QR, hash, B2C reporting, B2B clearance) | ERPNext > **ZATCA Business Settings** (KSA Compliance app) |
| 2 | Arabic tax invoice on 80 mm receipts | Automatic (receipt and credit-note printouts) |
| 3 | Saudi restaurant chart of accounts | Already set up for Sufra Restaurant (see section 1) |
| 4 | Opening balances | Masters > Opening balance |
| 5 | Automatic posting | Automatic; month-end items under Masters > Month-end |
| 6 | Monthly VAT return in ZATCA format | Reports > VAT return |
| 7 | Zakat report for annual filing | Reports > Zakat |


---

## 1. Chart of accounts (do this first)

The Saudi chart of accounts is already set up for Sufra Restaurant. For a new company, run `bench --site <site> execute restaurant_pos.ksa.coa.ensure --kwargs "{'company': '<Company>'}"`. It can be run any number of times. It only adds what is missing and never deletes or renumbers your own accounts.

It creates the accounts below (an existing account with the same purpose is reused) and wires them up:

| No. | Account | Used for |
|---|---|---|
| 1101 | Cash | Cash payments |
| 1111 | Main Bank Account | Wire, cheque, platform payouts |
| 1121 | Mada Clearing | Mada card payments until the bank settles |
| 1122 | Visa / Mastercard Clearing | Credit card payments |
| 1123 | Apple Pay / STC Pay Clearing | Wallet payments |
| 1131–1133 | Jahez / HungerStation / Keeta Receivable | Delivery-platform orders until payout |
| 1410 | Input VAT 15% | VAT on purchases and platform commission |
| 1510–1550, 1590 | Fixed assets, accumulated depreciation | Kitchen equipment, furniture, leasehold, vehicles, IT |
| 2310 | Output VAT 15% | VAT on sales |
| 2320 | VAT Payable to ZATCA | Net VAT after the period is closed |
| 2330 | Zakat Payable | Zakat provision |
| 2340 | GOSI Payable | Employer GOSI accrual |
| 2350 | Staff Tips Payable | Tips collected for staff (not income, no VAT) |
| 2510 | End of Service Benefits Provision | EOSB accrual |
| 3110, 3120 | Owner's Current Account, Statutory Reserve | Equity |
| 4120 | Service Charge Income | Service charge (VAT-able) |
| 4130 | Packaging Charges Income | Delivery packaging (VAT-able) |
| 4190 | Sales Discounts | Bill discounts (shown separately from gross sales) |
| 5110 | Food Wastage | Spoiled stock, dishes voided after cooking |
| 5210 | Delivery Platform Commission | Commission kept by Jahez/HungerStation/Keeta |
| 5310, 5320 | GOSI Expense, End of Service Expense | Monthly accrual |
| 5330 | Government Fees and Expat Levy | Iqama, Muqeem, levy |
| 5400 | Zakat Expense | Annual Zakat |

It also:
- sets the company defaults (bank, cash, receivable, payable, discount account) and turns on discount accounting;
- creates the tax category **KSA Standard Rate 15%**, the sales template **KSA VAT 15%** (posting to 2310) and the purchase template **KSA Input VAT 15%** (posting to 1410);
- points each payment method at its account (Mada → 1121, Visa/Mastercard → 1122 and so on);
- gives each delivery platform customer its own receivable account;
- fills the empty accounts on the branch (service charge, packaging, tips).

Accounts that are still empty and have no entries yet are switched to SAR.

## 2. Opening balances

Masters > **Opening balance** works like the account rows of an ERPNext Journal Entry.

1. Choose the date the balances are for (normally the day before you start using the system).
2. On each row, pick the **account** (type to search) and enter the **debit** or the **credit**. Receivable and payable accounts also need the customer or supplier.
3. **Post opening entry**. Each post is its own Journal Entry (type *Opening Entry*), so you can enter balances in several goes: bank and cash today, fixed assets when the accountant sends them, and so on. Earlier entries are never changed.
4. Whatever does not balance goes to **Opening Balance Equity**. The accountant should clear it to capital or retained earnings once all the figures are in.
5. Unposted rows are kept in the browser until you post or clear them.
6. A wrong entry: under *Opening entries*, click **Cancel** on that entry only, give a reason, and enter it again correctly.

Stock is not entered here. Enter opening stock at cost with a Stock Reconciliation in ERPNext (/app/stock-reconciliation) for the branch's store, dated the same day.

## 3. ZATCA e-invoicing (Fatoora Phase 2)

ZATCA onboarding is done in ERPNext: open **ZATCA Business Settings** for the company (KSA Compliance app) and go through the six steps below there. The KSA Compliance app does the signing and sending; RPOS bills are signed and reported automatically once it is enabled.

| Step | What you do | What happens |
|---|---|---|
| 1. Seller details | Seller name exactly as registered, 15-digit VAT number, CR, national address (4-digit building no., street, district, city, 5-digit postal code), unit name, server, invoice types | Saves the company address and the ZATCA settings. E-invoicing stays off. |
| 2. ZATCA tool | Click *Install ZATCA tool* | Downloads ZATCA's signing SDK and Java (about 100 MB, once per server) in the background. Click *Check again* after a few minutes. |
| 3. Compliance CSID | Enter the OTP, click *Get compliance CSID* | Generates the key and CSR and gets the compliance certificate. |
| 4. Compliance checks | Click *Run compliance checks* | Sends six test documents (simplified and standard invoice, credit note, debit note) to ZATCA. All six must pass. The test documents are rolled back, so they never reach your accounts. **Run it when the restaurant is closed**: for about a minute, other users' bills and purchases can wait. If ZATCA answers "rate limited", run it again a few minutes later. |
| 5. Production CSID | Enter a **new** OTP, click *Get production CSID* | Gets the production certificate. |
| 6. Go live | Click *Enable e-invoicing* | From then on every paid bill is signed (hash, ICV, cryptographic stamp, QR). Simplified (B2C) invoices are reported to ZATCA, and standard (B2B) invoices are cleared. |

### Sandbox first, then production
- **Sandbox**: server *Sandbox*. The OTP is always `123345`. Use the test VAT number `399999999900003`. Nothing you send counts.
- **Simulation** (optional dress rehearsal): server *Simulation*. Use your real VAT number and an OTP from the Fatoora **simulation** portal.
- **Production**:
  1. Change the server to *Production* in step 1 and enter the real VAT number, CR and address.
  2. In the Fatoora portal (https://fatoora.zatca.gov.sa), go to *Onboard new solution unit / device* and generate an OTP. It is valid for one hour.
  3. Run steps 3 to 6. Each branch (unit) is onboarded once.

  Moving from sandbox to production needs a fresh onboarding. The sandbox certificate cannot be reused.

### After go-live
- **24-hour rule.** Invoices are sent right after payment. If the internet is down, an hourly job resends them. The screen shows the counts per status and warns about any B2C invoice older than 24 hours that is still not reported. Rejected invoices are listed in *Sales Invoice Additional Fields*. Fix the cause and resend.
- **No cancelling.** A paid invoice cannot be cancelled once e-invoicing is on. Use **Bills > Refund**, which makes a credit note (type 381) that is signed and reported like an invoice.
- **B2B buyers.** When taking an order, choose a customer and open *Business customer*. Enter the buyer's VAT number, CR and national address. The bill then becomes a standard tax invoice (فاتورة ضريبية) and is cleared by ZATCA before it is final. Without a VAT number it is a simplified tax invoice (فاتورة ضريبية مبسطة).
- **Tips** are never on the tax invoice. Service charge and packaging are invoice lines with VAT, as ZATCA expects.

## 4. The receipt (80 mm)

Nothing to configure beyond the branch's name, Arabic name, VAT number and CR (Masters > Branches). Each receipt shows:

- the title in English and Arabic: *Simplified Tax Invoice / فاتورة ضريبية مبسطة*, or *Tax Invoice / فاتورة ضريبية* for B2B, or *Credit Note / إشعار دائن*;
- the seller's name, VAT number, CR and address;
- the buyer's name, VAT number and address on B2B invoices;
- the invoice number, the date and time of issue, and the ICV counter;
- lines, discount, service charge, the total excluding VAT, VAT 15% and the total including VAT;
- the QR code: the signed Phase 2 QR once e-invoicing is live, or the Phase 1 TLV QR (seller, VAT number, time, total, VAT) before that.

Refunds print a credit note that refers to the original invoice. For 58 mm printers, set the print width in Masters > Branches.

## 5. Posting map (for the accountant's review)

Everything below posts automatically when the action happens in the POS. Please check the accounts and the treatment, then tick *Posting map reviewed* with the owner.

| Event | Document | Debit | Credit |
|---|---|---|---|
| Bill paid | Sales Invoice | Customer (walk-in, B2B or platform receivable 1131–1133) | Food & beverage sales (net); 4120 Service charge; 4130 Packaging; 2310 Output VAT |
| Bill discount | on the Sales Invoice | 4190 Sales Discounts | (reduces the receivable) |
| Payment | Payment Entry per method | 1101 Cash / 1121 Mada / 1122 Visa-MC / 1123 Wallet | Customer |
| Tip | Journal Entry | Payment method account | 2350 Staff Tips Payable |
| Bill on credit / delivery platform | Sales Invoice only | Platform or company receivable | as above |
| Refund (full or partial) | Credit Note (return Sales Invoice) + Payment Entry | Sales, 4120/4130, 2310 Output VAT (reversal) | Customer, then the payment method account when paid back |
| Item voided before the kitchen | none | | |
| Item voided after the kitchen | Stock Entry (Material Issue) from the dish recipe at stock value | 5110 Food Wastage | Stock (branch store) |
| Wastage (spoiled, expired) | Stock Entry (Material Issue) | 5110 Food Wastage | Stock |
| Goods received | Purchase Receipt | Stock | Stock Received But Not Billed |
| Supplier invoice | Purchase Invoice (supplier invoice no. and date required) | Stock Received But Not Billed; 1410 Input VAT | Supplier (Creditors) |
| Supplier payment | Payment Entry, oldest invoices first | Supplier | Bank / Cash |
| Platform payout | Journal Entry | 1111 Bank (amount received); 5210 Commission; 1410 Input VAT on commission | Platform receivable |
| Month-end GOSI and EOSB | Journal Entry | 5310 GOSI Expense; 5320 End of Service Expense | 2340 GOSI Payable; 2510 EOSB Provision |
| VAT period close | Journal Entry | 2310 Output VAT | 1410 Input VAT; 2320 VAT Payable to ZATCA (net) |
| Zakat provision | Journal Entry | 5400 Zakat Expense | 2330 Zakat Payable |
| Opening balance | Journal Entry (Opening) | each account / party | Opening Balance Equity (difference) |

Points to confirm:
- **GOSI rates.** They are set in RPOS Settings (/app/rpos-settings, Saudi and non-Saudi employer %). **They are 0 on this site now**, so the accrual posts nothing until they are entered. Common rates are 11.75% for Saudis on contracts from before July 2024 (lower for newer contracts) and 2% for non-Saudis. Confirm them with the accountant.
- **EOSB** uses Labor Law art. 84: half a month's wage per year for the first five years and a full month after. The monthly accrual is wage/24 or wage/12. Wages and the GOSI wage are set per user (Masters > Users).
- **Tips** are a liability to staff, not revenue, and carry no VAT.
- **Service charge** is revenue with 15% VAT.
- **Platform commission** is treated as a purchase with 15% VAT (Jahez, HungerStation and Keeta are VAT-registered). Untick the option in the payout dialog if an invoice has no VAT.

## 6. Monthly or quarterly VAT return

Reports > **VAT return**. Pick the period (monthly if annual taxable supplies are over SAR 40 m, otherwise quarterly).

- Boxes 1–16 follow ZATCA's VAT return form: sales (standard-rated, zero-rated, exempt, exports), purchases (standard-rated, imports, reverse charge, zero-rated, exempt), VAT due, corrections from previous periods and net VAT due.
- The figures come from posted Sales and Purchase Invoices (credit notes and returns in the adjustment column) plus input VAT booked by journal entry, such as platform commission. A *Tie to the ledger* table compares them with the Output VAT and Input VAT ledger balances. A difference means VAT was posted to those accounts by hand.
- Copy the figures into the VAT return on the ZATCA portal, file, then close the period in Masters > Month-end > **Close VAT period**, which moves it to 2320. Pay ZATCA from 2320 (SADAD).
- Deadline: the last day of the month after the period ends.

## 7. Zakat report

Reports > **Zakat**. Pick the financial year, the calendar (Hijri 2.5%, or Gregorian 2.5777%, i.e. 2.5% × 365/354) and the Saudi/GCC ownership share (Zakat applies to that share; the rest falls under income tax).

The report works out the Zakat base from the ledger:
- **Sources**: capital, reserves, retained earnings, owner's current account, provisions (EOSB and others) and long-term loans.
- **Plus** adjusted net profit for the year.
- **Less** deductions: net fixed assets and long-term investments.

The base is never less than the adjusted net profit. Zakat = base × rate × ownership share.

The result is a working paper for the accountant, who files the Zakat return on the ZATCA portal within 120 days of year end. Book the provision with Masters > Month-end > **Zakat provision**: leave the amount empty to use the report's figure, or enter the filed amount.

## 8. Month-end routine (Masters > Month-end)

1. **GOSI and EOSB accrual** for the month (one click; posting twice is blocked).
2. **Delivery platform payouts**: for each statement, enter the amount received and the commission.
3. **Supplier payments**.
4. After filing VAT: **Close VAT period**.
5. At year end: **Zakat provision**.

## 9. Things to know

- ERPNext is pinned to 16.25.0. HRMS was moved to v16.10.1, the release that matches it, because HRMS 16.60 breaks journal entries on ERPNext 16.25. A backup taken before the change is in `sites/rms.itfarmer.in/private/backups/20261208_091711-*`. The migrate removed two orphan doctypes (Employee Document, Asset Request) whose data is in that backup.
- Sales reports count paid bills. Fully refunded bills have the status *Refunded*, and their credit notes are in the accounts and the VAT return.
- ZATCA's gateway rate-limits (HTTP 429) when many documents are sent quickly. Live invoices are retried hourly, so this only matters when onboarding.
