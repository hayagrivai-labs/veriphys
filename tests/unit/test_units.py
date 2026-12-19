import pytest

from veriphys.contracts.expressions import parse_expression
from veriphys.contracts.units import (
    conversion_factor,
    dimensions_of,
    infer_dimensions,
    parse_unit,
)
from veriphys.errors import UnitError, UnitScaleError

UNITS = {"m": "kg", "k": "N/m", "x": "m", "v": "m/s", "t": "s", "c": "kg/s"}


@pytest.mark.parametrize(
    "text", ["", "parsec_of_spam", "__import__('os')", "m; kg", "m**", "1/0", "m" * 400]
)
def test_bad_units_are_rejected(text):
    with pytest.raises(UnitError):
        parse_unit(text)


def test_conversion():
    assert conversion_factor("mm", "m") == pytest.approx(1e-3, rel=1e-15)
    assert conversion_factor("N/m", "kg/s**2") == pytest.approx(1.0, rel=1e-15)
    with pytest.raises(UnitError):
        conversion_factor("kg", "m")


def test_offset_units_cannot_be_used_as_a_factor():
    with pytest.raises(UnitError):
        conversion_factor("degC", "K")


@pytest.mark.parametrize(
    ("text", "unit"),
    [
        ("0.5*m*v**2 + 0.5*k*x**2", "J"),
        ("-(c*v + k*x)/m", "m/s**2"),
        ("sqrt(k/m)*t", "1"),
        ("x*cos(sqrt(k/m)*t)", "m"),
    ],
)
def test_dimensions_are_inferred(text, unit):
    actual = infer_dimensions(parse_expression(text), UNITS)
    expected = dimensions_of(unit)
    assert actual is not None and expected is not None
    assert actual.same_dimensions(expected) and actual.same_scale(expected)


@pytest.mark.parametrize("text", ["x + v", "sin(x)", "exp(t)", "m*x - k"])
def test_inconsistent_dimensions_are_found(text):
    with pytest.raises(UnitError):
        infer_dimensions(parse_expression(text), UNITS)


@pytest.mark.parametrize("text", ["x + d", "sin(x/d)", "exp(-t/h)", "x - v*h", "sin(a)"])
def test_units_of_different_size_are_not_mixed(text):
    """The dimensions agree, but the numbers would be wrong by a constant factor."""
    with pytest.raises(UnitScaleError, match="times the other"):
        infer_dimensions(parse_expression(text), {**UNITS, "d": "mm", "h": "hour", "a": "degree"})


def test_unknown_unit_gives_no_answer():
    assert infer_dimensions(parse_expression("x*q"), {**UNITS, "q": "unknown"}) is None
