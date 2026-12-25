"""What the services share that store something for a player."""

import time

from acb.log import EventLog, LimitByAddress, Who
from acb.services.caller import Caller
from acb.storage import Players

_log = EventLog("statistics")

# Of each IP address, so many `statistics.no_place` are logged in this time.
_MOST_NO_PLACE = 5
_NO_PLACE_SECONDS = 60.0


def is_stored_player(players: Players, caller: Caller, call: str) -> bool:
    """False for Tracking, and for a connection that never signed in. That is logged."""
    if players.has(caller.principal):
        return True
    _log.warning(
        "statistics.of_nobody",
        "sent {call}, but is no player that the server keeps, so nothing is stored",
        who=caller.who,
        call=call,
    )
    return False


def check_claim(claimed: int, caller: Caller, call: str) -> None:
    """Logs a report that names another player. It is the caller's all the same."""
    if claimed not in (0, caller.principal):
        _log.warning(
            "statistics.of_another",
            "sent {call} in the name of {claimed}, which counts as its own",
            who=caller.who,
            call=call,
            claimed=claimed,
        )


class NoPlaceEvents:
    """Tells what a player sent that is not stored, as it is more than a player can have. No real
    player should ever cause that, and who does can go on for ever."""

    def __init__(self) -> None:
        self._limits = LimitByAddress(_MOST_NO_PLACE, _log_no_place_left_out, _NO_PLACE_SECONDS)

    def tell(self, call: str, caller: Caller, count: int, limit: int, *, too_long: int = 0) -> None:
        """`count` values are not stored: `too_long` for their text, and the others as the player
        has `limit` already. Nothing is told of none."""
        if count and self._limits.allows(caller.address[0], time.monotonic()):
            _log.warning(
                "statistics.no_place",
                "sent {count} values with {call} that are not stored: the text of {too_long} is "
                "too long, and for all others there is no place, as a player can have {limit}",
                who=caller.who,
                call=call,
                count=count,
                too_long=too_long,
                limit=limit,
            )

    def tick(self, now: float) -> None:
        self._limits.tick(now)

    def close(self) -> None:
        self._limits.close()


class LostEvents:
    """Limits the events about results that are lost, as the database fails, to one in 10 seconds
    for each player: a whole match ends at one time. How many were left out is told later."""

    def __init__(self, call: str) -> None:
        self._call = call
        # By player and not by address. It forgets each when the time is over.
        self._limits = LimitByAddress(1, self._log_left_out)

    def __len__(self) -> int:
        """The players that are known."""
        return len(self._limits)

    def allows(self, caller: Caller, now: float) -> bool:
        """Whether one more may be logged."""
        return self._limits.allows(f"{caller.principal} {caller.name}", now)

    def tick(self, now: float) -> None:
        self._limits.tick(now)

    def close(self) -> None:
        self._limits.close()

    def _log_left_out(self, player: str, count: int) -> None:
        """`player` is empty for all those together who came while too many were known."""
        principal, _, name = player.partition(" ")
        _log.warning(
            "statistics.not_stored_left_out",
            "lost {count} more results sent by {call}",
            who=Who(player=name, principal=int(principal or 0)),
            call=self._call,
            count=count,
        )


def _log_no_place_left_out(address: str, count: int) -> None:
    _log.warning(
        "statistics.no_place_left_out",
        "sent values that are not stored {count} more times",
        who=Who(address=address),
        count=count,
    )
