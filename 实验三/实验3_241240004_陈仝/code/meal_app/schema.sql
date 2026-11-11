CREATE TABLE IF NOT EXISTS addresses (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    recipient TEXT NOT NULL,
    phone TEXT NOT NULL,
    distance_m INTEGER NOT NULL CHECK (typeof(distance_m) = 'integer' AND distance_m >= 0),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('customer', 'merchant', 'courier', 'admin')),
    phone TEXT NOT NULL UNIQUE,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    address_id INTEGER REFERENCES addresses(id)
);

CREATE TABLE IF NOT EXISTS stores (
    id INTEGER PRIMARY KEY,
    merchant_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
    name TEXT NOT NULL,
    address TEXT NOT NULL,
    phone TEXT NOT NULL,
    opens_at TEXT NOT NULL,
    closes_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resting')),
    forced_closed INTEGER NOT NULL DEFAULT 0 CHECK (forced_closed IN (0, 1)),
    packing_cents INTEGER NOT NULL CHECK (
        typeof(packing_cents) = 'integer' AND packing_cents >= 0
    ),
    delivery_cents INTEGER NOT NULL CHECK (
        typeof(delivery_cents) = 'integer' AND delivery_cents >= 0
    )
);

CREATE TABLE IF NOT EXISTS dishes (
    id INTEGER PRIMARY KEY,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    price_cents INTEGER NOT NULL CHECK (typeof(price_cents) = 'integer' AND price_cents >= 0),
    stock INTEGER NOT NULL CHECK (typeof(stock) = 'integer' AND stock >= 0),
    reserved INTEGER NOT NULL DEFAULT 0 CHECK (
        typeof(reserved) = 'integer' AND reserved >= 0 AND reserved <= stock
    ),
    listed INTEGER NOT NULL DEFAULT 1 CHECK (listed IN (0, 1)),
    deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1) AND deleted + listed <= 1)
);

CREATE UNIQUE INDEX IF NOT EXISTS unique_dish_name
    ON dishes (store_id, name)
    WHERE deleted = 0;

CREATE TABLE IF NOT EXISTS cart_items (
    user_id INTEGER NOT NULL REFERENCES users(id),
    dish_id INTEGER NOT NULL REFERENCES dishes(id),
    quantity INTEGER NOT NULL CHECK (typeof(quantity) = 'integer' AND quantity > 0),
    quoted_price_cents INTEGER NOT NULL CHECK (
        typeof(quoted_price_cents) = 'integer' AND quoted_price_cents >= 0
    ),
    PRIMARY KEY (user_id, dish_id)
);

CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY NOT NULL,
    customer_id INTEGER NOT NULL REFERENCES users(id),
    store_id INTEGER NOT NULL REFERENCES stores(id),
    status TEXT NOT NULL CHECK (status IN (
        'pending_payment', 'pending_accept', 'preparing', 'delivering', 'delivered',
        'completed', 'cancelled', 'refunding', 'refunded'
    )),
    total_cents INTEGER NOT NULL CHECK (
        typeof(total_cents) = 'integer' AND total_cents >= packing_cents + delivery_cents
    ),
    paid_cents INTEGER NOT NULL DEFAULT 0 CHECK (paid_cents IN (0, total_cents)),
    packing_cents INTEGER NOT NULL CHECK (
        typeof(packing_cents) = 'integer' AND packing_cents >= 0
    ),
    delivery_cents INTEGER NOT NULL CHECK (
        typeof(delivery_cents) = 'integer' AND delivery_cents >= 0
    ),
    address_id INTEGER NOT NULL REFERENCES addresses(id),
    address_name TEXT NOT NULL,
    recipient TEXT NOT NULL,
    phone TEXT NOT NULL,
    request_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    paid_at TEXT,
    accepted_at TEXT,
    ready_at TEXT,
    delivered_at TEXT,
    completed_at TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    cancel_reason TEXT NOT NULL DEFAULT '',
    issue_reason TEXT NOT NULL DEFAULT '',
    issue_pending INTEGER NOT NULL DEFAULT 0 CHECK (issue_pending IN (0, 1)),
    UNIQUE (customer_id, request_token)
);

CREATE INDEX IF NOT EXISTS orders_customer_date ON orders (customer_id, created_at);
CREATE INDEX IF NOT EXISTS orders_store_date ON orders (store_id, created_at);
CREATE INDEX IF NOT EXISTS orders_status ON orders (status);

CREATE TABLE IF NOT EXISTS order_items (
    order_id TEXT NOT NULL REFERENCES orders(id),
    dish_id INTEGER NOT NULL REFERENCES dishes(id),
    name_snapshot TEXT NOT NULL,
    unit_price_cents INTEGER NOT NULL CHECK (
        typeof(unit_price_cents) = 'integer' AND unit_price_cents >= 0
    ),
    quantity INTEGER NOT NULL CHECK (typeof(quantity) = 'integer' AND quantity > 0),
    PRIMARY KEY (order_id, dish_id)
);

CREATE INDEX IF NOT EXISTS order_items_dish ON order_items (dish_id);

CREATE TABLE IF NOT EXISTS deliveries (
    id INTEGER PRIMARY KEY,
    order_id TEXT NOT NULL UNIQUE REFERENCES orders(id),
    courier_id INTEGER REFERENCES users(id),
    status TEXT NOT NULL CHECK (status IN (
        'assigned', 'accepted', 'picked_up', 'delivered', 'closed'
    )),
    assigned_at TEXT,
    accepted_at TEXT,
    picked_up_at TEXT,
    delivered_at TEXT,
    note TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS deliveries_courier ON deliveries (courier_id);

CREATE TABLE IF NOT EXISTS refunds (
    id INTEGER PRIMARY KEY,
    order_id TEXT NOT NULL UNIQUE REFERENCES orders(id),
    amount_cents INTEGER NOT NULL CHECK (
        typeof(amount_cents) = 'integer' AND amount_cents >= 0
    ),
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY,
    actor_id INTEGER NOT NULL REFERENCES users(id),
    role TEXT NOT NULL CHECK (role IN ('customer', 'merchant', 'courier', 'admin')),
    store_id INTEGER REFERENCES stores(id),
    order_id TEXT REFERENCES orders(id),
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    before_state TEXT NOT NULL DEFAULT '',
    after_state TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS audit_logs_order ON audit_logs (order_id);
CREATE INDEX IF NOT EXISTS audit_logs_store_date ON audit_logs (store_id, created_at);
CREATE INDEX IF NOT EXISTS audit_logs_actor_date ON audit_logs (actor_id, created_at);
