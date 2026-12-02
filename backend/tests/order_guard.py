"""AST checks that keep order code inside trading_hub/staging/ (docs/PROPOSALS.md, Order staging).

Used by test_no_order_code.py and test_staging_rules.py. Works on the syntax tree, so
comments and docstrings don't count, and import aliases are resolved.
"""
from __future__ import annotations

import ast
import re

IB_MODULES = ("ib_async", "ib_insync")
ORDER_CLASSES = {
    "Order", "LimitOrder", "MarketOrder", "StopOrder", "StopLimitOrder", "ComboLeg",
    "BracketOrder", "OrderCondition", "PriceCondition", "TimeCondition",
}
ORDER_METHODS = {
    "placeOrder", "cancelOrder", "modifyOrder", "reqGlobalCancel", "whatIfOrder",
    "whatIfOrderAsync", "bracketOrder", "oneCancelAll",
}
ORDER_STRING = re.compile(r"(place|cancel|modify|whatif)_?order|globalcancel|bracketorder", re.I)
# .connect() receivers that are not TWS (sqlite3.connect etc.)
NON_IB_CONNECT = {"sqlite3", "socket", "duckdb", "aiosqlite"}


def _is_ib_module(name: str | None) -> bool:
    return bool(name) and name.split(".")[0] in IB_MODULES


def _is_staging_module(name: str | None, level: int) -> bool:
    if not name:
        return False
    if level:  # relative import: `from ..staging import x` or `from .staging import x`
        return name.split(".")[0] == "staging"
    return name == "trading_hub.staging" or name.startswith("trading_hub.staging.")


ORDER_CTORS = {"Order", "LimitOrder", "MarketOrder", "StopOrder", "StopLimitOrder"}


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                ids.add(id(body[0].value))
    return ids


def outside_staging_problems(src: str, path: str = "<src>") -> list[str]:
    """Problems for a file that is NOT in staging/."""
    tree = ast.parse(src, filename=path)
    out: list[str] = []
    docstrings = _docstring_ids(tree)

    def bad(node: ast.AST, why: str) -> None:
        out.append(f"{path}:{getattr(node, 'lineno', '?')}: {why}")

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if _is_staging_module(node.module, node.level):
                bad(node, f"imports staging ({node.module})")
            if node.module in (None, "trading_hub") and any(a.name == "staging" for a in node.names):
                bad(node, "imports trading_hub.staging")
            if _is_ib_module(node.module):
                for a in node.names:
                    if a.name in ORDER_CLASSES or a.name in ORDER_METHODS or a.name == "*":
                        bad(node, f"imports order API {a.name} from {node.module}")
        elif isinstance(node, ast.Import):
            for a in node.names:
                if _is_staging_module(a.name, 0):
                    bad(node, f"imports staging ({a.name})")
        elif isinstance(node, ast.Attribute):
            if node.attr in ORDER_METHODS:
                bad(node, f"uses order method .{node.attr}")
            elif node.attr in ORDER_CLASSES and isinstance(node.value, ast.Name):
                bad(node, f"uses order class .{node.attr}")
            elif node.attr == "transmit":
                bad(node, "touches .transmit")
        elif isinstance(node, ast.Name) and node.id in ORDER_METHODS:
            bad(node, f"names order method {node.id}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            if ORDER_STRING.search(node.value):
                bad(node, f"order-method name in a string: {node.value!r}")
            if "trading_hub.staging" in node.value:
                bad(node, "names trading_hub.staging in a string (dynamic import)")
        elif isinstance(node, ast.keyword) and node.arg == "transmit":
            bad(node, "passes transmit=")
        elif isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name) and f.id in ("getattr", "setattr") and len(node.args) >= 2:
                if not isinstance(node.args[1], ast.Constant):
                    bad(node, f"dynamic {f.id}() name (can hide order calls)")
            if isinstance(f, ast.Attribute) and f.attr in ("connect", "connectAsync"):
                recv = f.value.id if isinstance(f.value, ast.Name) else None
                if recv in NON_IB_CONNECT:
                    continue
                if any(k.arg is None for k in node.keywords):
                    bad(node, "connect(**kwargs): readonly can't be checked")
                ro = [k for k in node.keywords if k.arg == "readonly"]
                if not ro or not (isinstance(ro[0].value, ast.Constant) and ro[0].value.value is True):
                    bad(node, "TWS connect without literal readonly=True")
    return out


def staging_problems(src: str, path: str = "<src>") -> list[str]:
    """Problems for a file inside staging/: transmit may only ever be the literal False."""
    tree = ast.parse(src, filename=path)
    out: list[str] = []

    def is_false(v: ast.AST) -> bool:
        return isinstance(v, ast.Constant) and v.value is False

    # Names bound to order constructors in this file (resolves `import ... as` aliases).
    ctor_names = set(ORDER_CTORS)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and _is_ib_module(node.module):
            for a in node.names:
                if a.name in ORDER_CTORS:
                    ctor_names.add(a.asname or a.name)

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
            if name == "bracketOrder":
                out.append(f"{path}:{node.lineno}: bracketOrder sets transmit=True on its last child; build orders explicitly")
            elif name in ctor_names:
                kws = {k.arg: k.value for k in node.keywords}
                if None in kws:
                    out.append(f"{path}:{node.lineno}: {name}(**kwargs): transmit can't be checked")
                elif "transmit" not in kws:
                    out.append(f"{path}:{node.lineno}: {name}() without transmit=False (IB defaults to True)")
        if isinstance(node, ast.keyword) and node.arg == "transmit" and not is_false(node.value):
            out.append(f"{path}:{node.value.lineno}: transmit= must be the literal False")
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Attribute) and t.attr == "transmit":
                    if isinstance(node, ast.AugAssign) or not is_false(node.value):
                        out.append(f"{path}:{node.lineno}: .transmit may only be set to False")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "setattr":
            if len(node.args) >= 2 and not (isinstance(node.args[1], ast.Constant) and node.args[1].value != "transmit"):
                if len(node.args) < 3 or not is_false(node.args[2]):
                    out.append(f"{path}:{node.lineno}: setattr() could set transmit")
    return out


def reads_transmit_setting(src: str, path: str = "<src>") -> list[str]:
    """Any 'transmit' string key anywhere (e.g. settings['transmit']) is forbidden."""
    tree = ast.parse(src, filename=path)
    return [
        f"{path}:{n.lineno}: 'transmit' used as a string key"
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.strip().lower() == "transmit"
    ]
