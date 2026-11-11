"""桌面程序启动、账号选择与角色切换。"""

import logging
import sqlite3
import tkinter as tk
from tkinter import font, messagebox, ttk

from .catalog import CatalogService
from .customer_ui import CustomerView
from .db import BusinessError, Database
from .orders import OrderService
from .presentation import ROLE_NAMES
from .queries import QueryService
from .staff_ui import StaffView

LOGGER = logging.getLogger(__name__)


class MealApplication:
    def __init__(self, root, database):
        self.root = root
        self.catalog = CatalogService(database)
        self.orders = OrderService(database)
        self.queries = QueryService(database)
        self.page = None
        self.root.configure(background="#f6f4f0")
        self.root.report_callback_exception = self.show_unexpected_error
        self.show_accounts()

    def _resize(self, width, height, minimum_width, minimum_height):
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        width = min(width, screen_width - 40)
        height = min(height, screen_height - 84)
        self.root.minsize(min(minimum_width, width), min(minimum_height, height))
        x = (screen_width - width) // 2
        y = max(12, (screen_height - height - 42) // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _show(self, page):
        if self.page is not None:
            self.page.destroy()
        self.page = page
        self.page.pack(fill="both", expand=True)

    def show_accounts(self):
        self.root.title("饭点 · 选择演示账号")
        self._resize(520, 510, 390, 390)
        page = ttk.Frame(self.root, padding=(32, 26))
        ttk.Label(page, text="饭点", style="Brand.TLabel").pack(anchor="w")
        ttk.Label(page, text="校园外卖点餐与配送系统").pack(anchor="w", pady=(0, 20))
        ttk.Label(page, text="选择演示账号").pack(anchor="w", pady=(0, 6))
        body = ttk.Frame(page)
        body.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(body)
        scroll.pack(side="right", fill="y")
        account_list = tk.Listbox(body, exportselection=False, height=7, activestyle="none")
        account_list.configure(yscrollcommand=scroll.set)
        scroll.configure(command=account_list.yview)
        account_list.pack(side="left", fill="both", expand=True)
        accounts = self.catalog.list_accounts()
        for account in accounts:
            account_list.insert("end", f"{ROLE_NAMES[account['role']]}   {account['name']}")

        def enter(_event=None):
            selection = account_list.curselection()
            if selection:
                self.enter_account(accounts[selection[0]]["id"])

        button = ttk.Button(page, text="进入", command=enter, style="Accent.TButton")
        button.pack(anchor="e", pady=(15, 0))
        account_list.bind("<Double-Button-1>", enter)
        account_list.bind("<Return>", enter)
        if accounts:
            account_list.selection_set(0)
            account_list.focus_set()
        else:
            button.configure(state="disabled")
            ttk.Label(page, text="当前没有启用的演示账号。").pack(anchor="w")
        self._show(page)

    def enter_account(self, actor_id):
        try:
            account = self.catalog.login(actor_id)
            if account["role"] == "customer":
                view = CustomerView(
                    self.root, actor_id, self.catalog, self.orders, self.queries,
                    self.show_accounts,
                )
                size = (390, 844, 350, 480)
            else:
                view = StaffView(
                    self.root, account, self.catalog, self.orders, self.queries,
                    self.show_accounts,
                )
                size = (1366, 768, 820, 530)
        except BusinessError as error:
            messagebox.showerror("无法进入账号", str(error), parent=self.root)
            self.show_accounts()
            return
        self.root.title(f"饭点 · {ROLE_NAMES[account['role']]} · {account['name']}")
        self._resize(*size)
        self._show(view)

    def show_unexpected_error(self, exception_type, error, traceback):
        LOGGER.error("界面操作失败", exc_info=(exception_type, error, traceback))
        messagebox.showerror("操作失败", "操作未完成，请重试。", parent=self.root)


def configure_style(root):
    if "Microsoft YaHei UI" in font.families(root):
        font.nametofont("TkDefaultFont").configure(family="Microsoft YaHei UI", size=10)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TButton", padding=(9, 5))
    style.configure("Accent.TButton", background="#bc4b29", foreground="white")
    style.map("Accent.TButton", background=[("active", "#9e3d21")])
    style.configure("Brand.TLabel", font=("Microsoft YaHei UI", 24, "bold"))
    style.configure("Title.TLabel", font=("Microsoft YaHei UI", 14, "bold"))
    style.configure("Treeview", rowheight=29)


def run(database_path):
    root = tk.Tk()
    root.withdraw()
    try:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        database = Database(database_path)
        database.initialize()
        configure_style(root)
        MealApplication(root, database)
    except (OSError, sqlite3.Error):
        LOGGER.exception("无法启动数据库")
        messagebox.showerror("启动失败", "无法初始化本地数据库，请检查数据目录。", parent=root)
        root.destroy()
        raise SystemExit(1)
    root.deiconify()
    root.mainloop()
