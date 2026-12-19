"""Hostile and malformed documents. Nothing here may construct Python objects or hang."""

import time

import pytest
from support import contract_of

from veriphys.contracts.digest import contract_document
from veriphys.contracts.parser import (
    MAX_BYTES,
    load_json,
    parse_contract_data,
    parse_document,
    read_contract,
)
from veriphys.errors import ContractError


def code(data: str | bytes, *, is_json: bool = False) -> str:
    raw = data.encode() if isinstance(data, str) else data
    with pytest.raises(ContractError) as caught:
        parse_document(raw, is_json=is_json)
    assert caught.value.exit_code == 4
    return caught.value.diagnostics[0].code


@pytest.mark.parametrize(
    "text",
    [
        "a: !!python/object/apply:os.system ['echo unsafe']",
        "a: !!python/name:os.system ''",
        "a: !!python/object/new:subprocess.Popen [['echo']]",
        "a: !unknown x",
        "a: !!int abc",
        "a: !!float abc",
        "a: !!bool maybe",
        "a: !!timestamp x",
        "a: !!set {x, y}",
        "a: !!int '7'",
    ],
)
def test_yaml_tags_never_create_objects(text):
    assert code(text) == "document.tag"


def test_alias_bomb_is_stopped_before_expansion():
    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x]"]
    lines += [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 9)}]" for i in range(1, 12)]
    started = time.perf_counter()
    assert code("\n".join(lines)) in {"document.aliases", "document.too_large"}
    assert time.perf_counter() - started < 5


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a: 1\na: 2", "document.duplicate_key"),
        ("1: x", "document.key"),
        ("? [a, b]\n: x", "document.key"),
        ("", "document.empty"),
        ("- 1\n- 2", "document.root"),
        ("a: [1", "document.yaml"),
        ("a: 1\n---\nb: 2", "document.yaml"),
        ("a: .nan", "document.non_finite"),
        ("a: -.inf", "document.non_finite"),
        ("a: " + "[" * 40 + "]" * 40, "document.too_deep"),
        (b"a: \xff", "document.encoding"),
        ('a: "\\ud800"', "document.encoding"),
        ("a: " + "9" * 5000, "document.yaml"),
    ],
)
def test_malformed_yaml(text, expected):
    assert code(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"a": 1, "a": 2}', "document.duplicate_key"),
        ('{"a": NaN}', "document.non_finite"),
        ('{"a": Infinity}', "document.non_finite"),
        ('{"a": 1e999}', "document.non_finite"),
        ('{"a": ' + "[" * 60 + "]" * 60 + "}", "document.too_deep"),
        ("{", "document.json"),
        ("[1]", "document.root"),
        ('{"a": "\\ud800"}', "document.encoding"),
        ('{"\\ud800": 1}', "document.encoding"),
        ('{"a": ' + "9" * 5000 + "}", "document.json"),
    ],
)
def test_malformed_json(text, expected):
    assert code(text, is_json=True) == expected


def test_extreme_nesting_does_not_crash():
    with pytest.raises(ContractError):
        load_json("[" * 200_000)
    with pytest.raises(ContractError):
        parse_document(b"a: " + b"[" * 20_000, is_json=False)


def test_size_limit():
    assert code(b"a: " + b"x" * MAX_BYTES) == "document.too_large"


def test_yaml_scalars_follow_the_core_schema():
    document = parse_document(
        b"a: 1e-8\nb: yes\nc: 1.0\nd: 010\ne: 2026-12-19\nf: true", is_json=False
    )
    assert document == {
        "a": 1e-8, "b": "yes", "c": 1.0, "d": "010", "e": "2026-12-19", "f": True,
    }  # fmt: skip


@pytest.mark.parametrize("version", ["0.9", "2.0", 1.0, None])
def test_unknown_schema_versions_are_refused(version):
    document = contract_document(contract_of("exponential-decay"))
    document["schema_version"] = version
    with pytest.raises(ContractError, match="unsupported schema_version") as caught:
        parse_contract_data(document)
    assert caught.value.diagnostics[0].code == "schema.version"


@pytest.mark.parametrize(
    ("change", "where"),
    [
        (lambda d: d.update(extra=1), "$.extra"),
        (lambda d: d["problem"]["parameters"][0].update(nominal="0.7"), "nominal"),
        (lambda d: d["problem"]["parameters"][0].update(nominal=True), "nominal"),
        (lambda d: d["problem"]["ode"]["grid"].update(samples=101.5)
         if "ode" in d["problem"] else d["problem"]["grid"].update(samples=101.5), "samples"),
        (lambda d: d["claims"][0].pop("statement"), "statement"),
        (lambda d: d["verification"]["tolerances"]["decay.reference"].update(absolute=-1e-9),
         "absolute"),
        (lambda d: d["verification"]["tolerances"]["decay.reference"].update(relative=-1e-9),
         "relative"),
        (lambda d: d["verification"]["runner"].update(network="enabled"), "network"),
        (lambda d: d["verification"]["runner"].update(backend="subprocess"), "backend"),
        (lambda d: d["claims"][0]["predicate"].update(kind="llm_judge"), "predicate"),
        (lambda d: d.update(limitations=[]), "limitations"),
    ],
)  # fmt: skip
def test_structure_is_strict(change, where):
    document = contract_document(contract_of("exponential-decay"))
    change(document)
    with pytest.raises(ContractError) as caught:
        parse_contract_data(document)
    assert any(where in item.path for item in caught.value.diagnostics)


def test_file_errors(tmp_path):
    with pytest.raises(ContractError, match="cannot read"):
        read_contract(tmp_path / "missing.yaml")
    with pytest.raises(ContractError, match=r"must end in"):
        read_contract(tmp_path / "contract.py")
