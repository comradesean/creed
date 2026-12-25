"""Text for the replies."""


def to_wire(text: str) -> str:
    """A text of the wire has one character for each byte. The bytes of UTF-8 go out as they are,
    as the Go server sent them."""
    return text.encode().decode("latin-1")
