"""Protocol 0x79: the link of a save to Project Legacy, which only the single-player game uses.

The game asks for one value after the other, and an error ends that. So no call is ever refused.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from acb.log import EventLog
from acb.messages.game_profile import (
    ACPLAssassin,
    GetACPLAssassins,
    GetACPLAssassinsReply,
    GetACPLCash,
    GetACPLCashReply,
    GetACPLCollections,
    GetACPLCollectionsReply,
    GetACPLContracts,
    GetACPLContractsReply,
    GetACPLLandmarks,
    GetACPLLandmarksReply,
    RegisterSaveGame,
    RegisterSaveGameReply,
    UpdateAssassins,
    UpdateAssassinsReply,
    UpdateContracts,
    UpdateContractsReply,
    UpdateSaveGame,
    UpdateSaveGameReply,
)
from acb.rmc import Reply, Request
from acb.services.caller import Caller
from acb.services.dispatcher import CallRefused, Service, handles

_log = EventLog("player")

_MOST_RECRUITS = 50  # that one event names. The game has far fewer


@dataclass(frozen=True)
class ProjectLegacy:
    """What every player is told to have earned in Project Legacy, a Facebook game that is gone.

    Each figure is a total: the game acts only on the rise over the one in the save.
    """

    save_id: int = 1  # any but 0
    cash: int = 0
    #: Above 0 the game gives both capes, and nothing can take them back.
    collections: int = 0
    landmarks: int = 0  # a bit for each of 13
    contracts: int = 0  # a bit for each of 25
    #: The experience of recruits by their ids.
    assassins: Mapping[int, int] = field(default_factory=dict)


class ProjectLegacyService(Service):
    def __init__(self, settings: ProjectLegacy) -> None:
        self._link = RegisterSaveGameReply(sgid=settings.save_id)
        self._cash = GetACPLCashReply(cash=settings.cash)
        self._collections = GetACPLCollectionsReply(collections=settings.collections)
        self._landmarks = GetACPLLandmarksReply(landmarks=settings.landmarks)
        self._contracts = GetACPLContractsReply(contracts=settings.contracts)
        self._assassins = GetACPLAssassinsReply(
            assassins=[ACPLAssassin(id=id, xp=xp) for id, xp in settings.assassins.items()]
        )
        replies: dict[type[Request], Reply | CallRefused] = {
            RegisterSaveGame: self._link,
            GetACPLCash: self._cash,
            GetACPLCollections: self._collections,
            GetACPLLandmarks: self._landmarks,
            GetACPLContracts: self._contracts,
            GetACPLAssassins: self._assassins,
            UpdateAssassins: UpdateAssassinsReply(),
            UpdateContracts: UpdateContractsReply(),
            UpdateSaveGame: UpdateSaveGameReply(),
        }
        # Of the instance and not of the class, as the settings are in them.
        self.if_unreadable = replies  # type: ignore[misc]
        self.if_handler_fails = replies  # type: ignore[misc]
        self.if_not_vouched = replies  # type: ignore[misc]

    @handles(RegisterSaveGame)
    def register_save(self, request: RegisterSaveGame, caller: Caller) -> RegisterSaveGameReply:
        return self._link

    @handles(GetACPLCash)
    def cash(self, request: GetACPLCash, caller: Caller) -> GetACPLCashReply:
        return self._cash

    @handles(GetACPLCollections)
    def collections(self, request: GetACPLCollections, caller: Caller) -> GetACPLCollectionsReply:
        return self._collections

    @handles(GetACPLLandmarks)
    def landmarks(self, request: GetACPLLandmarks, caller: Caller) -> GetACPLLandmarksReply:
        return self._landmarks

    @handles(GetACPLContracts)
    def contracts(self, request: GetACPLContracts, caller: Caller) -> GetACPLContractsReply:
        return self._contracts

    @handles(GetACPLAssassins)
    def assassins(self, request: GetACPLAssassins, caller: Caller) -> GetACPLAssassinsReply:
        return self._assassins

    @handles(UpdateAssassins)
    def report_recruits(self, request: UpdateAssassins, caller: Caller) -> UpdateAssassinsReply:
        """The only source of the ids that the setting `assassins` takes."""
        _log.info(
            "player.recruits_reported",
            "has {count} recruits in the single-player game: {recruits}",
            who=caller.who,
            count=len(request.assassins),
            recruits=[
                f"{each.id} (level {each.level}, {each.xp} xp)"
                for each in request.assassins[:_MOST_RECRUITS]
            ],
        )
        return UpdateAssassinsReply()

    @handles(UpdateContracts)
    def report_contracts(self, request: UpdateContracts, caller: Caller) -> UpdateContractsReply:
        _log.info(
            "player.contracts_reported",
            "has contracts in the single-player game: {unlocked:#x} unlocked, {succeeded:#x} "
            "completed",
            who=caller.who,
            unlocked=request.contracts.contract_unlock,
            succeeded=request.contracts.contract_success,
        )
        return UpdateContractsReply()

    @handles(UpdateSaveGame)
    def report_save(self, request: UpdateSaveGame, caller: Caller) -> UpdateSaveGameReply:
        _log.info(
            "player.save_reported",
            "wrote a linked save of the single-player game, at {save_time}",
            who=caller.who,
            save_time=request.last_save_time,
        )
        return UpdateSaveGameReply()
