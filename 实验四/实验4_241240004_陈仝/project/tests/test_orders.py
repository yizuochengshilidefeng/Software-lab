"""Exercise order workflows against an isolated SQLite database."""

from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from meal_app.catalog import CatalogService
from meal_app.db import BusinessError, Database
from meal_app.orders import OrderService


CUSTOMER = 1
OTHER_CUSTOMER = 2
MERCHANT = 3
OTHER_MERCHANT = 4
COURIER = 5
OTHER_COURIER = 6
ADMIN = 7
STORE = 1
ADDRESS = 1
CHICKEN_RICE = 1
LEMON_TEA = 3


class OrderWorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Database(Path(folder.name) / "test.sqlite3")
        self.db.initialize()
        self.catalog = CatalogService(self.db)
        self.orders = OrderService(self.db)

    def read_one(self, sql, *values):
        with self.db.read() as conn:
            return conn.execute(sql, values).fetchone()

    def get_order(self, order_id):
        return self.read_one("SELECT * FROM orders WHERE id = ?", order_id)

    def get_delivery(self, order_id):
        return self.read_one("SELECT * FROM deliveries WHERE order_id = ?", order_id)

    def stock(self):
        row = self.read_one("SELECT stock, reserved FROM dishes WHERE id = ?", CHICKEN_RICE)
        return row["stock"], row["reserved"]

    def create_order(self, token):
        self.catalog.set_cart_quantity(CUSTOMER, CHICKEN_RICE, 1)
        self.catalog.set_cart_quantity(CUSTOMER, LEMON_TEA, 1)
        return self.orders.create_order(CUSTOMER, STORE, ADDRESS, token)["id"]

    def prepare_order(self, order_id):
        self.orders.pay(CUSTOMER, order_id, True)
        self.orders.accept_order(MERCHANT, order_id)
        self.orders.mark_ready(MERCHANT, order_id)

    def deliver_order(self, order_id):
        self.orders.assign(MERCHANT, order_id, COURIER)
        self.orders.accept_delivery(COURIER, order_id)
        self.orders.pick_up(COURIER, order_id)
        self.orders.deliver(COURIER, order_id, "送至宿舍门口")

    def test_27_yuan_order_can_be_submitted_once_and_fulfilled(self):
        initial_stock, _ = self.stock()
        order_id = self.create_order("main-flow")
        duplicate = self.orders.create_order(CUSTOMER, STORE, ADDRESS, "main-flow")
        self.assertEqual(duplicate["id"], order_id)
        self.assertEqual(duplicate["total_cents"], 2700)
        self.assertEqual(self.stock(), (initial_stock, 1))
        self.assertFalse(self.orders.pay(CUSTOMER, order_id, False))
        self.assertEqual(self.get_order(order_id)["status"], "pending_payment")

        self.prepare_order(order_id)
        self.deliver_order(order_id)
        self.orders.complete(CUSTOMER, order_id)
        self.assertEqual(self.stock(), (initial_stock - 1, 0))
        self.assertEqual(self.get_order(order_id)["paid_cents"], 2700)
        self.assertEqual(self.get_order(order_id)["status"], "completed")
        self.assertEqual(self.get_delivery(order_id)["status"], "delivered")
        with self.assertRaises(BusinessError):
            self.orders.complete(CUSTOMER, order_id)

        reopened = Database(self.db.path)
        reopened.initialize()
        with reopened.read() as conn:
            self.assertEqual(conn.execute("SELECT status FROM orders").fetchone()[0], "completed")

    def test_reserved_stock_blocks_second_checkout_and_is_released_on_cancel(self):
        with self.db.transaction() as conn:
            conn.execute("UPDATE dishes SET stock = 1 WHERE id = ?", (CHICKEN_RICE,))
        self.catalog.set_cart_quantity(OTHER_CUSTOMER, CHICKEN_RICE, 1)
        order_id = self.create_order("reserve-last")
        self.assertEqual(self.stock(), (1, 1))
        with self.assertRaises(BusinessError):
            self.orders.create_order(OTHER_CUSTOMER, STORE, ADDRESS, "no-stock")
        self.assertEqual(self.orders.cancel(CUSTOMER, order_id), "cancelled")
        self.assertEqual(self.stock(), (1, 0))
        self.assertEqual(self.read_one("SELECT COUNT(*) FROM refunds")[0], 0)
        second = self.orders.create_order(OTHER_CUSTOMER, STORE, ADDRESS, "second")
        self.assertEqual(second["status"], "pending_payment")

    def test_paid_refund_restores_stock_once(self):
        initial_stock, _ = self.stock()
        order_id = self.create_order("refund")
        self.orders.pay(CUSTOMER, order_id, True)
        with self.assertRaises(BusinessError):
            self.orders.reject_order(OTHER_MERCHANT, order_id, "店铺缺货")
        self.orders.reject_order(MERCHANT, order_id, "店铺缺货")
        self.assertEqual(self.get_order(order_id)["status"], "refunded")
        self.assertEqual(self.stock(), (initial_stock, 0))
        with self.assertRaises(BusinessError):
            self.orders.reject_order(MERCHANT, order_id, "再次拒单")
        self.assertEqual(self.stock(), (initial_stock, 0))
        self.assertEqual(self.read_one("SELECT COUNT(*) FROM refunds")[0], 1)
        self.assertEqual(self.read_one("SELECT amount_cents FROM refunds")[0], 2700)

    def test_stock_edit_leaves_room_for_refund(self):
        oid = self.create_order("stock-limit")
        self.orders.pay(CUSTOMER, oid, True)
        dish = dict(dish_id=CHICKEN_RICE, name="照烧鸡腿饭", category="主食", price_cents=1800, listed=True)
        with self.assertRaises(BusinessError):
            self.catalog.save_dish(MERCHANT, STORE, stock=(1 << 63) - 1, **dish)
        with self.db.transaction() as conn:  # 模拟旧版已保存的极端库存
            conn.execute("UPDATE dishes SET stock=? WHERE id=?", ((1 << 63) - 1, CHICKEN_RICE))
        with self.assertRaisesRegex(BusinessError, "库存"):
            self.orders.reject_order(MERCHANT, oid, "缺货")
        self.assertEqual(self.get_order(oid)["status"], "pending_accept")
        self.catalog.save_dish(MERCHANT, STORE, stock=(1 << 63) - 2, **dish)
        self.orders.reject_order(MERCHANT, oid, "缺货")
        self.assertEqual(self.stock(), ((1 << 63) - 1, 0))

    def test_preparing_cancel_requires_merchant_approval(self):
        order_id = self.create_order("cancel-approval")
        self.prepare_order(order_id)
        self.assertEqual(self.orders.cancel(CUSTOMER, order_id), "preparing")
        self.assertTrue(self.get_order(order_id)["cancel_requested"])
        self.orders.decide_cancel(MERCHANT, order_id, False, "餐品已制作")
        self.assertFalse(self.get_order(order_id)["cancel_requested"])
        self.assertEqual(self.get_order(order_id)["status"], "preparing")
        self.orders.cancel(CUSTOMER, order_id)
        self.orders.decide_cancel(MERCHANT, order_id, True)
        self.assertEqual(self.get_order(order_id)["status"], "refunded")

    def test_reassignment_reuses_delivery_and_respects_ownership(self):
        order_id = self.create_order("reassign")
        with self.assertRaises(BusinessError):
            self.orders.pay(OTHER_CUSTOMER, order_id, True)
        self.prepare_order(order_id)
        self.orders.assign(MERCHANT, order_id, COURIER)
        delivery_id = self.get_delivery(order_id)["id"]
        with self.assertRaises(BusinessError):
            self.orders.accept_delivery(OTHER_COURIER, order_id)
        self.orders.reject_delivery(COURIER, order_id, "已有其他任务")
        self.assertEqual(self.get_order(order_id)["status"], "preparing")
        self.orders.assign(ADMIN, order_id, OTHER_COURIER)
        self.orders.accept_delivery(OTHER_COURIER, order_id)
        with self.assertRaises(BusinessError):
            self.orders.deliver(OTHER_COURIER, order_id, "宿舍门口")
        self.orders.report_issue(CUSTOMER, order_id, "暂时联系不上")
        self.orders.resolve_issue(ADMIN, order_id, "reassign", courier_id=COURIER)
        self.orders.reject_delivery(COURIER, order_id, "无法配送")
        self.assertEqual(self.get_order(order_id)["status"], "delivering")
        self.assertTrue(self.get_order(order_id)["issue_pending"])
        self.orders.resolve_issue(ADMIN, order_id, "reassign", courier_id=OTHER_COURIER)
        self.orders.accept_delivery(OTHER_COURIER, order_id)
        self.assertEqual(self.get_delivery(order_id)["id"], delivery_id)
        self.orders.pick_up(OTHER_COURIER, order_id)
        self.orders.report_issue(OTHER_COURIER, order_id, "收货地址错误")
        with self.assertRaises(BusinessError):
            self.orders.resolve_issue(ADMIN, order_id, "reassign", courier_id=COURIER)
        self.orders.resolve_issue(ADMIN, order_id, "refund")
        self.assertEqual(self.get_order(order_id)["status"], "refunded")
        self.assertEqual(self.get_delivery(order_id)["status"], "closed")

    def test_manual_timeouts_process_unpaid_unaccepted_and_delivered_orders(self):
        unpaid = self.create_order("unpaid")
        unaccepted = self.create_order("unaccepted")
        self.orders.pay(CUSTOMER, unaccepted, True)
        delivered = self.create_order("unconfirmed")
        self.prepare_order(delivered)
        self.deliver_order(delivered)
        self.assertEqual(self.orders.check_timeouts(ADMIN), {
            "cancelled": 0, "refunded": 0, "completed": 0,
        })

        current = datetime.now()
        overdue_payment = (current - timedelta(minutes=16)).isoformat(sep=" ", timespec="seconds")
        overdue_accept = (current - timedelta(minutes=6)).isoformat(sep=" ", timespec="seconds")
        overdue_confirm = (current - timedelta(hours=25)).isoformat(sep=" ", timespec="seconds")
        with self.db.transaction() as conn:
            conn.execute("UPDATE orders SET created_at = ? WHERE id = ?", (overdue_payment, unpaid))
            conn.execute("UPDATE orders SET paid_at = ? WHERE id = ?", (overdue_accept, unaccepted))
            conn.execute("UPDATE orders SET delivered_at = ? WHERE id = ?", (overdue_confirm, delivered))
        self.assertEqual(self.orders.check_timeouts(ADMIN), {
            "cancelled": 1, "refunded": 1, "completed": 1,
        })
        self.assertEqual(self.get_order(unpaid)["status"], "cancelled")
        self.assertEqual(self.get_order(unaccepted)["status"], "refunded")
        self.assertEqual(self.get_order(delivered)["status"], "completed")
        self.assertEqual(self.orders.check_timeouts(ADMIN), {
            "cancelled": 0, "refunded": 0, "completed": 0,
        })

    def test_audit_failure_rolls_back_checkout_and_preserves_cart(self):
        initial_stock, _ = self.stock()
        self.catalog.set_cart_quantity(CUSTOMER, CHICKEN_RICE, 1)
        with self.db.transaction() as conn:
            conn.execute(
                """
                CREATE TRIGGER reject_audit BEFORE INSERT ON audit_logs
                BEGIN
                    SELECT RAISE(ABORT, 'test audit failure');
                END
                """
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.orders.create_order(CUSTOMER, STORE, ADDRESS, "audit-failure")
        self.assertEqual(self.read_one("SELECT COUNT(*) FROM orders")[0], 0)
        self.assertEqual(self.read_one("SELECT COUNT(*) FROM order_items")[0], 0)
        self.assertEqual(self.read_one("SELECT COUNT(*) FROM cart_items")[0], 1)
        self.assertEqual(self.stock(), (initial_stock, 0))


if __name__ == "__main__":
    unittest.main()
