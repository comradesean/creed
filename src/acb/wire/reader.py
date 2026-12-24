"""A position in received bytes."""

from acb.wire.errors import DecodeError


class Reader:
    """Hands out the bytes of a message from the front."""

    def __init__(self, data: bytes) -> None:
        self._data = bytes(data)
        self._at = 0

    @property
    def remaining(self) -> int:
        return len(self._data) - self._at

    def take(self, n: int) -> bytes:
        """The next `n` bytes."""
        if not 0 <= n <= self.remaining:
            raise DecodeError(f"needs {n} bytes, {self.remaining} left")
        block = self._data[self._at : self._at + n]
        self._at += n
        return block

    def take_int(self, size: int, *, signed: bool = False) -> int:
        """The next `size` bytes as an integer."""
        return int.from_bytes(self.take(size), "little", signed=signed)
