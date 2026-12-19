"""Formats in which a finished report can be written."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from veriphys.reporting.html import render_html
from veriphys.reporting.models import Report


class EvidenceExporter(ABC):
    """Writes a report in another format. It must not change or hide a verdict."""

    id: ClassVar[str]
    version: ClassVar[str] = "1.0.0"
    media_type: ClassVar[str]
    summary: ClassVar[str]

    @abstractmethod
    def export(self, report: Report) -> bytes:
        """Return the document. Equal reports give equal bytes."""


class HtmlExporter(EvidenceExporter):
    id = "html"
    media_type = "text/html"
    summary = "One static page without scripts."

    def export(self, report: Report) -> bytes:
        return render_html(report).encode("utf-8")


class JsonExporter(EvidenceExporter):
    id = "json"
    media_type = "application/json"
    summary = "The canonical report document."

    def export(self, report: Report) -> bytes:
        return report.to_json()


EXPORTERS: dict[str, EvidenceExporter] = {
    item.id: item for item in (HtmlExporter(), JsonExporter())
}
