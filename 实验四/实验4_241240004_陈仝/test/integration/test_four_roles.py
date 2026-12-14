"""Actual Tk buttons, account switching and SQLite. Only modal dialogs are substituted."""
import unittest
from unittest.mock import patch
import test_desktop
from meal_app.db import BusinessError, Database
from meal_app.queries import QueryService


class FourRoles(unittest.TestCase):
    click = test_desktop.DesktopWorkflowTest.click
    enter = test_desktop.DesktopWorkflowTest.enter
    order_and_pay = test_desktop.DesktopWorkflowTest.order_and_pay
    refresh_tabs = test_desktop.DesktopWorkflowTest.refresh_tabs

    def setUp(self):
        test_desktop.DesktopWorkflowTest.setUp(self)
        for method, value in [('messagebox.askyesno', True), ('simpledialog.askstring', '缺货'),
                              ('messagebox.showwarning', None)]:
            mock = patch('tkinter.' + method, return_value=value)
            self.addCleanup(mock.stop)
            result = mock.start()
            if method.endswith('showwarning'):
                self.addCleanup(result.assert_not_called)

    def dispatch(self):
        oid = self.order_and_pay()
        self.enter(3)
        self.click('接单')
        self.click('标记出餐')
        self.app.orders.assign(3, oid, 5)
        self.enter(5)
        self.click('接受任务')
        self.assertEqual(self.app.queries.get_order(5, oid)['status'], 'delivering')
        return oid

    def verify(self, oid, completed):
        self.enter(7)
        self.refresh_tabs()
        db = Database(self.app.queries.db.path)
        q = QueryService(db)
        order = q.get_order(7, oid)
        self.assertEqual(order['status'], 'completed' if completed else 'refunded')
        self.assertEqual(order['paid_cents'], 2700)
        stats = q.statistics(7)
        self.assertEqual((stats['completed_count'], stats['revenue_cents'], stats['refund_cents']),
                         (1, 2700, 0) if completed else (0, 0, 2700))
        self.assertTrue(q.list_logs(7, order_id=oid))
        with db.read() as conn:
            self.assertEqual(list(map(tuple, conn.execute(
                'SELECT stock,reserved FROM dishes WHERE id IN (1,3) ORDER BY id'))),
                [(29,0),(31,0)] if completed else [(30,0),(32,0)])
            self.assertEqual(conn.execute('SELECT count(*) FROM refunds').fetchone()[0], int(not completed))
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_fulfilled(self):
        oid = self.dispatch()
        self.click('确认取餐')
        self.click('确认送达')
        self.enter(1)
        self.click('订单')
        self.click('确认收货')
        self.verify(oid, True)

    def test_rejected(self):
        oid = self.order_and_pay()
        self.enter(3)
        self.click('拒单并退款')
        with self.assertRaises(BusinessError):
            self.app.orders.reject_order(3, oid, '重复')
        self.verify(oid, False)

    def test_reassigned_and_refunded(self):
        oid = self.dispatch()
        o, q = self.app.orders, self.app.queries
        delivery = q.get_order(5, oid)['delivery']['id']
        o.report_issue(5, oid, '无法配送')
        self.enter(7)
        o.resolve_issue(7, oid, 'reassign', courier_id=6)
        with self.assertRaises(BusinessError):
            o.pick_up(5, oid)
        self.enter(6)
        self.click('接受任务')
        self.click('确认取餐')
        o.report_issue(6, oid, '地址有误')
        self.enter(7)
        with self.assertRaises(BusinessError):
            o.resolve_issue(7, oid, 'reassign', courier_id=5)
        o.resolve_issue(7, oid, 'refund')
        row = q.get_order(7, oid)['delivery']
        self.assertEqual((row['id'], row['status']), (delivery, 'closed'))
        self.verify(oid, False)
