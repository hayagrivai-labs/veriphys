import json
import math

import pytest
from hypothesis import given
from hypothesis import strategies as st
from support import contract_of

from veriphys.canonical import canonical_json, digest, round_sig, sha256_bytes
from veriphys.contracts.digest import canonical_contract, contract_digest
from veriphys.contracts.parser import parse_contract_data, parse_document, read_contract

PLAIN = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(-(2**53), 2**53)
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(max_size=8),
    lambda inner: (
        st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=4), inner, max_size=4)
    ),
    max_leaves=12,
)


@given(PLAIN)
def test_canonical_form_is_a_fixed_point(value):
    data = canonical_json(value)
    assert canonical_json(json.loads(data)) == data


@given(st.dictionaries(st.text(max_size=4), st.integers(), min_size=2, max_size=6))
def test_key_order_does_not_change_the_digest(value):
    assert digest(value) == digest(dict(reversed(value.items())))


def test_known_bytes_and_digest():
    assert canonical_json({"b": [1.0, -0.0], "a": "é"}) == '{"a":"é","b":[1.0,0.0]}'.encode()
    assert sha256_bytes(b"") == (
        "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_numbers_are_rejected(value):
    with pytest.raises(ValueError, match="NaN or infinity"):
        canonical_json({"x": value})


@pytest.mark.parametrize("value", [{1: 2}, {"x": object()}, {"x": b"bytes"}])
def test_values_without_a_json_form_are_rejected(value):
    with pytest.raises(TypeError):
        canonical_json(value)


@given(st.floats(allow_nan=False, allow_infinity=False, allow_subnormal=False))
def test_rounding_is_idempotent(value):
    once = round_sig(value)
    assert round_sig(once) == once


def test_yaml_and_json_give_the_same_contract_digest(tmp_path):
    contract = contract_of("exponential-decay")
    target = tmp_path / "contract.json"
    pretty = json.dumps(json.loads(canonical_contract(contract)), indent=4, sort_keys=False)
    target.write_text(pretty, encoding="utf-8")
    assert contract_digest(read_contract(target)) == contract_digest(contract)


def test_digest_is_stable_under_formatting_and_changes_with_content():
    contract = contract_of("exponential-decay")
    text = canonical_contract(contract).decode()
    again = parse_contract_data(parse_document(text.encode(), is_json=False))  # JSON is YAML
    assert contract_digest(again) == contract_digest(contract)
    changed = parse_contract_data(
        parse_document(text.replace('"nominal":0.7', '"nominal":0.8').encode(), is_json=True)
    )
    assert contract_digest(changed) != contract_digest(contract)
