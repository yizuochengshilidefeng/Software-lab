"""四种角色共用的状态和金额格式。"""

from decimal import Decimal, InvalidOperation

from .db import BusinessError

ROLE_NAMES = {
    "customer": "顾客",
    "merchant": "商家",
    "courier": "配送员",
    "admin": "管理员",
}

ORDER_STATUS = {
    "pending_payment": "待支付",
    "pending_accept": "待接单",
    "preparing": "制作中",
    "delivering": "配送中",
    "delivered": "已送达",
    "completed": "已完成",
    "cancelled": "已取消",
    "refunding": "退款中",
    "refunded": "已退款",
}

DELIVERY_STATUS = {
    "assigned": "待接受",
    "accepted": "已接受",
    "picked_up": "已取餐",
    "delivered": "已送达",
    "closed": "已关闭",
}

STORE_STATUS = {"open": "营业中", "resting": "休息中", "closed": "强制停业"}


def money(cents):
    """从整数分生成显示金额。"""
    yuan, fraction = divmod(abs(cents), 100)
    sign = "-" if cents < 0 else ""
    return f"{sign}¥{yuan}.{fraction:02d}"


def cents_from_text(value):
    """将输入的元金额转换为 SQLite 可保存的整数分。"""
    try:
        amount = Decimal(value)
        if amount.is_finite() and 0 <= amount <= Decimal("92233720368547758.07"):
            cents = amount * 100
            if cents == cents.to_integral_value():
                return int(cents)
    except InvalidOperation:
        pass
    raise BusinessError("请输入有效金额，最多保留两位小数。")


def store_status(store):
    return STORE_STATUS["closed" if store["forced_closed"] else store["status"]]
