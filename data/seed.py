"""
BDM Inventory Intelligence — database seed script.

Creates data/bdm.db from scratch, populates all tables, and creates the
v_inventory_dashboard and v_purchase_orders views. Idempotent: re-running drops and recreates everything.

Run it with:  python data/seed.py
"""
# import libraries
import os
import random
import sqlite3
from datetime import date, timedelta

#define the path
#_file_ is the file path
# bdm.db is a SQLite database that gets created if does not exsist
_local_db = os.path.join(os.path.dirname(__file__), "bdm.db")
DB_PATH = _local_db if os.access(os.path.dirname(_local_db), os.W_OK) else "/tmp/bdm.db"

# this is the date that will be displayed on the front end
SNAPSHOT_DATE = "2026-11-11"


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

def create_tables(conn: sqlite3.Connection) -> None:
    '''
    Creates all the database tables and the dashboard tables that will be seen in the streamlit dashboard front end
    
    Drops tables in before recreating them so the script can be re run easily
    
     Parameters
        conn : sqlite3.Connection
            An open connection to the SQLite database file.
    
        Returns
        None
    
    '''
    
    conn.executescript("""
        DROP TABLE IF EXISTS purchase_orders;
        DROP TABLE IF EXISTS inventory_snapshots;
        DROP TABLE IF EXISTS stock_items;
        DROP TABLE IF EXISTS drug_shortages;
        DROP TABLE IF EXISTS drugs;
        DROP TABLE IF EXISTS sites;
        DROP TABLE IF EXISTS distributors;
        DROP VIEW  IF EXISTS v_inventory_dashboard;
        DROP VIEW  IF EXISTS v_purchase_orders;

        -- sites: the 5 hospital pharmacies. One row per site.
        CREATE TABLE sites (
            site_id   TEXT PRIMARY KEY,   -- short code like 'S01'
            site_name TEXT NOT NULL,
            city      TEXT NOT NULL,
            province  TEXT NOT NULL,
            region    TEXT NOT NULL       -- Prairies / Pacific / Central / Atlantic
        );

        -- drugs: the 5 tracked drugs.
        CREATE TABLE drugs (
            drug_id         TEXT PRIMARY KEY,       -- 'D1'..'D5'
            din             TEXT NOT NULL UNIQUE,   -- Health Canada Drug Identification Number (TEXT keeps leading zeros)
            generic_name    TEXT NOT NULL,
            brand_name      TEXT NOT NULL,
            atc_code        TEXT,                   -- WHO drug classification code
            dispensing_unit TEXT NOT NULL,          -- the one unit this drug is counted in: 'vials' / 'tablets' / 'IU'
            notes           TEXT
        );

        -- drug_shortages: one row per shortage. A shortage is national, so it
        -- belongs to a drug, not a site. A drug can have several over time; if
        -- the tier changes, end the old row and add a new one.
        CREATE TABLE drug_shortages (
            shortage_id TEXT PRIMARY KEY,                        -- 'SHT000001'
            drug_id     TEXT NOT NULL REFERENCES drugs(drug_id),
            tier        TEXT NOT NULL,                           -- severity, e.g. 'Tier 3'
            report_id   TEXT,                                    -- Health Canada report number; NULL if simulated
            start_date  TEXT NOT NULL,
            end_date    TEXT,                                    -- estimated end; NULL if unknown
            lookup_date TEXT                                     -- when we checked the source; NULL if simulated
        );

        -- stock_items: one row per drug carried at a site (5 sites x 5 drugs = 25 rows).
        -- This is the link between inventory and procurement: every inventory
        -- snapshot and every purchase order points at one stock item.
        CREATE TABLE stock_items (
            item_id  TEXT PRIMARY KEY,                               -- 'ITM000001'
            site_id  TEXT NOT NULL REFERENCES sites(site_id),
            drug_id  TEXT NOT NULL REFERENCES drugs(drug_id),
            UNIQUE (site_id, drug_id)                                -- a drug appears once per site
        );

        -- inventory_snapshots: stock level of one drug at one site on one date.
        -- This is the core table the dashboard is built on (5 sites x 5 drugs = 25 rows).
        -- Only measured values are stored. Days of supply and alert level are
        -- calculated in v_inventory_dashboard.
        CREATE TABLE inventory_snapshots (
            inventory_id        TEXT PRIMARY KEY,   -- 'INV000001', shown in the UI
            item_id             TEXT NOT NULL REFERENCES stock_items(item_id),
            snapshot_date       TEXT NOT NULL,
            qty_on_hand         REAL,               -- NULL = untracked; negative = bad data
            avg_daily_usage_7d  REAL NOT NULL,      -- units used per day, last 7 days
            avg_daily_usage_30d REAL NOT NULL,      -- units used per day, last 30 days
            UNIQUE (item_id, snapshot_date)         -- one stock count per item per day
        );

        -- distributors: Canadian hospital drug distributors.
        CREATE TABLE distributors (
            distributor_id   TEXT PRIMARY KEY,
            distributor_name TEXT NOT NULL,
            distributor_type TEXT NOT NULL   -- 'National' or 'Specialty'
        );

        -- purchase_orders: 6 months of procurement history per stock item.
        -- Delivery times and costs vary by distributor — this is the data that
        -- feeds future ML models for reorder-point and lead-time prediction.
        CREATE TABLE purchase_orders (
            order_id             TEXT PRIMARY KEY,   -- 'PO000001'
            item_id              TEXT    NOT NULL REFERENCES stock_items(item_id),
            distributor_id       TEXT    NOT NULL REFERENCES distributors(distributor_id),
            order_date           TEXT    NOT NULL,   -- ISO date
            delivery_date        TEXT    NOT NULL,
            unit_cost            REAL    NOT NULL,   -- cost per dispensing unit (vial / tablet / IU)
            quantity_ordered     INTEGER NOT NULL,
            status               TEXT    NOT NULL,   -- 'delivered' / 'in_transit' / 'pending'
            qty_on_hand_at_order INTEGER             -- stock level when this order was placed; NULL for untracked/negative sites
        );

    """)


# ---------------------------------------------------------------------------
# Sites
# ---------------------------------------------------------------------------

def insert_sites(conn: sqlite3.Connection) -> None:
    
    '''
    Inserts the 5 hospital pharmacy sites into the sites table
    
     Parameters
        conn : sqlite3.Connection
            An open connection to the SQLite database file.
    
        Returns
        None
    
    '''
    
    # Each tuple is one row, in the same column order as the sites table.
    rows = [
        ("S01", "Royal University Hospital Pharmacy",    "Saskatoon", "SK", "Prairies"),
        ("S02", "Foothills Medical Centre Pharmacy",     "Calgary",   "AB", "Prairies"),
        ("S03", "Vancouver General Hospital Pharmacy",   "Vancouver", "BC", "Pacific"),
        ("S04", "The Ottawa Hospital Pharmacy",          "Ottawa",    "ON", "Central"),
        ("S05", "QEII Health Sciences Pharmacy",         "Halifax",   "NS", "Atlantic"),
    ]
    # executemany runs the INSERT once per tuple. Each "?" is filled by one
    # value from the tuple. Using "?" (instead of building the string by hand)
    # is the safe way to pass values into SQL.
    conn.executemany(
        "INSERT INTO sites VALUES (?,?,?,?,?)",
        rows,
    )


# ---------------------------------------------------------------------------
# Drugs
# ---------------------------------------------------------------------------

def insert_drugs(conn: sqlite3.Connection) -> None:
    """
    Insert the five drugs into the drugs table.

    Names, DINs and ATC codes were looked up in the Health Canada Drug
    Product Database. dispensing_unit is the single unit each drug is counted in.

    Parameters
    ----------
    conn : sqlite3.Connection
        An open connection to the SQLite database file.

    Returns
    -------
    None
    """
    # (drug_id, din, generic_name, brand_name, atc_code, dispensing_unit, notes)
    rows = [
        ("D1", "02133326", "Acetylcholine Chloride", "MIOCHOL-E", "S01EB", "vials",
         "Ophthalmic surgical (cataract); manufacturing disruption."),
        ("D2", "02364123", "Hydromorphone HCl", "APO-Hydromorphone", "N02AA", "tablets",
         "Last shortage resolved 2017-12-14 (Report 26163). No active shortage."),
        ("D3", "02230711", "Atorvastatin", "Lipitor", "C10AA05", "tablets",
         "Common statin."),
        ("D4", "02240292", "Insulin Glargine", "Lantus", "A10AE04", "IU",
         "High daily volume long-acting insulin."),
        ("D5", "00648051", "Metoprolol", "Lopressor", "C07AB02", "tablets",
         "Common cardiac beta-blocker."),
    ]
    conn.executemany("INSERT INTO drugs VALUES (?,?,?,?,?,?,?)", rows)


# ---------------------------------------------------------------------------
# Drug shortages
# ---------------------------------------------------------------------------

def insert_drug_shortages(conn: sqlite3.Connection) -> None:
    """
    Insert one row per drug shortage.

    SHT000001 was looked up by hand on healthproductshortages.ca on 2026-11-11.
    SHT000002 is simulated to demonstrate a Tier 2 shortage, so it has no
    report number or lookup date.

    Parameters
    ----------
    conn : sqlite3.Connection
        An open connection to the SQLite database file.

    Returns
    -------
    None
    """
    # (shortage_id, drug_id, tier, report_id, start_date, end_date, lookup_date)
    rows = [
        ("SHT000001", "D1", "Tier 3", "272933", "2025-12-04", "2027-02-05", SNAPSHOT_DATE),
        ("SHT000002", "D5", "Tier 2", None,     "2026-09-15", "2027-03-01", None),
    ]
    conn.executemany("INSERT INTO drug_shortages VALUES (?,?,?,?,?,?,?)", rows)


# ---------------------------------------------------------------------------
# Stock items
# ---------------------------------------------------------------------------

# Every (site, drug) pair gets one permanent item_id. Pairs are numbered drug
# first, then site (D1 at S01..S05, then D2 ...), the same order the inventory
# snapshots are listed in below.
_ITEM_IDS = {
    (site_id, drug_id): f"ITM{n:06d}"
    for n, (drug_id, site_id) in enumerate(
        ((d, s) for d in ["D1", "D2", "D3", "D4", "D5"]
                for s in ["S01", "S02", "S03", "S04", "S05"]),
        start=1,
    )
}


def insert_stock_items(conn: sqlite3.Connection) -> None:
    '''
    Insert one stock_items row per site/drug pair (25 rows).

    Must run before inventory_snapshots and purchase_orders, since both
    tables reference stock_items.item_id as a foreign key.

    Parameters
    ----------
    conn : sqlite3.Connection
        An open connection to the SQLite database file.

    Returns
    -------
    None
    '''
    conn.executemany(
        "INSERT INTO stock_items (item_id, site_id, drug_id) VALUES (?,?,?)",
        [(item_id, site_id, drug_id) for (site_id, drug_id), item_id in _ITEM_IDS.items()],
    )


# ---------------------------------------------------------------------------
# Inventory snapshots
# ---------------------------------------------------------------------------

def insert_inventory_snapshots(conn: sqlite3.Connection) -> None:
    """
    Insert all 25 inventory snapshot rows into the inventory_snapshots table.

    One row per site/drug combination (5 sites × 5 drugs). Values were
    researched and approved by Dawson on 2026-11-11, chosen so the dashboard
    shows every inventory state.

    Only measured values go in. Days of supply and alert level are calculated
    by v_inventory_dashboard, so changing a quantity here changes its alert.
    The comment beside each row is the result to expect.

    Parameters
    ----------
    conn : sqlite3.Connection
        An open connection to the SQLite database file.

    Returns
    -------
    None
    """
    # (site_id, drug_id, qty_on_hand, avg_daily_usage_7d, avg_daily_usage_30d)
    rows = [
        # D1 — Acetylcholine Chloride (vials) — Active Shortage Tier 3
        ("S01", "D1", 32,    8,    7),      # 4 days, critical
        ("S02", "D1", 72,    6,    5),      # 12 days, concern
        ("S03", "D1", 180,   9,    9),      # 20 days, healthy
        ("S04", "D1", 49,    7,    7),      # 7 days, critical
        ("S05", "D1", None,  4,    4),      # untracked: no data

        # D2 — Hydromorphone HCl 2mg (tablets) — No Shortage
        ("S01", "D2", 7700,  220,  200),    # 35 days, healthy
        ("S02", "D2", 1980,  180,  170),    # 11 days, concern
        ("S03", "D2", 750,   150,  140),    # 5 days, critical
        ("S04", "D2", -40,   160,  155),    # negative: bad data
        ("S05", "D2", 2400,  120,  115),    # 20 days, healthy

        # D3 — Atorvastatin (tablets) — No Shortage
        ("S01", "D3", 1890,  90,   85),     # 21 days, healthy
        ("S02", "D3", 1200,  80,   78),     # 15 days, healthy
        ("S03", "D3", 1000,  100,  95),     # 10 days, concern
        ("S04", "D3", 350,   70,   68),     # 5 days, critical
        ("S05", "D3", 975,   65,   60),     # 15 days, healthy

        # D4 — Insulin Glargine (IU) — No Shortage
        ("S01", "D4", 36000, 1600, 1500),   # 22.5 days, healthy
        ("S02", "D4", 27000, 1800, 1700),   # 15 days, healthy
        ("S03", "D4", 18000, 2000, 1900),   # 9 days, concern
        ("S04", "D4", 14000, 1400, 1400),   # 10 days, concern
        ("S05", "D4", 7200,  1200, 1100),   # 6 days, critical

        # D5 — Metoprolol (tablets) — Active Shortage Tier 2
        ("S01", "D5", 2250,  150,  145),    # 15 days, healthy
        ("S02", "D5", 1920,  160,  155),    # 12 days, concern
        ("S03", "D5", 980,   140,  130),    # 7 days, critical
        ("S04", "D5", 1800,  120,  115),    # 15 days, healthy
        ("S05", "D5", 1200,  100,  95),     # 12 days, concern
    ]
    # Number the rows INV000001, INV000002 ... in the order listed, and swap
    # each site/drug pair for its item_id.
    conn.executemany(
        """INSERT INTO inventory_snapshots
           (inventory_id, item_id, snapshot_date, qty_on_hand,
            avg_daily_usage_7d, avg_daily_usage_30d)
           VALUES (?,?,?,?,?,?)""",
        [
            (f"INV{n:06d}", _ITEM_IDS[(site_id, drug_id)], SNAPSHOT_DATE, qty, avg7, avg30)
            for n, (site_id, drug_id, qty, avg7, avg30) in enumerate(rows, start=1)
        ],
    )


# ---------------------------------------------------------------------------
# Distributors
# ---------------------------------------------------------------------------

def insert_distributors(conn: sqlite3.Connection) -> None:
    
    """
    
    Insert the three Canadian hospital drug distributors into the distributor table
    
    distributors are classified as national which would ship abroad number of drugs across the country
    and then there's specialty Witch focus on complex high cost hard to handle drugs
      
    Parameters
       conn : sqlite3.Connection
           An open connection to the SQLite database file.
   
       Returns
       None
    
    """
    rows = [
        ("DIST01", "McKesson Canada", "National"),
        ("DIST02", "Cardinal Health Canada", "National"),
        ("DIST03", "Innomar Strategies", "Specialty"),
    ]
    conn.executemany("INSERT INTO distributors VALUES (?,?,?)", rows)
    print("Distributors inserted.")


# ---------------------------------------------------------------------------
# Purchase orders — 6 months generated programmatically (May–Nov 2026) with AI
# ---------------------------------------------------------------------------

# Lead time ranges (min, max) in days per distributor
_DIST_LEAD = {
    "DIST01": (2, 5),   # McKesson: national reach, reliable
    "DIST02": (3, 7),   # Cardinal: slightly longer, competitive cost
    "DIST03": (1, 4),   # Innomar: specialty/shortage drugs, fastest
}

# Per drug: (order_freq_days, unit_cost_lo, unit_cost_hi, primary_dist, secondary_dist)
# Innomar is primary for D1 (shortage drug). Cardinal primary for insulin (D4).
# McKesson primary for all others.
_DRUG_ORDER_PROFILE = {
    "D1": (14, 48.00, 62.00,  "DIST03", "DIST01"),
    "D2": (7,  0.52,  0.78,   "DIST01", "DIST02"),
    "D3": (14, 0.28,  0.52,   "DIST01", "DIST02"),
    "D4": (7,  0.052, 0.068,  "DIST02", "DIST01"),
    "D5": (14, 0.18,  0.32,   "DIST01", "DIST02"),
}

# Sites where Cardinal is preferred over McKesson for non-D1 drugs
_SITE_DIST_OVERRIDE = {"S03": "DIST02", "S05": "DIST02"}

# Avg daily usage per site-drug (mirrors inventory_snapshots values)
_AVG_DAILY = {
    ("S01","D1"): 8,    ("S02","D1"): 6,    ("S03","D1"): 9,    ("S04","D1"): 7,    ("S05","D1"): 4,
    ("S01","D2"): 220,  ("S02","D2"): 180,  ("S03","D2"): 150,  ("S04","D2"): 160,  ("S05","D2"): 120,
    ("S01","D3"): 90,   ("S02","D3"): 80,   ("S03","D3"): 100,  ("S04","D3"): 70,   ("S05","D3"): 65,
    ("S01","D4"): 1600, ("S02","D4"): 1800, ("S03","D4"): 2000, ("S04","D4"): 1400, ("S05","D4"): 1200,
    ("S01","D5"): 150,  ("S02","D5"): 160,  ("S03","D5"): 140,  ("S04","D5"): 120,  ("S05","D5"): 100,
}

# Snapshot qty per site-drug on 2026-11-11 (mirrors inventory_snapshots).
# None = untracked or negative — qty_on_hand_at_order will be NULL for all orders at that site/drug.
_SNAPSHOT_QTY = {
    ("S01","D1"): 32,    ("S02","D1"): 72,    ("S03","D1"): 180,  ("S04","D1"): 49,    ("S05","D1"): None,
    ("S01","D2"): 7700,  ("S02","D2"): 1980,  ("S03","D2"): 750,  ("S04","D2"): None,  ("S05","D2"): 2400,
    ("S01","D3"): 1890,  ("S02","D3"): 1200,  ("S03","D3"): 1000, ("S04","D3"): 350,   ("S05","D3"): 975,
    ("S01","D4"): 36000, ("S02","D4"): 27000, ("S03","D4"): 18000,("S04","D4"): 14000, ("S05","D4"): 7200,
    ("S01","D5"): 2250,  ("S02","D5"): 1920,  ("S03","D5"): 980,  ("S04","D5"): 1800,  ("S05","D5"): 1200,
}


def seed_purchase_orders(conn: sqlite3.Connection) -> None:
    
    '''
    Generate and insert 6 months of purchase order history into the purchase_orders table.

    Orders run from 2026-05-12 to the snapshot date of 2026-11-11, one sequence
    per site/drug combination (25 pairs × ~19 orders each ≈ 471 rows total).
    A fixed random seed (42) ensures the same data is generated on every run.

    Order frequency, cost range, and distributor assignment are driven by
    _DRUG_ORDER_PROFILE. Sites S03 and S05 have a regional distributor override
    for non-D1 drugs (Cardinal Health preferred over McKesson).

    qty_on_hand_at_order is computed with a forward walk rather than a backwards
    walk. The backwards walk broke for critically low items (e.g. D1/S01 has only
    32 vials at snapshot, which went immediately negative when subtracting a full
    delivery). The forward walk opens at 2 order cycles of stock and advances
    through each order chronologically.

    Parameters conn : sqlite3.Connection
        An open connection to the SQLite database file.

    Returns
    None
    '''
    
    
    
    rng = random.Random(42)  # fixed seed = reproducible data every run
    start = date(2026, 5, 12)
    today = date(2026, 11, 11)  # snapshot date

    all_rows = []
    order_num = 1

    for site_id in ["S01", "S02", "S03", "S04", "S05"]:
        for drug_id in ["D1", "D2", "D3", "D4", "D5"]:
            freq_days, cost_lo, cost_hi, primary_dist, secondary_dist = _DRUG_ORDER_PROFILE[drug_id]
            avg_daily = _AVG_DAILY[(site_id, drug_id)]

            # Regional distributor preference overrides for non-D1 drugs
            if drug_id != "D1" and site_id in _SITE_DIST_OVERRIDE:
                primary_dist = _SITE_DIST_OVERRIDE[site_id]
                secondary_dist = "DIST01"

            # Build all orders for this (site, drug) pair first so we can
            # backfill qty_on_hand_at_order across the whole sequence.
            pair_orders = []
            order_date = start
            while order_date <= today:
                #80% chance of using primary distributor 20% chance of using secondary
                dist_id = primary_dist if rng.random() < 0.80 else secondary_dist

                lead_lo, lead_hi = _DIST_LEAD[dist_id]
                lead_days = rng.randint(lead_lo, lead_hi)
                delivery_date = order_date + timedelta(days=lead_days)

                #quantities vary plus or -30% around the standard order size
                buffer = rng.uniform(0.90, 1.30)
                qty = max(1, round(avg_daily * freq_days * buffer))
                unit_cost = round(rng.uniform(cost_lo, cost_hi), 4)

                
                #status is determined by whether delivery falls before or after snapshot date
                if delivery_date <= today:
                    status = "delivered"
                elif order_date <= today:
                    status = "in_transit"
                else:
                    status = "pending"

                pair_orders.append({
                    "order_id":      f"PO{order_num:06d}",
                    "site_id":       site_id,
                    "drug_id":       drug_id,
                    "order_date":    order_date,
                    "delivery_date": delivery_date,
                    "unit_cost":     unit_cost,
                    "qty":           qty,
                    "status":        status,
                    "dist_id":       dist_id,
                })
                order_num += 1
                jitter = rng.randint(-2, 2)
                order_date += timedelta(days=freq_days + jitter)

            
            # --- qty_on_hand_at_order ---
            # Untracked/negative sites (D1/S05, D2/S04) get NULL — no stock figure to walk from.
            # All other pairs walk forward chronologically from an opening stock of 2 order cycles:
            #   opening = avg_daily × freq_days × 2
            # At each order: record current stock, then advance:
            #   running_qty = running_qty + qty_ordered - days_to_next_order × avg_daily
            
            if _SNAPSHOT_QTY[(site_id, drug_id)] is None:
                for o in pair_orders:
                    o["qty_on_hand_at_order"] = None
            else:
                asc = sorted(pair_orders, key=lambda x: x["order_date"])
                running_qty = float(avg_daily * freq_days * 2)  # ~2 cycles as opening stock
                for i, o in enumerate(asc):
                    o["qty_on_hand_at_order"] = max(0, round(running_qty))
                    days_gap = (
                        (asc[i + 1]["order_date"] - o["order_date"]).days
                        if i + 1 < len(asc)
                        else (today - o["order_date"]).days
                    )
                    running_qty = running_qty + o["qty"] - days_gap * avg_daily

            all_rows.extend(pair_orders)

    conn.executemany(
        """INSERT INTO purchase_orders
           (order_id, item_id, distributor_id, order_date, delivery_date,
            unit_cost, quantity_ordered, status, qty_on_hand_at_order)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        [
            (
                o["order_id"], _ITEM_IDS[(o["site_id"], o["drug_id"])], o["dist_id"],
                o["order_date"].isoformat(), o["delivery_date"].isoformat(),
                o["unit_cost"], o["qty"], o["status"],
                o["qty_on_hand_at_order"],
            )
            for o in all_rows
        ],
    )
    print(f"Purchase orders inserted: {len(all_rows)} rows.")


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

def create_views(conn: sqlite3.Connection) -> None:
    """
    Create the two views the Streamlit app reads from.

    A view stores no data. It is a saved query that runs against the tables at
    read time, so its calculated columns can never be out of date.

    v_inventory_dashboard
        One row per stock item, using its most recent snapshot, with site,
        drug and shortage details attached. Calculates:
            tracking_status : 'untracked' (NULL qty), 'negative' or 'tracked'
            days_of_supply  : qty_on_hand / avg_daily_usage_7d; NULL if not tracked
            alert_level     : 'critical' (<= 7 days), 'concern' (<= 14),
                              'none' (healthy) or 'untracked'
            display_qty     : e.g. '7,700 tablets', or 'N/A' if not tracked
        Shortage columns describe the shortage active on the snapshot date.

    v_purchase_orders
        Every purchase order plus lead_time_days (delivery date - order date).

    Parameters
    ----------
    conn : sqlite3.Connection
        An open connection to the SQLite database file.

    Returns
    -------
    None
    """
    conn.execute("""
        CREATE VIEW v_inventory_dashboard AS
        WITH latest AS (
            -- newest snapshot of each item, with its stock status and days of supply
            SELECT
                i.*,
                CASE
                    WHEN i.qty_on_hand IS NULL THEN 'untracked'
                    WHEN i.qty_on_hand < 0     THEN 'negative'
                    ELSE 'tracked'
                END AS tracking_status,
                CASE
                    WHEN i.qty_on_hand >= 0 AND i.avg_daily_usage_7d > 0
                    THEN i.qty_on_hand / i.avg_daily_usage_7d
                END AS days_of_supply
            FROM inventory_snapshots i
            WHERE i.snapshot_date = (
                SELECT MAX(x.snapshot_date) FROM inventory_snapshots x
                WHERE  x.item_id = i.item_id
            )
        )
        SELECT
            l.inventory_id,
            l.item_id,
            s.site_id,
            s.site_name,
            s.city,
            s.province,
            s.region,
            d.drug_id,
            d.generic_name,
            d.brand_name,
            d.din,
            d.atc_code,
            d.dispensing_unit,
            sh.shortage_id IS NOT NULL AS shortage_active,      -- 1 = yes, 0 = no
            sh.tier                    AS shortage_tier,
            sh.start_date              AS shortage_start_date,
            l.snapshot_date,
            l.qty_on_hand,
            l.tracking_status,
            l.avg_daily_usage_7d,
            l.avg_daily_usage_30d,
            l.days_of_supply,
            CASE
                WHEN l.tracking_status = 'tracked'
                THEN printf('%,d %s', CAST(l.qty_on_hand AS INTEGER), d.dispensing_unit)
                ELSE 'N/A'
            END AS display_qty,
            CASE
                WHEN l.tracking_status <> 'tracked' THEN 'untracked'
                WHEN l.days_of_supply <= 7          THEN 'critical'
                WHEN l.days_of_supply <= 14         THEN 'concern'
                ELSE 'none'
            END AS alert_level
        FROM  latest l
        JOIN  stock_items k ON k.item_id = l.item_id   -- item -> which site and drug
        JOIN  sites s       ON s.site_id = k.site_id
        JOIN  drugs d       ON d.drug_id = k.drug_id
        -- LEFT JOIN keeps drugs with no shortage. LIMIT 1 means overlapping
        -- shortages can never list the same stock item twice.
        LEFT JOIN drug_shortages sh ON sh.shortage_id = (
            SELECT x.shortage_id FROM drug_shortages x
            WHERE  x.drug_id = k.drug_id
              AND  x.start_date <= l.snapshot_date
              AND  (x.end_date IS NULL OR x.end_date >= l.snapshot_date)
            ORDER BY x.start_date DESC LIMIT 1
        )
    """)
    conn.execute("""
        CREATE VIEW v_purchase_orders AS
        SELECT
            p.*,
            CAST(ROUND(julianday(p.delivery_date) - julianday(p.order_date)) AS INTEGER) AS lead_time_days
        FROM purchase_orders p
    """)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def seed() -> None:
    
    
    """
    Build the database from scratch and populate all tables.

    Creates data/bdm.db (or /tmp/bdm.db on Streamlit Cloud), drops and
    recreates all tables, inserts all seed data, and creates the views. The entire operation runs inside a single transaction — if any
    step fails, all changes are rolled back and the database is left clean.

    Called automatically by app.py on first run if bdm.db does not exist.
    Can also be triggered manually by deleting bdm.db and restarting the app,
    or by running this file directly:

        python data/seed.py

    Returns
    -------
    None
    """
    
    # Make sure the data/ folder exists before SQLite tries to create a file in it.
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

    # Opens bdm.db, creating the file if it doesn't exist.
    conn = sqlite3.connect(DB_PATH)
    # SQLite ignores REFERENCES clauses unless this is switched on per
    # connection. With it on, a row pointing at a missing site, drug or
    # stock item makes the seed fail instead of saving a broken link.
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        # Order matters: parent tables (sites, drugs) must be filled before
        # tables that reference them, and the views are created last because
        # they read from the tables above.
        create_tables(conn)
        insert_distributors(conn)
        insert_sites(conn)
        insert_drugs(conn)
        insert_drug_shortages(conn)
        insert_stock_items(conn)
        insert_inventory_snapshots(conn)
        seed_purchase_orders(conn)
        create_views(conn)

        # Nothing is saved to disk until commit(). If any step above fails,
        # we never reach this line.
        conn.commit()
        print(f"\nDatabase created: {DB_PATH}")
        print("Tables: distributors, sites, drugs, drug_shortages, stock_items, inventory_snapshots, purchase_orders")
        print("Views:  v_inventory_dashboard, v_purchase_orders")
    except Exception:
        conn.rollback()  # undo any half-finished inserts
        raise            # re-raise so you still see the real error
    finally:
        conn.close()     # always runs, success or failure


# Only run seed() when this file is executed directly (python seed.py),
# not when another file does "import seed".
if __name__ == "__main__":
    seed()
