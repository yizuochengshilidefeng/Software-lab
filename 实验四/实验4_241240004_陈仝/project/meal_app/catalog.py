"""Account, store, menu and cart operations."""

import re

from .db import MAX_SQL_INTEGER, BusinessError, address_problem, mask_phone, require_actor, write_audit


CLOCK_TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


def _account_view(row):
    account = dict(row)
    account["phone"] = mask_phone(account["phone"])
    return account


def _store_view(row, actor):
    store = dict(row)
    if actor["role"] == "customer":
        store["phone"] = mask_phone(store["phone"])
    return store


def _scoped_store(conn, actor, store_id):
    store = conn.execute("SELECT * FROM stores WHERE id = ?", (store_id,)).fetchone()
    if store is None:
        raise BusinessError("找不到该店铺。")
    if actor["role"] == "merchant" and store["merchant_id"] != actor["id"]:
        raise BusinessError("商家只能查看或维护本店。")
    return store


def _required_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise BusinessError(f"请填写{field}。")
    return value.strip()


def _nonnegative_integer(value, field):
    if type(value) is not int or not 0 <= value <= MAX_SQL_INTEGER:
        raise BusinessError(f"{field}须为有效的非负整数。")
    return value


def _flag(value):
    if type(value) not in (bool, int) or value not in (0, 1):
        raise BusinessError("请选择有效状态。")
    return int(value)


class CatalogService:
    def __init__(self, db):
        self.db = db

    def list_accounts(self, actor_id=None):
        with self.db.read() as conn:
            if actor_id is None:
                rows = conn.execute("SELECT * FROM users WHERE enabled = 1 ORDER BY id")
            else:
                require_actor(conn, actor_id, "admin")
                rows = conn.execute("SELECT * FROM users ORDER BY id")
            return [_account_view(row) for row in rows]

    def login(self, actor_id):
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id)
            store = conn.execute(
                "SELECT id FROM stores WHERE merchant_id = ?", (actor_id,)
            ).fetchone()
            write_audit(
                conn,
                actor,
                "进入演示账号",
                actor["name"],
                store_id=store["id"] if store is not None else None,
            )
            return _account_view(actor)

    def get_account(self, actor_id):
        with self.db.read() as conn:
            return _account_view(require_actor(conn, actor_id))

    def set_account_enabled(self, actor_id, user_id, enabled):
        enabled = _flag(enabled)
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "admin")
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if user is None:
                raise BusinessError("找不到该账号。")
            if user["enabled"] == enabled:
                return
            if user["id"] == actor["id"] and not enabled:
                raise BusinessError("管理员不能停用自己的账号。")
            conn.execute("UPDATE users SET enabled = ? WHERE id = ?", (enabled, user_id))
            write_audit(
                conn,
                actor,
                "启用账号" if enabled else "停用账号",
                user["name"],
                before_state="启用" if user["enabled"] else "停用",
                after_state="启用" if enabled else "停用",
            )

    def list_couriers(self, actor_id):
        with self.db.read() as conn:
            require_actor(conn, actor_id, "merchant", "admin")
            rows = conn.execute(
                "SELECT * FROM users WHERE role = 'courier' AND enabled = 1 ORDER BY id"
            )
            return [_account_view(row) for row in rows]

    def list_addresses(self, actor_id):
        with self.db.read() as conn:
            require_actor(conn, actor_id, "customer")
            addresses = []
            for row in conn.execute("SELECT * FROM addresses ORDER BY id"):
                address = dict(row)
                address["problem"] = address_problem(row)
                address["phone"] = mask_phone(row["phone"])
                addresses.append(address)
            return addresses

    def select_address(self, actor_id, address_id):
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "customer")
            address = conn.execute(
                "SELECT * FROM addresses WHERE id = ?", (address_id,)
            ).fetchone()
            problem = address_problem(address)
            if problem:
                raise BusinessError(problem)
            if actor["address_id"] == address_id:
                return
            conn.execute(
                "UPDATE users SET address_id = ? WHERE id = ?", (address_id, actor_id)
            )
            write_audit(conn, actor, "选择收货地址", address["name"])

    def list_stores(
        self, actor_id, keyword="", category="", min_cents=None, max_cents=None
    ):
        if min_cents is not None:
            _nonnegative_integer(min_cents, "最低价格")
        if max_cents is not None:
            _nonnegative_integer(max_cents, "最高价格")
        if min_cents is not None and max_cents is not None and min_cents > max_cents:
            raise BusinessError("最低价格不能高于最高价格。")
        keyword = keyword.strip()
        with self.db.read() as conn:
            actor = require_actor(conn, actor_id, "customer", "merchant", "admin")
            conditions = []
            parameters = []
            if actor["role"] == "merchant":
                conditions.append("s.merchant_id = ?")
                parameters.append(actor_id)
            if actor["role"] == "customer":
                conditions.append("s.forced_closed = 0")
            if keyword or category or min_cents is not None or max_cents is not None:
                dish_conditions = [
                    "d.store_id = s.id", "d.deleted = 0", "d.listed = 1",
                    "d.stock > d.reserved",
                ]
                if keyword:
                    dish_conditions.append("(instr(s.name, ?) > 0 OR instr(d.name, ?) > 0)")
                    parameters.extend((keyword, keyword))
                if category:
                    dish_conditions.append("d.category = ?")
                    parameters.append(category)
                if min_cents is not None:
                    dish_conditions.append("d.price_cents >= ?")
                    parameters.append(min_cents)
                if max_cents is not None:
                    dish_conditions.append("d.price_cents <= ?")
                    parameters.append(max_cents)
                if actor["role"] == "customer":
                    conditions.append("s.status = 'open'")
                match = " AND ".join(dish_conditions)
                conditions.append(f"EXISTS (SELECT 1 FROM dishes d WHERE {match})")
            where = " WHERE " + " AND ".join(conditions) if conditions else ""
            rows = conn.execute("SELECT s.* FROM stores s" + where + " ORDER BY s.id", parameters)
            return [_store_view(row, actor) for row in rows]

    def get_store(self, actor_id, store_id):
        with self.db.read() as conn:
            actor = require_actor(conn, actor_id, "customer", "merchant", "admin")
            return _store_view(_scoped_store(conn, actor, store_id), actor)

    def list_categories(self, actor_id, store_id=None):
        with self.db.read() as conn:
            actor = require_actor(conn, actor_id, "customer", "merchant", "admin")
            conditions = ["d.deleted = 0"]
            parameters = []
            if store_id is not None:
                _scoped_store(conn, actor, store_id)
                conditions.append("d.store_id = ?")
                parameters.append(store_id)
            if actor["role"] == "customer":
                conditions.append("d.listed = 1")
                conditions.append("s.forced_closed = 0")
            if actor["role"] == "merchant":
                conditions.append("s.merchant_id = ?")
                parameters.append(actor_id)
            where = " AND ".join(conditions)
            rows = conn.execute(
                """
                SELECT DISTINCT d.category FROM dishes d JOIN stores s ON s.id = d.store_id
                WHERE """ + where + " ORDER BY d.category",
                parameters,
            )
            return [row["category"] for row in rows]

    def list_dishes(self, actor_id, store_id, category=""):
        with self.db.read() as conn:
            actor = require_actor(conn, actor_id, "customer", "merchant", "admin")
            _scoped_store(conn, actor, store_id)
            conditions = ["store_id = ?", "deleted = 0"]
            parameters = [store_id]
            if actor["role"] == "customer":
                conditions.append("listed = 1")
            if category:
                conditions.append("category = ?")
                parameters.append(category)
            where = " AND ".join(conditions)
            rows = conn.execute(
                "SELECT *, stock - reserved AS available FROM dishes WHERE "
                + where + " ORDER BY id",
                parameters,
            )
            return [dict(row) for row in rows]

    def update_store(
        self, actor_id, store_id, *, name, address, phone, opens_at, closes_at, status
    ):
        name = _required_text(name, "店名")
        address = _required_text(address, "店铺地址")
        phone = _required_text(phone, "店铺电话")
        opens_at = _required_text(opens_at, "营业开始时间")
        closes_at = _required_text(closes_at, "营业结束时间")
        if not CLOCK_TIME.fullmatch(opens_at) or not CLOCK_TIME.fullmatch(closes_at):
            raise BusinessError("营业时间须使用 24 小时制 HH:MM 格式。")
        if opens_at > closes_at:
            raise BusinessError("营业结束时间不能早于开始时间。")
        if status not in ("open", "resting"):
            raise BusinessError("请选择有效的营业状态。")
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "merchant")
            store = _scoped_store(conn, actor, store_id)
            conn.execute(
                """
                UPDATE stores
                SET name = ?, address = ?, phone = ?, opens_at = ?, closes_at = ?, status = ?
                WHERE id = ?
                """,
                (name, address, phone, opens_at, closes_at, status, store_id),
            )
            write_audit(
                conn, actor, "保存店铺资料", name, store_id=store_id,
                before_state=store["status"], after_state=status,
            )

    def set_forced_closed(self, actor_id, store_id, closed):
        closed = _flag(closed)
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "admin")
            store = _scoped_store(conn, actor, store_id)
            if store["forced_closed"] == closed:
                return
            conn.execute("UPDATE stores SET forced_closed = ? WHERE id = ?", (closed, store_id))
            write_audit(
                conn, actor, "强制停业" if closed else "解除停业", store["name"], store_id=store_id,
                before_state="强制停业" if store["forced_closed"] else store["status"],
                after_state="强制停业" if closed else store["status"],
            )

    def save_dish(
        self, actor_id, store_id, *, dish_id=None, name, category, price_cents, stock, listed
    ):
        name = _required_text(name, "菜品名称")
        category = _required_text(category, "菜品分类")
        price_cents = _nonnegative_integer(price_cents, "价格（分）")
        stock = _nonnegative_integer(stock, "库存")
        listed = _flag(listed)
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "merchant")
            _scoped_store(conn, actor, store_id)
            if dish_id is None:
                dish = None
            else:
                dish = conn.execute(
                    "SELECT * FROM dishes WHERE id = ? AND store_id = ? AND deleted = 0",
                    (dish_id, store_id),
                ).fetchone()
                if dish is None:
                    raise BusinessError("找不到该店铺的菜品。")
                if stock < dish["reserved"]:
                    raise BusinessError("库存不能低于待支付订单已预占的数量。")
                if stock > dish["stock"]:
                    pending = conn.execute(
                        """SELECT i.quantity FROM order_items i JOIN orders o ON o.id = i.order_id
                           WHERE i.dish_id = ? AND o.status IN
                           ('pending_accept', 'preparing', 'delivering', 'delivered')""", (dish_id,)
                    )
                    if stock + sum(row[0] for row in pending) > MAX_SQL_INTEGER:
                        raise BusinessError("库存过高，请为已付款订单的退款预留库存空间。")
            if conn.execute(
                """
                SELECT 1 FROM dishes
                WHERE store_id = ? AND name = ? AND deleted = 0 AND id IS NOT ?
                """,
                (store_id, name, dish_id),
            ).fetchone():
                raise BusinessError("同一家店已有同名菜品。")
            if dish is None:
                dish_id = conn.execute(
                    """
                    INSERT INTO dishes (store_id, name, category, price_cents, stock, listed)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (store_id, name, category, price_cents, stock, listed),
                ).lastrowid
                before = ""
            else:
                conn.execute(
                    """
                    UPDATE dishes
                    SET name = ?, category = ?, price_cents = ?, stock = ?, listed = ?
                    WHERE id = ?
                    """,
                    (name, category, price_cents, stock, listed, dish_id),
                )
                before = self._dish_state(dish["price_cents"], dish["stock"], dish["listed"])
            write_audit(
                conn, actor, "新增菜品" if dish is None else "编辑菜品", f"{name} #{dish_id}",
                store_id=store_id, before_state=before,
                after_state=self._dish_state(price_cents, stock, listed),
            )
            return dish_id

    @staticmethod
    def _dish_state(price_cents, stock, listed):
        listing = "上架" if listed else "下架"
        return f"{listing}，单价 {price_cents} 分，库存 {stock}"

    def delete_dish(self, actor_id, dish_id):
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "merchant")
            dish = conn.execute(
                """
                SELECT d.* FROM dishes d JOIN stores s ON s.id = d.store_id
                WHERE d.id = ? AND d.deleted = 0 AND s.merchant_id = ?
                """,
                (dish_id, actor_id),
            ).fetchone()
            if dish is None:
                raise BusinessError("找不到本店的该菜品。")
            active_order = conn.execute(
                """
                SELECT 1 FROM order_items i JOIN orders o ON o.id = i.order_id
                WHERE i.dish_id = ? AND o.status NOT IN ('completed', 'cancelled', 'refunded')
                LIMIT 1
                """,
                (dish_id,),
            ).fetchone()
            if active_order:
                raise BusinessError("菜品有未完成的订单，可先下架。")
            conn.execute("UPDATE dishes SET listed = 0, deleted = 1 WHERE id = ?", (dish_id,))
            write_audit(
                conn, actor, "删除菜品", f"{dish['name']} #{dish_id}", store_id=dish["store_id"],
                before_state="上架" if dish["listed"] else "下架", after_state="已删除",
            )

    def get_cart(self, actor_id):
        with self.db.read() as conn:
            require_actor(conn, actor_id, "customer")
            rows = conn.execute(
                """
                SELECT d.id AS dish_id, d.name, d.store_id, s.name AS store_name,
                       c.quantity, c.quoted_price_cents, d.price_cents,
                       d.stock - d.reserved AS available, d.listed, d.deleted,
                       s.packing_cents, s.delivery_cents, s.status AS store_status, s.forced_closed
                FROM cart_items c
                JOIN dishes d ON d.id = c.dish_id
                JOIN stores s ON s.id = d.store_id
                WHERE c.user_id = ?
                ORDER BY d.store_id, d.id
                """,
                (actor_id,),
            )
            return [dict(row) for row in rows]

    def set_cart_quantity(self, actor_id, dish_id, quantity):
        quantity = _nonnegative_integer(quantity, "购物车数量")
        with self.db.transaction() as conn:
            require_actor(conn, actor_id, "customer")
            current = conn.execute(
                "SELECT quantity FROM cart_items WHERE user_id = ? AND dish_id = ?",
                (actor_id, dish_id),
            ).fetchone()
            if quantity == 0:
                conn.execute(
                    "DELETE FROM cart_items WHERE user_id = ? AND dish_id = ?",
                    (actor_id, dish_id),
                )
                return
            if current is not None and quantity <= current["quantity"]:
                conn.execute(
                    "UPDATE cart_items SET quantity = ? WHERE user_id = ? AND dish_id = ?",
                    (quantity, actor_id, dish_id),
                )
                return
            dish = conn.execute(
                """
                SELECT d.*, s.status AS store_status, s.forced_closed
                FROM dishes d JOIN stores s ON s.id = d.store_id
                WHERE d.id = ?
                """,
                (dish_id,),
            ).fetchone()
            if dish is None or dish["deleted"] or not dish["listed"]:
                raise BusinessError("该菜品已下架或不存在。")
            if dish["store_status"] != "open" or dish["forced_closed"]:
                raise BusinessError("店铺当前暂停营业。")
            if quantity > dish["stock"] - dish["reserved"]:
                raise BusinessError("所选数量超过可售库存。")
            conn.execute(
                """
                INSERT INTO cart_items (user_id, dish_id, quantity, quoted_price_cents)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (user_id, dish_id) DO UPDATE SET quantity = excluded.quantity
                """,
                (actor_id, dish_id, quantity, dish["price_cents"]),
            )

    def clear_cart(self, actor_id, store_id=None):
        with self.db.transaction() as conn:
            require_actor(conn, actor_id, "customer")
            if store_id is None:
                conn.execute("DELETE FROM cart_items WHERE user_id = ?", (actor_id,))
            else:
                conn.execute(
                    """
                    DELETE FROM cart_items
                    WHERE user_id = ? AND dish_id IN (SELECT id FROM dishes WHERE store_id = ?)
                    """,
                    (actor_id, store_id),
                )
