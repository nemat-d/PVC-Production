"""Live normalization of every dimension expression in PVC product names."""
import re

# A dimension expression is two or more numeric parts separated by one or
# more asterisks. A literal backslash before the asterisk is accepted too,
# because some keyboards/input methods may insert it.
_DIMENSION_RE = re.compile(r"(?<!\d)(?P<dims>\d+(?:\s*\\?\*+\s*\d+)+)(?!\d)")
_SEPARATOR_RE = re.compile(r"\s*\\?\*+\s*")


def normalize_product_name_live(text):
    """Reverse the numeric parts of every dimension expression in the text.

    Text before, between, and after dimension expressions is preserved.
    No product-category or surrounding-word check is performed.
    """
    value = str(text or "")

    def replace(match):
        raw = match.group("dims")
        parts = _SEPARATOR_RE.split(raw)
        if len(parts) < 2:
            return raw
        return "*".join(reversed(parts))

    return _DIMENSION_RE.sub(replace, value)
