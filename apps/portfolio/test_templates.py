from pathlib import Path

import pytest
from django.conf import settings
from django.template.loader import get_template

TEMPLATE_ROOT = Path(settings.BASE_DIR) / "templates"
TEMPLATE_NAMES = tuple(
    str(template.relative_to(TEMPLATE_ROOT)) for template in sorted(TEMPLATE_ROOT.rglob("*.html"))
)


@pytest.mark.parametrize("template_name", TEMPLATE_NAMES)
def test_template_compiles(template_name):
    get_template(template_name)


@pytest.mark.parametrize("template_name", TEMPLATE_NAMES)
def test_django_template_delimiters_stay_on_one_line(template_name):
    template = TEMPLATE_ROOT / template_name
    for line_number, line in enumerate(template.read_text().splitlines(), start=1):
        assert line.count("{%") == line.count("%}"), (
            f"{template_name}:{line_number} has a split Django tag"
        )
        assert line.count("{{") == line.count("}}"), (
            f"{template_name}:{line_number} has a split Django variable"
        )
        assert line.count("{#") == line.count("#}"), (
            f"{template_name}:{line_number} has a split Django comment"
        )
