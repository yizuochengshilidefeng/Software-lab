"""Desktop view of the five customer screens from the design prototype."""

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from uuid import uuid4

from .db import BusinessError
from .presentation import DELIVERY_STATUS, ORDER_STATUS, cents_from_text, money


BACKGROUND = "#F6F4F0"
PAPER = "#FFFFFF"
INK = "#24262B"
MUTED = "#676875"
BORDER = "#E8E3DC"
ACCENT = "#B74522"
ACCENT_LIGHT = "#FBEAE2"
GREEN = "#38654F"
GREEN_LIGHT = "#E8EFE5"
GOLD = "#816318"
GOLD_LIGHT = "#F3EEDB"
FONT = "Microsoft YaHei UI"


def price_limit(value):
    """Parse an optional decimal yuan limit as integer cents."""
    return cents_from_text(value.strip()) if value.strip() else None


def label(parent, text, size=10, color=INK, bold=False, **options):
    return tk.Label(
        parent,
        text=text,
        font=(FONT, size, "bold" if bold else "normal"),
        foreground=color,
        background=parent.cget("bg"),
        anchor="w",
        justify="left",
        **options,
    )


def button(parent, text, action, *, style="plain", enabled=True, width=0):
    styles = {
        "plain": (PAPER, INK, BORDER),
        "primary": (ACCENT, PAPER, "#A63819"),
        "selected": (ACCENT_LIGHT, ACCENT, "#F4D9CC"),
        "dark": (INK, PAPER, "#36393E"),
    }
    fill, foreground, hover = styles[style]
    return tk.Button(
        parent,
        text=text,
        command=action,
        width=width,
        font=(FONT, 10, "bold" if style in {"primary", "selected"} else "normal"),
        background=fill,
        foreground=foreground,
        activebackground=hover,
        activeforeground=foreground,
        disabledforeground=MUTED,
        relief="flat",
        borderwidth=0,
        padx=10,
        pady=7,
        cursor="hand2" if enabled else "arrow",
        highlightthickness=1,
        highlightbackground=fill,
        highlightcolor=ACCENT,
        state="normal" if enabled else "disabled",
    )


def card(parent, pad=12):
    frame = tk.Frame(parent, background=PAPER, padx=pad, pady=pad)
    frame.pack(fill="x", pady=(0, 10))
    return frame


def separator(parent, pady=8):
    tk.Frame(parent, background=BORDER, height=1).pack(fill="x", pady=pady)


def tile(parent, symbol, style="accent"):
    fill, color = {
        "accent": (ACCENT_LIGHT, ACCENT),
        "green": (GREEN_LIGHT, GREEN),
        "gold": (GOLD_LIGHT, GOLD),
    }[style]
    return tk.Label(
        parent,
        text=symbol,
        background=fill,
        foreground=color,
        font=(FONT, 17, "bold"),
        width=2,
        padx=7,
        pady=7,
    )


class ScrollArea(tk.Frame):
    """Keep scrolling local to the customer page and its controls."""

    def __init__(self, parent):
        super().__init__(parent, background=BACKGROUND)
        self.canvas = tk.Canvas(
            self,
            background=BACKGROUND,
            borderwidth=0,
            highlightthickness=0,
        )
        bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=bar.set)
        self.content = tk.Frame(self.canvas, background=BACKGROUND, padx=16, pady=14)
        self.window = self.canvas.create_window(0, 0, anchor="nw", window=self.content)
        self.content.bind("<Configure>", self._resize_content)
        self.canvas.bind("<Configure>", self._resize_canvas)
        self.canvas.bind("<MouseWheel>", self._scroll)

    def _resize_content(self, _event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _resize_canvas(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)

    def _scroll(self, event):
        step = abs(event.delta) // 120 or 1
        self.canvas.yview_scroll(-step if event.delta > 0 else step, "units")
        return "break"

    def enable_wheel(self, container):
        if not isinstance(container, ttk.Combobox):
            container.bind("<MouseWheel>", self._scroll)
        for child in container.winfo_children():
            self.enable_wheel(child)


class CustomerView(tk.Frame):
    """Keep all transient selections scoped to the active customer account."""

    NAVIGATION = (
        ("home", "首页"),
        ("cart", "购物车"),
        ("orders", "订单"),
        ("account", "我的"),
    )
    PRICE_CHOICES = {
        "价格不限": (None, None),
        "¥15 以内": (None, 1500),
        "¥15 至 ¥25": (1500, 2500),
        "¥25 起": (2500, None),
    }
    ORDER_GROUPS = (("all", "全部"), ("active", "进行中"), ("completed", "已完成"))

    def __init__(self, parent, actor_id, catalog, orders, queries, switch_account):
        super().__init__(parent, background=BACKGROUND)
        self.actor_id = actor_id
        self.catalog = catalog
        self.orders = orders
        self.queries = queries
        self.switch_account = switch_account
        self.page = "home"
        self.cart = []
        self.store_id = None
        self.menu_category = ""
        self.cart_store_id = None
        self.home_keyword = ""
        self.home_category = ""
        self.home_price = "价格不限"
        self.custom_price = (None, None)
        self.order_group = "all"
        self.order_filters = {}
        self._build_layout()
        self.show("home")

    def _build_layout(self):
        self.header = tk.Frame(self, background=PAPER, padx=16, pady=12)
        self.header.pack(side="top", fill="x")
        self.footer = tk.Frame(self, background=PAPER, padx=8, pady=8)
        self.footer.pack(side="bottom", fill="x")
        self.scroll = ScrollArea(self)
        self.scroll.pack(fill="both", expand=True)
        self.body = self.scroll.content

    @staticmethod
    def _clear(container):
        for child in container.winfo_children():
            child.destroy()

    def _heading(self, text, *, trailing=None, back=None):
        if back:
            button(self.header, "‹ 返回", back).pack(side="left", padx=(0, 8))
        label(self.header, text, size=19, bold=True, wraplength=240).pack(side="left")
        if trailing:
            title, callback = trailing
            button(self.header, title, callback).pack(side="right")

    def _empty(self, parent, text):
        label(card(parent), text, color=MUTED, wraplength=285).pack(fill="x")

    def _show_error(self, error):
        messagebox.showwarning("饭点", str(error), parent=self)

    def show(self, page, *, preserve_scroll=False):
        position = self.scroll.canvas.yview()[0] if preserve_scroll else 0
        self.page = page
        for area in (self.header, self.body, self.footer):
            self._clear(area)
        pages = {
            "home": self._render_home,
            "store": self._render_store,
            "cart": self._render_cart,
            "orders": self._render_orders,
            "account": self._render_account,
        }
        self.cart = []
        try:
            self.cart = self.catalog.get_cart(self.actor_id)
            pages[page]()
        except BusinessError as error:
            self._empty(self.body, str(error))
            button(self.body, "切换账号", self.switch_account).pack(anchor="w")
        self._render_navigation()
        self.scroll.enable_wheel(self.body)
        self.update_idletasks()
        self.scroll.canvas.yview_moveto(position)

    def _render_navigation(self):
        quantity = sum(item["quantity"] for item in self.cart)
        active = "home" if self.page == "store" else self.page
        for column, (key, title) in enumerate(self.NAVIGATION):
            self.footer.columnconfigure(column, weight=1, uniform="navigation")
            if key == "cart" and quantity:
                title = f"{title} ({quantity})"
            style = "selected" if key == active else "plain"
            control = button(self.footer, title, lambda page=key: self.show(page), style=style)
            control.grid(row=0, column=column, sticky="ew", padx=2)

    def _run(self, action):
        try:
            action()
        except BusinessError as error:
            self._show_error(error)
        self.show(self.page, preserve_scroll=True)

    def _dialog(self, title):
        window = tk.Toplevel(self, background=PAPER, padx=16, pady=14)
        window.title(title)
        window.transient(self.winfo_toplevel())
        window.bind("<Escape>", lambda _event: window.destroy())
        window.grab_set()
        return window

    def _address(self, account):
        addresses = self.catalog.list_addresses(self.actor_id)
        return next((row for row in addresses if row["id"] == account["address_id"]), None)

    def _address_card(self, address, *, detailed=False):
        panel = card(self.body)
        text = "请选择校内收货地址"
        if address:
            text = f"送至 {address['name']}"
        row = tk.Frame(panel, background=PAPER)
        row.pack(fill="x")
        label(row, text, size=12, bold=True, wraplength=200).pack(side="left", fill="x")
        button(row, "更改" if address else "选择", self._choose_address).pack(side="right")
        if detailed and address:
            contact = f"{address['recipient']}  {address['phone'] or '—'}"
            label(panel, contact, color=MUTED).pack(fill="x")
        return panel

    def _choose_address(self):
        try:
            addresses = self.catalog.list_addresses(self.actor_id)
            account = self.catalog.get_account(self.actor_id)
        except BusinessError as error:
            self._show_error(error)
            return
        window = self._dialog("选择收货地址")
        selectable = {address["id"] for address in addresses if not address["problem"]}
        current = account["address_id"] if account["address_id"] in selectable else 0
        selection = tk.IntVar(window, value=current)
        if not addresses:
            label(window, "暂无预设地址。", color=MUTED).pack(fill="x")
        for address in addresses:
            name = f"{address['name']}  ·  {address['distance_m'] / 1000:g} km"
            if address["problem"]:
                name += f"  ·  {address['problem']}"
            control = ttk.Radiobutton(
                window,
                text=name,
                variable=selection,
                value=address["id"],
                state="normal" if address["id"] in selectable else "disabled",
            )
            control.pack(anchor="w", pady=5)

        def save():
            if selection.get() not in selectable:
                messagebox.showwarning(
                    "选择收货地址", "请选择一个可配送的地址。", parent=window
                )
                return
            try:
                self.catalog.select_address(self.actor_id, selection.get())
            except BusinessError as error:
                messagebox.showwarning("选择收货地址", str(error), parent=window)
                return
            window.destroy()
            self.show(self.page, preserve_scroll=True)

        button(window, "确认地址", save, style="primary", enabled=bool(selectable)).pack(
            side="right", pady=(8, 0)
        )

    def _render_home(self):
        self._heading("美食")
        self._address_card(self._address(self.catalog.get_account(self.actor_id)))
        search = tk.Frame(self.body, background=BACKGROUND)
        search.pack(fill="x", pady=(0, 10))
        keyword = tk.StringVar(self, value=self.home_keyword)
        entry = ttk.Entry(search, textvariable=keyword, width=17, font=(FONT, 11))
        entry.pack(side="left", fill="x", expand=True, ipady=5)

        def run_search(_event=None):
            self.home_keyword = keyword.get().strip()
            self.show("home")

        entry.bind("<Return>", run_search)
        button(search, "搜索店铺或菜品", run_search).pack(side="right", padx=(6, 0))
        self._home_filters()
        title = "搜索结果" if self.home_keyword else "附近店铺"
        label(self.body, title, size=14, bold=True).pack(fill="x", pady=(8, 10))
        minimum, maximum = self.PRICE_CHOICES.get(self.home_price, self.custom_price)
        stores = self.catalog.list_stores(
            self.actor_id,
            keyword=self.home_keyword,
            category=self.home_category,
            min_cents=minimum,
            max_cents=maximum,
        )
        if not stores:
            self._empty(self.body, "暂无符合条件的店铺，可以调整搜索词或筛选条件。")
        for store in stores:
            self._store_card(store)

    def _home_filters(self):
        row = tk.Frame(self.body, background=BACKGROUND)
        row.pack(fill="x", pady=(0, 9))
        categories = ("全部分类", *self.catalog.list_categories(self.actor_id))
        category = ttk.Combobox(row, values=categories, state="readonly", width=7)
        category.set(self.home_category or "全部分类")
        category.pack(side="left", fill="x", expand=True, ipady=4)
        prices = list(self.PRICE_CHOICES)
        if self.home_price == "自定义":
            prices.append("自定义")
        price = ttk.Combobox(row, values=prices, state="readonly", width=7)
        price.set(self.home_price)
        price.pack(side="left", fill="x", expand=True, padx=6, ipady=4)
        button(row, "自定义筛选", self._customize_price).pack(side="right")

        def apply_filter(_event):
            self.home_category = "" if category.current() == 0 else category.get()
            self.home_price = price.get()
            self.show("home")

        category.bind("<<ComboboxSelected>>", apply_filter)
        price.bind("<<ComboboxSelected>>", apply_filter)

    def _customize_price(self):
        window = self._dialog("自定义价格范围")
        entries = []
        for title, cents in zip(("最低单价（元）", "最高单价（元）"), self.custom_price):
            label(window, title).pack(fill="x", pady=(4, 2))
            entry = ttk.Entry(window, width=26)
            if cents is not None:
                entry.insert(0, money(cents).removeprefix("¥"))
            entry.pack(fill="x", ipady=4)
            entries.append(entry)
        label(window, "留空表示不限", color=MUTED).pack(fill="x", pady=(8, 0))

        def apply():
            try:
                minimum, maximum = (price_limit(field.get()) for field in entries)
                if minimum is not None and maximum is not None and minimum > maximum:
                    raise ValueError("最低单价不能高于最高单价。")
            except ValueError as error:
                messagebox.showwarning("自定义价格范围", str(error), parent=window)
                return
            self.custom_price = minimum, maximum
            self.home_price = "自定义" if any(x is not None for x in self.custom_price) else "价格不限"
            window.destroy()
            self.show("home")

        button(window, "应用", apply, style="primary").pack(side="right", pady=(8, 0))
        entries[0].focus_set()

    def _store_card(self, store):
        panel = card(self.body)
        tile(panel, store["name"][:1], "accent" if store["id"] % 2 else "green").pack(
            side="left", padx=(0, 12)
        )
        information = tk.Frame(panel, background=PAPER)
        information.pack(side="left", fill="both", expand=True)
        label(information, store["name"], size=13, bold=True, wraplength=170).pack(fill="x")
        summary = f"校内配送 · {money(store['delivery_cents'])}"
        if store["forced_closed"]:
            summary = "已停业"
        elif store["status"] == "resting":
            summary = "休息中"
        label(information, summary, color=MUTED).pack(fill="x", pady=(5, 0))
        button(panel, "点餐 ›", lambda: self._open_store(store["id"]), style="selected").pack(
            side="right", padx=(5, 0)
        )

    def _open_store(self, store_id):
        self.store_id = store_id
        self.menu_category = ""
        self.show("store")

    def _render_store(self):
        store = self.catalog.get_store(self.actor_id, self.store_id)
        self._heading(store["name"], back=lambda: self.show("home"))
        opened = store["status"] == "open" and not store["forced_closed"]
        status = "营业中" if opened else "暂停下单"
        note = f"{status} · {store['opens_at']}–{store['closes_at']} · 配送 {money(store['delivery_cents'])}"
        label(self.body, note, color=MUTED, wraplength=310).pack(fill="x", pady=(0, 8))
        label(self.body, f"{store['address']}  ·  {store['phone']}", color=MUTED, wraplength=310).pack(
            fill="x", pady=(0, 10)
        )
        categories = self.catalog.list_categories(self.actor_id, self.store_id)
        options = ("全部菜品", *categories)
        choice = ttk.Combobox(self.body, values=options, state="readonly")
        choice.set(self.menu_category or "全部菜品")
        choice.pack(anchor="w", ipady=4, pady=(0, 12))

        def filter_menu(_event):
            self.menu_category = "" if choice.current() == 0 else choice.get()
            self.show("store")

        choice.bind("<<ComboboxSelected>>", filter_menu)
        dishes = self.catalog.list_dishes(self.actor_id, self.store_id, self.menu_category)
        cart_quantities = {item["dish_id"]: item["quantity"] for item in self.cart}
        if not dishes:
            self._empty(self.body, "该分类暂无可选菜品。")
        for dish in dishes:
            self._dish_card(dish, cart_quantities.get(dish["id"], 0), opened)
        self._menu_cart_summary()

    def _dish_card(self, dish, quantity, opened):
        panel = card(self.body)
        category = dish["category"]
        symbol, style = {
            "主食": ("饭", "accent"),
            "饮品": ("茶", "green"),
            "甜点": ("甜", "gold"),
        }.get(category, (dish["name"][:1], "gold"))
        tile(panel, symbol, style).pack(side="left", padx=(0, 12))
        information = tk.Frame(panel, background=PAPER)
        information.pack(side="left", fill="both", expand=True)
        label(information, dish["name"], size=12, bold=True, wraplength=165).pack(fill="x")
        label(information, money(dish["price_cents"]), size=12, color=ACCENT, bold=True).pack(fill="x")
        if not dish["available"]:
            label(information, "已售罄", color=MUTED).pack(fill="x")
        elif quantity:
            label(information, f"已选 {quantity} 件", color=MUTED).pack(fill="x")
        available = opened and dish["listed"] and dish["available"] > quantity
        button(
            panel,
            "＋",
            lambda: self._change_quantity(dish["id"], quantity + 1),
            enabled=available,
            style="primary",
            width=2,
        ).pack(side="right")

    def _menu_cart_summary(self):
        items = [row for row in self.cart if row["store_id"] == self.store_id]
        quantity = sum(row["quantity"] for row in items)
        subtotal = sum(row["price_cents"] * row["quantity"] for row in items)
        panel = tk.Frame(self.body, background=INK, padx=10, pady=5)
        panel.pack(fill="x", pady=(4, 0))
        label(panel, f"已选 {quantity} 件  {money(subtotal)}", color=PAPER, bold=True).pack(side="left")

        def open_cart():
            self.cart_store_id = self.store_id
            self.show("cart")

        button(panel, "查看购物车 ›", open_cart, style="dark").pack(side="right")

    def _change_quantity(self, dish_id, quantity):
        self._run(lambda: self.catalog.set_cart_quantity(self.actor_id, dish_id, quantity))

    def _render_cart(self):
        clear_action = ("清空", self._clear_cart) if self.cart else None
        self._heading("购物车", trailing=clear_action)
        address = self._address(self.catalog.get_account(self.actor_id))
        self._address_card(address, detailed=True)
        if not self.cart:
            self._empty(self.body, "购物车是空的。")
            button(self.body, "去点餐", lambda: self.show("home"), style="primary").pack(anchor="w")
            return

        stores = {row["store_id"]: row["store_name"] for row in self.cart}
        if self.cart_store_id not in stores:
            self.cart_store_id = next(iter(stores))
        if len(stores) > 1:
            self._cart_store_selector(stores)
        items = [row for row in self.cart if row["store_id"] == self.cart_store_id]
        panel = card(self.body)
        label(panel, stores[self.cart_store_id], size=14, bold=True, wraplength=270).pack(fill="x")
        for item in items:
            separator(panel)
            self._cart_item(panel, item)
        self._checkout_summary(address, items)

    def _cart_store_selector(self, stores):
        row = tk.Frame(self.body, background=BACKGROUND)
        row.pack(fill="x", pady=(0, 10))
        label(row, "本次结算店铺", bold=True).pack(side="left", padx=(0, 8))
        ids = list(stores)
        names = [stores[store_id] for store_id in ids]
        choice = ttk.Combobox(row, values=names, state="readonly", width=14)
        choice.current(ids.index(self.cart_store_id))
        choice.pack(side="left", fill="x", expand=True, ipady=4)

        def select(_event):
            self.cart_store_id = ids[choice.current()]
            self.show("cart")

        choice.bind("<<ComboboxSelected>>", select)

    @staticmethod
    def _item_problem(item):
        if not item["listed"] or item["deleted"]:
            return "已下架"
        if item["available"] < item["quantity"]:
            return f"当前可售 {item['available']} 件，请调整数量"
        return ""

    def _cart_item(self, parent, item):
        row = tk.Frame(parent, background=PAPER)
        row.pack(fill="x")
        quantity = item["quantity"]
        dish_id = item["dish_id"]
        controls = tk.Frame(row, background=PAPER)
        controls.pack(side="right", padx=(3, 0))
        button(controls, "−", lambda: self._change_quantity(dish_id, quantity - 1), width=1).pack(
            side="left"
        )
        label(controls, str(quantity), bold=True).pack(side="left", padx=4)
        button(
            controls,
            "＋",
            lambda: self._change_quantity(dish_id, quantity + 1),
            width=1,
            enabled=(
                not self._item_problem(item)
                and quantity < item["available"]
                and not item["forced_closed"]
                and item["store_status"] == "open"
            ),
        ).pack(side="left")
        name = tk.Frame(row, background=PAPER)
        name.pack(side="left", fill="both", expand=True)
        label(name, item["name"], size=11, bold=True, wraplength=155).pack(fill="x")
        label(name, money(item["price_cents"]), color=ACCENT, bold=True).pack(fill="x")
        problem = self._item_problem(item)
        if problem:
            label(parent, problem, color=ACCENT).pack(fill="x", pady=(4, 0))
        elif item["price_cents"] != item["quoted_price_cents"]:
            previous = money(item["quoted_price_cents"])
            label(parent, f"价格已更新，原单价 {previous}", color=ACCENT).pack(fill="x", pady=(4, 0))

    def _clear_cart(self):
        confirmed = messagebox.askyesno("清空购物车", "清空所有店铺的购物车？", parent=self)
        if confirmed:
            self._run(lambda: self.catalog.clear_cart(self.actor_id))

    def _checkout_summary(self, address, items):
        subtotal = sum(row["price_cents"] * row["quantity"] for row in items)
        packing = items[0]["packing_cents"]
        delivery = items[0]["delivery_cents"]
        total = subtotal + packing + delivery
        panel = card(self.body)
        for name, cents in (("餐品金额", subtotal), ("打包费", packing), ("配送费", delivery)):
            row = tk.Frame(panel, background=PAPER)
            row.pack(fill="x", pady=3)
            label(row, name, color=MUTED).pack(side="left")
            label(row, money(cents)).pack(side="right")
        separator(panel)
        if items[0]["forced_closed"] or items[0]["store_status"] != "open":
            checkout_problem = "店铺暂不接收新订单。"
        elif any(self._item_problem(row) for row in items):
            checkout_problem = "请先调整不可结算的菜品。"
        elif not address or address["problem"]:
            checkout_problem = "请选择可配送的收货地址。"
        else:
            checkout_problem = ""
        if checkout_problem:
            label(panel, checkout_problem, color=ACCENT, wraplength=255).pack(fill="x", pady=(0, 5))
        row = tk.Frame(panel, background=PAPER)
        row.pack(fill="x")
        label(row, f"合计 {money(total)}", size=14, color=ACCENT, bold=True).pack(side="left")
        button(
            row,
            "提交订单",
            lambda: self._submit_order(items, address, total),
            style="primary",
            enabled=not checkout_problem,
        ).pack(side="right")

    def _submit_order(self, items, address, total):
        if any(row["price_cents"] != row["quoted_price_cents"] for row in items):
            prompt = f"菜品价格已更新。确认以 {money(total)} 提交订单？"
            if not messagebox.askyesno("确认新价格", prompt, parent=self):
                return
        prices = {row["dish_id"]: row["price_cents"] for row in items}
        try:
            self.orders.create_order(
                self.actor_id,
                items[0]["store_id"],
                address["id"],
                uuid4().hex,
                expected_prices=prices,
            )
        except BusinessError as error:
            self._show_error(error)
            self.show("cart", preserve_scroll=True)
            return
        self.order_group = "all"
        self.order_filters = {}
        self.show("orders")

    def _render_orders(self):
        self._heading("我的订单", trailing=("筛选", self._filter_orders))
        tabs = tk.Frame(self.body, background=BACKGROUND)
        tabs.pack(fill="x", pady=(0, 12))
        for group, title in self.ORDER_GROUPS:
            style = "selected" if group == self.order_group else "plain"
            control = button(tabs, title, lambda key=group: self._select_order_group(key), style=style)
            control.pack(side="left", fill="x", expand=True, padx=2)
        if self.order_filters:
            filters = tk.Frame(self.body, background=BACKGROUND)
            filters.pack(fill="x", pady=(0, 8))
            label(filters, "已应用筛选", color=MUTED).pack(side="left")
            button(filters, "清除筛选", self._reset_order_filters).pack(side="right")
        orders = self.queries.list_orders(self.actor_id, group=self.order_group, **self.order_filters)
        if not orders:
            self._empty(self.body, "暂无符合条件的订单。")
        for order in orders:
            self._order_card(order)

    def _select_order_group(self, group):
        self.order_group = group
        self.show("orders")

    def _reset_order_filters(self):
        self.order_filters = {}
        self.show("orders")

    def _filter_orders(self):
        try:
            orders = self.queries.list_orders(self.actor_id)
        except BusinessError as error:
            self._show_error(error)
            return
        window = self._dialog("筛选订单")
        order_filters = self.order_filters
        status_codes = ["", *ORDER_STATUS]
        statuses = ["全部状态", *ORDER_STATUS.values()]
        label(window, "订单状态").pack(fill="x", pady=(4, 2))
        status = ttk.Combobox(window, values=statuses, state="readonly", width=25)
        status.current(status_codes.index(order_filters.get("status", "")))
        status.pack(fill="x", ipady=3)
        stores = {None: "全部店铺"}
        stores.update((row["store_id"], row["store_name"]) for row in orders)
        store_ids = list(stores)
        label(window, "店铺").pack(fill="x", pady=(8, 2))
        store = ttk.Combobox(window, values=list(stores.values()), state="readonly", width=25)
        selected_store = order_filters.get("store_id")
        store.current(store_ids.index(selected_store) if selected_store in stores else 0)
        store.pack(fill="x", ipady=3)
        fields = {}
        for key, title in (
            ("order_id", "订单号"),
            ("start", "起始日期（YYYY-MM-DD）"),
            ("end", "结束日期（YYYY-MM-DD）"),
        ):
            label(window, title).pack(fill="x", pady=(8, 2))
            field = ttk.Entry(window, width=25)
            field.insert(0, order_filters.get(key, ""))
            field.pack(fill="x", ipady=3)
            fields[key] = field

        def apply():
            filters = {key: field.get().strip() for key, field in fields.items()}
            filters["status"] = status_codes[status.current()]
            filters["store_id"] = store_ids[store.current()]
            filters = {key: value for key, value in filters.items() if value}
            try:
                self.queries.list_orders(self.actor_id, group=self.order_group, **filters)
            except BusinessError as error:
                messagebox.showwarning("筛选订单", str(error), parent=window)
                return
            self.order_filters = filters
            window.destroy()
            self.show("orders")

        button(window, "应用筛选", apply, style="primary").pack(side="right", pady=(12, 0))

    def _order_card(self, order):
        panel = card(self.body)
        status = order["status"]
        order_id = order["id"]
        header = tk.Frame(panel, background=PAPER)
        header.pack(fill="x")
        label(header, ORDER_STATUS[status], color=GREEN if status == "delivering" else ACCENT, bold=True).pack(
            side="right"
        )
        label(header, order["store_name"], size=13, bold=True, wraplength=165).pack(
            side="left", fill="x", expand=True
        )
        separator(panel)
        summary = order["item_summary"]
        delivery_status = order["delivery_status"]
        if status == "preparing" and not order["ready_at"]:
            summary = "商家正在制作"
        elif status in {"preparing", "delivering", "delivered"}:
            summary = (
                "等待配送分配"
                if delivery_status in {None, "closed"}
                else DELIVERY_STATUS[delivery_status]
            )
        label(panel, summary, color=MUTED, wraplength=270).pack(fill="x", pady=(0, 7))
        if order["cancel_requested"]:
            label(panel, "取消申请待处理", color=ACCENT).pack(fill="x")
        if order["issue_pending"]:
            label(panel, "配送问题待处理", color=ACCENT).pack(fill="x")
        summary_row = tk.Frame(panel, background=PAPER)
        summary_row.pack(fill="x", pady=(0, 7))
        label(summary_row, f"共 {order['item_count']} 件", color=MUTED).pack(side="left")
        label(summary_row, money(order["total_cents"]), size=13, bold=True).pack(side="right")
        actions = tk.Frame(panel, background=PAPER)
        actions.pack(fill="x")
        button(actions, "详情", lambda: self._order_detail(order_id)).pack(side="left")
        self._order_actions(actions, order)

    def _order_actions(self, parent, order):
        status = order["status"]
        order_id = order["id"]
        if status == "pending_payment":
            button(parent, "去支付", lambda: self._pay_dialog(order), style="primary").pack(side="right")
            button(parent, "取消订单", lambda: self._cancel_order(order)).pack(side="right")
        elif status == "pending_accept":
            button(parent, "取消并退款", lambda: self._cancel_order(order)).pack(side="right")
        elif status == "preparing":
            button(
                parent,
                "申请取消",
                lambda: self._cancel_order(order),
                enabled=not order["cancel_requested"],
            ).pack(side="right")
        elif status == "delivering":
            button(parent, "上报问题", lambda: self._report_issue(order_id)).pack(side="right")
        elif status == "delivered":
            button(
                parent,
                "确认收货",
                lambda: self._confirm_receipt(order_id),
                style="primary",
            ).pack(side="right")
            button(parent, "上报问题", lambda: self._report_issue(order_id)).pack(side="right")

    def _order_detail(self, order_id):
        try:
            order = self.queries.get_order(self.actor_id, order_id)
        except BusinessError as error:
            self._show_error(error)
            return
        window = self._dialog(f"订单 {order_id}")
        window.geometry("410x570")
        scroller = ScrollArea(window)
        scroller.pack(fill="both", expand=True)
        panel = card(scroller.content)
        label(panel, order["store_name"], size=14, bold=True).pack(fill="x")
        label(panel, ORDER_STATUS[order["status"]], color=ACCENT).pack(fill="x", pady=(3, 0))
        self._detail_line(panel, "订单号", order["id"])
        self._detail_line(panel, "下单时间", order["created_at"])
        self._detail_line(panel, "收货地址", order["address_name"])
        self._detail_line(panel, "收件人", f"{order['recipient']}  {order['phone'] or '—'}")
        separator(panel)
        for item in order["items"]:
            amount = f"{money(item['unit_price_cents'])} × {item['quantity']}"
            self._detail_line(panel, item["name_snapshot"], amount)
        self._detail_line(panel, "打包费", money(order["packing_cents"]))
        self._detail_line(panel, "配送费", money(order["delivery_cents"]))
        self._detail_line(panel, "订单金额", money(order["total_cents"]))
        self._detail_line(panel, "实付金额", money(order["paid_cents"]))
        if order["delivery"]:
            self._delivery_detail(panel, order["delivery"])
        if order["refund"]:
            separator(panel)
            self._detail_line(panel, "退款金额", money(order["refund"]["amount_cents"]))
            self._detail_line(panel, "退款原因", order["refund"]["reason"])
            self._detail_line(panel, "退款时间", order["refund"]["created_at"])
        if order["cancel_reason"]:
            self._detail_line(panel, "取消原因", order["cancel_reason"])
        if order["issue_reason"]:
            self._detail_line(panel, "问题原因", order["issue_reason"])
        scroller.enable_wheel(scroller.content)
        button(window, "关闭", window.destroy).pack(side="bottom", anchor="e", pady=(8, 0))

    @staticmethod
    def _detail_line(parent, title, value):
        row = tk.Frame(parent, background=PAPER)
        row.pack(fill="x", pady=3)
        label(row, title, color=MUTED, wraplength=120).pack(side="left", padx=(0, 8))
        detail = label(row, str(value), wraplength=185)
        detail.configure(anchor="e", justify="right")
        detail.pack(side="right", fill="x", expand=True)

    def _delivery_detail(self, parent, delivery):
        separator(parent)
        self._detail_line(parent, "配送进度", DELIVERY_STATUS[delivery["status"]])
        for key, title in (
            ("assigned_at", "派单时间"),
            ("accepted_at", "接任务时间"),
            ("picked_up_at", "取餐时间"),
            ("delivered_at", "送达时间"),
            ("note", "送达说明"),
        ):
            if delivery[key]:
                self._detail_line(parent, title, delivery[key])

    def _pay_dialog(self, order):
        window = self._dialog("模拟支付")
        label(window, f"应付 {money(order['total_cents'])}", size=15, bold=True).pack(fill="x", pady=(0, 10))
        actions = tk.Frame(window, background=PAPER)
        actions.pack(fill="x")

        def pay(success):
            try:
                paid = self.orders.pay(self.actor_id, order["id"], success)
            except BusinessError as error:
                messagebox.showwarning("模拟支付", str(error), parent=window)
                return
            window.destroy()
            self.show("orders", preserve_scroll=True)
            if not paid:
                messagebox.showinfo("模拟支付", "付款失败。订单仍待支付，可以重试。", parent=self)

        button(actions, "模拟失败", lambda: pay(False)).pack(side="left")
        button(actions, "模拟成功", lambda: pay(True), style="primary").pack(side="right")

    def _cancel_order(self, order):
        reason = ""
        if order["status"] == "preparing":
            reason = simpledialog.askstring("申请取消", "请输入取消原因", parent=self)
            if reason is None:
                return
        else:
            prompt = "确认取消订单？"
            if order["status"] == "pending_accept":
                prompt = f"确认取消并全额退回 {money(order['paid_cents'])}？"
            if not messagebox.askyesno("取消订单", prompt, parent=self):
                return
        self._run(lambda: self.orders.cancel(self.actor_id, order["id"], reason.strip()))

    def _report_issue(self, order_id):
        reason = simpledialog.askstring("上报配送问题", "请输入问题原因", parent=self)
        if reason is not None:
            self._run(lambda: self.orders.report_issue(self.actor_id, order_id, reason.strip()))

    def _confirm_receipt(self, order_id):
        if messagebox.askyesno("确认收货", "确认已收到订单中的餐品？", parent=self):
            self._run(lambda: self.orders.complete(self.actor_id, order_id))

    def _render_account(self):
        self._heading("我的")
        account = self.catalog.get_account(self.actor_id)
        profile = card(self.body)
        tile(profile, account["name"][:1]).pack(side="left", padx=(0, 12))
        identity = tk.Frame(profile, background=PAPER)
        identity.pack(side="left", fill="both", expand=True)
        label(identity, account["name"], size=17, bold=True, wraplength=230).pack(fill="x")
        label(identity, account["phone"] or "—", color=MUTED).pack(fill="x")
        label(self.body, "收货地址", size=13, bold=True).pack(fill="x", pady=(12, 9))
        self._address_card(self._address(account), detailed=True)
        actions = card(self.body, pad=5)
        button(actions, "切换账号 ›", self.switch_account).pack(fill="x")
