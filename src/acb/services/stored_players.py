"""What the services share that store something for a player."""

from acb.log import EventLog, Who
from acb.services.caller import Caller
from acb.services.dispatcher import may_log_storage_failure
from acb.storage import Players

_log = EventLog("statistics")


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


def may_log_lost(caller: Caller, call: str) -> bool:
    """Whether one more loss may be logged, which is one in 10 seconds for each player and call: a
    whole match ends at one time. How many were left out is told later."""
    player = Who(player=caller.name, principal=caller.principal)

    def tell(count: int) -> None:
        _log.warning(
            "statistics.not_stored_left_out",
            "lost {count} more results sent by {call}",
            who=player,
            call=call,
            count=count,
        )

    return may_log_storage_failure((call, caller.principal), tell)
