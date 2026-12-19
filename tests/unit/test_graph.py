"""Every relationship class is reachable, and missing metadata never counts as independence."""

import pytest
from support import contract_of, edit

from veriphys.contracts.models import DIMENSIONS
from veriphys.errors import ContractError
from veriphys.oracles.graph import OracleGraph

REVIEW = {"status": "REVIEWED", "reviewers": ["test reviewer"], "reference": "test fixture"}


def graph(first=None, second=None, *, review=REVIEW, parent=None):
    """Two expression oracles with complete, disjoint provenance, then the given changes."""

    def change(document):
        template = next(
            item for item in document["oracles"] if "expressions" in item["implementation"]
        )
        oracles = []
        for name, extra in (("a", first), ("b", second)):
            provenance = {key: [f"{name}:{key}"] for key in DIMENSIONS}
            provenance.update(extra or {}, review=review)
            oracles.append({**template, "id": name, "provenance": provenance})
        if parent:
            oracles[1]["provenance"][parent] = ["a"]
        document["oracles"] = oracles
        document["oracle_relationships"] = []

    return OracleGraph(edit(contract_of("exponential-decay"), change).oracles)


def test_complete_reviewed_disjoint_provenance_is_the_only_way_to_independence():
    found = graph().assess("a", "b")
    assert found.relationship == "INDEPENDENT_EVIDENCE_ROUTE"
    assert not found.unknown and not found.shared and not found.paths


def test_unreviewed_provenance_is_unknown():
    found = graph(review={"status": "NOT_REVIEWED"}).assess("a", "b")
    assert found.relationship == "UNKNOWN"
    assert any("not been reviewed" in reason for reason in found.reasons)


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_one_missing_dimension_is_unknown(dimension):
    found = graph({dimension: None}).assess("a", "b")
    assert found.relationship == "UNKNOWN" and found.unknown == (dimension,)


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_one_shared_item_is_never_independent(dimension):
    same = {dimension: ["common"]}
    found = graph(same, same).assess("a", "b")
    strong = dimension in {"implementation", "datasets"}
    assert found.relationship == ("DEPENDENT" if strong else "PARTIALLY_DEPENDENT")
    assert "common" in found.shared[dimension]


@pytest.mark.parametrize("relation", ["derived_from", "reimplementation_of"])
def test_ancestry_is_dependence_even_when_nothing_else_is_shared(relation):
    found = graph(parent=relation).assess("a", "b")
    assert found.relationship == "DEPENDENT" and found.paths == (("a", "b"),)


def test_cycles_and_unknown_parents_are_refused():
    with pytest.raises(ContractError, match="own ancestor"):
        graph({"derived_from": ["b"]}, {"derived_from": ["a"]})
    with pytest.raises(ContractError, match="unknown oracle"):
        graph({"derived_from": ["missing"]})


def test_the_document_never_contains_a_probability():
    document = graph().to_dict()
    assert document["assessments"][0]["relationship"] == "INDEPENDENT_EVIDENCE_ROUTE"
    assert not any("probability" in key or "score" in key for key in document)


def test_a_review_needs_a_name_and_a_reference():
    for review in ({"status": "REVIEWED"}, {"status": "REVIEWED", "reviewers": ["x"]},
                   {"status": "REVIEWED", "reference": "x"}):  # fmt: skip
        with pytest.raises(ContractError):
            edit(contract_of("exponential-decay"),
                 lambda doc, review=review: doc["metadata"].update(review=review))  # fmt: skip
