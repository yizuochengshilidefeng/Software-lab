"""SQLite connections, data initialization and shared persistence rules."""

from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
import re
import sqlite3


class BusinessError(ValueError):
    """A validation or permission error that can be shown to the operator."""


MAX_SQL_INTEGER = (1 << 63) - 1
PHONE_PATTERN = re.compile(r"1[0-9]{10}|0[0-9]{2,3}[- ]?[0-9]{7,8}")
EMBEDDED_PHONE_PATTERN = re.compile(
    rf"(?<![0-9])(?:{PHONE_PATTERN.pattern})(?![0-9])"
)


def now_text():
    """Return a local timestamp ordered chronologically by SQLite TEXT comparison."""
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def mask_phone(phone):
    if not phone:
        return ""
    return f"{phone[:3]}****{phone[-4:]}" if len(phone) >= 8 else "****"


def mask_contacts(text):
    return EMBEDDED_PHONE_PATTERN.sub(lambda match: mask_phone(match[0]), text)


def address_problem(address):
    if address is None:
        return "请选择有效的收货地址。"
    if not address["enabled"]:
        return "该收货地址已停用。"
    if address["distance_m"] > 3000:
        return "该地址超出 3 公里配送范围。"
    if not PHONE_PATTERN.fullmatch(address["phone"]):
        return "该地址的联系电话无效。"
    return ""


def require_actor(conn, actor_id, *roles):
    actor = conn.execute("SELECT * FROM users WHERE id = ?", (actor_id,)).fetchone()
    if actor is None:
        raise BusinessError("演示账号不存在。")
    if not actor["enabled"]:
        raise BusinessError("该账号已停用，请切换账号。")
    if roles and actor["role"] not in roles:
        raise BusinessError("当前角色无权执行此操作。")
    return actor


def write_audit(
    conn,
    actor,
    action,
    target,
    *,
    store_id=None,
    order_id=None,
    before_state="",
    after_state="",
    result="成功",
):
    conn.execute(
        """
        INSERT INTO audit_logs (
            actor_id, role, store_id, order_id, action, target,
            before_state, after_state, result, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            actor["id"],
            actor["role"],
            store_id,
            order_id,
            mask_contacts(str(action)),
            mask_contacts(str(target)),
            mask_contacts(str(before_state)),
            mask_contacts(str(after_state)),
            mask_contacts(str(result)),
            now_text(),
        ),
    )


class Database:
    def __init__(self, path):
        self.path = Path(path)

    def _connect(self):
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def read(self):
        with closing(self._connect()) as conn, conn:
            conn.execute("PRAGMA query_only = ON")
            conn.execute("BEGIN")
            yield conn

    @contextmanager
    def transaction(self):
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            yield conn

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        sql = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        with closing(self._connect()) as conn, conn:
            conn.executescript("BEGIN IMMEDIATE;\n" + sql)
            if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None:
                _seed_demo(conn)


def _seed_demo(conn):
    conn.executemany(
        """
        INSERT INTO addresses (id, name, recipient, phone, distance_m, enabled)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (1, "仙二宿舍楼", "林同学", "13800006001", 1200, 1),
            (2, "校图书馆北门", "周同学", "13800006002", 2800, 1),
            (3, "北区维修通道", "林同学", "13800006001", 950, 0),
            (4, "校外实践基地", "周同学", "13800006002", 3300, 1),
            (5, "实验中心东门", "林同学", "未登记", 2000, 1),
        ],
    )
    conn.executemany(
        """
        INSERT INTO users (id, name, role, phone, address_id)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (1, "林同学", "customer", "13800006001", 1),
            (2, "周同学", "customer", "13800006002", 2),
            (3, "禾香店长", "merchant", "13800006003", None),
            (4, "甜品店长", "merchant", "13800006004", None),
            (5, "许配送员", "courier", "13800006005", None),
            (6, "陈配送员", "courier", "13800006006", None),
            (7, "平台管理员", "admin", "13800006007", None),
        ],
    )
    conn.executemany(
        """
        INSERT INTO stores (
            id, merchant_id, name, address, phone, opens_at, closes_at,
            packing_cents, delivery_cents
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (1, 3, "禾香小馆", "校内食堂一层", "025-80006003", "10:00", "21:00", 100, 200),
            (2, 4, "小满甜品", "校内商业街", "025-80006004", "10:30", "22:00", 100, 200),
        ],
    )
    conn.executemany(
        """
        INSERT INTO dishes (id, store_id, name, category, price_cents, stock)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (1, 1, "照烧鸡腿饭", "主食", 1800, 30),
            (2, 1, "番茄鸡蛋面", "主食", 1400, 25),
            (3, 1, "冰柠檬茶", "饮品", 600, 32),
            (4, 2, "芒果布丁", "甜点", 1200, 20),
            (5, 2, "桂花酒酿", "甜点", 1500, 20),
            (6, 2, "茉莉奶茶", "饮品", 1100, 30),
        ],
    )
