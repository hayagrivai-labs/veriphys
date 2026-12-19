import math

import numpy as np
import pytest
import sympy
from hypothesis import given
from hypothesis import strategies as st
from sympy.parsing.sympy_parser import parse_expr, rationalize, standard_transformations

from veriphys.contracts.expressions import (
    additive_terms,
    evaluate,
    join_terms,
    parse_expression,
    symbols,
    to_text,
)
from veriphys.contracts.precise import constant, jet, number, variable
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


X, Y = sympy.symbols("x y", real=True)


def by_sympy(text, x, y, order=0):
    """SymPy is a separate implementation of the same arithmetic and of derivatives."""
    names = {"x": X, "y": Y, "abs": sympy.Abs}
    steps = (*standard_transformations, rationalize)
    expression = parse_expr(text, names, transformations=steps)
    for _ in range(order):
        expression = sympy.diff(expression, X)
    return float(expression.subs({X: sympy.Rational(x), Y: sympy.Rational(y)}).evalf(40))


@given(EXPRESSIONS, st.floats(-2, 2), st.floats(-2, 2))
def test_evaluation_agrees_with_sympy(text, x, y):
    expected = by_sympy(text, x, y)
    actual = evaluate(parse_expression(text, {"x", "y"}), {"x": x, "y": y})
    assert actual == pytest.approx(expected, rel=1e-9, abs=1e-9)


@pytest.mark.parametrize(
    "text",
    [
        "x**3 - 2*x*y + y**2", "y/(1 + x**2)", "exp(-x*y)*sin(3*x)", "log(x**2 + 1)", "sqrt(x + 3)",
        "(x + y)**-2", "(x + 3)**2.5", "tan(x/2)", "tanh(x*y)", "sinh(x) - cosh(y*x)", "abs(x)*x",
        "x**1", "x**0", "x/y/x", "cos(pi*x)",
    ],
)  # fmt: skip
@pytest.mark.parametrize(("x", "y"), [(0.375, 1.25), (-0.5, 0.75)])
def test_precise_derivatives_agree_with_sympy(text, x, y):
    env = {"x": variable(number(x)), "y": constant(number(y))}
    for order, value in enumerate(jet(parse_expression(text), env)):
        assert float(value) == pytest.approx(by_sympy(text, x, y, order), rel=1e-14, abs=1e-14)


@pytest.mark.parametrize(
    "text", ["1/x", "log(x)", "log(x - 1)", "sqrt(x - 1)", "exp(exp(exp(x + 9)))", "1e300*1e300*y"]
)
def test_precise_evaluation_refuses_undefined_and_huge_values(text):
    with pytest.raises(ExpressionError):
        jet(parse_expression(text), {"x": variable(number(0.0)), "y": constant(number(1.0))})


def test_precise_evaluation_at_the_ends_of_a_domain():
    zero = {"x": constant(number(0.0))}
    assert jet(parse_expression("sqrt(x) + x**2.5 + x**0 + x**1"), zero)[0] == 1
    assert jet(parse_expression("x**2"), {"x": variable(number(0.0))}) == (0, 0, 2)


@pytest.mark.parametrize("text", ["(((x**16)**16)**2)", "((x**9 + 1)**9)*y", "sin(x**16)**5"])
def test_nested_exponents_are_bounded(text):
    with pytest.raises(ExpressionError, match="nested exponents"):
        parse_expression(text)
    parse_expression("(x**16)**4 * y**16 * x**16")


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
