"""File formats."""


class BadArchive(ValueError):
    """Bytes that are not a settings archive or a block of one, or a folder that makes none."""
