"""Errors raised by the wire layer."""

from typing import Self


class WireError(ValueError):
    """Base class for every wire layer error.

    `path` leads to the value at fault: a class name, then field names and `[index]` steps.
    """

    def __init__(self, reason: str, path: tuple[str, ...] = ()) -> None:
        super().__init__(reason, path)
        self.reason = reason
        self.path = path

    def under(self, step: str) -> Self:
        """The same error, seen from one level further out."""
        return type(self)(self.reason, (step, *self.path))

    def __str__(self) -> str:
        if not self.path:
            return self.reason
        first, *rest = self.path
        steps = "".join(step if step.startswith("[") else f".{step}" for step in rest)
        return f"{first}{steps}: {self.reason}"


class SchemaError(WireError):
    """A class declares an impossible layout."""


class DecodeError(WireError):
    """Received bytes do not fit the layout."""


class EncodeError(WireError):
    """A value does not fit its field."""
