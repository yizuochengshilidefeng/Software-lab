"""Translate the order module's five local contracts into counterexample queries.

Run in a project copy. Reads orders.py only, never the patch list or expected answers.
The model covers one customer, one item, valid address/price, no unrelated reservations.
"""
import ast
import json
from pathlib import Path

import z3 as z


tree = ast.parse(Path("meal_app/orders.py").read_text(encoding="utf-8"))
functions = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
results = {}


def one(nodes):
    result, = nodes
    return result


def call(function, callee):
    return one(n for n in ast.walk(functions[function])
               if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == callee)


def check(key, nodes, domain, violation, **values):
    solver = z.Solver()
    solver.add(domain, violation)
    answer = solver.check()
    if answer == z.unknown:
        raise RuntimeError(solver.reason_unknown())
    results[key] = {"lines": [node.lineno for node in nodes], "result": str(answer)}
    if answer == z.sat:
        model = solver.model()
        results[key]["example"] = {k: model.eval(v, model_completion=True).as_string()
                                   if z.is_string(v) else str(model.eval(v, model_completion=True))
                                   for k, v in values.items()}


# Missing lookup: follow the None branch up to the first customer_id access.
missing = z.Bool("order_is_none")
guard = one(n for n in functions["_get_order"].body if isinstance(n, ast.If)
            and ast.unparse(n.test) == "order is None")
action = one(guard.body)
if not isinstance(action, (ast.Expr, ast.Raise)):
    raise ValueError("Unsupported missing-order handling")
access = one(n for n in ast.walk(functions["_get_order"]) if isinstance(n, ast.Subscript)
             and ast.unparse(n) == "order['customer_id']")
assert guard.lineno < access.lineno
stops = z.And(missing, isinstance(action, ast.Raise))
check("D1", [action], missing, z.Not(stops), missing=missing, stopped=stops)


# Restricted AST translation, no execution of arbitrary Python expressions.
def expr(node, row):
    if isinstance(node, ast.Constant) and type(node.value) == int:
        return z.IntVal(node.value)
    if isinstance(node, ast.Subscript) and ast.unparse(node.value) == "item":
        return row[ast.literal_eval(node.slice)]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -expr(node.operand, row)
    if isinstance(node, ast.BinOp):
        a, b = expr(node.left, row), expr(node.right, row)
        if isinstance(node.op, ast.Sub):
            return a - b
        if isinstance(node.op, ast.Mult):
            return a * b
    if isinstance(node, ast.Compare):
        a, b = expr(node.left, row), expr(one(node.comparators), row)
        op = one(node.ops)
        if isinstance(op, ast.Lt):
            return a < b
        if isinstance(op, ast.LtE):
            return a <= b
    raise ValueError(ast.unparse(node))


s, q = z.Ints("initial_stock quantity")
zero = z.IntVal(0)
item = {"stock": s, "reserved": zero, "quantity": q}
domain = z.And(s >= 1, s <= 30, q >= 1, q <= s)
boundary = one(n.test for n in ast.walk(functions["_checkout_items"])
               if isinstance(n, ast.If) and "item['stock']" in ast.unparse(n.test))
blocked = expr(boundary, item)
check("D2", [boundary], domain, blocked, stock=s, quantity=q, rejected=blocked)


def update(function, before):
    target = call(function, "_adjust_stock")
    change = {arg.arg: expr(arg.value, item) for arg in target.keywords}
    stock, reserved = before
    return (stock + change.get("stock", zero), reserved + change.get("reserved", zero))


# The stock UPDATE must be able to commit. All values here are well below 2**63.
def valid(pair):
    stock, reserved = pair
    return z.And(stock >= reserved, reserved >= 0, stock <= 2**63 - 1)


held = update("create_order", (s, zero))
paid = update("pay", held)
placed = z.And(domain, z.Not(blocked), valid(held))
for key, function, pre, old in [
    ("D3", "_release_unpaid_order", placed, held),
    ("D4", "_refund", z.And(placed, valid(paid)), paid),
]:
    after = update(function, old)
    check(key, [call(function, "_adjust_stock")], z.And(pre, valid(after)),
          z.Or(after[0] != s, after[1] != zero), stock=s, quantity=q,
          stock_after=after[0], reserved_after=after[1])


# A completed order must follow delivery. Both guards must allow the same edge.
table = one(n.value for n in tree.body if isinstance(n, ast.Assign)
            and ast.unparse(n.targets[0]) == "ORDER_TRANSITIONS")
edges = ast.literal_eval(table)
entry = call("complete", "_check_status")
allowed = [ast.literal_eval(arg) for arg in entry.args[1:]]
goal = ast.literal_eval(call("complete", "_transition").args[3])
before = z.String("before")
by_entry = z.Or(*[before == name for name in allowed])
by_table = z.Or(*[before == name for name in edges if goal in edges[name]])
check("D5", [entry, table], z.And(by_entry, by_table), before != "delivered", before=before)
if "example" in results["D5"]:
    origin = results["D5"]["example"]["before"]
    results["D5"]["lines"][1] = one(k.lineno for k in table.keys if ast.literal_eval(k) == origin)
    results["D5"]["example"]["after"] = goal

print(json.dumps(results, ensure_ascii=False, indent=2))
