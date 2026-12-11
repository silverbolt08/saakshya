"""A tiny, safe expression language for metrics: Decimal arithmetic over typed references.

Grammar (recursive descent; no eval, no ast):

    expr   := term (('+' | '-') term)*
    term   := unary (('*' | '/') unary)*
    unary  := '-' unary | atom
    atom   := NUMBER | REF | 'avg' '(' expr ',' expr ')' | '(' expr ')'
    REF    := kind ':' id ['@' period]        kind in field, metric, cme, proposal, threshold

A period is an explicit one (FY2026, Q1FY2027), `prev` (the next older period) or `latest_fy`.
Anything else is a ValueError at parse time. Evaluation refuses (raises `Refusal`) instead of
returning a number that would mislead: division by zero, a negative denominator, adding
different units, mixing consolidated and standalone figures.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal

from saakshya.domain import Unit

RefKind = Literal["field", "metric", "cme", "proposal", "threshold"]
KINDS = ("field", "metric", "cme", "proposal", "threshold")
_PERIOD_RE = re.compile(r"^(prev|latest_fy|(Q[1-4])?FY\d{4})$")
PRECISION = 34

# Longest-first alternatives; a ref id may contain "/" only for thresholds (policy rule ids).
_TOKEN_RE = re.compile(
    r"""\s*(?:
      (?P<num>\d+(?:\.\d+)?)
    | (?P<ref>(?P<kind>field|metric|cme|proposal):(?P<id>[A-Za-z_][A-Za-z0-9_.]*)(?:@(?P<per>[A-Za-z0-9_]+))?)
    | (?P<tref>threshold:(?P<tid>[A-Za-z0-9_./]*[A-Za-z0-9_])(?:@(?P<tper>[A-Za-z0-9_]+))?)
    | (?P<avg>avg(?=\s*\())
    | (?P<op>[-+*/(),])
    )""",
    re.VERBOSE,
)


class Refusal(Exception):
    """A metric that must not be shown as a number. `code` is one of the four refusal codes."""

    def __init__(self, code: str, reason: str):
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason


@dataclass(frozen=True)
class Ref:
    kind: RefKind
    id: str
    period: str | None = None

    def __str__(self) -> str:
        return f"{self.kind}:{self.id}" + (f"@{self.period}" if self.period else "")


@dataclass(frozen=True)
class Num:
    value: Decimal


@dataclass(frozen=True)
class RefNode:
    ref: Ref


@dataclass(frozen=True)
class Neg:
    operand: Node


@dataclass(frozen=True)
class Bin:
    op: str
    left: Node
    right: Node


@dataclass(frozen=True)
class Avg:
    a: Node
    b: Node


Node = Num | RefNode | Neg | Bin | Avg


@dataclass(frozen=True)
class Operand:
    """A resolved reference. `needs_basis` marks period-bound figures (statements), whose
    consolidated/standalone basis matters; `basis` None with `needs_basis` means unknown."""

    value: Decimal
    unit: Unit | None = None
    basis: str | None = None
    needs_basis: bool = False


@dataclass(frozen=True)
class Evaluation:
    value: Decimal
    unit: Unit | None
    basis: str | None
    unknown_basis: tuple[str, ...]  # refs whose basis is unknown while a known one is present

    @property
    def review_reasons(self) -> tuple[str, ...]:
        if self.basis is None:
            return ()
        return tuple(f"basis unknown for {r}" for r in self.unknown_basis)


# --- parsing ---------------------------------------------------------------------------------


def _tokens(expr: str) -> list[tuple[str, object]]:
    out: list[tuple[str, object]] = []
    pos = 0
    text = expr.rstrip()
    while pos < len(text):
        m = _TOKEN_RE.match(text, pos)
        if m is None or m.end() == pos:
            raise ValueError(f"unexpected input at {pos} in {expr!r}: {text[pos:pos + 12]!r}")
        pos = m.end()
        if m.group("num") is not None:
            out.append(("num", Decimal(m.group("num"))))
        elif m.group("ref") is not None:
            out.append(("ref", _make_ref(m.group("kind"), m.group("id"), m.group("per"))))
        elif m.group("tref") is not None:
            out.append(("ref", _make_ref("threshold", m.group("tid"), m.group("tper"))))
        elif m.group("avg") is not None:
            out.append(("avg", "avg"))
        else:
            out.append(("op", m.group("op")))
    return out


def _make_ref(kind: str, rid: str, period: str | None) -> Ref:
    if period is not None and not _PERIOD_RE.match(period):
        raise ValueError(f"bad period {period!r} in ref {kind}:{rid}")
    return Ref(kind, rid, period)  # type: ignore[arg-type]


class _Parser:
    def __init__(self, tokens: list[tuple[str, object]], expr: str):
        self.t = tokens
        self.i = 0
        self.expr = expr

    def _peek(self) -> tuple[str, object] | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def _take_op(self, *ops: str) -> str | None:
        tok = self._peek()
        if tok and tok[0] == "op" and tok[1] in ops:
            self.i += 1
            return str(tok[1])
        return None

    def _expect(self, op: str) -> None:
        if self._take_op(op) is None:
            raise ValueError(f"expected {op!r} in {self.expr!r}")

    def parse(self) -> Node:
        node = self._expr()
        if self._peek() is not None:
            raise ValueError(f"unexpected token {self._peek()[1]!r} in {self.expr!r}")  # type: ignore[index]
        return node

    def _expr(self) -> Node:
        node = self._term()
        while (op := self._take_op("+", "-")) is not None:
            node = Bin(op, node, self._term())
        return node

    def _term(self) -> Node:
        node = self._unary()
        while (op := self._take_op("*", "/")) is not None:
            node = Bin(op, node, self._unary())
        return node

    def _unary(self) -> Node:
        if self._take_op("-") is not None:
            return Neg(self._unary())
        return self._atom()

    def _atom(self) -> Node:
        tok = self._peek()
        if tok is None:
            raise ValueError(f"unexpected end of {self.expr!r}")
        kind, val = tok
        if kind == "num":
            self.i += 1
            return Num(val)  # type: ignore[arg-type]
        if kind == "ref":
            self.i += 1
            return RefNode(val)  # type: ignore[arg-type]
        if kind == "avg":
            self.i += 1
            self._expect("(")
            a = self._expr()
            self._expect(",")
            b = self._expr()
            self._expect(")")
            return Avg(a, b)
        if self._take_op("(") is not None:
            node = self._expr()
            self._expect(")")
            return node
        raise ValueError(f"unexpected token {val!r} in {self.expr!r}")


def parse(expr: str) -> Node:
    if not isinstance(expr, str) or not expr.strip():
        raise ValueError("empty expression")
    return _Parser(_tokens(expr), expr).parse()


def refs(node: Node) -> list[Ref]:
    """Every reference in the expression, in source order (duplicates kept)."""
    if isinstance(node, RefNode):
        return [node.ref]
    if isinstance(node, Neg):
        return refs(node.operand)
    if isinstance(node, Bin):
        return refs(node.left) + refs(node.right)
    if isinstance(node, Avg):
        return refs(node.a) + refs(node.b)
    return []


# --- evaluation ------------------------------------------------------------------------------


@dataclass
class _V:
    value: Decimal
    unit: Unit | None = None
    basis: str | None = None
    unknown: tuple[str, ...] = field(default_factory=tuple)


def _merge_basis(a: _V, b: _V) -> tuple[str | None, tuple[str, ...]]:
    if a.basis and b.basis and a.basis != b.basis:
        raise Refusal("NON_COMPARABLE_PERIOD", f"basis differs: {a.basis} vs {b.basis}")
    return a.basis or b.basis, tuple(dict.fromkeys(a.unknown + b.unknown))


def _combine(op: str, a: _V, b: _V) -> _V:
    basis, unknown = _merge_basis(a, b)
    if op in "+-":
        if a.unit is not None and b.unit is not None and a.unit != b.unit:
            raise Refusal("UNIT_MISMATCH", f"cannot {'add' if op == '+' else 'subtract'} "
                          f"{a.unit.value} and {b.unit.value}")  # fmt: skip
        unit = a.unit or b.unit
        value = a.value + b.value if op == "+" else a.value - b.value
    else:
        unit = None
        if op == "*":
            value = a.value * b.value
        else:
            if b.value == 0:
                raise Refusal("DIV_BY_ZERO", "denominator is zero")
            if b.value < 0:
                raise Refusal("NEGATIVE_DENOMINATOR", "denominator is negative")
            value = a.value / b.value
    return _V(value, unit, basis, unknown)


def _eval(node: Node, resolve: Callable[[Ref], Operand]) -> _V:
    if isinstance(node, Num):
        return _V(node.value)
    if isinstance(node, RefNode):
        op = resolve(node.ref)
        unknown = (str(node.ref),) if op.needs_basis and op.basis is None else ()
        return _V(op.value, op.unit, op.basis, unknown)
    if isinstance(node, Neg):
        v = _eval(node.operand, resolve)
        return _V(-v.value, v.unit, v.basis, v.unknown)
    if isinstance(node, Avg):
        a, b = _eval(node.a, resolve), _eval(node.b, resolve)
        basis, unknown = _merge_basis(a, b)
        if a.unit is not None and b.unit is not None and a.unit != b.unit:
            raise Refusal("UNIT_MISMATCH", f"cannot average {a.unit.value} and {b.unit.value}")
        return _V((a.value + b.value) / 2, a.unit or b.unit, basis, unknown)
    return _combine(node.op, _eval(node.left, resolve), _eval(node.right, resolve))


def evaluate_detailed(node: Node, resolve: Callable[[Ref], Operand]) -> Evaluation:
    """Evaluate at precision 34. Raises `Refusal`; also reports the result's basis and the
    refs whose basis was unknown beside a known one (the caller marks the metric REVIEW)."""
    with localcontext() as ctx:
        ctx.prec = PRECISION
        try:
            v = _eval(node, resolve)
        except InvalidOperation as exc:  # pragma: no cover - guarded above
            raise Refusal("DIV_BY_ZERO", "undefined result") from exc
    return Evaluation(v.value, v.unit, v.basis, v.unknown)


def evaluate(node: Node, resolve: Callable[[Ref], Operand]) -> Decimal:
    return evaluate_detailed(node, resolve).value


# --- rendering -------------------------------------------------------------------------------

_PREC = {"+": 1, "-": 1, "*": 2, "/": 2}


def _num_text(d: Decimal) -> str:
    return format(d.normalize(), "f") if d != d.to_integral() else str(int(d))


def _render(node: Node, name: Callable[[Ref], str], sp: str, avg_fn: str) -> tuple[str, int]:
    """Return (text, precedence); atoms have precedence 9."""
    if isinstance(node, Num):
        return _num_text(node.value), 9
    if isinstance(node, RefNode):
        return name(node.ref), 9
    if isinstance(node, Neg):
        text, p = _render(node.operand, name, sp, avg_fn)
        return ("-" + (f"({text})" if p < 9 else text)), 3
    if isinstance(node, Avg):
        a, _ = _render(node.a, name, sp, avg_fn)
        b, _ = _render(node.b, name, sp, avg_fn)
        return f"{avg_fn}({a},{sp}{b})", 9
    lt, lp = _render(node.left, name, sp, avg_fn)
    rt, rp = _render(node.right, name, sp, avg_fn)
    p = _PREC[node.op]
    if lp < p:
        lt = f"({lt})"
    if rp < p or (rp == p and node.op in "-/"):
        rt = f"({rt})"
    return f"{lt}{sp}{node.op}{sp}{rt}", p


def to_text(node: Node, name: Callable[[Ref], str]) -> str:
    """Human-readable infix form with refs written by `name` (used for the Excel hint)."""
    return _render(node, name, " ", "avg")[0]


def to_excel(node: Node, cell_of: Callable[[Ref], str]) -> str:
    """An Excel formula string starting with '='; avg(a, b) becomes AVERAGE(a,b)."""
    return "=" + _render(node, cell_of, "", "AVERAGE")[0]
