"""Order, stock, refund and delivery workflows."""

from datetime import datetime, timedelta
from uuid import uuid4

from .db import MAX_SQL_INTEGER, BusinessError, address_problem, now_text, require_actor, write_audit


ORDER_TRANSITIONS = {
    "pending_payment": {"pending_accept", "cancelled"},
    "pending_accept": {"preparing", "refunding"},
    "preparing": {"delivering", "refunding"},
    "delivering": {"delivered", "refunding"},
    "delivered": {"completed", "refunding"},
    "refunding": {"refunded"},
}
ORDER_TIMESTAMPS = {
    "pending_accept": "paid_at",
    "preparing": "accepted_at",
    "delivered": "delivered_at",
    "completed": "completed_at",
}


def _required_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise BusinessError(f"请填写{label}。")
    return value.strip()


def _optional_reason(reason, fallback):
    if reason is None:
        return fallback
    if not isinstance(reason, str):
        raise BusinessError("原因须为文字。")
    return reason.strip() or fallback


def _get_order(conn, actor, order_id):
    order = conn.execute(
        """
        SELECT o.*, s.merchant_id, s.status AS store_status, s.forced_closed
        FROM orders AS o JOIN stores AS s ON s.id = o.store_id
        WHERE o.id = ?
        """,
        (order_id,),
    ).fetchone()
    if order is None:
        raise BusinessError("订单不存在或不在当前账号的权限范围内。")

    role = actor["role"]
    if role == "admin":
        return order
    if role == "customer" and order["customer_id"] == actor["id"]:
        return order
    if role == "merchant" and order["merchant_id"] == actor["id"]:
        return order
    if role == "courier":
        assignment = conn.execute(
            "SELECT 1 FROM deliveries WHERE order_id = ? AND courier_id = ?",
            (order_id, actor["id"]),
        ).fetchone()
        if assignment is not None:
            return order
    raise BusinessError("订单不存在或不在当前账号的权限范围内。")


def _get_delivery(conn, order_id):
    return conn.execute(
        "SELECT * FROM deliveries WHERE order_id = ?", (order_id,)
    ).fetchone()


def _check_status(order, *allowed):
    if order["status"] not in allowed:
        raise BusinessError("当前订单状态无法执行此操作，请刷新订单。")


def _order_log(conn, actor, order, action, *, before=None, after=None, result="成功"):
    write_audit(
        conn,
        actor,
        action,
        f"订单 {order['id']}",
        store_id=order["store_id"],
        order_id=order["id"],
        before_state=order["status"] if before is None else before,
        after_state=order["status"] if after is None else after,
        result=result,
    )


def _transition(conn, actor, order, status, action, *, result="成功", timestamp=None):
    before = order["status"]
    if status not in ORDER_TRANSITIONS.get(before, ()):
        raise BusinessError("订单不能进行此状态转换。")

    fields = ["status = ?", "cancel_requested = 0"]
    values = [status]
    timestamp_field = ORDER_TIMESTAMPS.get(status)
    if timestamp_field is not None:
        fields.append(f"{timestamp_field} = ?")
        values.append(timestamp or now_text())
    if status in ("completed", "refunded"):
        fields.append("issue_pending = 0")

    updated = conn.execute(
        f"UPDATE orders SET {', '.join(fields)} WHERE id = ? AND status = ?",
        (*values, order["id"], before),
    )
    if updated.rowcount != 1:
        raise BusinessError("订单状态已经变化，请刷新后重试。")
    _order_log(conn, actor, order, action, before=before, after=status, result=result)


def _adjust_stock(conn, dish_id, *, stock=0, reserved=0):
    updated = conn.execute(
        """
        UPDATE dishes
        SET stock = stock + ?, reserved = reserved + ?
        WHERE id = ? AND stock + ? >= reserved + ? AND reserved + ? >= 0
          AND stock <= ?
        """,
        (stock, reserved, dish_id, stock, reserved, reserved, MAX_SQL_INTEGER - max(stock, 0)),
    )
    if updated.rowcount != 1:
        if stock > 0:
            raise BusinessError("退款后库存将超出上限，请先核对并调整库存。")
        raise BusinessError("库存或预占数量不足，请检查菜品库存。")


def _order_items(conn, order_id):
    return conn.execute(
        "SELECT dish_id, quantity FROM order_items WHERE order_id = ?", (order_id,)
    ).fetchall()


def _release_unpaid_order(conn, actor, order, action):
    _check_status(order, "pending_payment")
    for item in _order_items(conn, order["id"]):
        _adjust_stock(conn, item["dish_id"], reserved=-item["quantity"])
    _transition(conn, actor, order, "cancelled", action)


def _refund(conn, actor, order, action, reason):
    _check_status(order, "pending_accept", "preparing", "delivering", "delivered")
    if order["paid_at"] is None:
        raise BusinessError("订单尚未付款，不能退款。")

    _transition(conn, actor, order, "refunding", action, result=reason)
    conn.execute(
        "INSERT INTO refunds (order_id, amount_cents, reason, created_at) VALUES (?, ?, ?, ?)",
        (order["id"], order["paid_cents"], reason, now_text()),
    )
    for item in _order_items(conn, order["id"]):
        _adjust_stock(conn, item["dish_id"], stock=item["quantity"])
    conn.execute(
        "UPDATE deliveries SET status = 'closed' WHERE order_id = ?", (order["id"],)
    )
    refunding_order = dict(order, status="refunding")
    _transition(conn, actor, refunding_order, "refunded", "完成模拟全额退款")


def _checkout_items(conn, actor_id, store_id, expected_prices):
    items = conn.execute(
        """
        SELECT d.*, c.quantity, c.quoted_price_cents
        FROM cart_items AS c JOIN dishes AS d ON d.id = c.dish_id
        WHERE c.user_id = ? AND d.store_id = ?
        ORDER BY d.id
        """,
        (actor_id, store_id),
    ).fetchall()
    if not items:
        raise BusinessError("所选店铺的购物车为空。")

    current_prices = {item["id"]: item["price_cents"] for item in items}
    if expected_prices is None:
        expected_prices = {item["id"]: item["quoted_price_cents"] for item in items}
    if current_prices != expected_prices:
        raise BusinessError("菜品或价格已变化，请重新核对购物车和总金额。")
    for item in items:
        if item["deleted"] or not item["listed"]:
            raise BusinessError(f"{item['name']}已下架，请先从购物车移除。")
        if item["stock"] - item["reserved"] < item["quantity"]:
            raise BusinessError(f"{item['name']}可售库存不足，请修改购买数量。")
    return items


def _save_assignment(conn, order_id, courier_id):
    conn.execute(
        """
        INSERT INTO deliveries (order_id, courier_id, status, assigned_at)
        VALUES (?, ?, 'assigned', ?)
        ON CONFLICT(order_id) DO UPDATE SET
            courier_id = excluded.courier_id,
            status = excluded.status,
            assigned_at = excluded.assigned_at,
            accepted_at = NULL,
            picked_up_at = NULL,
            delivered_at = NULL,
            note = ''
        """,
        (order_id, courier_id, now_text()),
    )


def _check_delivery(delivery, status):
    if delivery is None or delivery["status"] != status:
        raise BusinessError("当前配送任务状态无法执行此操作，请刷新任务。")


class OrderService:
    """Apply order commands and their audit records in one SQLite transaction."""

    def __init__(self, db):
        self.db = db

    def create_order(self, actor_id, store_id, address_id, request_token, expected_prices=None):
        """Create a single-store order and reserve its stock."""
        token = _required_text(request_token, "下单请求编号")
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "customer")
            existing = conn.execute(
                "SELECT * FROM orders WHERE customer_id = ? AND request_token = ?",
                (actor_id, token),
            ).fetchone()
            if existing is not None:
                return dict(existing)

            store = conn.execute("SELECT * FROM stores WHERE id = ?", (store_id,)).fetchone()
            if store is None or store["status"] != "open" or store["forced_closed"]:
                raise BusinessError("当前店铺无法接收新订单。")
            address = conn.execute(
                "SELECT * FROM addresses WHERE id = ?", (address_id,)
            ).fetchone()
            problem = address_problem(address)
            if problem:
                raise BusinessError(problem)
            items = _checkout_items(conn, actor_id, store_id, expected_prices)
            total = sum(item["price_cents"] * item["quantity"] for item in items)
            total += store["packing_cents"] + store["delivery_cents"]
            if total > MAX_SQL_INTEGER:
                raise BusinessError("订单总金额超出上限，请减少购买数量。")
            order_id = f"FP-{uuid4().hex.upper()}"
            conn.execute(
                """
                INSERT INTO orders (
                    id, customer_id, store_id, status, total_cents, packing_cents,
                    delivery_cents, address_id, address_name, recipient, phone,
                    request_token, created_at
                ) VALUES (?, ?, ?, 'pending_payment', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_id, actor_id, store_id, total, store["packing_cents"],
                    store["delivery_cents"], address_id, address["name"],
                    address["recipient"], address["phone"], token, now_text(),
                ),
            )
            for item in items:
                conn.execute(
                    """
                    INSERT INTO order_items (
                        order_id, dish_id, name_snapshot, unit_price_cents, quantity
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (order_id, item["id"], item["name"], item["price_cents"], item["quantity"]),
                )
                _adjust_stock(conn, item["id"], reserved=item["quantity"])
                conn.execute(
                    "DELETE FROM cart_items WHERE user_id = ? AND dish_id = ?",
                    (actor_id, item["id"]),
                )
            order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            _order_log(conn, actor, order, "提交订单并预占库存", before="")
            return dict(order)

    def pay(self, actor_id, order_id, success):
        """Simulate payment and turn reserved stock into a purchase."""
        if not isinstance(success, bool):
            raise BusinessError("请选择模拟支付结果。")
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "customer")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "pending_payment")
            if not success:
                _order_log(conn, actor, order, "模拟支付", result="支付失败，可再次付款")
                return False

            for item in _order_items(conn, order_id):
                _adjust_stock(
                    conn, item["dish_id"], stock=-item["quantity"], reserved=-item["quantity"]
                )
            conn.execute("UPDATE orders SET paid_cents = total_cents WHERE id = ?", (order_id,))
            _transition(conn, actor, order, "pending_accept", "模拟支付成功")
            return True

    def accept_order(self, actor_id, order_id):
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "merchant")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "pending_accept")
            if order["store_status"] != "open" or order["forced_closed"]:
                raise BusinessError("店铺休息或停业期间无法接单。")
            _transition(conn, actor, order, "preparing", "商家接单")

    def reject_order(self, actor_id, order_id, reason):
        reason = _required_text(reason, "拒单原因")
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "merchant")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "pending_accept")
            if order["forced_closed"]:
                raise BusinessError("强制停业店铺的待接单订单由管理员处理退款。")
            _refund(conn, actor, order, "商家拒单", reason)

    def mark_ready(self, actor_id, order_id):
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "merchant")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "preparing")
            if order["ready_at"] is not None:
                raise BusinessError("订单已标记出餐。")
            conn.execute("UPDATE orders SET ready_at = ? WHERE id = ?", (now_text(), order_id))
            _order_log(conn, actor, order, "商家出餐")

    def assign(self, actor_id, order_id, courier_id):
        """Assign or reassign a preparing order after the merchant has marked it ready."""
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "merchant", "admin")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "preparing")
            if order["ready_at"] is None:
                raise BusinessError("请先标记出餐，再分配配送员。")
            courier = require_actor(conn, courier_id, "courier")
            delivery = _get_delivery(conn, order_id)
            if delivery is not None and delivery["status"] != "closed":
                current = conn.execute(
                    "SELECT enabled FROM users WHERE id = ?", (delivery["courier_id"],)
                ).fetchone()
                if current is not None and current["enabled"]:
                    raise BusinessError("该订单已有待接受的配送任务。")
            _save_assignment(conn, order_id, courier_id)
            previous = delivery["status"] if delivery is not None else ""
            _order_log(
                conn, actor, order, "人工派单",
                before=previous, after="assigned", result=f"派给 {courier['name']}",
            )

    def accept_delivery(self, actor_id, order_id):
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "courier")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "preparing", "delivering")
            _check_delivery(_get_delivery(conn, order_id), "assigned")
            conn.execute(
                "UPDATE deliveries SET status = 'accepted', accepted_at = ? WHERE order_id = ?",
                (now_text(), order_id),
            )
            if order["status"] == "preparing":
                result = "成功"
                if order["cancel_requested"]:
                    result = "订单进入配送，制作中取消申请结束"
                _transition(conn, actor, order, "delivering", "配送员接受任务", result=result)
            else:
                conn.execute("UPDATE orders SET issue_pending = 0 WHERE id = ?", (order_id,))
                _order_log(
                    conn, actor, order, "配送员接受改派任务", before="assigned", after="accepted",
                )

    def reject_delivery(self, actor_id, order_id, reason):
        reason = _required_text(reason, "拒绝任务原因")
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "courier")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "preparing", "delivering")
            _check_delivery(_get_delivery(conn, order_id), "assigned")
            conn.execute(
                "UPDATE deliveries SET status = 'closed', courier_id = NULL WHERE order_id = ?",
                (order_id,),
            )
            _order_log(
                conn, actor, order, "配送员拒绝任务",
                before="assigned", after="closed", result=reason,
            )

    def pick_up(self, actor_id, order_id):
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "courier")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "delivering")
            _check_delivery(_get_delivery(conn, order_id), "accepted")
            conn.execute(
                "UPDATE deliveries SET status = 'picked_up', picked_up_at = ? WHERE order_id = ?",
                (now_text(), order_id),
            )
            _order_log(conn, actor, order, "配送员取餐", before="accepted", after="picked_up")

    def deliver(self, actor_id, order_id, note):
        note = _required_text(note, "送达说明")
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "courier")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "delivering")
            _check_delivery(_get_delivery(conn, order_id), "picked_up")
            timestamp = now_text()
            conn.execute(
                """
                UPDATE deliveries SET status = 'delivered', delivered_at = ?, note = ?
                WHERE order_id = ?
                """,
                (timestamp, note, order_id),
            )
            _transition(conn, actor, order, "delivered", "配送员送达", timestamp=timestamp)

    def complete(self, actor_id, order_id):
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "customer")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "delivered")
            _transition(conn, actor, order, "completed", "顾客确认收货")

    def cancel(self, actor_id, order_id, reason=""):
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "customer")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "pending_payment", "pending_accept", "preparing")
            if order["status"] == "pending_payment":
                _release_unpaid_order(conn, actor, order, "顾客取消待支付订单")
                return "cancelled"
            if order["status"] == "pending_accept":
                _refund(
                    conn, actor, order, "顾客取消待接单订单", _optional_reason(reason, "顾客取消订单"),
                )
                return "refunded"

            if order["cancel_requested"]:
                raise BusinessError("已提交取消申请，请等待商家处理。")
            reason = _optional_reason(reason, "顾客申请取消")
            conn.execute(
                "UPDATE orders SET cancel_requested = 1, cancel_reason = ? WHERE id = ?",
                (reason, order_id),
            )
            _order_log(conn, actor, order, "顾客申请取消", result=reason)
            return "preparing"

    def decide_cancel(self, actor_id, order_id, approve, reason=""):
        if not isinstance(approve, bool):
            raise BusinessError("请选择是否批准取消申请。")
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "merchant")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "preparing")
            if not order["cancel_requested"]:
                raise BusinessError("订单没有待处理的取消申请。")
            if approve:
                _refund(
                    conn, actor, order, "商家批准取消申请", _optional_reason(reason, "商家同意取消"),
                )
            else:
                conn.execute("UPDATE orders SET cancel_requested = 0 WHERE id = ?", (order_id,))
                _order_log(
                    conn, actor, order, "商家拒绝取消申请",
                    result=_optional_reason(reason, "商家拒绝取消"),
                )

    def report_issue(self, actor_id, order_id, reason):
        reason = _required_text(reason, "配送问题原因")
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "customer", "courier")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "delivering", "delivered")
            conn.execute(
                "UPDATE orders SET issue_pending = 1, issue_reason = ? WHERE id = ?",
                (reason, order_id),
            )
            _order_log(conn, actor, order, "上报配送问题", result=reason)

    def resolve_issue(self, actor_id, order_id, action, reason="", courier_id=None):
        if action not in ("delay", "reassign", "refund"):
            raise BusinessError("请选择有效的异常处理操作。")
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "admin")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "delivering", "delivered")
            if not order["issue_pending"]:
                raise BusinessError("该订单没有待处理的配送问题。")
            if action == "delay":
                _order_log(
                    conn, actor, order, "记录配送延迟", result=_optional_reason(reason, "已记录延迟"),
                )
            elif action == "refund":
                _refund(
                    conn, actor, order, "管理员处理异常退款",
                    _optional_reason(reason, order["issue_reason"]),
                )
            else:
                self._reassign(conn, actor, order, courier_id, reason)

    def _reassign(self, conn, actor, order, courier_id, reason):
        delivery = _get_delivery(conn, order["id"])
        if delivery is None or delivery["picked_up_at"] is not None:
            raise BusinessError("只有尚未取餐的配送任务可以改派。")
        courier = require_actor(conn, courier_id, "courier")
        if delivery["courier_id"] == courier_id:
            raise BusinessError("请选择另一名配送员。")
        reason = _optional_reason(reason, order["issue_reason"])
        _save_assignment(conn, order["id"], courier_id)
        _order_log(
            conn, actor, order, "管理员改派配送",
            before=delivery["status"], after="assigned",
            result=f"改派给 {courier['name']}。原因：{reason}",
        )

    def refund_closed_store_order(self, actor_id, order_id, reason):
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "admin")
            order = _get_order(conn, actor, order_id)
            _check_status(order, "pending_accept")
            if not order["forced_closed"]:
                raise BusinessError("仅可处理强制停业店铺的待接单订单。")
            _refund(
                conn, actor, order, "管理员处理停业退款", _optional_reason(reason, "店铺被强制停业"),
            )

    def check_timeouts(self, actor_id):
        """Manually process unpaid, unaccepted, and unconfirmed orders."""
        counts = {"cancelled": 0, "refunded": 0, "completed": 0}
        rules = (
            ("pending_payment", "created_at", timedelta(minutes=15), "cancelled"),
            ("pending_accept", "paid_at", timedelta(minutes=5), "refunded"),
            ("delivered", "delivered_at", timedelta(hours=24), "completed"),
        )
        with self.db.transaction() as conn:
            actor = require_actor(conn, actor_id, "admin")
            current = datetime.fromisoformat(now_text())
            for status, time_column, wait, result in rules:
                cutoff = (current - wait).isoformat(sep=" ", timespec="seconds")
                orders = conn.execute(
                    f"SELECT * FROM orders WHERE status = ? AND {time_column} <= ? ORDER BY id",
                    (status, cutoff),
                ).fetchall()
                for order in orders:
                    if result == "cancelled":
                        _release_unpaid_order(conn, actor, order, "支付超时取消")
                    elif result == "refunded":
                        _refund(conn, actor, order, "接单超时", "商家在支付后 5 分钟内未接单")
                    else:
                        _transition(conn, actor, order, "completed", "送达满 24 小时确认")
                counts[result] = len(orders)
        return counts
