"""The station URLs that a player publishes, before other players are given them."""

import time

from acb.log import EventLog, Limit
from acb.messages import Url
from acb.services.caller import Caller

_log = EventLog("matchmaking")

_MOST_EVENTS = 10  # in 10 seconds, of all connections together


def _log_left_out(count: int) -> None:
    _log.warning(
        "addresses.of_another_left_out",
        "{count} more times a game published addresses with the number of another player",
        count=count,
    )


class OwnUrls:
    """Keeps a player from publishing an address with the `PID` of another.

    A console that gets such a URL would ask to be introduced to the other player, who has
    nothing to do with it. The game sends its own `PID` or none in all our captures.
    """

    def __init__(self) -> None:
        self._events = Limit(_MOST_EVENTS, _log_left_out)

    def of(self, urls: list[Url], caller: Caller, call: str) -> list[Url]:
        """The same URLs, but with the caller's `PID` in each that has another. One without stays
        without. `call` is the name of the message class, for the log."""
        own = str(caller.principal)
        # By the text: a game may read something like `+5` in another way than we do.
        others = [url for url in urls if url.params.get("PID", own) != own]
        if not others:
            return urls
        if self._events.allows(time.monotonic()):
            _log.warning(
                "addresses.of_another",
                "sent {call} with {count} addresses that have the number of another player, first "
                "{claimed}; they get its own",
                who=caller.who,
                call=call,
                count=len(others),
                claimed=others[0].pid,
            )
        return [
            Url(url.scheme, url.params | {"PID": own}) if "PID" in url.params else url
            for url in urls
        ]

    def tick(self, now: float) -> None:
        """Tells how many warnings were not logged, when their time is over."""
        self._events.tick(now)

    def close(self) -> None:
        """Tells it at once, for a server that stops."""
        self._events.close()
