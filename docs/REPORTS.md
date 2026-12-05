# RPOS reports: what each one is for

Open **Reports** in the left menu, pick a report on the left, then choose the period at the top: Today, Yesterday, 7 days, 30 days, 90 days, This month or Custom. The green button is the period you are looking at, and the dates are repeated in the top-right corner of the report. Some reports have extra dropdowns (filters) under the period buttons. Each report remembers its own filter choices until you leave the screen.

**Who sees what:** Managers see every report marked *Manager*. Admins see all of them. Waiters, cashiers and kitchen staff do not see reports.

**Outlet filter:** If an Admin has more than one outlet in the same currency, most reports show an **Outlet** dropdown. It defaults to the current outlet, and **All outlets** adds them together. Managers always see their own outlet.

**Net sales** in these reports means the amount after discounts, without VAT.

---

## Orders & bills

### Bill register *(Manager)*
**For:** finding any bill, and checking the day's bills one by one.
**Shows:** every paid bill with:
- time
- type
- table or delivery app and order number
- customer
- waiter and cashier
- subtotal, discount, VAT, tip and total
- how it was paid
- how many times it was printed
- its invoice number

A print count above 1 is shown in red. The totals at the top include how many bills were printed more than once and how many have no invoice.
**Filters:** Order type (all, dine-in, takeaway, delivery) and Outlet.
**Note:** it lists at most 2,000 bills, newest first. For a busy month, use a shorter period.

### Online orders *(Manager)*
**For:** seeing how each delivery app (Grubtech, Deliverect and others) is doing for you.
**Shows:**
- **Per app:** orders received, completed, rejected, cancelled after accepting, still open, sales, average basket, how many were paid online, and the average time to accept and to have the food ready.
- **Why orders were rejected or cancelled.**
- **The top 10 dishes on each app.**
- **A list of every online order.**

**Filters:** Outlet.
**Note:**
- *Time to accept* runs from the moment the order arrived to the moment the kitchen got the ticket. Automatic accept counts as 0.
- *Rejected* means cancelled before the kitchen got the ticket.

### Cancellations & voids *(Manager)*
**For:** knowing how much money is lost to cancelled orders and voided dishes, why, and who did it.
**Shows:**
- the value of cancelled orders and voided items
- how much of it the kitchen had already started (food likely wasted)
- a chart of reasons
- each cancelled order, with who cancelled it and who approved
- each voided item
- totals per staff member

**Filters:** Outlet.

### Discounts *(Manager)*
**For:** controlling discounts.
**Shows:**
- total discount, and discount as a % of sales before discount
- how many bills got one
- the average discount
- totals by reason and by the person who approved (or the cashier)
- every discounted bill, with its % of the bill

**Filters:** Outlet.

### Complimentary bills *(Manager)*
**For:** tracking food given away for free.
**Shows:** bills that were discounted 100%, or discounted with a reason containing *complimentary*, *free*, *house*, *FOC* or *staff meal*. You see them by reason, by approver and as a list, with the menu value given away.
**Filters:** Outlet.
**Tip:** add reasons such as "Complimentary" or "Staff meal" to the discount reasons in Settings so partial giveaways are counted too.

### Credit & due payments *(Manager)*
**For:** following up customers who paid on credit (on account).
**Shows:**
- credit given in the period
- how much has been collected since and how much is still due
- overdue bills
- totals per customer, including their oldest unpaid bill
- every credit bill with its due date

**Filters:** Outlet.
**Note:** *collected* and *still due* come from the bill's Sales Invoice in accounting. Payments received in accounting therefore show up here.

### Changes after pre-bill & reprints *(Manager)*
**For:** spotting a common fraud pattern: the bill is shown to the guest, then items are removed or the bill is printed again.
**Shows:**
- items added or voided after the pre-bill was printed, with value, who did it and who approved
- bill reprints and kitchen-ticket reprints
- totals per staff member
- bills printed more than once

**Filters:** Outlet.
**Note:** changes after the pre-bill are recorded only from the December 2026 update onward. Reprints are recorded for older bills too.

### Tips *(Manager)*
**For:** sharing tips fairly and seeing who earns them.
**Shows:**
- total tips
- how many bills had a tip
- the average tip
- tips as a % of sales
- tips by day, by waiter (with % of their sales), by cashier and by payment method

**Filters:** Outlet.

---

## Sales & service

### Sales summary *(Manager)*
**For:** the overall picture of the period.
**Shows:**
- net sales, with the change against the previous period of the same length
- bills, average bill and guests
- discounts and tax
- sales by day and by hour
- sales by order type and by payment method

**Filters:** Outlet.

### Item sales *(Manager)*
**For:** knowing what sells.
**Shows:** every dish with its category, quantity, sales and share of sales, plus totals by category.
**Filters:** Outlet.

### Item sales by hour & day *(Manager)*
**For:** knowing *when* each dish sells, to plan prep, staffing and offers.
**Shows:** a grid with dishes down the side and one column per hour, weekday or day. The cards above the grid show the busiest hour, weekday or day, the best seller and the total.
**Filters:**
- *Columns:* By hour, By weekday or By day
- *Show:* Quantity or Sales
- Outlet

**Tips:**
- To compare weekdays, pick 7 days or more. With "Today" you only see one weekday.
- *By day* shows at most the last 62 days.

### Floors & tables *(Manager)*
**For:** seeing which floors and tables earn the most.
**Shows:** dine-in sales by floor and table, and how long guests stay.

### Revenue per seat-hour *(Manager)*
**For:** comparing areas fairly, for example the family floor against the rooftop.
**Shows:** sales per seat per open hour, by floor and hour.

### Kitchen ticket times *(Manager)*
**For:** kitchen speed.
**Shows:** average minutes from order to pass, by station and by hour.

### Sales per labor hour *(Manager)*
**For:** checking whether the roster fits demand.
**Shows:** sales against staff hours worked, so you can see where you are over- or understaffed.
**Best with:** 30 days or more.

### Add-ons & variants *(Manager)*
**For:** finding out which extras and portion sizes sell, and how much they earn.
**Shows:**
- add-on revenue
- the % of dish lines that got an add-on
- each add-on with how often it was chosen, its revenue and the dish it is mostly added to
- dishes and their add-on rate
- variants (sizes or portions) with quantity and sales

**Filters:** Outlet.
**Note:** only paid orders count. A line stores one total add-on price, which is split between its add-ons by their list prices.

### Dayparts *(Manager)*
**For:** seeing which part of the day makes the money.
**Shows:** bills, guests, net sales, share, average bill, a dine-in / takeaway / delivery split and the top dish for each daypart:

| Daypart | Normal days | Ramadan days |
|---|---|---|
| Breakfast | 05-11 | |
| Lunch | 11-16 | |
| Dinner | 16-22 | |
| Late night | 22-05 | |
| Daytime | | 05-17 |
| Iftar | | 17-21 |
| Night | | 21-01 |
| Suhoor | | 01-05 |

Ramadan days are found automatically from the Hijri calendar.
**Filters:** Outlet.

### Staff performance *(Manager)*
**For:** comparing waiters and cashiers.
**Shows:** sales per waiter and cashier, with their voids and discounts.

### Shifts *(Manager)*
**For:** cash control.
**Shows:** every shift with its sales and the cash difference (short or over) at closing.

---

## Profit

### Profit & loss *(Admin)*
**For:** knowing whether you make money, for one outlet or the whole restaurant.
**Shows:** revenue, cost of sales, gross profit, operating expenses and net profit.
**Filters:**
- Outlet
- Channel
- Columns: by day, week or month
- Cost of sales: recipe cost, stock used or purchases
- Compare with
- Other expenses from accounting

### Menu engineering *(Admin)*
**For:** deciding what to promote, reprice or drop.
**Shows:** each dish's popularity against its profit per plate, sorted into stars, plowhorses, puzzles and dogs, with advice for each.
**Best with:** 30 days or more.

### Recipe cost & profit per dish *(Admin)*
**For:** knowing what each dish costs to make and what it earns, e.g. how much chicken, rice and spice go into a Chicken Kabsa and what is left after paying for them.
**Shows:** every raw material in each dish's recipe with its quantity and cost per plate and for all the plates sold in the period, the selling price without VAT, and the profit and margin per plate and in total. Also the raw materials all the dishes sold used, and which dishes have no recipe yet.
**Filters:**
- Outlet
- Material cost: current cost (stock value, else last purchase price), average purchase price in the period, or the cost saved in the recipe
- Dish: all dishes, or one dish for its recipe card

Recipes are entered in **Menu**: edit a dish and add the raw materials of one plate under **Recipe**.

### Recipe vs actual usage *(Admin)*
**For:** finding stock that disappears.
**Shows:** what the recipes say you should have used against what actually left stock.

### Delivery & takeaway profit *(Admin)*
**For:** seeing what each delivery app really leaves you.
**Shows:** per platform: sales, commission, promotions, per-order costs, food cost and what is left.

### Prime cost trend *(Admin)*
**For:** watching the two biggest costs.
**Shows:** food cost plus labor cost as a share of sales, day by day.

---

## Saudi operations

### Prayer-time rhythm *(Manager)*
**For:** planning breaks and prep around prayer times.
**Shows:** how orders drop and surge before and after each adhan.
**Best with:** 30 days or more.

### Saudi demand calendar *(Manager)*
**For:** preparing for busy and quiet days.
**Shows:** the next 120 days scored for expected demand: Ramadan, Eid, paydays and public holidays.

### VAT & ZATCA *(Admin)*
**For:** your VAT return and e-invoicing.
**Shows:** output and input VAT for the period, and the status of every e-invoice.

### Workforce cost & Saudization *(Admin)*
**For:** payroll cost and Nitaqat.
**Shows:** payroll, GOSI and the expat levy, plus the Saudization ratio that Qiwa will count.

---

## Control

### Voids & discounts *(Manager)*
**For:** an event-by-event audit trail.
**Shows:** every void, discount, cancel and reprint as it happened.

### Loss prevention *(Manager)*
**For:** spotting risky staff behaviour.
**Shows:** voids, discounts, reprints and cancels per staff member, with a risk score.

### Waste & write-offs *(Manager)*
**For:** reducing waste.
**Shows:** logged waste by reason, and the dishes that cause it.

### Purchases & requests *(Admin)*
**For:** purchasing follow-up.
**Shows:** purchase orders, goods received and material requests.

### Stock opening & closing *(Admin)*
**For:** stock count and stock value.
**Shows:**
- opening stock value, stock in, stock out and closing stock value
- what moved stock (receipts, transfers, wastage, sales)
- every material with its opening, in, out and closing quantities, values and average cost

**Filters:** Outlet.
**Note:** it uses the outlet's warehouse, which you set in Settings. Sales reduce stock only if the outlet updates stock on its invoices.

### Supplier balances *(Admin)*
**For:** knowing what you owe and to whom.
**Shows:** per supplier:
- goods received in the POS in the period
- invoiced in the period
- paid in the period
- owed today and how much of that is overdue
- the oldest due date

**Filters:** Outlet. The outlet applies only to *received in the POS*. *Invoiced*, *paid* and *owed* come from accounting for the whole company.

### Supplier price index *(Admin)*
**For:** watching purchase price inflation.
**Shows:** how purchase prices changed over the period, by category.
**Best with:** 90 days or more.

---

## Growth

### Growth vs earlier period *(Manager)*
**For:** knowing whether you are growing.
**Shows:**
- net sales, bills, average bill and guests, each with the % change
- a day-by-day line comparing both periods
- changes by order type and by category
- each day next to its matching day

**Filters:** *Compare with*: the previous period of the same length, or the same dates last year. Also Outlet.

### Customer spend *(Manager)*
**For:** knowing your regulars.
**Shows:** named customers with:
- visits and bills
- net spend and spend per visit
- first visit ever and last visit
- days since their last visit
- whether they are new in this period

Also: their share of total sales and the % who came more than once.
**Filters:** Outlet.
**Note:** only bills with a named customer count. Walk-ins and delivery-app orders are left out.

### Dishes by outlet *(Admin)*
**For:** comparing branches dish by dish.
**Shows:** every dish (top 150) with its quantity or sales in each outlet side by side, and totals per outlet.
**Filters:** *Show*: Quantity or Sales.

### Daily sales rhythm *(Manager)*
**For:** seeing the weekly pattern.
**Shows:** net sales by day, with the weekday rhythm.
**Best with:** 30 days or more.

### Guest retention *(Manager)*
**For:** loyalty.
**Shows:** how many named guests come back, grouped by the month of their first visit.
**Best with:** 90 days or more.

### Outlet league table *(Admin)*
**For:** ranking branches.
**Shows:** every outlet on sales, growth, prime cost, waste and ticket time.

---

## Export and print

Every report has **Export CSV**, which opens in Excel, and **Print** at the top right. Both use the period and filters on screen.
