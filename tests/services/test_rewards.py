"""Uplay rewards, actions and units, and privileges, as the game asks for them."""

import logging
from collections.abc import Sequence

import pytest
from consoles import Console, Lobby
from server_log import caught

from acb.formats.catalog import Catalog, CatalogAction, CatalogReward
from acb.formats.npticket import Trust
from acb.log import label
from acb.messages.privileges import GetPrivileges, GetPrivilegesReply, Privilege
from acb.messages.ubi_account import (
    CreateAccount,
    CreateAccountReply,
    LinkAccount,
    LinkAccountReply,
    UbiAccount,
)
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
from acb.rmc import Reply, ReplyEnvelope, Request, RequestEnvelope, decode_envelope
from acb.services import Dispatcher
from acb.services.account import NewAccounts
from acb.services.rewards import RewardsService
from acb.storage import StorageError

PASSWORD = "invented1"

CATALOG = Catalog(
    rewards=(
        CatalogReward("ACBREWARD02", "Altaïr's Robes", "Wear them.", 20, "Single Player", "ACB"),
        CatalogReward("ACBREWARD03", "Invented", "Invented.", 40, "Single Player", "ACB"),
    ),
    actions=(
        CatalogAction("1", "Déjà Vu", "Do it again.", 10, "ACB"),
        CatalogAction("2", "Invented", "Invented.", 20, "ACB"),
    ),
)


@pytest.fixture(autouse=True)
def _catalog(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb")
    lobby.serve(catalog=CATALOG)


def wire(text: str) -> str:
    return text.encode().decode("latin-1")


def sign_up(console: Console, number: int = 1) -> int:
    """The number of the new account."""
    form = UbiAccount(
        username=f"testplayer{number}", email=f"player{number}@example.com", password=PASSWORD
    )
    assert console.ask(CreateAccount(account=form), CreateAccountReply).problems == []
    return account_of(console)


def account_of(console: Console) -> int:
    account = console._lobby.database.accounts.of_player(console.principal)
    assert account is not None
    return account.account


def sign_in(console: Console) -> None:
    console.ask(LinkAccount(login="testplayer1", password=PASSWORD), LinkAccountReply)


def rewards(console: Console) -> list[Reward]:
    return console.ask(GetRewards(count=100), GetRewardsReply).rewards


def actions(console: Console) -> list[Action]:
    return console.ask(GetActions(culture_name="en-US"), GetActionsReply).actions


def report(console: Console, codes: Sequence[str]) -> list[Action]:
    request = SetActionsCompleted(action_codes=list(codes), culture_name="en-US")
    return console.ask(request, SetActionsCompletedReply).actions


def earn(console: Console, code: str) -> Action:
    request = SetActionCompleted(action_code=code, culture_name="en-US")
    return console.ask(request, SetActionCompletedReply).action


def catalog_action(number: int, completed: bool) -> Action:
    entry = CATALOG.actions[number - 1]
    return Action(
        code=entry.code,
        name=wire(entry.name),
        description=entry.description,
        value=entry.award,
        game_code="ACB",
        platforms=[ActionPlatform(platform_code="PS3", completed=completed)],
    )


def fail(lobby: Lobby, table: str) -> None:
    lobby.database._connection.execute(
        f"CREATE TRIGGER no_{table} BEFORE INSERT ON {table}"
        " BEGIN SELECT RAISE(ABORT, 'disk I/O error'); END"
    )


def cut_off(lobby: Lobby, request: Request, reply: type[Reply]) -> Reply:
    """The reply to a call whose last byte is missing."""
    body = request.encode()[:-1]
    call = RequestEnvelope(request.protocol, 3, request.method, body).encode()
    answer = lobby.dispatcher.answer(call, lobby.host.caller)
    assert answer is not None
    envelope = decode_envelope(answer)
    assert isinstance(envelope, ReplyEnvelope)
    return reply.decode(envelope.body)


# GetRewards


def test_the_rewards_of_the_account(lobby: Lobby) -> None:
    account = sign_up(lobby.host)
    assert rewards(lobby.host) == []
    lobby.database.units.give(account, "ACBREWARD02", "PS3")
    robes = Reward(
        code="ACBREWARD02",
        name=wire("Altaïr's Robes"),
        description="Wear them.",
        value=20,
        reward_type_name="Single Player",
        game_code="ACB",
        platforms=[RewardPlatform(platform_code="PS3", purchased=True)],
    )
    assert rewards(lobby.host) == [robes]
    assert rewards(lobby.guest) == []
    sign_in(lobby.guest)
    assert rewards(lobby.guest) == [robes]


def test_a_reward_that_the_catalog_lacks_keeps_its_code(lobby: Lobby) -> None:
    lobby.database.units.give(sign_up(lobby.host), "ACBREWARD06", "PS3")
    platforms = [RewardPlatform(platform_code="PS3", purchased=True)]
    assert rewards(lobby.host) == [Reward(code="ACBREWARD06", platforms=platforms)]


def test_rewards_without_the_database_are_none(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    lobby.database.units.give(sign_up(lobby.host), "ACBREWARD02", "PS3")
    lobby.database.close()
    assert rewards(lobby.host) == []
    [failed] = caught(caplog, "server.storage_failed")
    assert failed.fields["call"] == "GetRewards"


def test_rewards_are_no_error_whatever_fails(
    lobby: Lobby, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    lobby.database.units.give(sign_up(lobby.host), "x" * 65535, "PS3")
    assert rewards(lobby.host) == []  # it cannot be encoded

    def broken(account: int) -> None:
        raise RuntimeError("invented")

    monkeypatch.setattr(lobby.database.units, "owned", broken)
    assert rewards(lobby.host) == []
    assert len(caught(caplog, "call.unhandled")) == 2


@pytest.mark.parametrize(
    ("request_", "reply"),
    [
        (GetRewards(), GetRewardsReply()),
        (GetActions(), GetActionsReply()),
        (SetActionsCompleted(), SetActionsCompletedReply()),
        (GetPrivileges(), GetPrivilegesReply()),
    ],
    ids=lambda value: type(value).__name__,
)
def test_what_cannot_be_read_gets_an_empty_list(
    lobby: Lobby, request_: Request, reply: Reply
) -> None:
    assert cut_off(lobby, request_, type(reply)) == reply


# Actions


def test_an_action_is_answered_and_paid(lobby: Lobby) -> None:
    account = sign_up(lobby.host)
    assert earn(lobby.host, "1") == catalog_action(1, True)
    assert lobby.database.units.balance(account) == 20
    assert lobby.database.units.completed(account) == {"1"}


def test_an_unknown_action_is_answered_bare_and_pays_nothing(lobby: Lobby) -> None:
    account = sign_up(lobby.host)
    platforms = [ActionPlatform(platform_code="PS3", completed=True)]
    assert earn(lobby.host, "9") == Action(code="9", platforms=platforms)
    assert report(lobby.host, ["9", ""]) == [catalog_action(1, False), catalog_action(2, False)]
    assert lobby.database.units.balance(account) == 10
    assert lobby.database.units.completed(account) == set()


def test_two_reports_of_an_action_pay_once(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    account = sign_up(lobby.host)
    sign_in(lobby.guest)
    both = [catalog_action(1, False), catalog_action(2, True)]
    assert report(lobby.host, ["2", "2"]) == both
    assert report(lobby.host, ["2"]) == both
    assert report(lobby.guest, ["2"]) == both
    earn(lobby.host, "2")
    assert lobby.database.units.balance(account) == 30
    [event] = caught(caplog, "account.action_completed")
    assert dict(event.fields) == {"action": "2", "units": 20, "account": account}
    assert event.who == lobby.host.caller.who


def test_a_player_without_an_account_is_answered_and_nothing_is_stored(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    assert earn(lobby.host, "1") == catalog_action(1, True)
    assert report(lobby.host, ["1"]) == [catalog_action(1, False), catalog_action(2, False)]
    lobby.guest.caller.principal, lobby.guest.caller.name = 105, "Tracking"
    assert earn(lobby.guest, "1") == catalog_action(1, True)
    assert rewards(lobby.guest) == []
    for table in "done_actions", "ledger":
        assert not lobby.database._connection.execute(f"SELECT * FROM {table}").fetchall()
    assert not caught(caplog, "account.action_completed")
    # The game sends all of them again at its next sign-in.
    account = sign_up(lobby.host)
    assert report(lobby.host, ["1"]) == [catalog_action(1, True), catalog_action(2, False)]
    assert lobby.database.units.balance(account) == 20


def test_actions_are_answered_without_the_database(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    account = sign_up(lobby.host)
    fail(lobby, "ledger")
    assert earn(lobby.host, "1") == catalog_action(1, True)
    assert report(lobby.host, ["1"]) == [catalog_action(1, False), catalog_action(2, False)]
    failed = caught(caplog, "server.storage_failed")
    assert [each.fields["call"] for each in failed] == ["SetActionCompleted", "SetActionsCompleted"]
    assert not caught(caplog, "account.action_completed")
    assert lobby.database.units.completed(account) == set()


# GetActions


def test_the_catalog_comes_once_after_an_account_was_made(lobby: Lobby) -> None:
    assert actions(lobby.host) == []
    sign_up(lobby.host)
    assert actions(lobby.guest) == []
    assert actions(lobby.host) == [catalog_action(1, False), catalog_action(2, False)]
    assert actions(lobby.host) == []


def test_a_sign_in_is_no_new_account(lobby: Lobby) -> None:
    sign_up(lobby.host)
    sign_in(lobby.guest)
    assert actions(lobby.guest) == []


def test_a_refused_account_is_no_new_account(lobby: Lobby) -> None:
    sign_up(lobby.host)
    form = UbiAccount(username="testplayer1", email="player2@example.com", password=PASSWORD)
    assert lobby.guest.ask(CreateAccount(account=form), CreateAccountReply).problems
    assert actions(lobby.guest) == []


def test_the_new_accounts_that_are_remembered_have_a_limit() -> None:
    new = NewAccounts()
    for principal in range(5000):
        new.add(principal)
    assert len(new._principals) == 1000
    assert not new.take(3999)
    assert new.take(4000)
    assert not new.take(4000)
    assert new.take(4999)


# GetUserToken


def token_of(console: Console) -> str:
    text: str = console.ask(GetUserToken(), GetUserTokenReply).token
    return text


def test_the_token_is_that_of_the_connection(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    lobby.host.caller.connection, lobby.guest.caller.connection = 4, 5
    first, other, second = token_of(lobby.host), token_of(lobby.guest), token_of(lobby.host)
    assert lobby.tokens.player(first) is None
    assert lobby.tokens.player(other) == lobby.guest.principal
    assert lobby.tokens.player(second) == lobby.host.principal
    given = caught(caplog, "overlay.token_given")
    assert [dict(event.fields) for event in given] == [
        {"token_label": label(token)} for token in (first, other, second)
    ]
    assert [event.who for event in given[:2]] == [lobby.host.caller.who, lobby.guest.caller.who]
    for token in first, other, second:
        assert token not in caplog.text + repr(given)


@pytest.mark.parametrize("who", ["nobody", "not registered", "another", "Tracking"])
def test_who_is_no_registered_player_gets_an_empty_token(
    lobby: Lobby, caplog: pytest.LogCaptureFixture, who: str
) -> None:
    caller = lobby.host.caller
    match who:
        case "nobody":
            caller.principal = 0
        case "not registered":
            caller.player = None
        case "another":  # who signed in after the registration
            caller.principal = lobby.guest.principal
        case "Tracking":
            caller.principal, caller.name = 105, "Tracking"
            lobby.host.register()
    assert token_of(lobby.host) == ""
    assert not caught(caplog, "overlay.token_given")


def test_the_token_is_empty_and_no_error_whatever_fails(
    lobby: Lobby, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An error would end the start of the overlay."""

    def failing(error: Exception) -> None:
        def give(connection: int, principal: int) -> str:
            raise error

        monkeypatch.setattr(lobby.tokens, "give", give)

    failing(RuntimeError("invented"))
    assert token_of(lobby.host) == ""
    failing(StorageError("invented"))
    assert token_of(lobby.host) == ""
    empty = GetUserTokenReply()
    for replies in (
        RewardsService.if_unreadable,
        RewardsService.if_not_vouched,
        RewardsService.if_storage_fails,
        RewardsService.if_handler_fails,
    ):
        assert replies[GetUserToken] == empty


def test_enforce_gives_a_token_only_to_who_is_vouched_for(lobby: Lobby) -> None:
    service = RewardsService(lobby.database, CATALOG, NewAccounts(), lobby.tokens, lobby.failures)
    lobby.dispatcher = Dispatcher([service], lobby.failures, trust=Trust.ENFORCE)
    assert token_of(lobby.host) == ""
    lobby.host.caller.vouch()
    assert lobby.tokens.player(token_of(lobby.host)) == lobby.host.principal


def test_many_tokens_leave_few_events_and_their_number(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    for _ in range(25):
        assert token_of(lobby.host)
    assert len(caught(caplog, "overlay.token_given")) == 20
    lobby.dispatcher.close()
    [left_out] = caught(caplog, "overlay.events_left_out")
    assert dict(left_out.fields) == {"kind": "overlay.token_given", "count": 5}


def test_every_uplay_call_has_a_handler(lobby: Lobby) -> None:
    for call in GetRewards, GetActions, SetActionCompleted, SetActionsCompleted, GetUserToken:
        assert lobby.dispatcher.handles(call)


def test_without_a_catalog_rewards_keep_their_codes(lobby: Lobby) -> None:
    lobby.database.units.give(sign_up(lobby.host), "ACBREWARD02", "PS3")
    lobby.dispatcher = Dispatcher(
        [RewardsService(lobby.database, Catalog(), NewAccounts(), lobby.tokens, lobby.failures)],
        lobby.failures,
    )
    assert [each.code for each in rewards(lobby.host)] == ["ACBREWARD02"]
    assert report(lobby.host, ["1"]) == []


# Privileges


def test_the_privileges_of_the_player(lobby: Lobby) -> None:
    players = lobby.database.players
    for number in 1008, 1, 77:
        players.grant(lobby.host.principal, number)
    request = GetPrivileges(locale_code="en-US")
    assert lobby.host.ask(request, GetPrivilegesReply).privileges == [
        Privilege(key=1, id=1, description="PLAY_ONLINE"),
        Privilege(key=77, id=77, description="77"),
        Privilege(key=1008, id=1008, description="UPLAY"),
    ]
    assert lobby.guest.ask(request, GetPrivilegesReply).privileges == []


def test_privileges_without_the_database_are_none(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    lobby.database.players.grant(lobby.host.principal, 1)
    lobby.database.close()
    assert lobby.host.ask(GetPrivileges(), GetPrivilegesReply).privileges == []
    assert len(caught(caplog, "server.storage_failed")) == 1


# What a new account gets


def test_a_new_account_gets_units_and_privileges(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    lobby.serve(catalog=CATALOG, sign_up_units=25, granted_privileges=(1004, 1, 1))
    lobby.database.players.grant(lobby.host.principal, 1000)
    account = sign_up(lobby.host)
    assert lobby.database.units.balance(account) == 25
    entries = lobby.database._connection.execute("SELECT kind, note FROM ledger").fetchall()
    assert entries == [("grant", "registration bonus")]
    assert lobby.database.players.privileges(lobby.host.principal) == [1, 1000, 1004]
    sign_in(lobby.guest)
    assert lobby.database.players.privileges(lobby.guest.principal) == []
    [event] = caught(caplog, "account.created")
    assert dict(event.fields) == {"account": account, "units": 25, "privileges": (1004, 1, 1)}


def test_no_units_leave_no_entry(lobby: Lobby) -> None:
    lobby.serve(catalog=CATALOG, sign_up_units=0)
    sign_up(lobby.host)
    assert not lobby.database._connection.execute("SELECT * FROM ledger").fetchall()


def leaves_nothing(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    form = UbiAccount(username="testplayer1", email="player1@example.com", password=PASSWORD)
    reply = lobby.host.ask(CreateAccount(account=form), CreateAccountReply)
    assert [each.code for each in reply.problems] == [1]
    for table in "accounts", "account_links", "ledger", "privileges":
        assert not lobby.database._connection.execute(f"SELECT * FROM {table}").fetchall(), table
    assert not caught(caplog, "account.created")
    assert actions(lobby.host) == []


def test_a_failing_ledger_leaves_no_account(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    fail(lobby, "ledger")
    leaves_nothing(lobby, caplog)


def test_a_failing_privilege_leaves_no_account_and_no_units(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    lobby.serve(catalog=CATALOG, granted_privileges=(1,))
    fail(lobby, "privileges")
    leaves_nothing(lobby, caplog)
