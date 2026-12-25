"""Who the requests of a Uplay overlay come from."""

import hashlib
import secrets

_TOKEN_BYTES = 24


def account_id(principal: int) -> str:
    """The account number that `GetAccount` gives a player, in the form of a GUID. Made from the
    principal, not from the account, as a web request may have it to say which player asks. That
    proves nothing: only the token does."""
    return f"{principal:08x}-0000-4000-8000-{principal:012x}"


class OverlayTokens:
    """Gives each game connection at most one token, which names its player until it ends.

    The overlay gets the token over its game connection and sends it with its web requests, but
    for the downloads of its package. Only hashes are kept, so nothing here can tell a token.
    """

    def __init__(self) -> None:
        self._players: dict[bytes, int] = {}  # principals, by the hash of the token
        self._hashes: dict[int, bytes] = {}  # by the number of the connection

    def give(self, connection: int, principal: int) -> str:
        """A new token. One that the connection had before ends."""
        self.end(connection)
        token = secrets.token_urlsafe(_TOKEN_BYTES)
        hashed = self._hashes[connection] = _hash(token)
        self._players[hashed] = principal
        return token

    def player(self, token: str) -> int | None:
        """The principal that a token stands for, or None if it is none of ours or has ended."""
        return self._players.get(_hash(token))

    def end(self, connection: int) -> None:
        """Ends the token of a connection, if it has one."""
        hashed = self._hashes.pop(connection, None)
        if hashed is not None:
            del self._players[hashed]


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()
