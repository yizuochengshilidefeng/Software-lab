"""Run the same externally observable scenarios against either project copy."""
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path.cwd()))
from meal_app.catalog import CatalogService
from meal_app.db import BusinessError, Database
from meal_app.orders import OrderService
from meal_app.queries import QueryService


def observe(key, initial, quantity):
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "orders.sqlite3")
        db.initialize()
        catalog, service = CatalogService(db), OrderService(db)
        if key == "D1":
            try:
                service.pay(1, "missing", True)
            except (BusinessError, TypeError) as exc:
                return {"exception": type(exc).__name__, "message": str(exc)}
            return {"exception": None}

        catalog.save_dish(3, 1, dish_id=1, name="照烧鸡腿饭", category="主食",
                          price_cents=1800, stock=initial, listed=True)
        catalog.set_cart_quantity(1, 1, quantity)
        try:
            oid = service.create_order(1, 1, 1, "checkout")["id"]
        except BusinessError as exc:
            if key != "D2":
                raise
            return {"status": "rejected", "message": str(exc)}
        if key == "D3":
            service.cancel(1, oid)
        if key in ("D4", "D5"):
            service.pay(1, oid, True)
        if key == "D4":
            service.reject_order(3, oid, "售罄")
        if key == "D5":
            service.accept_order(3, oid)
            service.mark_ready(3, oid)
            service.assign(3, oid, 5)
            service.accept_delivery(5, oid)
            try:
                service.complete(1, oid)
            except BusinessError:
                pass

        row = QueryService(db).get_order(1, oid)
        with db.read() as conn:
            stock, reserved = conn.execute("SELECT stock,reserved FROM dishes WHERE id=1").fetchone()
            refunds = conn.execute("SELECT count(*) FROM refunds").fetchone()[0]
        return {"status": row["status"], "stock": stock, "reserved": reserved,
                "refunds": refunds, "delivery": row["delivery_status"]}


def run(examples=None):
    results = {}
    for key in ("D1", "D2", "D3", "D4", "D5"):
        # Default cases use the demo stock. An alternate run can replay Z3 witnesses.
        inputs = (examples or {}).get(key, {}).get("example", {})
        stock = int(inputs.get("stock", 30))
        quantity = int(inputs.get("quantity", stock if key == "D2" else 1))
        expected = {
            "D1": {"exception": "BusinessError"},
            "D2": {"status": "pending_payment", "reserved": quantity},
            "D3": {"status": "cancelled", "stock": stock, "reserved": 0},
            "D4": {"status": "refunded", "stock": stock, "reserved": 0, "refunds": 1},
            "D5": {"status": "delivering", "delivery": "accepted"},
        }[key]
        actual = observe(key, stock, quantity)
        results[key] = {
            "input": {"order": "missing"} if key == "D1" else {"stock": stock, "quantity": quantity},
            "expected": expected, "actual": actual,
            "passed": all(actual.get(k) == v for k, v in expected.items()),
        }
    return results


if __name__ == "__main__":
    examples = json.loads(Path(sys.argv[1]).read_text("utf-8")) if len(sys.argv) > 1 else None
    print(json.dumps(run(examples), ensure_ascii=False, indent=2))
