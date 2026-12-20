"""Settings of the documentation. ``scripts/build_site.py`` calls Sphinx."""

from veriphys import __version__

project = "VeriPhys"
author = "HayagrivAI Labs"
project_copyright = "VeriPhys contributors"
release = version = __version__
extensions = ["myst_parser", "sphinx.ext.autodoc", "sphinx_copybutton"]
myst_heading_anchors = 3
autodoc_typehints = "description"
autodoc_typehints_format = "short"
html_theme = "furo"
html_title = f"VeriPhys {__version__}"
html_show_sourcelink = False
html_theme_options = {
    "source_repository": "https://github.com/hayagrivai-labs/veriphys/",
    "source_branch": "main",
    "source_directory": "docs/",
    "announcement": '<a href="../index.html">VeriPhys</a> is an alpha version. '
    "No domain expert has reviewed the benchmark cases.",
}
