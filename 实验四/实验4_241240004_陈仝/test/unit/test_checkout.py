"""REQ-004/006/007/025. Each case gets a new, isolated SQLite file."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from meal_app.catalog import CatalogService
from meal_app.db import Database, BusinessError
from meal_app.orders import OrderService


class Checkout(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Database(Path(folder.name) / 'test.sqlite3')
        self.db.initialize()
        self.c = CatalogService(self.db)
        self.o = OrderService(self.db)
        self.c.set_cart_quantity(1, 1, 1)

    def sql(self, statement, *args):
        with self.db.transaction() as conn:
            conn.execute(statement, args)

    def submit(self, **args):
        fields = dict(actor_id=1, store_id=1, address_id=1, request_token='order-A')
        return self.o.create_order(**{**fields, **args})

    def snapshot(self):
        with self.db.read() as conn:
            return [tuple(map(tuple, conn.execute('SELECT * FROM ' + table + ' ORDER BY rowid')))
                    for table in ('orders', 'order_items', 'cart_items', 'dishes', 'audit_logs')]

    def rejected(self, message='', **args):
        before = self.snapshot()
        with self.assertRaisesRegex(BusinessError, message):
            self.submit(**args)
        self.assertEqual(before, self.snapshot())

    def test_01_single(self):
        order = self.submit()
        self.assertEqual((order['total_cents'], order['status']), (2100, 'pending_payment'))
        self.assertFalse(self.c.get_cart(1))

    def test_02_multi(self):
        self.c.set_cart_quantity(1, 3, 2)
        self.assertEqual(self.submit()['total_cents'], 3300)

    def test_03_last_serving(self):
        self.c.set_cart_quantity(1, 1, 30)
        self.submit()
        with self.db.read() as conn:
            self.assertEqual(tuple(conn.execute('SELECT stock,reserved FROM dishes WHERE id=1').fetchone()), (30,30))

    def test_04_insufficient(self):
        self.sql('UPDATE dishes SET stock=0 WHERE id=1')
        self.rejected('库存不足')

    def test_05_other_reservation(self):
        self.c.set_cart_quantity(2, 1, 30)
        self.submit(actor_id=2)
        self.rejected('库存不足')

    def test_06_delisted(self):
        self.sql('UPDATE dishes SET listed=0 WHERE id=1')
        self.rejected('下架')

    def test_07_changed_price(self):
        self.sql('UPDATE dishes SET price_cents=2100 WHERE id=1')
        self.rejected('价格已变化')
        self.assertEqual(self.submit(expected_prices={1:2100})['total_cents'], 2400)

    def test_08_empty(self):
        self.c.clear_cart(1)
        self.rejected('购物车为空')

    def test_09_resting(self):
        self.sql("UPDATE stores SET status='resting' WHERE id=1")
        self.rejected('店铺')

    def test_10_forced_closed(self):
        self.c.set_forced_closed(7, 1, True)
        self.rejected('店铺')

    def test_11_disabled_address(self):
        self.rejected('停用', address_id=3)

    def test_12_distance(self):
        self.rejected('3 公里', address_id=4)
        self.sql('UPDATE addresses SET distance_m=3000 WHERE id=4')
        self.assertEqual(self.submit(address_id=4)['address_id'], 4)

    def test_13_phone(self):
        self.rejected('电话', address_id=5)

    def test_14_retry(self):
        order = self.submit()
        before = self.snapshot()
        self.assertEqual(self.submit(), order)
        self.assertEqual(before, self.snapshot())

    def test_15_one_store(self):
        self.c.set_cart_quantity(1, 4, 1)
        self.submit()
        self.assertEqual([x['dish_id'] for x in self.c.get_cart(1)], [4])

    def test_16_audit_rollback(self):
        self.sql("CREATE TRIGGER no_log BEFORE INSERT ON audit_logs BEGIN SELECT RAISE(ABORT,'audit'); END")
        before = self.snapshot()
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'audit'):
            self.submit()
        self.assertEqual(before, self.snapshot())

    def test_17_max_total(self):
        self.sql('UPDATE dishes SET price_cents=? WHERE id=1', (1<<63)-301)
        self.assertEqual(self.submit(expected_prices={1:(1<<63)-301})['total_cents'], (1<<63)-1)

    def test_18_overflow_by_one(self):
        self.sql('UPDATE dishes SET price_cents=? WHERE id=1', (1<<63)-300)
        self.rejected(expected_prices={1:(1<<63)-300})
