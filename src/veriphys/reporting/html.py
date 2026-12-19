"""Render a report as one static, self-contained HTML page."""

from __future__ import annotations

from functools import lru_cache

from jinja2 import Environment, PackageLoader, StrictUndefined, Template

from veriphys.reporting.models import Report, report_from_json


@lru_cache(maxsize=1)
def _template() -> Template:
    # Autoescaping is unconditional: contract text, labels and messages may be hostile.
    environment = Environment(
        loader=PackageLoader("veriphys.reporting", "templates"),
        autoescape=True,
        undefined=StrictUndefined,
    )
    return environment.get_template("report.html.j2")


def render_html(report: Report) -> str:
    """Return the page. It contains no script and loads nothing from the network."""
    # A report in memory and the same report read from a capsule must give the same page.
    report = report_from_json(report.to_json())
    return _template().render(
        r=report,
        required=[item for item in report.obligations if item.required],
        examples=[item for item in report.checks if item.counterexample is not None],
        graph=report.oracle_graph,
    )
