
"""SQLite access, schema and settings.

Layout:
- One platform database for hotels, platform admins and customer accounts.
- One database file per restaurant.
- Each restaurant has its own menu, staff, orders, payments and tables.
"""

import os
import sqlite3

from flask import current_app, g


PLATFORM_SCHEMA = """
CREATE TABLE IF NOT EXISTS restaurants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active','suspended')),
    plan TEXT NOT NULL DEFAULT 'trial'
        CHECK (plan IN ('trial','monthly','yearly')),
    paid_until INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS platform_admins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    phone TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    phone_verified INTEGER NOT NULL DEFAULT 0,
    consent_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    last_login_at INTEGER,
    login_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS customer_hotels (
    customer_id INTEGER NOT NULL,
    restaurant_id INTEGER NOT NULL,
    first_at INTEGER NOT NULL,
    PRIMARY KEY (customer_id, restaurant_id)
);
"""


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('owner','cashier','kitchen')),
    active INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS menu (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL REFERENCES categories(id),
    name TEXT NOT NULL,
    price INTEGER NOT NULL CHECK (price >= 0),
    diet TEXT NOT NULL DEFAULT '' CHECK (diet IN ('','veg','nonveg')),
    available INTEGER NOT NULL DEFAULT 1,
    active INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    image BLOB,
    image_type TEXT NOT NULL DEFAULT '',
    image_v INTEGER NOT NULL DEFAULT 0
);

-- Individual tables belonging to this restaurant.
-- Each table gets its own unique QR token.
CREATE TABLE IF NOT EXISTS restaurant_tables (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    table_number INTEGER NOT NULL UNIQUE
        CHECK (table_number BETWEEN 1 AND 999),
    label TEXT NOT NULL,
    qr_token TEXT NOT NULL UNIQUE,
    active INTEGER NOT NULL DEFAULT 1
        CHECK (active IN (0, 1)),
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    tok INTEGER NOT NULL,
    code TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL CHECK (source IN ('counter','app')),
    status TEXT NOT NULL DEFAULT 'placed'
        CHECK (status IN ('placed','preparing','ready','collected','cancelled')),
    customer_name TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    eta_min INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    preparing_at INTEGER,
    ready_at INTEGER,
    collected_at INTEGER,
    cancelled_at INTEGER,
    cancel_reason TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    customer_id INTEGER,
    table_id INTEGER REFERENCES restaurant_tables(id),
    table_label TEXT NOT NULL DEFAULT '',
    rating INTEGER CHECK (rating BETWEEN 1 AND 5),
    rating_note TEXT NOT NULL DEFAULT '',
    rated_at INTEGER,
    UNIQUE (day, tok)
);

CREATE TABLE IF NOT EXISTS order_items (
    order_id INTEGER NOT NULL REFERENCES orders(id),
    item_id INTEGER NOT NULL REFERENCES menu(id),
    name TEXT NOT NULL,
    price INTEGER NOT NULL,
    qty INTEGER NOT NULL CHECK (qty > 0),
    PRIMARY KEY (order_id, item_id)
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    method TEXT NOT NULL CHECK (method IN ('UPI','Cash')),
    amount INTEGER NOT NULL,
    at INTEGER NOT NULL,
    user_id INTEGER REFERENCES users(id),
    ref TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS order_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    text TEXT NOT NULL,
    at INTEGER NOT NULL,
    user TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_orders_day
    ON orders(day, status);

CREATE INDEX IF NOT EXISTS idx_orders_phone
    ON orders(phone);

CREATE INDEX IF NOT EXISTS idx_payments_order
    ON payments(order_id);
"""


# Indexes created after migrations, because older databases
# receive new columns during initialization.
LATE_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_orders_customer
    ON orders(customer_id);

CREATE INDEX IF NOT EXISTS idx_orders_table_day
    ON orders(table_id, day);

CREATE INDEX IF NOT EXISTS idx_restaurant_tables_active_number
    ON restaurant_tables(active, table_number);
"""


DEFAULT_SETTINGS = {
    "restaurant_name": "My Restaurant",
    "accepting_orders": "1",
    "payment_mode": "demo",
    "upi_vpa": "",
    "upi_name": "",
    "eta_base": "10",
    "eta_per_order": "4",
    "whatsapp_template": (
        "Hi {name}, your order at {restaurant} is ready. "
        "Token {tok}. Please collect it at the parcel counter."
    ),
    "receipt_address": "",
    "receipt_phone": "",
    "receipt_footer": "Thank you! Visit again.",
}


# Settings that customers who are not logged in may see.
PUBLIC_SETTINGS = (
    "restaurant_name",
    "accepting_orders",
    "payment_mode",
)


def _connect(path):
    """Create a database connection with row access and foreign keys enabled."""
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def data_dir():
    return current_app.config["DATA_DIR"]


def platform_path():
    return os.path.join(data_dir(), "platform.db")


def restaurant_path(slug):
    return os.path.join(data_dir(), "restaurants", slug + ".db")


# Database files already initialized or upgraded in this process.
_ready = set()


def _ready_restaurant(path):
    """Create or upgrade a restaurant database once per process."""
    if path not in _ready:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        init_db(path)
        _ready.add(path)


def db():
    """Return the current restaurant database."""
    if "db" not in g:
        rest = g.get("rest")

        if rest is None:
            raise RuntimeError(
                "No restaurant selected for this request"
            )

        path = restaurant_path(rest["slug"])
        _ready_restaurant(path)
        g.db = _connect(path)

    return g.db


def pdb():
    """Return the platform database."""
    if "pdb" not in g:
        path = platform_path()

        if path not in _ready:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            init_platform_db(path)
            _ready.add(path)

        g.pdb = _connect(path)

    return g.pdb


def open_restaurant_db(slug):
    """
    Open another restaurant database.

    Used by the platform dashboard and customer order history.
    The caller must close the returned connection.
    """
    path = restaurant_path(slug)
    _ready_restaurant(path)
    return _connect(path)


def link_customer_hotel(customer_id):
    """Remember that a customer has ordered from this restaurant."""
    import time

    pdb().execute(
        """
        INSERT OR IGNORE INTO customer_hotels
        (customer_id, restaurant_id, first_at)
        VALUES (?, ?, ?)
        """,
        (
            customer_id,
            g.rest["id"],
            int(time.time() * 1000),
        ),
    )
    pdb().commit()


def close_db(_exc=None):
    """Close database connections at the end of each request."""
    for key in ("db", "pdb"):
        conn = g.pop(key, None)

        if conn is not None:
            conn.close()


def init_platform_db(path):
    """Create the platform database and its initial schema."""
    conn = sqlite3.connect(path)

    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(PLATFORM_SCHEMA)
        conn.commit()
    finally:
        conn.close()


# Columns added after the first release.
# Existing restaurant databases receive these automatically.
MIGRATIONS = {
    "menu": [
        ("description", "TEXT NOT NULL DEFAULT ''"),
        ("image", "BLOB"),
        ("image_type", "TEXT NOT NULL DEFAULT ''"),
        ("image_v", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "orders": [
        ("customer_id", "INTEGER"),
        ("rating", "INTEGER CHECK (rating BETWEEN 1 AND 5)"),
        ("rating_note", "TEXT NOT NULL DEFAULT ''"),
        ("rated_at", "INTEGER"),
        ("pay_pref", "TEXT NOT NULL DEFAULT ''"),
        ("table_id", "INTEGER REFERENCES restaurant_tables(id)"),
        ("table_label", "TEXT NOT NULL DEFAULT ''"),
    ],
}


def init_db(path):
    """
    Create or upgrade a restaurant database.

    Existing orders and restaurant data are preserved.
    New table QR functionality is added through safe schema
    creation and migrations.
    """
    conn = sqlite3.connect(path)

    try:
        conn.execute("PRAGMA journal_mode = WAL")

        # Create tables and indexes that do not depend on
        # columns added by migrations.
        conn.executescript(SCHEMA)

        # Add missing columns to older database files.
        for table, columns in MIGRATIONS.items():
            have = {
                row[1]
                for row in conn.execute(
                    f"PRAGMA table_info({table})"
                )
            }

            for name, ddl in columns:
                if name not in have:
                    conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"
                    )

        # These indexes depend on migrated columns.
        conn.executescript(LATE_INDEXES)

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def all_settings():
    """Return all restaurant settings, including defaults."""
    saved = {
        row["key"]: row["value"]
        for row in db().execute(
            "SELECT key, value FROM settings"
        )
    }

    return {**DEFAULT_SETTINGS, **saved}


def public_settings():
    """Return only settings safe to show to customers."""
    settings = all_settings()

    return {
        key: settings[key]
        for key in PUBLIC_SETTINGS
    }


def set_setting(key, value, conn=None):
    """Insert or update one restaurant setting."""
    connection = conn or db()

    connection.execute(
        """
        INSERT INTO settings (key, value)
        VALUES (?, ?)
        ON CONFLICT(key)
        DO UPDATE SET value = excluded.value
        """,
        (key, str(value)),
    )


SAMPLE_MENU = {
    "Biryani": [
        ("Mutton Biryani", 280, "nonveg"),
        ("Chicken Biryani", 220, "nonveg"),
        ("Egg Biryani", 160, "nonveg"),
    ],
    "Starters": [
        ("Pepper Chicken Dry", 210, "nonveg"),
        ("Mutton Chops", 260, "nonveg"),
        ("Egg Fry", 40, "nonveg"),
    ],
    "Meals & Tiffin": [
        ("Mudde & Naati Saaru", 150, "nonveg"),
        ("Kal Dosa (2)", 60, "veg"),
        ("Curd Rice", 70, "veg"),
    ],
}


def seed_sample_menu(conn=None):
    """Insert the sample menu into an empty restaurant menu."""
    connection = conn or db()

    for category_order, (category, items) in enumerate(
        SAMPLE_MENU.items()
    ):
        category_id = connection.execute(
            """
            INSERT INTO categories (name, sort_order)
            VALUES (?, ?)
            """,
            (category, category_order),
        ).lastrowid

        for item_order, (name, price, diet) in enumerate(items):
            connection.execute(
                """
                INSERT INTO menu
                (category_id, name, price, diet, sort_order)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    category_id,
                    name,
                    price,
                    diet,
                    item_order,
                ),
            )
