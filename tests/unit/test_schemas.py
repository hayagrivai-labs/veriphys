import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest
from support import contract_of, edit, plan_of

import veriphys
from veriphys import schemas
from veriphys.contracts.digest import contract_document

ROOT = Path(__file__).resolve().parents[2]


def notation(value):
    """Remove what some versions of Pydantic write and others leave out, without a meaning."""
    if isinstance(value, list):
        return [notation(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: notation(item) for key, item in value.items()}
    if "const" in result and result.get("enum") == [result["const"]]:
        del result["enum"]
    if result.get("type") == "object" and result.get("additionalProperties") is True:
        del result["additionalProperties"]
    return result


def test_packaged_schemas_are_current():
    for name, schema in schemas.build_schemas().items():
        assert notation(schemas.load_schema(name)) == notation(json.loads(json.dumps(schema))), (
            "run scripts/generate.py"
        )


@pytest.mark.parametrize("name", schemas.NAMES)
def test_schemas_are_valid_and_closed(name):
    schema = schemas.load_schema(name)
    jsonschema.Draft202012Validator.check_schema(schema)
    assert schema["additionalProperties"] is False
    assert schema["$id"].endswith(f"/{name}/1.0")


@pytest.mark.parametrize("case", ["exponential-decay", "damped-oscillator", "heat-mms"])
def test_documents_match_their_schemas(case):
    jsonschema.validate(contract_document(contract_of(case)), schemas.load_schema("contract"))
    jsonschema.validate(json.loads(plan_of(case).to_json()), schemas.load_schema("plan"))


def test_schema_rejects_unknown_fields():
    document = contract_document(contract_of("exponential-decay"))
    document["verdict"] = "PASS"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(document, schemas.load_schema("contract"))


def test_public_interface():
    for name in veriphys.__all__:
        assert getattr(veriphys, name) is not None
    assert set(veriphys.__all__) <= set(dir(veriphys))
    with pytest.raises(AttributeError, match="no attribute"):
        _ = veriphys.does_not_exist


def test_load_contract_rejects_contradictions(tmp_path):
    from veriphys.contracts.digest import canonical_contract
    from veriphys.errors import ContractError

    bad = edit(
        contract_of("exponential-decay"),
        lambda d: d["problem"]["parameters"][0].update(nominal=99.0),
    )
    path = tmp_path / "contract.json"
    path.write_bytes(canonical_contract(bad))
    with pytest.raises(ContractError):
        veriphys.load_contract(path)


def test_module_entry_point():
    result = subprocess.run(
        [sys.executable, "-m", "veriphys", "--version"], capture_output=True, text=True, check=True
    )
    assert veriphys.__version__ in result.stdout


def test_version_has_one_source():
    text = (ROOT / "src/veriphys/_version.py").read_text(encoding="utf-8")
    assert f'"{veriphys.__version__}"' in text
