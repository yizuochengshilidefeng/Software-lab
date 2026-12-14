"""用实际 Tk 控件验证四角色如何衔接订单。"""

from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

from meal_app.app import MealApplication, configure_style
from meal_app.db import Database


def widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from widgets(child)


class DesktopWorkflowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"无法创建 Tk 窗口：{error}")
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        database = Database(Path(temporary.name) / "desktop.sqlite3")
        database.initialize()
        configure_style(self.root)
        self.app = MealApplication(self.root, database)
        self.callback_errors = []
        self.root.report_callback_exception = lambda _type, error, _traceback: (
            self.callback_errors.append(error)
        )

    def click(self, label, parent=None, index=0):
        parent = self.app.page if parent is None else parent
        matches = [
            widget for widget in widgets(parent)
            if isinstance(widget, (tk.Button, ttk.Button)) and widget.cget("text") == label
        ]
        self.assertGreater(len(matches), index, f"找不到按钮 {label}")
        matches[index].invoke()
        self.root.update()
        self.assertEqual(self.callback_errors, [])

    def enter(self, actor_id):
        self.app.enter_account(actor_id)
        self.root.update()
        self.assertEqual(self.callback_errors, [])

    def order_and_pay(self):
        self.enter(1)
        self.click("点餐 ›")
        self.click("＋", index=0)
        self.click("＋", index=2)
        self.click("查看购物车 ›")
        cart_labels = [
            widget.cget("text") for widget in widgets(self.app.page)
            if isinstance(widget, tk.Label)
        ]
        self.assertIn("合计 ¥27.00", cart_labels)
        self.click("提交订单")
        self.click("去支付")
        self.click("模拟成功", self.root)
        orders = self.app.queries.list_orders(1, status="pending_accept")
        self.assertEqual(len(orders), 1)
        return orders[0]["id"]

    def refresh_tabs(self):
        staff = self.app.page
        for tab in staff.notebook.tabs():
            staff.notebook.select(tab)
            staff.refresh()
            self.root.update()
        self.assertEqual(self.callback_errors, [])

    @patch("tkinter.messagebox.askyesno", return_value=True)
    @patch("tkinter.simpledialog.askstring", return_value="演示说明")
    @patch("tkinter.messagebox.showwarning")
    def test_checkout_delivery_refund_and_role_navigation(self, warning, _text, _confirm):
        order_id = self.order_and_pay()
        self.enter(3)
        self.click("接单")
        self.click("标记出餐")

        def submit_default_courier(_parent, _title, fields, on_submit):
            on_submit({key: value for key, _label, value, _choices in fields})
            return type("DialogResult", (), {"result": True})()

        with patch("meal_app.staff_ui.FieldDialog", side_effect=submit_default_courier):
            self.click("人工派单")
        self.refresh_tabs()

        self.enter(5)
        self.click("接受任务")
        self.click("确认取餐")
        self.click("确认送达")
        self.refresh_tabs()

        self.enter(1)
        self.click("订单")
        self.click("确认收货")
        self.assertEqual(self.app.queries.get_order(1, order_id)["status"], "completed")
        self.click("我的")
        self.click("切换账号 ›")
        self.enter(2)
        self.click("订单")
        self.assertEqual(self.app.queries.list_orders(2), [])

        refund_id = self.order_and_pay()
        self.enter(3)
        tabs = self.app.page.notebook
        tabs.nametowidget(tabs.select()).table.tree.selection_set(refund_id)
        self.root.update()
        self.click("拒单并退款")
        self.enter(7)
        self.refresh_tabs()
        refund = self.app.queries.get_order(7, refund_id)
        self.assertEqual(refund["status"], "refunded")
        self.assertEqual(refund["refund"]["amount_cents"], 2700)
        stats = self.app.queries.statistics(7)
        self.assertEqual(stats["completed_count"], 1)
        self.assertEqual(stats["refund_cents"], 2700)
        warning.assert_not_called()


if __name__ == "__main__":
    unittest.main()
