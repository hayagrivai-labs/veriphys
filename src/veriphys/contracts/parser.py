"""Bounded, safe loading of contract documents."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from veriphys.canonical import canonical_json
from veriphys.contracts.diagnostics import Diagnostic
from veriphys.contracts.models import SCHEMA_NAME, SCHEMA_VERSION, Contract
from veriphys.errors import ContractError

MAX_BYTES = 1_000_000
MAX_DEPTH = 24
MAX_NODES = 50_000
MAX_ALIASES = 32


class _ContractLoader(yaml.SafeLoader):
    """SafeLoader with YAML 1.2 core scalars, so ``1e-8`` is a number and ``yes`` is text."""

    yaml_implicit_resolvers: dict[str, list[tuple[str, re.Pattern[str]]]] = {}  # noqa: RUF012


_ContractLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|false)$"), list("tf")
)
_ContractLoader.add_implicit_resolver(
    "tag:yaml.org,2002:null", re.compile(r"^(?:null|~|)$"), ["n", "~", ""]
)
_ContractLoader.add_implicit_resolver(
    "tag:yaml.org,2002:int", re.compile(r"^[-+]?(?:0|[1-9][0-9]*)$"), list("-+0123456789")
)
_ContractLoader.add_implicit_resolver(
    "tag:yaml.org,2002:float",
    re.compile(r"^[-+]?(?:(?:\d+\.\d*|\.\d+)(?:[eE][-+]?\d+)?|\d+[eE][-+]?\d+|\.(?:inf|nan))$"),
    list("-+.0123456789"),
)


def _fail(code: str, message: str) -> ContractError:
    return ContractError(message, [Diagnostic("error", code, "$", message)])


def _check_tag(loader: _ContractLoader, node: yaml.Node) -> None:
    """Refuse a node whose tag was written by hand, unless it says what is true anyway."""
    if isinstance(node, yaml.ScalarNode):
        plain = node.style is None
        expected = loader.resolve(  # type: ignore[no-untyped-call]
            yaml.ScalarNode, node.value, (plain, not plain)
        )
    else:
        kind = "map" if isinstance(node, yaml.MappingNode) else "seq"
        expected = f"tag:yaml.org,2002:{kind}"
    if node.tag != expected:
        raise _fail("document.tag", f"YAML tags are not supported: {node.tag[:80]}")


def _check_yaml_graph(loader: _ContractLoader, root: yaml.Node) -> None:
    """Reject deep, huge, aliased, tagged or duplicate-key documents before building objects."""
    seen: set[int] = set()
    aliases = 0
    count = 0
    stack: list[tuple[yaml.Node, int]] = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > MAX_NODES:
            raise _fail("document.too_large", f"document expands to more than {MAX_NODES} nodes")
        if depth > MAX_DEPTH:
            raise _fail("document.too_deep", f"document nesting exceeds {MAX_DEPTH} levels")
        if id(node) in seen:
            aliases += 1
            if aliases > MAX_ALIASES:
                raise _fail("document.aliases", f"more than {MAX_ALIASES} alias expansions")
        seen.add(id(node))
        _check_tag(loader, node)
        if isinstance(node, yaml.MappingNode):
            keys: set[str] = set()
            for key, value in node.value:
                if not isinstance(key, yaml.ScalarNode) or key.tag != "tag:yaml.org,2002:str":
                    raise _fail("document.key", "mapping keys must be plain strings")
                if key.value in keys:
                    raise _fail("document.duplicate_key", f"duplicate key {key.value!r}")
                keys.add(key.value)
                stack.append((value, depth + 1))
        elif isinstance(node, yaml.SequenceNode):
            stack.extend((item, depth + 1) for item in node.value)


def _load_yaml(text: str) -> Any:
    loader = _ContractLoader(text)
    try:
        root = loader.get_single_node()
        if root is None:
            raise _fail("document.empty", "document is empty")
        _check_yaml_graph(loader, root)
        return loader.construct_document(root)
    except yaml.YAMLError as exc:
        raise _fail("document.yaml", f"invalid or unsafe YAML: {exc}") from exc
    except ValueError as exc:  # for example an integer with thousands of digits
        raise _fail("document.yaml", f"a value cannot be read: {exc}") from exc
    except RecursionError as exc:
        raise _fail("document.too_deep", "document nesting is too deep") from exc
    finally:
        loader.dispose()


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _fail("document.duplicate_key", f"duplicate key {key!r}")
        result[key] = value
    return result


def _reject_constant(name: str) -> Any:
    raise _fail("document.non_finite", f"non-finite number {name} is not allowed")


def load_json(text: str) -> Any:
    """Parse JSON strictly: no duplicate keys, NaN, infinity or excessive nesting."""
    try:
        data = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except RecursionError as exc:
        raise _fail("document.too_deep", "document nesting is too deep") from exc
    except ValueError as exc:
        raise _fail("document.json", f"invalid JSON: {exc}") from exc
    _check_plain(data)
    return data


def _check_plain(data: Any) -> None:
    """Bound a decoded document and reject values that are not plain finite JSON."""
    count = 0
    stack: list[tuple[Any, int]] = [(data, 1)]
    while stack:
        value, depth = stack.pop()
        count += 1
        if count > MAX_NODES:
            raise _fail("document.too_large", f"document has more than {MAX_NODES} values")
        if depth > MAX_DEPTH:
            raise _fail("document.too_deep", f"document nesting exceeds {MAX_DEPTH} levels")
        if isinstance(value, dict):
            stack.extend((item, depth + 1) for item in value.values())
            stack.extend((key, depth) for key in value)
        elif isinstance(value, str):
            if any("\ud800" <= char <= "\udfff" for char in value):
                raise _fail("document.encoding", "text contains half of a surrogate pair")
        elif isinstance(value, list):
            stack.extend((item, depth + 1) for item in value)
        elif isinstance(value, float) and not math.isfinite(value):
            raise _fail("document.non_finite", "NaN and infinity are not allowed")
        elif not (value is None or isinstance(value, (bool, int, float))):
            raise _fail("document.type", f"unsupported value of type {type(value).__name__}")


def parse_document(data: bytes, *, is_json: bool) -> dict[str, Any]:
    """Decode a bounded YAML or JSON document into plain data."""
    if len(data) > MAX_BYTES:
        raise _fail("document.too_large", f"document is larger than {MAX_BYTES} bytes")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _fail("document.encoding", "document is not valid UTF-8") from exc
    document = load_json(text) if is_json else _load_yaml(text)
    _check_plain(document)
    if not isinstance(document, dict):
        raise _fail("document.root", "the document root must be a mapping")
    return document


def parse_contract_data(document: dict[str, Any]) -> Contract:
    """Validate the structure of a decoded contract. Semantic checks are separate."""
    if document.get("schema") != SCHEMA_NAME:
        raise _fail("schema.name", f"expected schema {SCHEMA_NAME!r}")
    if document.get("schema_version") != SCHEMA_VERSION:
        raise _fail(
            "schema.version",
            f"unsupported schema_version {document.get('schema_version')!r}; "
            f"this release reads {SCHEMA_VERSION!r} only",
        )
    try:
        return Contract.model_validate_json(canonical_json(document))
    except ValidationError as exc:
        diagnostics = [
            Diagnostic(
                "error",
                f"schema.{item['type']}",
                "$" + "".join(f".{part}" for part in item["loc"]),
                item["msg"],
            )
            for item in exc.errors(include_url=False, include_input=False)
        ]
        raise ContractError(
            f"contract does not match schema {SCHEMA_VERSION} ({len(diagnostics)} problem(s))",
            diagnostics,
        ) from exc


def read_contract(path: str | Path) -> Contract:
    """Read and structurally validate a contract file."""
    source = Path(path)
    suffix = source.suffix.lower()
    if suffix not in {".yaml", ".yml", ".json"}:
        raise _fail("document.suffix", "contract files must end in .yaml, .yml or .json")
    try:
        with source.open("rb") as handle:
            data = handle.read(MAX_BYTES + 1)
    except OSError as exc:
        raise _fail("document.read", f"cannot read {source.name}: {exc.strerror}") from exc
    return parse_contract_data(parse_document(data, is_json=suffix == ".json"))
