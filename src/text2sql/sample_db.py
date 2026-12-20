"""Builds the synthetic sample shop database from a fixed seed."""

from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

DEFAULT_SEED = 7

SCHEMA_SQL = """
CREATE TABLE categories (
    category_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE
);

CREATE TABLE products (
    product_id  INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES categories (category_id),
    unit_price  REAL NOT NULL,
    stock       INTEGER NOT NULL
);

CREATE TABLE customers (
    customer_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    city        TEXT NOT NULL,
    country     TEXT NOT NULL,
    signup_date TEXT NOT NULL
);

CREATE TABLE orders (
    order_id    INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers (customer_id),
    order_date  TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('completed', 'cancelled', 'returned'))
);

CREATE TABLE order_items (
    order_item_id INTEGER PRIMARY KEY,
    order_id      INTEGER NOT NULL REFERENCES orders (order_id),
    product_id    INTEGER NOT NULL REFERENCES products (product_id),
    quantity      INTEGER NOT NULL,
    unit_price    REAL NOT NULL
);
"""

# category -> (product nouns, lowest price, highest price)
CATALOGUE = {
    "Coffee": (
        [
            "Espresso Beans",
            "Filter Roast",
            "Decaf Blend",
            "Cold Brew Pack",
            "Single Origin Ethiopia",
            "Single Origin Colombia",
            "House Blend",
        ],
        6.0,
        24.0,
    ),
    "Tea": (["Earl Grey", "Sencha", "Chai Mix", "Peppermint", "Rooibos", "Oolong"], 4.0, 18.0),
    "Equipment": (
        [
            "Hand Grinder",
            "Pour Over Kit",
            "French Press",
            "Milk Frother",
            "Digital Scale",
            "Gooseneck Kettle",
            "Espresso Tamper",
        ],
        15.0,
        140.0,
    ),
    "Mugs": (
        [
            "Stoneware Mug",
            "Travel Tumbler",
            "Glass Cup Set",
            "Espresso Cups",
            "Enamel Mug",
            "Thermo Flask",
        ],
        8.0,
        35.0,
    ),
    "Snacks": (
        [
            "Butter Cookies",
            "Dark Chocolate Bar",
            "Almond Biscotti",
            "Granola Bites",
            "Salted Caramels",
            "Oat Bars",
            "Hazelnut Wafers",
        ],
        2.5,
        12.0,
    ),
    "Accessories": (
        [
            "Paper Filters",
            "Cleaning Tablets",
            "Storage Tin",
            "Tote Bag",
            "Descaler",
            "Coffee Scoop",
            "Gift Card Sleeve",
        ],
        3.0,
        28.0,
    ),
}

FIRST_NAMES = [
    "Anna",
    "Jonas",
    "Leila",
    "Marco",
    "Sofia",
    "Tariq",
    "Emma",
    "Lukas",
    "Nadia",
    "Felix",
    "Ines",
    "Omar",
    "Clara",
    "Mateo",
    "Hana",
    "Piotr",
    "Elif",
    "Hugo",
    "Mira",
    "Stefan",
]
LAST_NAMES = [
    "Becker",
    "Novak",
    "Rossi",
    "Haddad",
    "Jansen",
    "Keller",
    "Moreau",
    "Lindqvist",
    "Garcia",
    "Yilmaz",
    "Schmidt",
    "Dubois",
    "Kowalski",
    "Fischer",
    "Costa",
]

CITIES = [
    ("Berlin", "Germany"),
    ("Hamburg", "Germany"),
    ("Munich", "Germany"),
    ("Vienna", "Austria"),
    ("Graz", "Austria"),
    ("Zurich", "Switzerland"),
    ("Amsterdam", "Netherlands"),
    ("Rotterdam", "Netherlands"),
    ("Paris", "France"),
    ("Lyon", "France"),
    ("Madrid", "Spain"),
]

N_CUSTOMERS = 120
# Customers above this id never order, so LEFT JOIN / NOT EXISTS questions have data.
LAST_ORDERING_CUSTOMER = 108
N_ORDERS = 600

FIRST_DAY = date(2024, 1, 1)
LAST_DAY = date(2025, 12, 31)


class _Rng:
    """Uses only ``Random.random()``: its sequence per seed is stable across Python versions."""

    def __init__(self, seed: int) -> None:
        self._random = random.Random(seed)

    def below(self, n: int) -> int:
        return int(self._random.random() * n)

    def between(self, low: int, high: int) -> int:
        return low + self.below(high - low + 1)

    def pick(self, items):
        return items[self.below(len(items))]

    def chance(self, probability: float) -> bool:
        return self._random.random() < probability

    def price(self, low: float, high: float) -> float:
        # Work in cents to get clean two-decimal prices.
        return self.between(int(low * 100), int(high * 100)) / 100


def _random_day(rng: _Rng, first: date, last: date) -> str:
    return (first + timedelta(days=rng.below((last - first).days + 1))).isoformat()


def populate(conn: sqlite3.Connection, seed: int = DEFAULT_SEED) -> None:
    """Create the schema and insert the synthetic rows."""
    rng = _Rng(seed)
    conn.executescript(SCHEMA_SQL)

    products: list[tuple[int, float]] = []  # (product_id, list price)
    product_id = 0
    for category_id, (category, (nouns, low, high)) in enumerate(CATALOGUE.items(), start=1):
        conn.execute("INSERT INTO categories VALUES (?, ?)", (category_id, category))
        for noun in nouns:
            product_id += 1
            price = rng.price(low, high)
            stock = 0 if rng.chance(0.1) else rng.between(5, 250)
            conn.execute(
                "INSERT INTO products VALUES (?, ?, ?, ?, ?)",
                (product_id, noun, category_id, price, stock),
            )
            products.append((product_id, price))

    for customer_id in range(1, N_CUSTOMERS + 1):
        name = f"{rng.pick(FIRST_NAMES)} {rng.pick(LAST_NAMES)}"
        city, country = rng.pick(CITIES)
        signup = _random_day(rng, date(2023, 1, 1), date(2024, 12, 31))
        conn.execute(
            "INSERT INTO customers VALUES (?, ?, ?, ?, ?)",
            (customer_id, name, city, country, signup),
        )

    item_id = 0
    for order_id in range(1, N_ORDERS + 1):
        customer_id = rng.between(1, LAST_ORDERING_CUSTOMER)
        order_date = _random_day(rng, FIRST_DAY, LAST_DAY)
        roll = rng.below(100)
        status = "completed" if roll < 85 else "cancelled" if roll < 93 else "returned"
        conn.execute(
            "INSERT INTO orders VALUES (?, ?, ?, ?)",
            (order_id, customer_id, order_date, status),
        )
        chosen: list[tuple[int, float]] = []
        for _ in range(rng.between(1, 4)):
            candidate = rng.pick(products)
            if candidate not in chosen:
                chosen.append(candidate)
        for chosen_id, list_price in chosen:
            item_id += 1
            # One item in five sells at a 10% discount, so price paid can differ from list price.
            paid = round(list_price * 0.9, 2) if rng.chance(0.2) else list_price
            conn.execute(
                "INSERT INTO order_items VALUES (?, ?, ?, ?, ?)",
                (item_id, order_id, chosen_id, rng.between(1, 5), paid),
            )
    conn.commit()


def build_sample_db(path: str | Path, seed: int = DEFAULT_SEED) -> Path:
    """Write the sample database to ``path``, replacing any existing file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    try:
        populate(conn, seed)
    finally:
        conn.close()
    return path
