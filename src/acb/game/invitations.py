"""Invitations to a session. They wait here until the recipient asks for them.

All of it is inferred: no 1.0 program sends these calls (see `acb.messages.game_session`).
"""

from acb.game.players import OnlinePlayers
from acb.log import EventLog
from acb.messages import Moment
from acb.messages.common import SessionKey
from acb.messages.game_session import Invitation

_log = EventLog("matchmaking")

_KEPT = 20  # for each recipient


class Invitations:
    def __init__(self, players: OnlinePlayers) -> None:
        self._players = players
        self._waiting: dict[int, list[Invitation]] = {}  # by recipient, the newest last

    def send(
        self, sender: int, key: SessionKey, recipients: list[int], message: str, created: Moment
    ) -> None:
        invitation = Invitation(key=key, sender_principal=sender, message=message, created=created)
        offline = 0
        for recipient in dict.fromkeys(recipients):  # one each, also if named twice
            if self._players.find(recipient) is None:
                # Nobody would remove it.
                offline += 1
                continue
            waiting = self._waiting.setdefault(recipient, [])
            waiting.append(invitation)
            del waiting[:-_KEPT]
        if offline:
            _log.info(
                "invitation.recipients_offline",
                "{count} players are not online and are not invited to session {session}",
                principal=sender,
                session=key.session_id,
                count=offline,
            )

    def received(
        self, principal: int, session_type: int, offset: int, size: int
    ) -> list[Invitation]:
        """The newest first. Type 0 is any type, and size 0 is no limit."""
        found = [
            each
            for each in reversed(self._waiting.get(principal, []))
            if session_type in (0, each.key.type_id)
        ]
        return found[offset : offset + size if size else None]

    def accept(self, principal: int, invitation: Invitation) -> None:
        """Remove what this sender sent for this session. The client joins by itself."""
        waiting = self._waiting.get(principal, [])
        waiting[:] = [
            each
            for each in waiting
            if (each.key, each.sender_principal) != (invitation.key, invitation.sender_principal)
        ]

    def forget(self, principal: int) -> None:
        self._waiting.pop(principal, None)
