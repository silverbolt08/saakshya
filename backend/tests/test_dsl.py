from decimal import Decimal

import pytest

from saakshya.analyse.dsl import (
    Operand,
    Ref,
    Refusal,
    evaluate,
    evaluate_detailed,
    parse,
    refs,
    to_excel,
    to_text,
)
from saakshya.domain import Unit


def _resolver(**vals):
    def resolve(ref: Ref) -> Operand:
        v = vals[ref.id if ref.period is None else f"{ref.id}@{ref.period}"]
        return v if isinstance(v, Operand) else Operand(Decimal(str(v)), Unit.percent)

    return resolve


def test_parse_and_evaluate():
    node = parse("field:a / field:b * 100")
    assert evaluate(node, _resolver(a=1, b=4)) == Decimal(25)
    assert refs(node) == [Ref("field", "a"), Ref("field", "b")]


def test_unit_mismatch_on_add():
    node = parse("field:a + field:b")
    res = _resolver(a=Operand(Decimal(1), Unit.percent), b=Operand(Decimal(1), Unit.ratio))
    with pytest.raises(Refusal) as e:
        evaluate(node, res)
    assert e.value.code == "UNIT_MISMATCH"


def test_plain_number_adds_to_unit_operand():
    assert evaluate(parse("100 - field:a"), _resolver(a=40)) == Decimal(60)


def test_div_by_zero():
    with pytest.raises(Refusal) as e:
        evaluate(parse("field:a / field:b"), _resolver(a=1, b=0))
    assert e.value.code == "DIV_BY_ZERO"


def test_negative_denominator():
    with pytest.raises(Refusal) as e:
        evaluate(parse("field:a / field:b"), _resolver(a=1, b=-2))
    assert e.value.code == "NEGATIVE_DENOMINATOR"


@pytest.mark.parametrize("bad", ["__import__('os')", "field:a ** 2", "foo(1)", "", "field:a +",
                                 "(field:a", "field:a@nextyear", "avg(field:a)", "1 2"])
def test_rejects_unknown_syntax(bad):
    with pytest.raises(ValueError):
        parse(bad)


def test_to_excel():
    cells = {"x": "D5", "x@prev": "C5", "n": "D7", "n@prev": "C7"}

    def cell_of(r: Ref) -> str:
        return cells[r.id + (f"@{r.period}" if r.period else "")]

    g = parse("(field:x - field:x@prev) / field:x@prev * 100")
    assert to_excel(g, cell_of) == "=(D5-C5)/C5*100"
    assert to_excel(parse("avg(field:n, field:n@prev)"), cell_of) == "=AVERAGE(D7,C7)"
    assert to_excel(parse("field:x - (field:x@prev - 1)"), cell_of) == "=D5-(C5-1)"
    assert to_text(parse("avg(field:n, field:n@prev) * 2"), str) == (
        "avg(field:n, field:n@prev) * 2"
    )


def test_threshold_ref_with_slashes():
    node = parse("field:p * (1 - threshold:IP/EQ/5.1.1 / 100)")
    assert Ref("threshold", "IP/EQ/5.1.1") in refs(node)
    res = _resolver(p=100, **{"IP/EQ/5.1.1": 10})
    assert evaluate(node, res) == Decimal(90)


def test_decimal_precision():
    v = evaluate(parse("1 / 3 * 3"), _resolver())
    assert v != 1  # not forced to a float-like 1.0 by accident: precision 34, not exact
    assert abs(v - 1) < Decimal("1e-30")
    assert f"{v.quantize(Decimal('0.01'))}" == "1.00"


def test_basis_rules():
    res = _resolver(
        a=Operand(Decimal(10), Unit.INR_crore, "standalone", True),
        b=Operand(Decimal(5), Unit.INR_crore, "consolidated", True),
        c=Operand(Decimal(5), Unit.INR_crore, None, True),
    )
    with pytest.raises(Refusal) as e:
        evaluate(parse("field:a - field:b"), res)
    assert e.value.code == "NON_COMPARABLE_PERIOD"
    ev = evaluate_detailed(parse("field:a - field:c"), res)
    assert ev.value == 5
    assert ev.review_reasons == ("basis unknown for field:c",)
    assert evaluate_detailed(parse("field:c - field:c"), res).review_reasons == ()


def test_negation_and_precedence():
    assert evaluate(parse("-field:a + 2 * 3"), _resolver(a=1)) == Decimal(5)
