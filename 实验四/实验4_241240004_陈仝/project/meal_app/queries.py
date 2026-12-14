"""Role-scoped order, delivery, statistics and audit views."""

from datetime import date

from .db import BusinessError, mask_contacts, mask_phone, require_actor


ORDER_TABLES = """
    FROM orders o
    JOIN stores s ON s.id = o.store_id
    JOIN users customer ON customer.id = o.customer_id
    LEFT JOIN deliveries d ON d.order_id = o.id
    LEFT JOIN users courier ON courier.id = d.courier_id
"""

ORDER_COLUMNS = """
    o.*, s.name AS store_name, s.merchant_id,
    s.status AS store_status, s.forced_closed,
    customer.name AS customer_name, d.status AS delivery_status,
    d.courier_id, courier.name AS courier_name
"""


def _scope_for_orders(actor):
    predicates = {
        "customer": "o.customer_id = ?",
        "merchant": "s.merchant_id = ?",
        "courier": "d.courier_id = ?",
    }
    scope = predicates.get(actor["role"])
    if scope:
        return [scope], [actor["id"]]
    return [], []


def _date_filter(conditions, parameters, column, start, end):
    try:
        first = date.fromisoformat(start) if start else None
        last = date.fromisoformat(end) if end else None
    except (TypeError, ValueError) as exc:
        raise BusinessError("日期请使用 YYYY-MM-DD 格式。") from exc
    if first is not None and last is not None and first > last:
        raise BusinessError("结束日期不能早于开始日期。")
    if first is not None:
        conditions.append(f"substr({column}, 1, 10) >= ?")
        parameters.append(first.isoformat())
    if last is not None:
        conditions.append(f"substr({column}, 1, 10) <= ?")
        parameters.append(last.isoformat())


def _where(conditions):
    return " WHERE " + " AND ".join(conditions) if conditions else ""


def _order_view(row, full_phone=False):
    order = dict(row)
    if not full_phone:
        order["phone"] = mask_phone(order["phone"])
    return order


class QueryService:
    def __init__(self, db):
        self.db = db

    def list_orders(
        self, actor_id, *, status="", group="", start="", end="", store_id=None,
        order_id="", issue_only=False,
    ):
        with self.db.read() as conn:
            actor = require_actor(conn, actor_id)
            conditions, parameters = _scope_for_orders(actor)
            if group == "active":
                conditions.append("o.status NOT IN ('completed', 'cancelled', 'refunded')")
            elif group == "completed":
                conditions.append("o.status = 'completed'")
            elif group not in ("", "all"):
                raise BusinessError("请选择有效的订单分类。")
            if status:
                conditions.append("o.status = ?")
                parameters.append(status)
            if store_id is not None:
                conditions.append("o.store_id = ?")
                parameters.append(store_id)
            if order_id:
                conditions.append("o.id = ?")
                parameters.append(order_id.strip())
            if issue_only:
                conditions.append("o.issue_pending = 1")
            _date_filter(conditions, parameters, "o.created_at", start, end)
            rows = conn.execute(
                "SELECT " + ORDER_COLUMNS + """,
                    COALESCE(
                        (SELECT SUM(i.quantity) FROM order_items i WHERE i.order_id = o.id), 0
                    ) AS item_count,
                    COALESCE((
                        SELECT group_concat(item_label, '、')
                        FROM (
                            SELECT i.name_snapshot || ' × ' || i.quantity AS item_label
                            FROM order_items i WHERE i.order_id = o.id ORDER BY i.dish_id
                        )
                    ), '') AS item_summary
                """ + ORDER_TABLES + _where(conditions)
                + " ORDER BY o.created_at DESC, o.id DESC",
                parameters,
            )
            return [_order_view(row) for row in rows]

    def get_order(self, actor_id, order_id):
        with self.db.read() as conn:
            actor = require_actor(conn, actor_id)
            conditions, parameters = _scope_for_orders(actor)
            conditions.append("o.id = ?")
            parameters.append(order_id)
            row = conn.execute(
                "SELECT " + ORDER_COLUMNS + ORDER_TABLES + _where(conditions),
                parameters,
            ).fetchone()
            if row is None:
                raise BusinessError("找不到当前账号可查看的订单。")
            order = _order_view(row, full_phone=actor["role"] == "courier")
            order["items"] = [
                dict(item) for item in conn.execute(
                    "SELECT * FROM order_items WHERE order_id = ? ORDER BY dish_id", (order_id,)
                )
            ]
            delivery = conn.execute(
                """
                SELECT d.*, u.name AS courier_name
                FROM deliveries d LEFT JOIN users u ON u.id = d.courier_id
                WHERE d.order_id = ?
                """,
                (order_id,),
            ).fetchone()
            refund = conn.execute(
                "SELECT * FROM refunds WHERE order_id = ?", (order_id,)
            ).fetchone()
            order["delivery"] = dict(delivery) if delivery is not None else None
            order["refund"] = dict(refund) if refund is not None else None
            return order

    def list_deliveries(self, actor_id):
        with self.db.read() as conn:
            actor = require_actor(conn, actor_id, "merchant", "courier", "admin")
            conditions, parameters = _scope_for_orders(actor)
            conditions.append("d.id IS NOT NULL")
            rows = conn.execute(
                """
                SELECT d.*, o.status AS order_status, o.issue_pending, s.name AS store_name,
                       o.address_name, courier.name AS courier_name
                """ + ORDER_TABLES + _where(conditions)
                + " ORDER BY d.assigned_at DESC, d.id DESC",
                parameters,
            )
            return [dict(row) for row in rows]

    def statistics(self, actor_id, start="", end=""):
        with self.db.read() as conn:
            actor = require_actor(conn, actor_id, "merchant", "admin")
            conditions, parameters = _scope_for_orders(actor)
            _date_filter(conditions, parameters, "o.created_at", start, end)
            query_scope = _where(conditions)
            totals = conn.execute(
                """
                SELECT COUNT(CASE WHEN o.status = 'completed' THEN 1 END) AS completed_count,
                       COALESCE(SUM(CASE WHEN o.status = 'completed' THEN o.paid_cents END), 0)
                           AS revenue_cents,
                       COALESCE(SUM(CASE WHEN o.status = 'refunded' THEN r.amount_cents END), 0)
                           AS refund_cents
                FROM orders o
                JOIN stores s ON s.id = o.store_id
                LEFT JOIN refunds r ON r.order_id = o.id
                """ + query_scope,
                parameters,
            ).fetchone()
            count = totals["completed_count"]
            revenue = totals["revenue_cents"]
            rows = conn.execute(
                """
                SELECT d.name, SUM(i.quantity) AS quantity
                FROM order_items i
                JOIN orders o ON o.id = i.order_id
                JOIN stores s ON s.id = o.store_id
                JOIN dishes d ON d.id = i.dish_id
                """ + _where(conditions + ["o.status = 'completed'"])
                + " GROUP BY d.id, d.name ORDER BY quantity DESC, d.name, d.id",
                parameters,
            )
            return {
                "completed_count": count,
                "revenue_cents": revenue,
                "average_cents": (revenue + count // 2) // count if count else 0,
                "refund_cents": totals["refund_cents"],
                "top_items": [dict(row) for row in rows],
            }

    def list_logs(self, actor_id, *, start="", end="", operator="", order_id="", action=""):
        with self.db.read() as conn:
            actor = require_actor(conn, actor_id, "merchant", "courier", "admin")
            conditions = []
            parameters = []
            if actor["role"] == "merchant":
                conditions.append("s.merchant_id = ?")
                parameters.append(actor_id)
            if actor["role"] == "courier":
                conditions.append("l.actor_id = ?")
                parameters.append(actor_id)
            if operator:
                conditions.append("(CAST(l.actor_id AS TEXT) = ? OR instr(u.name, ?) > 0)")
                parameters.extend((str(operator).strip(), str(operator).strip()))
            if order_id:
                conditions.append("l.order_id = ?")
                parameters.append(order_id.strip())
            if action:
                conditions.append("instr(l.action, ?) > 0")
                parameters.append(action.strip())
            _date_filter(conditions, parameters, "l.created_at", start, end)
            rows = conn.execute(
                """
                SELECT l.*, u.name AS actor_name, s.name AS store_name
                FROM audit_logs l
                JOIN users u ON u.id = l.actor_id
                LEFT JOIN stores s ON s.id = l.store_id
                """ + _where(conditions) + " ORDER BY l.created_at DESC, l.id DESC",
                parameters,
            )
            logs = []
            for row in rows:
                entry = dict(row)
                for field in ("action", "target", "before_state", "after_state", "result",
                              "actor_name", "store_name"):
                    if entry[field] is not None:
                        entry[field] = mask_contacts(entry[field])
                logs.append(entry)
            return logs
