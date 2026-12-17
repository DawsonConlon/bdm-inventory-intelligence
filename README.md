# BDM Inventory Intelligence

### Check out my protfoliio website for more on me: [https://dawsonconlon.github.io/](url) (copy and paste in new tab)

A web-based inventory decision-support tool that answers one question: **which drugs, at which sites, have seven days of supply or less?**

Built with Streamlit and SQLite. Designed for hospital pharmacy environments where supply disruptions carry direct patient-care risk.

**Click live app below to run the software.**

[Live App](https://bdm-inventory-intelligence-cz7r5peqw3kpppnxxb976j.streamlit.app/)

---

## What It Does

- Flags drugs at critical supply levels (7 days or less) across multiple hospital sites
- Surfaces active Health Canada drug shortages alongside inventory alerts
- Shows procurement history per drug-site pair with derived consumption metrics
- Filters by region, province, city, or individual site
- Displays a full inventory view across all alert levels

---

## Features

### Critical Alerts

![Critical Alerts](docs/screenshots/critical-alerts.webp)

The primary view. Every drug-site pair at 7 days of supply or less is surfaced here, sorted by days remaining. Each row is color-coded: maroon for items that also carry an active Health Canada shortage alert, orange for critical items with no current shortage. The Shortage column shows the tier (Tier 1, 2, or 3) or None. Summary tiles at the top show total critical items, active shortage flags, sites affected, and provinces affected — all driven by the current geography filter.

---

### Full Inventory

![Full Inventory](docs/screenshots/full-inventory.webp)

A complete view of all 25 drug-site combinations across all alert states. Rows are color-coded by alert level: maroon (critical + shortage), orange (critical), amber (concern, 8–14 days), grey (untracked or negative quantity), and no fill for healthy stock (greater than 14 days). This tab lets a pharmacist confirm the full picture — not just what is urgent, but what is trending toward critical and what is comfortable. There is a legend with the colors that will be showed below.

---

### Geography Filters and Legends

![Sidebar Legends](docs/screenshots/sidebar-legends.webp)

The sidebar provides cascading geography filters — Region, Province, City, Site that narrows all tables simultaneously. Below the filters, two reference legends are always visible: the alert level legend explaining what each row color means operationally, and the Health Canada Shortage Tiers legend defining Tier 1 (Manageable), Tier 2 (Serious), and Tier 3 (Critical) with plain-language descriptions sourced from Health Canada classifications.

---

### Procurement History

![Procurement History](docs/screenshots/procurement-history.webp)

Selecting any drug-site pair from the Critical Alerts tab opens a procurement history panel. It shows the five most recent orders with order date, distributor, quantity on hand at the time of order, days since the previous order, units consumed between orders, quantity ordered, unit cost, days to delivery, and status. Three summary metrics at the top show average lead time (delivered orders only), average unit cost, and total orders over the past six months. Units consumed is a derived field calculated from consecutive order records rather than direct dispensing logs.

# Machine Leanring Applications

The idea of the procurement history is to start collecting data that can be used to train a ML model to forecast stock and tell users when they should order more of an item. If we collect how much a site uses and how long it takes to get a drug we could train a model to make these predictions. Implenting these predictions can guide users and prevent shortages, advice sites to send drugs to other sites that may need them etc.

---

### Record IDs

Every row on screen carries a unique ID, so any line can be referenced exactly:

| ID | Example | Shown in | Identifies |
|---|---|---|---|
| Inventory ID | `INV000001` | Full Inventory, Critical Alerts | One stock count: one drug at one site on one date |
| Order ID | `PO000014` | Procurement table | One purchase order |
| Shortage ID | `SHT000001` | Database only | One national shortage of one drug |
| Item ID | `ITM000001` | Procurement heading | One drug carried at one site |

IDs are sequential and never reused, so they stay unique as daily snapshots and new orders are added. A critical alert keeps the same Inventory ID it has in Full Inventory. Inventory and orders are linked through the `stock_items` table: each snapshot and each purchase order holds an `item_id` foreign key, and the procurement panel looks up orders by that key.

```
sites ─┐
       ├─> stock_items (item_id) ─┬─> inventory_snapshots (inventory_id)
drugs ─┘                          └─> purchase_orders (order_id) <── distributors
  └─> drug_shortages (shortage_id)
```

Days of supply, alert level and lead time are calculated by database views, not stored. Full diagram: [er-proposed.png](docs/diagrams/er-proposed.png).

---

## Running Locally

**Requirements:** Python 3.10+

```bash
pip install -r requirements.txt
streamlit run app.py
```

The database is created automatically on first run. No setup required.

---

## Tech Stack

| Layer | Tool |
|---|---|
| UI | Streamlit |
| Database | SQLite |
| Data | Pandas |
| Seed data | Python (data/seed.py) |

---

## Data

All inventory quantities, purchase order history, usage rates, and shortage flags are simulated. Drug names and classifications are drawn from the Health Canada Drug Product Database. Daily usage rates are grounded in WHO Defined Daily Dose (DDD) values scaled to a plausible Canadian hospital inpatient volume. Shortage tier definitions follow Health Canada classifications (Tier 1 Manageable, Tier 2 Serious, Tier 3 Critical).

Consumption between orders is derived from procurement events using:

```
units used = qty on hand at previous order + qty ordered − qty on hand at current order
```

---

## Deployment

Deployed on Streamlit Cloud. The app auto-reseeds the database on first launch. Because the Streamlit Cloud filesystem is read-only, the database is written to `/tmp` when the `data/` directory is not writable.

---

## Future Plans

- Live shortage tier data via the Health Canada Health Product Shortages API (`healthproductshortages.ca/api/`)
- Integration with live pharmacy information system data feeds
- Alert notifications for newly flagged critical items

---

## Sources

- Health Canada Drug Product Database — canada.ca
- Health Canada Health Product Shortages — healthproductshortages.ca
- WHO ATC/DDD Index — atcddd.fhi.no
- Canadian Journal of Hospital Pharmacy (2016) — opioid prescribing in Canadian tertiary care hospitals
- Tu et al. (2009) — statin and beta-blocker prescribing rates in Ontario
- Schlenker et al. (2016) — cataract surgery volume and OR throughput benchmarks

Full citations in [BIBLIOGRAPHY.md](BIBLIOGRAPHY.md).
