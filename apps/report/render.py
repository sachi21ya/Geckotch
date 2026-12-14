"""Write report.html into the run folder with Jinja2."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from apps.report.view import build_view
from core.runner import RunSummary

TEMPLATES = Path(__file__).parent / "templates"
# Each language has its own template; the template is the language resource (Q6).
REPORT_TEMPLATE = "ja/report.html.j2"


def render_report(summary: RunSummary, run_dir: Path) -> Path:
    environment = Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    html = environment.get_template(REPORT_TEMPLATE).render(view=build_view(summary))
    path = run_dir / "report.html"
    path.write_text(html, encoding="utf-8")
    return path
