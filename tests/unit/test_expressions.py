import math

import numpy as np
import pytest
import sympy
from hypothesis import given
from hypothesis import strategies as st

from veriphys.contracts.expressions import (
    additive_terms,
    evaluate,
    join_terms,
    parse_expression,
    symbols,
    to_sympy,
    to_text,
)
from veriphys.errors import ExpressionError


@pytest.mark.parametrize(
    "text",
    [
        "__import__('os').system('echo unsafe')",
        "().__class__.__bases__",
        "x.real",
        "x[0]",
        "lambda: 1",
        "open('a')",
        "eval(x)",
        "x if x else 1",
        "x; y",
        "x = 1",
        "x ^ 2",
        "x // 2",
        "x % 2",
        "f'{x}'",
        "'text'",
        "x\ny",
        "1 +",
        "(x",
        "x)",
        "",
        "x x",
        "1e999",
        "nan",
        "inf",
        "ｘ",
        "x\u200b",
        "sin",
        "sin(x, x)",
        "(" * 200 + "x" + ")" * 200,
        "+".join(["x"] * 5000),
        "2**x**9**9**9",
        "x**y",
    ],
)
def test_text_outside_the_grammar_is_rejected(text):
    with pytest.raises(ExpressionError):
        parse_expression(text, {"x", "y"})


def test_unknown_symbols_are_rejected():
    with pytest.raises(ExpressionError, match="z"):
        parse_expression("x + z", {"x"})


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1 - 2 - 3", -4.0),
        ("12 / 2 / 3", 2.0),
        ("-x**2", -9.0),
        ("2*x**2", 18.0),
        ("(x + 1)*2", 8.0),
        ("exp(0) + cos(0) + sqrt(x + 1)", 4.0),
        ("pi", math.pi),
        (".5e1", 5.0),
    ],
)
def test_precedence_and_functions(text, value):
    assert evaluate(parse_expression(text), {"x": 3.0}) == pytest.approx(value, rel=1e-15)


EXPRESSIONS = st.recursive(
    st.sampled_from(["x", "y", "2", "0.5"]),
    lambda inner: (
        st.tuples(inner, st.sampled_from(["+", "-", "*"]), inner).map(
            lambda parts: f"({parts[0]} {parts[1]} {parts[2]})"
        )
        | inner.map(lambda text: f"-{text}")
        | inner.map(lambda text: f"sin({text})")
    ),
    max_leaves=10,
)


@given(EXPRESSIONS, st.floats(-2, 2), st.floats(-2, 2))
def test_evaluation_agrees_with_sympy(text, x, y):
    """SymPy is a separate implementation of the same arithmetic."""
    node = parse_expression(text, {"x", "y"})
    table = {name: sympy.Symbol(name) for name in ("x", "y")}
    expected = float(to_sympy(node, table).subs({table["x"]: x, table["y"]: y}))
    assert evaluate(node, {"x": x, "y": y}) == pytest.approx(expected, rel=1e-9, abs=1e-9)


@given(EXPRESSIONS)
def test_printing_and_parsing_round_trip(text):
    node = parse_expression(text)
    again = parse_expression(to_text(node))
    env = {"x": 0.3, "y": -1.7}
    assert evaluate(again, env) == pytest.approx(evaluate(node, env), rel=1e-12, abs=1e-12)
    assert symbols(again) == symbols(node)


def test_terms_split_and_join():
    node = parse_expression("a*x - (b*y - c) + 2")
    terms = additive_terms(node)
    assert len(terms) == 4
    env = {"a": 2.0, "x": 3.0, "b": 5.0, "y": 7.0, "c": 11.0}
    assert evaluate(join_terms(terms), env) == evaluate(node, env) == -16.0


def test_arrays_are_evaluated_elementwise():
    node = parse_expression("x*exp(-t)")
    t = np.linspace(0, 1, 5)
    np.testing.assert_allclose(evaluate(node, {"x": 2.0, "t": t}), 2 * np.exp(-t), rtol=1e-15)
