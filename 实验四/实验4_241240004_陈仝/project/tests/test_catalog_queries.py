"""Acceptance tests for catalog queries and SQLite persistence."""

from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from meal_app.catalog import CatalogService
from meal_app.db import BusinessError, Database, require_actor, write_audit
from meal_app.queries import QueryService


class CatalogQueryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.sqlite3"
        self.db = Database(self.path)
        self.db.initialize()
        self.catalog = CatalogService(self.db)
        self.queries = QueryService(self.db)

    def add_order(self, order_id, status, created_at="2026-11-11 12:00:00"):
        paid = 0 if status == "pending_payment" else 2700
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO orders (
                    id, customer_id, store_id, status, total_cents, paid_cents,
                    packing_cents, delivery_cents, address_id, address_name, recipient,
                    phone, request_token, created_at
                ) VALUES (?, 1, 1, ?, 2700, ?, 100, 200, 1, '仙二宿舍楼', '林同学',
                    '13800006001', ?, ?)
                """,
                (order_id, status, paid, order_id, created_at),
            )
            conn.executemany(
                """
                INSERT INTO order_items (
                    order_id, dish_id, name_snapshot, unit_price_cents, quantity
                ) VALUES (?, ?, ?, ?, 1)
                """,
                [
                    (order_id, 1, "照烧鸡腿饭", 1800),
                    (order_id, 3, "冰柠檬茶", 600),
                ],
            )
            if status == "refunded":
                conn.execute(
                    """
                    INSERT INTO refunds (order_id, amount_cents, reason, created_at)
                    VALUES (?, 2700, '商家拒单', ?)
                    """,
                    (order_id, created_at),
                )

    def test_combined_filters_match_same_available_dish(self):
        self.assertEqual(self.catalog.list_stores(1, category="主食", max_cents=700), [])
        matched = self.catalog.list_stores(1, category="饮品", max_cents=700)
        self.assertEqual([store["id"] for store in matched], [1])
        self.assertEqual(self.catalog.list_stores(1, keyword="'_%"), [])
        self.assertEqual(self.catalog.list_stores(1, keyword="冰柠檬茶")[0]["id"], 1)
        with self.assertRaises(BusinessError):
            self.catalog.list_stores(1, min_cents=800, max_cents=700)
        self.catalog.save_dish(
            3, 1, dish_id=3, name="冰柠檬茶", category="饮品", price_cents=600,
            stock=0, listed=True,
        )
        self.assertEqual(self.catalog.list_stores(1, category="饮品", max_cents=700), [])

    def test_admin_cannot_disable_self(self):
        with self.assertRaises(BusinessError):
            self.catalog.set_account_enabled(7, 7, False)
        self.assertTrue(self.catalog.login(7)["enabled"])

    def test_account_disable_and_record_ownership(self):
        self.add_order("order-1", "pending_payment")
        self.assertEqual(self.queries.list_orders(2, order_id="order-1"), [])
        self.assertEqual(self.queries.list_orders(4, order_id="order-1"), [])
        with self.assertRaises(BusinessError):
            self.queries.get_order(2, "order-1")
        with self.assertRaises(BusinessError):
            self.catalog.get_store(4, 1)
        self.catalog.set_account_enabled(7, 1, False)
        with self.assertRaises(BusinessError):
            self.catalog.login(1)
        with self.assertRaises(BusinessError):
            self.queries.get_order(1, "order-1")
        with self.assertRaises(BusinessError):
            self.catalog.set_cart_quantity(1, 1, 1)
        self.assertNotIn(1, [account["id"] for account in self.catalog.list_accounts()])

    def test_cart_quote_and_existing_order_snapshot_survive_price_change(self):
        self.catalog.set_cart_quantity(1, 1, 1)
        self.add_order("order-1", "completed")
        self.catalog.save_dish(
            3, 1, dish_id=1, name="新鸡腿饭", category="主食", price_cents=2100,
            stock=30, listed=True,
        )
        cart_row = self.catalog.get_cart(1)[0]
        self.assertEqual(cart_row["price_cents"], 2100)
        self.assertEqual(cart_row["quoted_price_cents"], 1800)
        order = self.queries.get_order(1, "order-1")
        self.assertEqual(order["total_cents"], 2700)
        self.assertEqual(order["items"][0]["unit_price_cents"], 1800)
        self.assertEqual(order["items"][0]["name_snapshot"], "照烧鸡腿饭")

    def test_statistics_filter_by_created_date_and_scope(self):
        self.add_order("order-1", "completed")
        self.add_order("order-2", "refunded")
        self.add_order("order-3", "pending_payment")
        self.add_order("order-4", "completed", "2026-11-10 12:00:00")
        totals = self.queries.statistics(3, "2026-11-11", "2026-11-11")
        self.assertEqual(totals["completed_count"], 1)
        self.assertEqual(totals["revenue_cents"], 2700)
        self.assertEqual(totals["average_cents"], 2700)
        self.assertEqual(totals["refund_cents"], 2700)
        self.assertEqual({row["quantity"] for row in totals["top_items"]}, {1})
        self.assertEqual(self.queries.statistics(4)["completed_count"], 0)
        self.assertEqual(self.queries.statistics(7)["completed_count"], 2)
        with self.assertRaises(BusinessError):
            self.queries.statistics(1)
        with self.assertRaises(BusinessError):
            self.queries.statistics(7, "2026-11-12", "2026-11-11")

    def test_large_revenue_stays_exact(self):
        self.add_order("a", "completed")
        self.add_order("b", "completed")
        with self.db.transaction() as conn:
            conn.execute("UPDATE orders SET total_cents=?, paid_cents=?", (1 << 62, 1 << 62))
        self.assertEqual(self.queries.statistics(7)["revenue_cents"], 1 << 63)

    def test_address_validation_and_restart(self):
        for invalid_address in (3, 4, 5, 999):
            with self.subTest(address=invalid_address), self.assertRaises(BusinessError):
                self.catalog.select_address(1, invalid_address)
        self.catalog.select_address(1, 2)
        self.catalog.set_cart_quantity(1, 3, 2)
        self.add_order("order-1", "refunded")
        reopened_db = Database(self.path)
        reopened_db.initialize()
        reopened_catalog = CatalogService(reopened_db)
        self.assertEqual(reopened_catalog.get_account(1)["address_id"], 2)
        self.assertEqual(reopened_catalog.get_cart(1)[0]["quantity"], 2)
        self.assertEqual(reopened_catalog.get_cart(2), [])
        detail = QueryService(reopened_db).get_order(1, "order-1")
        self.assertEqual(detail["address_name"], "仙二宿舍楼")
        self.assertEqual(detail["refund"]["amount_cents"], 2700)

    def test_audit_scope_and_contact_masking(self):
        self.add_order("order-1", "completed")
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO deliveries (order_id, courier_id, status)
                VALUES ('order-1', 5, 'delivered')
                """
            )
            write_audit(
                conn, require_actor(conn, 5), "送达", "通知电话 13800006001",
                order_id="order-1", store_id=1,
            )
        order = self.queries.list_orders(1, group="completed")[0]
        self.assertEqual(order["phone"], "138****6001")
        self.assertEqual(order["item_summary"], "照烧鸡腿饭 × 1、冰柠檬茶 × 1")
        self.assertEqual(self.queries.list_deliveries(6), [])
        self.assertEqual(self.queries.list_deliveries(5)[0]["order_status"], "completed")
        self.assertEqual(self.queries.list_logs(4, order_id="order-1"), [])
        self.assertEqual(self.queries.list_logs(6, order_id="order-1"), [])
        logs = self.queries.list_logs(3, operator=5, action="送达", order_id="order-1")
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0]["target"], "通知电话 138****6001")

    def test_write_rolls_back_when_audit_fails(self):
        with self.db.transaction() as conn:
            conn.execute(
                """
                CREATE TRIGGER test_fail_audit BEFORE INSERT ON audit_logs
                BEGIN SELECT RAISE(ABORT, 'forced test error'); END
                """
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.catalog.set_forced_closed(7, 1, True)
        self.assertFalse(self.catalog.get_store(3, 1)["forced_closed"])
