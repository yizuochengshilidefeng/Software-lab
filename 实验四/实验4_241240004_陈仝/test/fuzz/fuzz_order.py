"""Run with Atheris on Linux. Replay needs only the Python standard library."""
import sys
from pathlib import Path
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "project"))
mode = sys.argv.pop(1)
replay = sys.argv[1:2] == ["--replay"]
if not replay:
    import atheris
    with atheris.instrument_imports(include=["meal_app"]):
        import meal_app.catalog, meal_app.orders, meal_app.queries
from meal_app.catalog import CatalogService
from meal_app.db import BusinessError, Database
from meal_app.orders import OrderService
from meal_app.queries import QueryService


def exercise(data):
    if len(data) != 8:
        return
    price = int.from_bytes(data, 'little') & ((1 << 63) - 1)
    if mode == 'stats' and price > (1 << 63) - 301:
        return  # Only exercise statistics for orders that fit individually.
    with tempfile.TemporaryDirectory() as folder:
        db = Database(Path(folder) / 'meal.sqlite3')
        db.initialize()
        c, o = CatalogService(db), OrderService(db)
        c.save_dish(3, 1, dish_id=1, name='main', category='meal',
                    price_cents=price, stock=30, listed=True)
        for token in ('a', 'b'):
            c.set_cart_quantity(1, 1, 2 if mode == 'checkout' else 1)
            try:
                oid = o.create_order(1, 1, 1, token)['id']
            except BusinessError:
                return
            if mode == 'checkout':
                return
            o.pay(1, oid, True)
            o.accept_order(3, oid)
            o.mark_ready(3, oid)
            o.assign(3, oid, 5)
            o.accept_delivery(5, oid)
            o.pick_up(5, oid)
            o.deliver(5, oid, 'ok')
            o.complete(1, oid)
        QueryService(db).statistics(7)


if __name__ == '__main__':
    if mode not in ('checkout', 'stats'):
        raise SystemExit('choose checkout or stats')
    if replay:
        sample = Path(sys.argv[2]).read_bytes()
        print(mode, 'price_cents =', int.from_bytes(sample, 'little') & ((1 << 63)-1), flush=True)
        exercise(sample)
    else:
        atheris.Setup(sys.argv, atheris.instrument_func(exercise))
        atheris.Fuzz()
