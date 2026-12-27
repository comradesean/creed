"""Protocol 0x78: Uplay rewards, and the actions that earn the units to buy them.

All of it belongs to the Ubisoft account that the player is signed in to. The game asks for the
rewards at each start and waits for the answer. That is the only way in which one that was bought
in the overlay reaches it.

The overlay also gets the token here by which the web server knows its player.
"""

import logging
import time
from collections.abc import Mapping, Sequence
from typing import ClassVar

from acb.formats.catalog import PLATFORM, Catalog, CatalogAction
from acb.game import OverlayTokens
from acb.log import EventLog, Limit, label
from acb.messages.uplay_win import (
    Action,
    ActionPlatform,
    GetActions,
    GetActionsReply,
    GetRewards,
    GetRewardsReply,
    GetUserToken,
    GetUserTokenReply,
    Reward,
    RewardPlatform,
    SetActionCompleted,
    SetActionCompletedReply,
    SetActionsCompleted,
    SetActionsCompletedReply,
)
from acb.rmc import Reply, Request
from acb.services.account import NewAccounts
from acb.services.caller import Caller
from acb.services.dispatcher import CallRefused, Service, handles
from acb.services.storage_failures import StorageFailures
from acb.services.wire_text import to_wire
from acb.storage import FIRST_PRINCIPAL, Database, StorageError

_log = EventLog("account")
_overlay_log = EventLog("overlay")

_MOST_TOKEN_EVENTS = 20  # in 10 seconds, of all connections together


class RewardsService(Service):
    if_unreadable: ClassVar[Mapping[type[Request], Reply | CallRefused]] = {
        GetRewards: GetRewardsReply(),
        GetActions: GetActionsReply(),
        SetActionsCompleted: SetActionsCompletedReply(),
        GetUserToken: GetUserTokenReply(),
    }
    # With an error the game would not start. Without its rewards it finds them the next time. The
    # overlay would not start either, and without a token it opens without a player.
    if_storage_fails: ClassVar[Mapping[type[Request], Reply | CallRefused]] = {
        GetRewards: GetRewardsReply(),
        GetUserToken: GetUserTokenReply(),
    }
    if_handler_fails = if_storage_fails
    if_not_vouched = if_storage_fails

    def __init__(
        self,
        database: Database,
        catalog: Catalog,
        new_accounts: NewAccounts,
        tokens: OverlayTokens,
        failures: StorageFailures,
    ) -> None:
        self._accounts = database.accounts
        self._units = database.units
        self._rewards = {each.code: each for each in catalog.rewards}
        self._actions = {each.code: each for each in catalog.actions}
        self._new_accounts = new_accounts
        self._tokens = tokens
        self._failures = failures
        self._token_events = Limit(_MOST_TOKEN_EVENTS, _log_tokens_left_out)

    def tick(self, now: float) -> None:
        self._token_events.tick(now)

    def close(self) -> None:
        self._token_events.close()

    @handles(GetRewards)
    def rewards(self, request: GetRewards, caller: Caller) -> GetRewardsReply:
        account = self._accounts.of_player(caller.principal)
        if account is None:
            return GetRewardsReply()
        owned = dict.fromkeys(each.code for each in self._units.owned(account.account))
        return GetRewardsReply(rewards=[self._reward(code) for code in owned])

    def _reward(self, code: str) -> Reward:
        """The game reads only the code, so a reward that left the catalog still counts."""
        platforms = [RewardPlatform(platform_code=PLATFORM, purchased=True)]
        entry = self._rewards.get(code)
        if entry is None:
            return Reward(code=to_wire(code), platforms=platforms)
        return Reward(
            code=code,
            name=to_wire(entry.name),
            description=to_wire(entry.description),
            value=entry.price,
            reward_type_name=to_wire(entry.type_name),
            game_code=to_wire(entry.game_code),
            platforms=platforms,
        )

    @handles(GetActions)
    def actions(self, request: GetActions, caller: Caller) -> GetActionsReply:
        """The account-linking part of the overlay asks this after a new account and after a
        sign-in. All it reads is whether the list is empty: if not, its welcome page speaks of a
        new account and the units that came with it."""
        if not self._new_accounts.take(caller.principal):
            return GetActionsReply()
        return GetActionsReply(actions=self._catalog(done=set()))

    @handles(SetActionCompleted)
    def complete_one(self, request: SetActionCompleted, caller: Caller) -> SetActionCompletedReply:
        """The game says that the player just did this, so the reply says so in any case."""
        code = request.action_code
        entry = self._actions.get(code)
        if entry is None:
            return SetActionCompletedReply(action=Action(code=code, platforms=_platforms(True)))
        self._store([entry], caller, SetActionCompleted)
        return SetActionCompletedReply(action=_action(entry, True))

    @handles(SetActionsCompleted)
    def complete_all(
        self, request: SetActionsCompleted, caller: Caller
    ) -> SetActionsCompletedReply:
        """The game sends all that the player ever did, at each start. What an earlier call could
        not store is made up for here."""
        reported = set(request.action_codes)
        entries = [entry for code, entry in self._actions.items() if code in reported]
        done = self._store(entries, caller, SetActionsCompleted)
        return SetActionsCompletedReply(actions=self._catalog(done))

    def _store(
        self, entries: Sequence[CatalogAction], caller: Caller, call: type[Request]
    ) -> set[str]:
        """Pays for those that are new. The codes of all that the account is known to have done.

        A player without an account has done nothing yet.
        """
        done: set[str] = set()
        try:
            account = self._accounts.of_player(caller.principal)
            if account is None:
                return done
            # Read first: most reports hold nothing new, and then nothing needs to be written.
            done |= self._units.completed(account.account)
            for entry in entries:
                if entry.code in done:
                    continue
                new = self._units.complete(account.account, entry.code, entry.award)
                done.add(entry.code)
                if new:
                    _log.info(
                        "account.action_completed",
                        "completed Uplay action {action}, which earned {units} units for the "
                        "Ubisoft account {account}",
                        who=caller.who,
                        action=entry.code,
                        units=entry.award,
                        account=account.account,
                    )
        except StorageError as error:
            self._failures.log(call.__name__, caller, error)
        return done

    def _catalog(self, done: set[str]) -> list[Action]:
        return [_action(entry, code in done) for code, entry in self._actions.items()]

    @handles(GetUserToken)
    def user_token(self, request: GetUserToken, caller: Caller) -> GetUserTokenReply:
        """The overlay sends the token with its web requests. It ends with this connection.

        Only a registered player gets one, which the pseudo-user of telemetry never is.
        """
        player = caller.player
        if (
            player is None
            or player.principal != caller.principal
            or player.principal < FIRST_PRINCIPAL
        ):
            return GetUserTokenReply()
        token = self._tokens.give(caller.connection, caller.principal)
        if _overlay_log.enabled(logging.INFO) and self._token_events.allows(time.monotonic()):
            _overlay_log.info(
                "overlay.token_given",
                "the Uplay overlay got the token {token_label}",
                who=caller.who,
                token_label=label(token),
            )
        return GetUserTokenReply(token=token)


def _log_tokens_left_out(count: int) -> None:
    _overlay_log.warning(
        "overlay.events_left_out",
        "{count} more {kind} left out",
        kind="overlay.token_given",
        count=count,
    )


def _action(entry: CatalogAction, completed: bool) -> Action:
    return Action(
        code=entry.code,
        name=to_wire(entry.name),
        description=to_wire(entry.description),
        value=entry.award,
        game_code=to_wire(entry.game_code),
        platforms=_platforms(completed),
    )


def _platforms(completed: bool) -> list[ActionPlatform]:
    return [ActionPlatform(platform_code=PLATFORM, completed=completed)]
