"""商家、配送员和管理员的桌面工作台。"""

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from .db import BusinessError
from .presentation import (
    DELIVERY_STATUS, ORDER_STATUS, ROLE_NAMES, cents_from_text, money, store_status,
)


def prompt_text(parent, title, label):
    value = simpledialog.askstring(title, label, parent=parent)
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise BusinessError(f"请填写{label}")
    return value


def label_entry(parent, label, width, initial=""):
    ttk.Label(parent, text=label).pack(side="left", padx=(0, 4))
    field = ttk.Entry(parent, width=width)
    field.insert(0, initial)
    field.pack(side="left", padx=(0, 9))
    return field


class RecordTable(ttk.Frame):
    def __init__(self, parent, columns, on_select=None, height=10):
        super().__init__(parent)
        names = [name for name, _, _ in columns]
        self.tree = ttk.Treeview(
            self, columns=names, show="headings", selectmode="browse", height=height,
        )
        for name, heading, width in columns:
            self.tree.heading(name, text=heading)
            self.tree.column(name, width=width, minwidth=65)
        yscroll = ttk.Scrollbar(self, command=self.tree.yview)
        xscroll = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        if on_select is not None:
            self.tree.bind("<<TreeviewSelect>>", lambda _event: on_select())

    def selected(self):
        selection = self.tree.selection()
        return selection[0] if selection else None

    def replace(self, rows):
        previous = self.selected()
        self.tree.delete(*self.tree.get_children())
        for key, values in rows:
            self.tree.insert("", "end", iid=str(key), values=values)
        if previous and self.tree.exists(previous):
            self.tree.selection_set(previous)
        elif self.tree.get_children():
            self.tree.selection_set(self.tree.get_children()[0])


class FieldDialog(simpledialog.Dialog):
    def __init__(self, parent, title, fields, on_submit):
        self.fields = fields
        self.on_submit = on_submit
        self.inputs = {}
        super().__init__(parent, title=title)

    def body(self, master):
        for row, (key, label, value, choices) in enumerate(self.fields):
            ttk.Label(master, text=label).grid(row=row, column=0, sticky="w", pady=4)
            if choices:
                entry = ttk.Combobox(master, width=29, values=list(choices), state="readonly")
                entry.set(value)
            else:
                entry = ttk.Entry(master, width=32)
                entry.insert(0, value)
            entry.grid(row=row, column=1, sticky="ew", padx=(12, 0), pady=4)
            self.inputs[key] = entry
        return next(iter(self.inputs.values()))

    def buttonbox(self):
        controls = ttk.Frame(self)
        controls.pack(pady=(0, 10))
        ttk.Button(controls, text="确定", command=self.ok).pack(side="left", padx=4)
        ttk.Button(controls, text="取消", command=self.cancel).pack(side="left", padx=4)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)

    def validate(self):
        values = {name: field.get().strip() for name, field in self.inputs.items()}
        try:
            self.on_submit(values)
        except BusinessError as error:
            messagebox.showwarning("请检查输入", str(error), parent=self)
            return False
        self.result = True
        return True


class StaffView(ttk.Frame):
    def __init__(self, parent, account, catalog, orders, queries, switch_account):
        super().__init__(parent, padding=(18, 14))
        self.actor_id = account["id"]
        self.role = account["role"]
        self.catalog = catalog
        self.orders = orders
        self.queries = queries
        header = ttk.Frame(self)
        header.pack(fill="x", pady=(0, 12))
        role_name = ROLE_NAMES[self.role]
        ttk.Label(header, text=f"{role_name}工作台", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text=account["name"]).pack(side="left", padx=14)
        ttk.Button(header, text="切换账号", command=switch_account).pack(side="right")
        if self.role == "admin":
            ttk.Button(header, text="检查订单超时", command=self.check_timeouts).pack(
                side="right", padx=8,
            )
        self.feedback = tk.StringVar(self)
        ttk.Label(self, textvariable=self.feedback).pack(side="bottom", anchor="w", pady=(7, 0))
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        if self.role == "courier":
            self.add_page(TaskPanel, "我的配送")
        else:
            self.add_page(OrderPanel, "订单")
            if self.role == "merchant":
                self.add_page(MerchantPanel, "店铺与菜品")
            else:
                self.add_page(AdminPanel, "账号与店铺")
            self.add_page(StatisticsPanel, "经营统计")
        self.add_page(LogPanel, "操作日志")
        self.notebook.bind("<<NotebookTabChanged>>", lambda _event: self.refresh())

    def add_page(self, panel_type, title):
        panel = panel_type(self.notebook, self)
        self.notebook.add(panel, text=title)

    def perform(self, action, success=None):
        try:
            result = action()
        except BusinessError as error:
            self.feedback.set(str(error))
            messagebox.showwarning("操作未完成", str(error), parent=self)
            return False
        self.feedback.set(success(result) if callable(success) else success or "")
        return True

    def refresh(self):
        tab = self.notebook.select()
        if tab:
            self.perform(self.nametowidget(tab).reload)

    def check_timeouts(self):
        def action():
            counts = self.orders.check_timeouts(self.actor_id)
            self.refresh()
            return counts

        self.perform(
            action,
            lambda counts: (
                f"超时检查完成。取消 {counts['cancelled']} 笔，"
                f"退款 {counts['refunded']} 笔，确认收货 {counts['completed']} 笔。"
            ),
        )


class OrderPanel(ttk.Frame):
    def __init__(self, parent, staff):
        super().__init__(parent, padding=12)
        self.staff = staff
        self.status_labels = {"全部": "", **{name: key for key, name in ORDER_STATUS.items()}}
        self.stores_by_label = {"全部": None}
        filters = ttk.Frame(self)
        filters.pack(fill="x", pady=(0, 8))
        ttk.Label(filters, text="状态").pack(side="left")
        self.status = ttk.Combobox(filters, width=9, state="readonly", values=list(self.status_labels))
        self.status.set("全部")
        self.status.pack(side="left", padx=(4, 9))
        self.store_filter = ttk.Combobox(filters, width=12, state="readonly", values=("全部",))
        self.store_filter.set("全部")
        if self.staff.role == "admin":
            ttk.Label(filters, text="店铺").pack(side="left")
            self.store_filter.pack(side="left", padx=(4, 9))
        self.order_id = label_entry(filters, "订单号", 17)
        dates = ttk.Frame(self)
        dates.pack(fill="x", pady=(0, 8))
        self.start = label_entry(dates, "起始日期", 11)
        self.end = label_entry(dates, "结束日期", 11)
        self.issue_only = tk.BooleanVar(self)
        if self.staff.role == "admin":
            ttk.Checkbutton(dates, text="待处理异常", variable=self.issue_only).pack(side="left")
        ttk.Button(dates, text="查询", command=lambda: self.staff.perform(self.reload)).pack(
            side="left", padx=(6, 0),
        )
        self.table = RecordTable(
            self,
            (("id", "订单号", 235), ("store", "店铺", 130), ("customer", "顾客", 100),
             ("status", "状态", 86), ("total", "应付", 86), ("created", "下单时间", 155)),
            self.show_selected,
        )
        self.table.pack(fill="both", expand=True)
        self.empty = ttk.Label(self)
        self.empty.pack(anchor="w", pady=(3, 0))
        self.details = tk.Text(self, height=7, wrap="word", relief="flat", padx=8, pady=6)
        self.details.pack(fill="x", pady=(5, 7))
        self.actions = ttk.Frame(self)
        self.actions.pack(fill="x")

    def reload(self):
        actor = self.staff.actor_id
        if self.staff.role == "admin":
            stores = self.staff.catalog.list_stores(actor)
            self.stores_by_label = {"全部": None}
            for store in stores:
                self.stores_by_label[f"{store['name']}（{store['id']}）"] = store["id"]
            self.store_filter.configure(values=list(self.stores_by_label))
            if self.store_filter.get() not in self.stores_by_label:
                self.store_filter.set("全部")
        orders = self.staff.queries.list_orders(
            actor,
            status=self.status_labels[self.status.get()],
            start=self.start.get().strip(),
            end=self.end.get().strip(),
            store_id=self.stores_by_label[self.store_filter.get()],
            order_id=self.order_id.get().strip(),
            issue_only=self.issue_only.get(),
        )
        self.table.replace(
            (order["id"], (order["id"], order["store_name"], order.get("customer_name", ""),
                           ORDER_STATUS[order["status"]], money(order["total_cents"]),
                           order["created_at"]))
            for order in orders
        )
        self.empty.configure(text="" if orders else "没有符合条件的订单。日期格式为 YYYY-MM-DD。")
        self.show_selected()

    def show_selected(self):
        selected = self.table.selected()
        for widget in self.actions.winfo_children():
            widget.destroy()
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.configure(state="disabled")
        if selected:
            self.staff.perform(lambda: self.show_details(selected))

    def show_details(self, selected):
        order = self.staff.queries.get_order(self.staff.actor_id, selected)
        delivery = order["delivery"]
        refund = order["refund"]
        lines = [
            f"{ORDER_STATUS[order['status']]}    应付 {money(order['total_cents'])}"
            f"    实付 {money(order['paid_cents'])}",
            "餐品  " + "，".join(
                f"{item['name_snapshot']} ×{item['quantity']}" for item in order["items"]
            ),
            f"收货  {order['address_name']} · {order['recipient']} · {order['phone']}",
        ]
        if delivery is not None:
            courier = delivery.get("courier_name") or "未分配"
            lines.append(f"配送  {DELIVERY_STATUS[delivery['status']]} · {courier}")
        elif order["ready_at"]:
            lines.append("配送  已出餐，待分配")
        if order["cancel_requested"]:
            lines.append(f"取消申请  {order['cancel_reason'] or '顾客申请取消'}")
        if order["issue_reason"]:
            issue_status = "待处理" if order["issue_pending"] else "已处理"
            lines.append(f"配送问题（{issue_status}）  {order['issue_reason']}")
        if refund:
            lines.append(f"退款  {money(refund['amount_cents'])} · {refund['reason']}")
        self.details.configure(state="normal")
        self.details.insert("1.0", "\n".join(lines))
        self.details.configure(state="disabled")
        self.show_actions(order, delivery)

    def add_action(self, label, callback):
        ttk.Button(
            self.actions, text=label,
            command=lambda: self.staff.perform(callback),
        ).pack(side="left", padx=(0, 7))

    def show_actions(self, order, delivery):
        orders = self.staff.orders
        order_id = order["id"]
        status = order["status"]
        if self.staff.role == "merchant" and status == "pending_accept":
            if order["forced_closed"]:
                ttk.Label(self.actions, text="店铺已强制停业，待管理员处理退款。").pack(side="left")
                return
            if order["store_status"] == "open":
                self.add_action("接单", lambda: self.apply(orders.accept_order, order_id))
            else:
                ttk.Label(self.actions, text="店铺暂停营业，当前无法接单。").pack(side="left", padx=(0, 7))
            self.add_action("拒单并退款", lambda: self.with_reason(orders.reject_order, order_id, "拒单原因"))
        if status == "preparing":
            if self.staff.role == "merchant":
                if not order["ready_at"]:
                    self.add_action("标记出餐", lambda: self.apply(orders.mark_ready, order_id))
                if order["cancel_requested"]:
                    self.add_action("批准取消", lambda: self.approve_cancel(order_id))
                    self.add_action("拒绝取消", lambda: self.with_reason(
                        orders.decide_cancel, order_id, "拒绝原因", False,
                    ))
            if order["ready_at"] and self.can_assign(delivery):
                self.add_action("人工派单", lambda: self.choose_courier(order_id))
        if self.staff.role == "admin":
            if status == "pending_accept" and order["forced_closed"]:
                self.add_action("停业订单退款", lambda: self.with_reason(
                    orders.refund_closed_store_order, order_id, "退款原因",
                ))
            if order["issue_pending"] and status in ("delivering", "delivered"):
                self.add_action("记录延迟", lambda: self.with_reason(
                    orders.resolve_issue, order_id, "延迟说明", "delay",
                ))
                if delivery and not delivery["picked_up_at"]:
                    self.add_action("改派配送员", lambda: self.choose_courier(order_id, reassign=True))
                self.add_action("确认异常退款", lambda: self.with_reason(
                    orders.resolve_issue, order_id, "退款原因", "refund",
                ))

    def can_assign(self, delivery):
        if delivery is None or delivery["status"] == "closed":
            return True
        couriers = self.staff.catalog.list_couriers(self.staff.actor_id)
        return all(courier["id"] != delivery["courier_id"] for courier in couriers)

    def apply(self, operation, order_id, *args):
        operation(self.staff.actor_id, order_id, *args)
        self.reload()

    def with_reason(self, operation, order_id, label, *args):
        reason = prompt_text(self, label, label)
        if reason is not None:
            self.apply(operation, order_id, *args, reason)

    def approve_cancel(self, order_id):
        if messagebox.askyesno("批准取消", "批准后将全额退款。是否继续？", parent=self):
            self.apply(self.staff.orders.decide_cancel, order_id, True)

    def choose_courier(self, order_id, reassign=False):
        couriers = self.staff.catalog.list_couriers(self.staff.actor_id)
        if not couriers:
            raise BusinessError("当前没有启用的配送员。")
        choices = {f"{courier['name']}（{courier['id']}）": courier["id"] for courier in couriers}
        fields = [("courier", "配送员", next(iter(choices)), list(choices))]
        if reassign:
            fields.append(("reason", "改派原因", "", None))

        def submit(values):
            courier_id = choices[values["courier"]]
            if reassign:
                self.staff.orders.resolve_issue(
                    self.staff.actor_id, order_id, "reassign", values["reason"], courier_id,
                )
            else:
                self.staff.orders.assign(self.staff.actor_id, order_id, courier_id)

        if FieldDialog(self, "改派配送员" if reassign else "人工派单", fields, submit).result:
            self.reload()


class TaskPanel(ttk.Frame):
    def __init__(self, parent, staff):
        super().__init__(parent, padding=12)
        self.staff = staff
        ttk.Button(self, text="刷新任务", command=lambda: self.staff.perform(self.reload)).pack(
            anchor="e", pady=(0, 7),
        )
        self.table = RecordTable(
            self,
            (("order", "订单号", 220), ("store", "店铺", 135), ("status", "配送状态", 90),
             ("assigned", "分配时间", 160), ("picked_up", "取餐时间", 160),
             ("delivered", "送达时间", 160)),
            self.show_selected,
        )
        self.table.pack(fill="both", expand=True)
        self.summary = tk.StringVar(self)
        ttk.Label(self, textvariable=self.summary, wraplength=750).pack(anchor="w", pady=8)
        self.actions = ttk.Frame(self)
        self.actions.pack(fill="x")

    def reload(self):
        tasks = self.staff.queries.list_deliveries(self.staff.actor_id)
        self.table.replace(
            (task["order_id"], (task["order_id"], task["store_name"],
                                DELIVERY_STATUS[task["status"]], task["assigned_at"] or "",
                                task["picked_up_at"] or "", task["delivered_at"] or ""))
            for task in tasks
        )
        self.show_selected()

    def show_selected(self):
        for widget in self.actions.winfo_children():
            widget.destroy()
        selected = self.table.selected()
        if selected:
            self.staff.perform(lambda: self.show_details(selected))
        else:
            self.summary.set("当前没有配送任务。")

    def show_details(self, order_id):
        order = self.staff.queries.get_order(self.staff.actor_id, order_id)
        delivery = order["delivery"]
        self.summary.set(
            f"{ORDER_STATUS[order['status']]}  ·  送往 {order['address_name']}"
            f"  ·  {order['recipient']}  {order['phone']}"
        )
        if order["status"] in ("completed", "cancelled", "refunded"):
            return
        service = self.staff.orders
        if delivery["status"] == "assigned":
            self.add_action("接受任务", service.accept_delivery, order_id)
            self.add_action("拒绝任务", service.reject_delivery, order_id, "拒绝原因")
        elif delivery["status"] == "accepted":
            self.add_action("确认取餐", service.pick_up, order_id)
        elif delivery["status"] == "picked_up":
            self.add_action("确认送达", service.deliver, order_id, "送达说明")
        if order["status"] in ("delivering", "delivered"):
            self.add_action("上报问题", service.report_issue, order_id, "问题原因")

    def add_action(self, label, operation, order_id, prompt=None):
        def submit():
            if prompt:
                reason = prompt_text(self, label, prompt)
                if reason is None:
                    return
                operation(self.staff.actor_id, order_id, reason)
            else:
                operation(self.staff.actor_id, order_id)
            self.reload()

        ttk.Button(self.actions, text=label, command=lambda: self.staff.perform(submit)).pack(
            side="left", padx=(0, 7),
        )


class MerchantPanel(ttk.Frame):
    def __init__(self, parent, staff):
        super().__init__(parent, padding=12)
        self.staff = staff
        self.store = None
        self.dishes = {}
        header = ttk.Frame(self)
        header.pack(fill="x", pady=(0, 8))
        self.store_info = ttk.Label(header)
        self.store_info.pack(side="left")
        ttk.Button(
            header, text="编辑店铺", command=lambda: staff.perform(self.edit_store),
        ).pack(side="right")
        self.table = RecordTable(
            self,
            (("name", "菜品", 160), ("category", "分类", 110), ("price", "单价", 90),
             ("stock", "实物库存", 85), ("reserved", "预占", 85),
             ("available", "可售", 85), ("listed", "状态", 85)),
        )
        self.table.pack(fill="both", expand=True)
        actions = ttk.Frame(self)
        actions.pack(fill="x", pady=(8, 0))
        for title, action in (
            ("新增菜品", self.edit_dish),
            ("编辑选中菜品", self.edit_selected),
            ("上架／下架", self.toggle_dish),
            ("删除选中菜品", self.delete_dish),
        ):
            ttk.Button(
                actions, text=title, command=lambda action=action: staff.perform(action),
            ).pack(side="left", padx=(0, 7))

    def reload(self):
        stores = self.staff.catalog.list_stores(self.staff.actor_id)
        if not stores:
            self.store = None
            self.store_info.configure(text="当前账号没有关联店铺。")
            self.dishes.clear()
            self.table.replace([])
            return
        self.store = store = stores[0]
        self.store_info.configure(
            text=f"{store['name']}  ·  {store_status(store)}  ·  "
                 f"{store['opens_at']}–{store['closes_at']}  ·  {store['address']}"
        )
        dishes = self.staff.catalog.list_dishes(self.staff.actor_id, store["id"])
        self.dishes = {str(dish["id"]): dish for dish in dishes}
        self.table.replace(
            (dish["id"], (dish["name"], dish["category"], money(dish["price_cents"]),
                          dish["stock"], dish["reserved"], dish["available"],
                          "上架" if dish["listed"] else "下架"))
            for dish in dishes
        )

    def require_store(self):
        if self.store is None:
            raise BusinessError("当前账号没有关联店铺。")
        return self.store

    def edit_store(self):
        store = self.require_store()
        states = {"营业中": "open", "休息中": "resting"}
        fields = [
            ("name", "店铺名称", store["name"], None),
            ("address", "地址", store["address"], None),
            ("phone", "联系电话", store["phone"], None),
            ("opens_at", "营业开始（HH:MM）", store["opens_at"], None),
            ("closes_at", "营业结束（HH:MM）", store["closes_at"], None),
            ("status", "营业状态", "营业中" if store["status"] == "open" else "休息中", states),
        ]

        def submit(values):
            values["status"] = states[values["status"]]
            self.staff.catalog.update_store(self.staff.actor_id, store["id"], **values)

        if FieldDialog(self, "编辑店铺", fields, submit).result:
            self.reload()

    def selected_dish(self):
        dish = self.dishes.get(self.table.selected())
        if dish is None:
            raise BusinessError("请选择一个菜品。")
        return dish

    def edit_selected(self):
        self.edit_dish(self.selected_dish())

    def edit_dish(self, dish=None):
        store = self.require_store()
        original = dish or {}
        price = original.get("price_cents", 0)
        fields = [
            ("name", "菜品名称", original.get("name", ""), None),
            ("category", "菜品分类", original.get("category", ""), None),
            ("price", "单价（元）", money(price)[1:] if dish else "", None),
            ("stock", "实物库存", original.get("stock", 0), None),
            ("listed", "状态", "上架" if original.get("listed", True) else "下架", ("上架", "下架")),
        ]

        def submit(values):
            try:
                stock = int(values["stock"])
            except ValueError as error:
                raise BusinessError("实物库存须为非负整数。") from error
            self.staff.catalog.save_dish(
                self.staff.actor_id, store["id"], dish_id=original.get("id"),
                name=values["name"], category=values["category"],
                price_cents=cents_from_text(values["price"]), stock=stock,
                listed=values["listed"] == "上架",
            )

        if FieldDialog(self, "编辑菜品" if dish else "新增菜品", fields, submit).result:
            self.reload()

    def toggle_dish(self):
        store = self.require_store()
        dish = self.selected_dish()
        self.staff.catalog.save_dish(
            self.staff.actor_id, store["id"], dish_id=dish["id"], name=dish["name"],
            category=dish["category"], price_cents=dish["price_cents"],
            stock=dish["stock"], listed=not dish["listed"],
        )
        self.reload()

    def delete_dish(self):
        dish = self.selected_dish()
        if messagebox.askyesno("删除菜品", f"确定删除「{dish['name']}」？", parent=self):
            self.staff.catalog.delete_dish(self.staff.actor_id, dish["id"])
            self.reload()


class AdminPanel(ttk.Frame):
    def __init__(self, parent, staff):
        super().__init__(parent, padding=12)
        self.staff = staff
        self.accounts = {}
        self.stores = {}
        accounts = ttk.Labelframe(self, text="账号", padding=8)
        accounts.pack(fill="both", expand=True, pady=(0, 8))
        self.account_table = RecordTable(
            accounts, (("name", "账号", 145), ("role", "角色", 105), ("state", "状态", 105)),
            height=5,
        )
        self.account_table.pack(fill="both", expand=True)
        ttk.Button(
            accounts, text="启用／停用选中账号", command=lambda: staff.perform(self.toggle_account),
        ).pack(anchor="w", pady=(6, 0))
        stores = ttk.Labelframe(self, text="店铺", padding=8)
        stores.pack(fill="both", expand=True)
        self.store_table = RecordTable(
            stores, (("name", "店铺", 155), ("address", "地址", 220), ("state", "营业状态", 115)),
            height=4,
        )
        self.store_table.pack(fill="both", expand=True)
        ttk.Button(
            stores, text="强制停业／解除停业", command=lambda: staff.perform(self.toggle_store),
        ).pack(anchor="w", pady=(6, 0))

    def reload(self):
        actor = self.staff.actor_id
        accounts = self.staff.catalog.list_accounts(actor)
        stores = self.staff.catalog.list_stores(actor)
        self.accounts = {str(account["id"]): account for account in accounts}
        self.stores = {str(store["id"]): store for store in stores}
        self.account_table.replace(
            (account["id"], (account["name"], ROLE_NAMES[account["role"]],
                             "已启用" if account["enabled"] else "已停用"))
            for account in accounts
        )
        self.store_table.replace(
            (store["id"], (store["name"], store["address"], store_status(store)))
            for store in stores
        )

    def toggle_account(self):
        account = self.accounts.get(self.account_table.selected())
        if account is None:
            raise BusinessError("请先选择账号。")
        enabled = not account["enabled"]
        action = "启用" if enabled else "停用"
        if messagebox.askyesno("确认账号状态", f"确定{action}「{account['name']}」？", parent=self):
            self.staff.catalog.set_account_enabled(self.staff.actor_id, account["id"], enabled)
            self.reload()

    def toggle_store(self):
        store = self.stores.get(self.store_table.selected())
        if store is None:
            raise BusinessError("请先选择店铺。")
        closed = not store["forced_closed"]
        action = "强制停业" if closed else "解除停业"
        prompt = f"确定对「{store['name']}」执行{action}？"
        if closed:
            prompt += "\n可以在订单页逐笔退款该店的待接单订单。"
        if messagebox.askyesno("确认营业状态", prompt, parent=self):
            self.staff.catalog.set_forced_closed(self.staff.actor_id, store["id"], closed)
            self.reload()


class StatisticsPanel(ttk.Frame):
    def __init__(self, parent, staff):
        super().__init__(parent, padding=12)
        self.staff = staff
        header = ttk.Frame(self)
        header.pack(fill="x")
        self.start = label_entry(header, "起始日期", 12)
        self.end = label_entry(header, "结束日期", 12)
        ttk.Button(header, text="统计", command=lambda: staff.perform(self.reload)).pack(side="left")
        ttk.Label(header, text="按下单日期 · YYYY-MM-DD").pack(side="left", padx=10)
        self.summary = ttk.Label(self, style="Title.TLabel")
        self.summary.pack(anchor="w", pady=12)
        ttk.Label(self, text="热销菜品").pack(anchor="w", pady=(3, 6))
        self.table = RecordTable(self, (("name", "菜品", 250), ("quantity", "销量", 120)))
        self.table.pack(fill="both", expand=True)

    def reload(self):
        stats = self.staff.queries.statistics(
            self.staff.actor_id, self.start.get().strip(), self.end.get().strip(),
        )
        self.summary.configure(
            text=f"已完成 {stats['completed_count']} 单    营业额 {money(stats['revenue_cents'])}"
                 f"    客单价 {money(stats['average_cents'])}    退款 {money(stats['refund_cents'])}"
        )
        self.table.replace(
            (index, (item["name"], item["quantity"]))
            for index, item in enumerate(stats["top_items"], 1)
        )


class LogPanel(ttk.Frame):
    def __init__(self, parent, staff):
        super().__init__(parent, padding=12)
        self.staff = staff
        filters = ttk.Frame(self)
        filters.pack(fill="x", pady=(0, 7))
        self.operator = label_entry(filters, "操作人", 12)
        self.order_id = label_entry(filters, "订单号", 16)
        self.action = label_entry(filters, "动作", 12)
        dates = ttk.Frame(self)
        dates.pack(fill="x", pady=(0, 8))
        self.start = label_entry(dates, "起始日期", 12)
        self.end = label_entry(dates, "结束日期", 12)
        ttk.Button(dates, text="查询", command=lambda: staff.perform(self.reload)).pack(side="left")
        ttk.Label(dates, text="日期格式 YYYY-MM-DD").pack(side="left", padx=10)
        self.table = RecordTable(
            self, (("time", "时间", 160), ("name", "操作人", 100), ("role", "角色", 80),
                   ("action", "动作", 130), ("target", "对象", 180), ("before", "变更前", 110),
                   ("after", "变更后", 110), ("result", "结果", 140)),
        )
        self.table.pack(fill="both", expand=True)

    def reload(self):
        logs = self.staff.queries.list_logs(
            self.staff.actor_id,
            start=self.start.get().strip(), end=self.end.get().strip(),
            operator=self.operator.get().strip(), order_id=self.order_id.get().strip(),
            action=self.action.get().strip(),
        )
        self.table.replace(
            (entry["id"], (entry["created_at"], entry["actor_name"], ROLE_NAMES[entry["role"]],
                           entry["action"], entry["target"], self.state_text(entry["before_state"]),
                           self.state_text(entry["after_state"]), entry["result"]))
            for entry in logs
        )

    @staticmethod
    def state_text(value):
        return ORDER_STATUS.get(value, DELIVERY_STATUS.get(value, value))
