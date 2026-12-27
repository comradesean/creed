"""What the overlay's web service answers, with the test in the place of the event loop."""

import asyncio
import hashlib
import itertools
import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from xml.etree.ElementTree import Element, fromstring

import pytest
from http_client import ask
from server_log import caught
from ubi_accounts import make_account, sign_in

from acb.formats.catalog import Catalog, CatalogAction, CatalogReward, load_catalog
from acb.game import OverlayTokens, account_id
from acb.log import label
from acb.storage import Database, NewAccount, StorageError, hash_password
from acb.web import (
    HttpListener,
    OnLoop,
    OverlayApi,
    OverlayEvents,
    Response,
    WebRequest,
)
from acb.web.on_loop import LoopBusy
from acb.web.overlay_api import refusal

ROOT = Path(__file__).parents[2]
BASE = "/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/XML/"
MENU = "UplayUserId/PS3/ACB/en-US/"
HISTORY = "UplayUserId/History/en-US/"
BUY = "UplayUserId/Rewards/PS3"

#: Those of tests/fixtures/uplay_menu.md, as is all that `shop` stores.
CATALOG = Catalog(
    rewards=(
        CatalogReward(
            "ACBREWARD01",
            "Invented Theme",
            "Look at it.",
            10,
            "Downloadable",
            "AC_BH",
            image="Games/ACB/rewards/one.jpg",
            download="ondisk://media/invented.p3t",
        ),
        CatalogReward("ACBREWARD02", "Robes & <Hoods>", "Wear them.", 20, "Single Player", "AC_BH"),
    ),
    actions=(
        CatalogAction(
            "1", "Déjà Vu", "Do it again.", 30, "AC_BH", image="Games/ACB/actions/one.jpg"
        ),
        CatalogAction("2", "Not Yet", "Do it once.", 40, "AC_BH"),
    ),
)


def purchase(code: str) -> bytes:
    """As the page makes it (docs/mainfeu-map.md, 3.2)."""
    return (
        '<BuyRewardRESTXML xmlns="http://tempuri.org/"><accountType>UplayPoint</accountType>'
        f"<rewardCode>{code}</rewardCode></BuyRewardRESTXML>"
    ).encode()


def edit(values: dict[str, str]) -> tuple[str, bytes]:
    """The path and the body, which the page puts together from texts (docs/uplay.md, "Editing
    the profile")."""
    profile = values.keys() <= {"Quote", "Avatar"}
    item, name = ("UserProfileData", "Field") if profile else ("KeyValuePair", "Key")
    contracts = "http://schemas.datacontract.org/2004/07/Ubisoft.OBD.ProfileServicesFacade"
    fields = "".join(
        f"<{item}><{name}>{key}</{name}><Value>{value}</Value></{item}>"
        for key, value in values.items()
    )
    body = (
        f'<ArrayOf{item} xmlns="{contracts}.DataContracts" xmlns:i="http://tempuri.org">'
        f"{fields}</ArrayOf{item}>"
    )
    return f"UplayUserId/{'Profile' if profile else 'UserInfos'}", body.encode()


class Here(OnLoop):
    """Does the work at once, on the thread of the test."""

    def __init__(self) -> None:
        self.busy = False
        self.calls = 0

    def call[T](self, work: Callable[[], T]) -> T:
        self.calls += 1
        if self.busy:
            raise LoopBusy
        return work()


class Shop:
    """The service, with a player who has an account and a token."""

    def __init__(self, catalog: Catalog = CATALOG) -> None:
        self.database = Database(None)
        self.tokens = OverlayTokens()
        self.loop = Here()
        self.events = OverlayEvents()
        self.serve(catalog)
        self.principal = self.database.players.principal_for("testplayer1")
        self.token = self.tokens.give(1, self.principal)

    def serve(
        self, catalog: Catalog, *, credential_edits: bool = False, loop: OnLoop | None = None
    ) -> None:
        self.api = OverlayApi(
            self.database,
            catalog,
            self.tokens,
            loop or self.loop,
            self.events,
            credential_edits=credential_edits,
        )

    def sign_up(self) -> int:
        new = NewAccount(
            username="testplayer1",
            email="player1@example.com",
            country_code="ca",
            language="en",
            opt_in=True,
        )
        account = make_account(self.database.accounts, new, self.principal, "invented1").account
        self.database._connection.execute(
            "UPDATE accounts SET first_name = 'Zoé', last_name = 'O''Test & <Co>',"
            " quote = 'Nothing is \"true\"', timezone = '0' WHERE account = ?",
            (account,),
        )
        return account

    def ask(
        self,
        path: str,
        token: str | None = None,
        method: str = "GET",
        body: bytes = b"",
        **query: str,
    ) -> Response:
        token = self.token if token is None else token
        return self.api.answer(WebRequest(method, BASE + path, query, body, token))

    def buy(self, code: str = "ACBREWARD02", path: str = BUY, token: str | None = None) -> Response:
        return self.ask(path, token, "POST", purchase(code))

    def edit(self, token: str | None = None, /, **values: str) -> Response:
        """Sends a quote or an avatar to the one call, and all else to the other."""
        path, body = edit(values)
        return self.ask(path, token, "POST", body)

    def accounts(self) -> list[tuple[object, ...]]:
        """All that an edit could change."""
        return self.database._connection.execute("SELECT * FROM accounts").fetchall()

    def written(self) -> list[list[tuple[object, ...]]]:
        """All that a purchase could change."""
        return [
            self.database._connection.execute(f"SELECT * FROM {table}").fetchall()
            for table in ("ledger", "owned_rewards")
        ]

    def document(self, path: str = MENU, token: str | None = None, **query: str) -> Element:
        answer = self.ask(path, token, **query)
        assert answer.status == 200
        assert answer.headers["Content-Type"] == "text/xml; charset=utf-8"
        return fromstring(answer.body)


@pytest.fixture
def shop(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> Iterator[Shop]:
    monkeypatch.setattr("acb.storage.passwords._LOG_N", 4)
    clock = itertools.count(1_700_000_000)
    monkeypatch.setattr("acb.storage.units.time", SimpleNamespace(time=lambda: next(clock)))
    caplog.set_level(logging.DEBUG)
    shop = Shop()
    account = shop.sign_up()
    ledger = shop.database.units
    ledger.credit(account, 10, "registration bonus")
    for at, code in enumerate(("1", "gone"), 1):
        insert_action(shop, account, code, 1_700_000_000 + at)
    ledger.give(account, "ACBREWARD02", "PS3")
    shop.database._connection.execute(
        "INSERT INTO ledger (account, at, delta, kind, code) VALUES (?, 1700000003, -20,"
        " 'reward', 'ACBREWARD02')",
        (account,),
    )
    yield shop
    shop.database.close()


@pytest.fixture
def buyer(shop: Shop) -> Shop:
    """The same player with 30 units and no reward."""
    for table in "ledger", "owned_rewards", "done_actions":
        shop.database._connection.execute(f"DELETE FROM {table}")
    shop.database.units.credit(1, 30, "invented")
    return shop


def insert_action(shop: Shop, account: int, code: str, at: int) -> None:
    connection = shop.database._connection
    connection.execute(
        "INSERT INTO done_actions (account, code, completed) VALUES (?, ?, ?)", (account, code, at)
    )
    connection.execute(
        "INSERT INTO ledger (account, at, delta, kind, code) VALUES (?, ?, 30, 'action', ?)",
        (account, at, code),
    )


def listed(element: Element) -> list[tuple[str, str]]:
    """Every element with its text, in order. The path of each tells its depth."""

    def walk(each: Element, above: str) -> Iterator[tuple[str, str]]:
        path = f"{above}/{each.tag}"
        yield path, each.text or ""
        for child in each:
            yield from walk(child, path)

    return list(walk(element, ""))


def fields(root: Element, path: str) -> list[str]:
    return [each.text or "" for each in root.findall(path)]


def codes(root: Element) -> list[str]:
    return [each[0].text or "" for each in root]


def fail(*args: object) -> None:
    raise StorageError("invented")


# The menu


def test_the_menu_equals_the_go_menu(shop: Shop) -> None:
    """tests/fixtures/uplay_menu.md tells how that was made."""
    fixture = (ROOT / "tests" / "fixtures" / "uplay_menu.xml").read_bytes()
    assert listed(shop.document()) == listed(fromstring(fixture))


@pytest.mark.parametrize("what", ["token", "account", "database", "loop", "catalog"])
def test_the_menu_is_complete_without(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, what: str
) -> None:
    whole = {path for path, _ in listed(shop.document())}
    caplog.clear()
    token = shop.token
    match what:
        case "token":
            token = "invented"
        case "account":
            shop.database._connection.execute("DELETE FROM account_links")
        case "database":
            monkeypatch.setattr(shop.database.units, "balance", fail)
        case "loop":
            shop.loop.busy = True
        case "catalog":
            shop.serve(Catalog())
    root = shop.document(token=token)
    names = {path for path, _ in listed(root)}
    lists = "/UplayBootstrap/Actions/", "/UplayBootstrap/Rewards/"
    of_history = "/UplayBootstrap/History/"
    if what == "catalog":
        assert names == {path for path in whole if not path.startswith(lists)}
        assert fields(root, "AccountBalance") == ["50"]
    else:
        assert names == {path for path in whole if not path.startswith(of_history)}
        assert fields(root, "AccountBalance") == ["0"]
        assert "true" not in fields(root, "Rewards/Reward/Platforms/*/Purchased")
        user = [(each.tag, each.text) for each in root.iterfind("User/*") if each.text]
        assert user == [
            ("Id", str(shop.principal) if what == "account" else "0"),
            ("CountryCode", "US"),
            ("IsUplayUser", "true"),
            ("OptInUbisoft", "false"),
            ("OptInThirdParty", "false"),
        ]
        assert fields(root, "User/Profile/UserProfileData/Value") == ["", "", ""]
    [opened] = caught(caplog, "overlay.opened")
    known, reason = {
        "token": (False, "no valid token of this player"),
        "account": (True, "without a Ubisoft account"),
        "database": (False, "the database failed"),
        "loop": (False, "the server was too busy"),
        "catalog": (True, "with a Ubisoft account"),
    }[what]
    assert dict(opened.fields) == {
        "token_label": label(token),
        "player_known": known,
        "reason": reason,
    }
    failed = [dict(event.fields) for event in caught(caplog, "overlay.storage_failed")]
    assert failed == ([{"call": "menu", "reason": "invented"}] if what == "database" else [])


def test_an_account_without_a_country_has_one_in_the_menu(shop: Shop) -> None:
    """The overlay looks up a text by it."""
    assert fields(shop.document(), "User/CountryCode") == ["CA"]
    shop.database._connection.execute("UPDATE accounts SET country_code = ''")
    assert fields(shop.document(), "User/CountryCode") == ["US"]


def test_the_requested_game_code_is_everywhere(shop: Shop) -> None:
    root = shop.document("UplayUserId/PS3/Other-Game_2/fr-FR")
    for path, number in {
        "UplayGames/Game/Code": 1,
        "Games/Game/Code": 1,
        "Actions/Achievement/GameCode": 2,
        "Rewards/Reward/GameCode": 2,
    }.items():
        assert fields(root, path) == ["Other-Game_2"] * number
    assert fields(root, "History/UserHistory/GameCode") == ["Other-Game_2"] * 3 + ["UPLAY"]


def test_no_code_is_empty(shop: Shop) -> None:
    found = [text for path, text in listed(shop.document()) if path.endswith("Code")]
    assert len(found) > 20
    assert all(found)


@pytest.mark.parametrize("game", ["", " ", "\x00"])
def test_a_menu_for_no_game_is_unknown(shop: Shop, game: str) -> None:
    assert shop.ask(f"UplayUserId/PS3/{game}/en-US").status == 404


def test_only_ondisk_rewards_are_downloads(shop: Shop) -> None:
    shop.serve(load_catalog(ROOT / "runtime" / "assets" / "uplay" / "catalog.json"))
    rewards = shop.document().findall("Rewards/Reward")
    assert len(rewards) == 7
    downloads = [each for each in rewards if each.find("DownloadSpecifications") is not None]
    assert [each.findtext("Code") for each in downloads] == ["ACBREWARD01"]


def test_a_reward_is_owned_for_every_platform_name(shop: Shop) -> None:
    root = shop.document("UplayUserId/ps3/ACB/en-US")
    assert fields(root, "Rewards/Reward/Platforms/*/Purchased") == ["false", "true"]


def test_an_ended_token_has_no_player(shop: Shop) -> None:
    shop.tokens.end(1)
    assert fields(shop.document(), "User/Id") == ["0"]
    assert shop.ask(HISTORY).status == 403


# Who asks


def test_the_own_account_id_may_stand_in_the_path(shop: Shop) -> None:
    own = account_id(shop.principal)
    for user in own, own.upper():
        assert fields(shop.document(f"{user}/PS3/ACB/en-US"), "User/Id") == ["65536"]
        assert len(shop.document(f"{user}/History/en-US")) == 4


def test_another_players_id_is_refused(shop: Shop, caplog: pytest.LogCaptureFixture) -> None:
    other = account_id(shop.principal + 1)
    root = shop.document(f"{other}/PS3/ACB/en-US/")
    assert fields(root, "User/Id") + fields(root, "AccountBalance") == ["0", "0"]
    [opened] = caught(caplog, "overlay.opened")
    assert opened.fields["player_known"] is False
    answer = shop.ask(f"{other}/History/en-US/")
    assert (answer.status, answer.body) == (403, refusal("UbiAccountNotFound").body)
    [refused] = caught(caplog, "overlay.refused")
    assert dict(refused.fields) == {
        "token_label": label(shop.token),
        "call": "History",
        "reason": "no valid token of this player",
    }


# The history


def test_the_history_has_every_kind(shop: Shop) -> None:
    root = shop.document(HISTORY, pCode="PS3")
    assert codes(root) == ["ACBREWARD02", "gone", "1", "UPLAYGRANT1"]
    assert [entry[6].text for entry in root] == ["Reward", "Achievement", "Achievement", "Grant"]
    assert [entry[7].text for entry in root] == ["-20", "30", "30", "10"]


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ({"max": "1", "start": "1"}, ["gone"]),
        ({"max": "0"}, []),
        ({"max": "2", "start": ""}, ["ACBREWARD02", "gone"]),
        ({"start": "3"}, ["UPLAYGRANT1"]),
        ({"start": "9" * 9}, []),
        ({"max": "-1"}, None),
        ({"max": "x", "start": "x"}, None),
        ({"max": "501"}, None),
        ({"max": "²", "start": "9" * 5000}, None),
    ],
)
def test_a_part_of_the_history(shop: Shop, query: dict[str, str], found: list[str] | None) -> None:
    everything = ["ACBREWARD02", "gone", "1", "UPLAYGRANT1"]
    assert codes(shop.document(HISTORY, **query)) == (everything if found is None else found)


def test_the_history_ends_after_500_entries(shop: Shop) -> None:
    for _ in range(500):
        shop.database.units.credit(1, 1, "")
    for most in "500", "501", "-1":
        assert len(shop.document(HISTORY, max=most)) == 500
    assert len(shop.document(HISTORY, start="500")) == 4


def test_a_player_without_an_account_has_no_history(shop: Shop) -> None:
    shop.database._connection.execute("DELETE FROM account_links")
    assert codes(shop.document(HISTORY)) == []


def test_a_history_that_cannot_be_read_is_refused(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    shop.loop.busy = True
    refused = refusal("LspError", 503)
    answer = shop.ask(HISTORY)
    assert (answer, answer.failed) == (refused, False)
    [busy] = caught(caplog)
    assert (busy.name, busy.fields["call"]) == ("overlay.refused", "History")
    shop.loop.busy = False
    monkeypatch.setattr(shop.database.units, "entries", fail)
    answer = shop.ask(HISTORY)
    assert (answer, answer.failed) == (refused, True)
    [failed] = caught(caplog, "overlay.storage_failed")
    assert dict(failed.fields) == {"call": "History", "reason": "invented"}


# Buying


def balance_in(answer: Response) -> str | None:
    assert answer.status == 200
    assert answer.headers["Content-Type"] == "text/xml; charset=utf-8"
    root = fromstring(answer.body)
    assert root.tag == "{http://schemas.microsoft.com/2003/10/Serialization/}decimal"
    return root.text


def test_a_purchase_charges_once(buyer: Shop, caplog: pytest.LogCaptureFixture) -> None:
    for _ in range(2):
        assert balance_in(buyer.buy()) == "10"
    ledger, owned = buyer.written()
    assert [row[3:6] for row in ledger[1:]] == [(-20, "reward", "ACBREWARD02")]
    assert [row[1:3] for row in owned] == [("ACBREWARD02", "PS3")]
    [bought] = caught(caplog, "overlay.reward_bought")
    assert dict(bought.fields) == {
        "token_label": label(buyer.token),
        "reward": "ACBREWARD02",
        "price": 20,
        "balance": 10,
        "account": 1,
    }
    assert not caught(caplog, "overlay.refused")
    root = buyer.document()
    assert fields(root, "AccountBalance") == ["10"]
    assert fields(root, "Rewards/Reward/Platforms/*/Purchased") == ["false", "true"]
    assert codes(buyer.document(HISTORY))[0] == "ACBREWARD02"


def test_the_last_units_can_be_spent(buyer: Shop) -> None:
    buyer.database.units.credit(1, -10, "")
    assert balance_in(buyer.buy()) == "0"


def test_the_price_is_that_of_the_catalog(buyer: Shop) -> None:
    body = purchase("ACBREWARD02").replace(b"<accountType>", b"<Value>1</Value><accountType>")
    assert balance_in(buyer.ask(BUY, None, "POST", body, Value="1", price="1")) == "10"


@pytest.mark.parametrize("path", ["uplayuserid/rewards/ps3/", "UPLAYUSERID/REWARDS/PS3"])
def test_a_purchase_is_found_in_any_case(buyer: Shop, path: str) -> None:
    assert balance_in(buyer.buy(path=path)) == "10"
    assert buyer.database.units.owned(1)[0].platform == "PS3"


def test_owned_under_another_platform_costs_nothing(
    buyer: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    buyer.database.units.give(1, "ACBREWARD02", "PC")
    before = buyer.written()
    assert balance_in(buyer.buy()) == "30"
    assert buyer.written() == before
    assert not caught(caplog)


@pytest.mark.parametrize(
    ("case", "status", "name", "reason"),
    [
        ("no token", 403, "UbiAccountNotFound", "no valid token of this player"),
        ("ended token", 403, "UbiAccountNotFound", "no valid token of this player"),
        ("other player", 403, "UbiAccountNotFound", "no valid token of this player"),
        ("no account", 403, "UbiAccountNotFound", "without a Ubisoft account"),
        ("unknown reward", 404, "InvalidParameter", "an unknown reward"),
        ("other platform", 404, "InvalidParameter", "another platform"),
        ("too few units", 402, "InvalidParameter", "too few units"),
        ("no code", 400, "InvalidParameter", "no code of a reward"),
        ("no XML", 400, "InvalidParameter", "it is no XML that can be read"),
        ("document type", 400, "InvalidParameter", "it has a document type"),
        ("busy", 503, "LspError", "the server was too busy"),
    ],
)
def test_a_purchase_is_refused(
    buyer: Shop,
    caplog: pytest.LogCaptureFixture,
    case: str,
    status: int,
    name: str,
    reason: str,
) -> None:
    token, path, body = buyer.token, BUY, purchase("ACBREWARD02")
    match case:
        case "no token":
            token = ""
        case "ended token":
            buyer.tokens.end(1)
        case "other player":
            path = f"{account_id(buyer.principal + 1)}/Rewards/PS3"
        case "no account":
            buyer.database._connection.execute("DELETE FROM account_links")
        case "unknown reward":
            body = purchase("Secret")
        case "other platform":
            path = "UplayUserId/Rewards/Secret"
        case "too few units":
            buyer.database.units.credit(1, -11, "")
        case "no code":
            body = b"<Secret/>"
        case "no XML":
            body = b"rewardCode=Secret"
        case "document type":
            body = b"<!DOCTYPE Secret>" + body
        case "busy":
            buyer.loop.busy = True
    before = buyer.written()
    answer = buyer.ask(path, token, "POST", body)
    assert answer == refusal(name, status)
    root = fromstring(answer.body)
    assert (root.findtext("FaultNum"), root.findtext("FaultDesc")) == ("26", f"Uplay: {name}")
    assert buyer.written() == before
    [refused] = caught(caplog)
    assert (refused.name, dict(refused.fields)) == (
        "overlay.refused",
        {"token_label": label(token), "call": "BuyReward", "reason": reason},
    )
    assert "Secret" not in str(refused) + repr(refused)


@pytest.mark.parametrize("statement", ["ledger", "owned_rewards", "balance", "commit"])
def test_a_database_that_fails_leaves_no_half_purchase(
    buyer: Shop,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    statement: str,
) -> None:
    connection, units = buyer.database._connection, buyer.database.units
    before = buyer.written()
    with monkeypatch.context() as patch:
        if statement == "balance":  # the new one, after the charge
            read = units.balance

            def balance(account: int) -> int:
                if units.owned(account):
                    raise StorageError("invented")
                return read(account)

            patch.setattr(units, "balance", balance)
        elif statement == "commit":
            execute = connection.execute
            patch.setattr(
                connection,
                "execute",
                lambda sql, *values: fail() if sql == "COMMIT" else execute(sql, *values),
            )
        else:
            connection.execute(
                f"CREATE TRIGGER broken AFTER INSERT ON {statement}"
                " BEGIN SELECT RAISE(ABORT, 'invented'); END"
            )
        assert buyer.buy() == refusal("LspError", 503)
    assert buyer.written() == before
    [failed] = caught(caplog)
    assert (failed.name, dict(failed.fields)) == (
        "overlay.storage_failed",
        {"call": "BuyReward", "reason": "invented"},
    )
    connection.execute("DROP TRIGGER IF EXISTS broken")
    assert balance_in(buyer.buy()) == "10"


def test_a_purchase_that_was_too_late_never_charges(buyer: Shop) -> None:
    loop = asyncio.new_event_loop()
    try:
        buyer.serve(CATALOG, loop=OnLoop(loop, 0.01))
        before = buyer.written()
        assert buyer.buy() == refusal("LspError", 503)  # as nobody runs the loop
        loop.run_until_complete(asyncio.sleep(0.01))
        assert buyer.written() == before
    finally:
        loop.close()


def test_refusals_do_not_hide_a_purchase(buyer: Shop, caplog: pytest.LogCaptureFixture) -> None:
    for _ in range(25):
        buyer.buy(token="")
    buyer.buy()
    assert len(caught(caplog, "overlay.refused")) == 20
    assert len(caught(caplog, "overlay.reward_bought")) == 1
    for code in range(22):
        buyer.serve(Catalog((replace(CATALOG.rewards[0], code=f"INVENTED{code}", price=0),)))
        assert buyer.buy(f"INVENTED{code}").status == 200
    assert len(caught(caplog, "overlay.reward_bought")) == 20
    buyer.events.close()
    left_out = [dict(event.fields) for event in caught(caplog, "overlay.events_left_out")]
    assert sorted(left_out, key=lambda each: str(each["kind"])) == [
        {"kind": "overlay.refused", "count": 5},
        {"kind": "overlay.reward_bought", "count": 3},
    ]


# Editing the profile

DONE = b"<?xml version='1.0' encoding='utf-8'?>\n<int>1</int>"


@pytest.fixture
def editor(shop: Shop) -> Shop:
    """The same player on a server with `credential_edits`, and a second with an account."""
    shop.serve(CATALOG, credential_edits=True)
    second = shop.database.players.principal_for("testplayer2")
    other = NewAccount("testplayer2", "player2@example.com")
    make_account(shop.database.accounts, other, second, "invented2")
    return shop


def lock(shop: Shop) -> None:
    shop.database._connection.execute("UPDATE accounts SET password = NULL WHERE account = 1")


def signs_in(shop: Shop, password: str) -> bool:
    accounts = shop.database.accounts
    return sign_in(accounts, "testplayer1", password, shop.principal) is not None


@pytest.mark.parametrize(
    ("name", "sent", "path", "shown"),
    [
        ("Quote", "Requiescat%20in%20pace", 'Profile/UserProfileData[Field="quote"]/Value', None),
        ("Avatar", "12", 'Profile/UserProfileData[Field="avatar"]/Value', None),
        ("FirstName", "Zo%C3%A9", "FirstName", None),
        ("LastName", "O%27Test", "LastName", None),
        ("DateOfBirth", "03-02-1990", "BirthDate", "1990-02-03T00:00:00"),
        ("BirthDate", "4-2-1990", "BirthDate", "1990-02-04T00:00:00"),
        ("Gender", "F", "Gender", None),
        ("OptInUbisoft", "false", "OptInUbisoft", None),
        ("OptInThirdParty", "true", "OptInThirdParty", None),
        ("Email", "player3@example.com", "Email", None),
    ],
)
def test_an_edit_is_shown_in_the_next_menu(
    editor: Shop,
    caplog: pytest.LogCaptureFixture,
    name: str,
    sent: str,
    path: str,
    shown: str | None,
) -> None:
    before = editor.accounts()
    answer = editor.edit(**{name: sent})
    assert (answer.status, answer.body) == (200, DONE)
    assert answer.headers["Content-Type"] == "text/xml; charset=utf-8"
    assert fields(editor.document(), f"User/{path}") == [shown or sent]
    assert editor.accounts()[0] != before[0]
    assert editor.accounts()[1:] == before[1:]
    column = {
        "FirstName": "first_name",
        "LastName": "last_name",
        "DateOfBirth": "date_of_birth",
        "BirthDate": "date_of_birth",
        "OptInUbisoft": "opt_in",
        "OptInThirdParty": "third_party_opt_in",
    }.get(name, name.lower())
    [changed] = [each for each in caught(caplog) if each.name != "overlay.opened"]
    kind = "credentials" if name == "Email" else "profile"
    assert (changed.name, dict(changed.fields)) == (
        f"overlay.{kind}_changed",
        {"token_label": label(editor.token), "fields": (column,), "account": 1},
    )


def test_a_form_is_stored_as_a_whole(editor: Shop, caplog: pytest.LogCaptureFixture) -> None:
    answer = editor.edit(FirstName="Ana", LastName="", Email="player3@example.com", Password="new1")
    assert answer.body == DONE
    account = editor.database.accounts.of_player(editor.principal)
    assert account is not None
    assert (account.first_name, account.last_name, account.email) == (
        "Ana",
        "",
        "player3@example.com",
    )
    assert signs_in(editor, "new1")
    assert [(event.name, event.fields["fields"]) for event in caught(caplog)] == [
        ("overlay.profile_changed", ("first_name", "last_name")),
        ("overlay.credentials_changed", ("email", "password")),
    ]
    levels = [record.levelname for record in caplog.records]
    assert levels == ["INFO", "WARNING"]


@pytest.mark.parametrize(
    ("values", "status", "name", "reason"),
    [
        ({"Quote": "Secret" * 5, "Avatar": "1"}, 400, "UseOfRestrictedWord", "a text is too long"),
        ({"Avatar": "Secret", "Quote": "x"}, 400, "InvalidParameter", "a value is not of its kind"),
        (
            {"FirstName": "Secret", "Email": " Player2@Example.com"},
            400,
            "EmailNotAvailable",
            "the e-mail address of another account",
        ),
        (
            {"FirstName": "Secret", "Email": "player2@example.com", "Password": "invented3"},
            400,
            "EmailNotAvailable",
            "the e-mail address of another account",
        ),
        (
            {"FirstName": "Secret", "Email": "Secret"},
            400,
            "InvalidParameter",
            "no e-mail address",
        ),
        (
            {"FirstName": "Secret", "Password": "Secret"},
            400,
            "PasswordWrongFormat",
            "a password against the rules",
        ),
        (
            {"FirstName": "Secret", "Password": "Secret-Secret-123"},
            400,
            "PasswordWrongFormat",
            "a password against the rules",
        ),
        (
            {"FirstName": "Secret", "Email": f"{'Secret' * 41}@example.com"},
            400,
            "InvalidParameter",
            "no e-mail address",
        ),
        (
            {"FirstName": "Secret", "Password": ""},
            400,
            "PasswordWrongFormat",
            "a password against the rules",
        ),
        (
            {"FirstName": "Secret", "Password": "my-TestPlayer1"},
            400,
            "PasswordWithinUsername",
            "a password against the rules",
        ),
        ({"FirstName": "<Secret>"}, 400, "InvalidParameter", "it is no XML that can be read"),
    ],
)
def test_a_refused_field_stores_nothing(
    editor: Shop,
    caplog: pytest.LogCaptureFixture,
    values: dict[str, str],
    status: int,
    name: str,
    reason: str,
) -> None:
    before = editor.accounts()
    assert editor.edit(**values) == refusal(name, status)
    assert editor.accounts() == before
    call = "Profile" if "Avatar" in values else "UserInfos"
    [refused] = caught(caplog)
    assert (refused.name, dict(refused.fields)) == (
        "overlay.refused",
        {"token_label": label(editor.token), "call": call, "reason": reason},
    )


@pytest.mark.parametrize("case", ["no token", "ended token", "other player", "no account", "busy"])
@pytest.mark.parametrize("values", [{"Quote": "x"}, {"Password": "invented3"}], ids=["one", "two"])
def test_an_edit_of_who_is_not_known_stores_nothing(
    editor: Shop, case: str, values: dict[str, str]
) -> None:
    path, body = edit(values)
    token, expected = editor.token, refusal("UbiAccountNotFound", 403)
    match case:
        case "no token":
            token = ""
        case "ended token":
            editor.tokens.end(1)
        case "other player":
            path = path.replace("UplayUserId", account_id(editor.principal + 1))
        case "no account":
            editor.database._connection.execute("DELETE FROM account_links")
        case "busy":
            editor.loop.busy = True
            expected = refusal("LspError", 503)
    before = editor.accounts()
    assert editor.ask(path, token, "POST", body) == expected
    assert editor.accounts() == before


@pytest.mark.parametrize("field", ["Password", "Email"])
def test_credentials_are_refused_by_default(
    shop: Shop, caplog: pytest.LogCaptureFixture, field: str
) -> None:
    before = shop.accounts()
    value = {"Password": "invented3", "Email": "player3@example.com"}[field]
    assert shop.edit(FirstName="Ana", **{field: value}) == refusal("NoPrivilege", 400)
    assert shop.accounts() == before
    [refused] = caught(caplog)
    assert refused.fields["reason"] == "uplay.credential_edits is false"


@pytest.mark.parametrize("field", ["Password", "Email"])
def test_a_locked_account_stays_locked(
    editor: Shop, caplog: pytest.LogCaptureFixture, field: str
) -> None:
    lock(editor)
    before = editor.accounts()
    value = {"Password": "invented3", "Email": "player3@example.com"}[field]
    assert editor.edit(FirstName="Ana", **{field: value}) == refusal("NoPrivilege", 400)
    assert editor.accounts() == before
    [refused] = caught(caplog)
    assert refused.fields["reason"] == "the account is locked"
    assert editor.edit(FirstName="Ana").body == DONE
    [account] = [each for each in editor.database.accounts.all() if each.account == 1]
    assert (account.first_name, account.locked) == ("Ana", True)


def test_the_own_address_is_no_change(shop: Shop, caplog: pytest.LogCaptureFixture) -> None:
    lock(shop)
    before = shop.accounts()
    assert shop.edit(Email=" PLAYER1@example.com").body == DONE
    assert shop.accounts() == before
    assert not caught(caplog)
    assert shop.edit(Email="player1@example.com", FirstName="Ana").body == DONE
    [changed] = caught(caplog)
    assert (changed.name, changed.fields["fields"]) == ("overlay.profile_changed", ("first_name",))


def test_unknown_fields_are_left_out_and_named(
    shop: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    long = "a" * 50
    answer = shop.edit(
        FirstName="Ana", DateOfBirth="Secret", OldPassword="Secret", **{long: "Secret", "é": ""}
    )
    assert answer.body == DONE
    changed, left_out = caught(caplog)
    assert changed.fields["fields"] == ("first_name",)
    assert (left_out.name, dict(left_out.fields)) == (
        "overlay.fields_left_out",
        {
            "token_label": label(shop.token),
            "fields": ("dateofbirth", "oldpassword", "a" * 40, "?"),
            "count": 4,
            "account": 1,
        },
    )
    caplog.clear()
    assert shop.edit(**{f"x{number}": "" for number in range(80)}).body == DONE
    [left_out] = caught(caplog)
    assert left_out.fields["fields"] == tuple(f"x{number}" for number in range(10))
    assert left_out.fields["count"] == 80


@pytest.mark.parametrize(
    "name",
    ["Quote", "Avatar", "FirstName", "LastName", "DateOfBirth", "Gender", "OptInUbisoft"]
    + ["OptInThirdParty", "Email", "Password", "Unknown"],
)
def test_no_value_is_logged(editor: Shop, caplog: pytest.LogCaptureFixture, name: str) -> None:
    marker = "Marker7@example.com"
    for allowed in True, False:
        editor.serve(CATALOG, credential_edits=allowed)
        for value in marker, marker * 5, f"{marker}\n{marker}", f"<{marker}":
            editor.edit(**{name: value})
    assert caught(caplog)
    for record in caplog.records:
        shown = record.getMessage() + repr(getattr(record.msg, "fields", ""))
        assert "Marker7" not in shown


def test_an_edit_that_the_database_does_not_take_is_refused(
    editor: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    connection = editor.database._connection
    connection.execute(
        "CREATE TRIGGER broken AFTER UPDATE ON accounts BEGIN SELECT RAISE(ABORT, 'invented'); END"
    )
    before = editor.accounts()
    assert editor.edit(Email="player3@example.com", Password="new1") == refusal("LspError", 503)
    assert editor.accounts() == before
    [failed] = caught(caplog)
    assert (failed.name, dict(failed.fields)) == (
        "overlay.storage_failed",
        {"call": "UserInfos", "reason": "invented"},
    )


@pytest.mark.parametrize(
    ("meanwhile", "expected"),
    [
        ("token ended", refusal("UbiAccountNotFound", 403)),
        ("signed out", refusal("UbiAccountNotFound", 403)),
        ("other account", refusal("UbiAccountNotFound", 403)),
        ("locked", refusal("NoPrivilege", 400)),
        ("address taken", refusal("EmailNotAvailable", 400)),
        ("busy", refusal("LspError", 503)),
        ("nothing", Response(200, DONE, refusal("").headers)),
    ],
)
def test_all_is_checked_again_after_the_hash(
    editor: Shop, monkeypatch: pytest.MonkeyPatch, meanwhile: str, expected: Response
) -> None:
    execute = editor.database._connection.execute
    before: list[tuple[object, ...]] = []

    def hashing(password: str) -> str:
        match meanwhile:
            case "token ended":
                editor.tokens.end(1)
            case "signed out":
                execute("DELETE FROM account_links WHERE account = 1")
            case "other account":
                execute("UPDATE account_links SET account = 2")
            case "locked":
                lock(editor)
            case "address taken":
                execute("UPDATE accounts SET email_key = 'player3@example.com' WHERE account = 2")
            case "busy":
                editor.loop.busy = True
        before[:] = editor.accounts()
        return hash_password(password)

    monkeypatch.setattr("acb.web.overlay_api.hash_password", hashing)
    assert editor.edit(Email="player3@example.com", Password="new1") == expected
    assert (editor.accounts() == before) == (meanwhile != "nothing")


def test_only_so_many_passwords_are_hashed_at_once(
    editor: Shop, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """From within one hash come the requests that would need another at the same time."""
    accounts, players = editor.database.accounts, editor.database.players
    third = players.principal_for("testplayer3")
    new = NewAccount("testplayer3", "player3@example.com")
    make_account(accounts, new, third, "invented3")
    tokens = [
        editor.token,
        editor.tokens.give(2, players.principal_for("testplayer2")),
        editor.tokens.give(3, third),
    ]
    inside: list[int] = []

    def nested(password: str) -> str:
        # The second account gets its turn, and the third none while two are at it.
        monkeypatch.setattr("acb.web.overlay_api.hash_password", innermost)
        same = editor.edit(tokens[0], Password="again1")
        other = editor.edit(tokens[1], Password="again1")
        assert not same.failed
        inside.extend((same.status, other.status, editor.edit(tokens[0], FirstName="A").status))
        return hash_password(password)

    def innermost(password: str) -> str:
        inside.append(editor.edit(tokens[2], Password="again1").status)
        return hash_password(password)

    monkeypatch.setattr("acb.web.overlay_api.hash_password", nested)
    assert editor.edit(Password="again2").status == 200
    assert inside == [503, 503, 200, 200]
    reasons = {event.fields["reason"] for event in caught(caplog, "overlay.refused")}
    assert reasons == {"too many new passwords at once"}
    monkeypatch.undo()
    monkeypatch.setattr("acb.storage.passwords._LOG_N", 4)
    assert editor.edit(tokens[2], Password="again3").status == 200  # all places are free again


def test_a_failed_hash_gives_its_place_back(editor: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    def fails(password: str) -> str:
        raise RuntimeError

    with monkeypatch.context() as patch:
        patch.setattr("acb.web.overlay_api.hash_password", fails)
        with pytest.raises(RuntimeError):
            editor.edit(Password="new1")
    assert editor.edit(Password="new1").body == DONE


def test_a_hash_without_memory_is_refused_with_a_body(
    editor: Shop, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fails(*_: object, **__: object) -> bytes:
        raise ValueError("[common libcrypto routines] malloc failure")  # as OpenSSL tells it

    before = editor.accounts()
    with monkeypatch.context() as patch:
        patch.setattr(hashlib, "scrypt", fails)
        answer = editor.edit(Password="new1", FirstName="A")
    assert answer == refusal("LspError", 503)
    assert answer.body
    assert answer.failed
    assert editor.accounts() == before
    [event] = caught(caplog, "overlay.refused")
    assert event.fields["reason"] == "not enough memory for the hash"
    assert editor.edit(Password="new1").body == DONE  # its place is free again


def test_hashing_does_not_hold_the_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.storage.passwords._LOG_N", 4)
    begun, go_on = threading.Event(), threading.Event()

    def slowly(password: str) -> str:
        begun.set()
        assert go_on.wait(10)
        return hash_password(password)

    monkeypatch.setattr("acb.web.overlay_api.hash_password", slowly)

    async def test() -> None:
        shop = Shop()
        with closing(shop.database):
            shop.sign_up()
            loop = OnLoop(asyncio.get_running_loop())
            shop.serve(CATALOG, credential_edits=True, loop=loop)
            change = asyncio.create_task(asyncio.to_thread(shop.edit, Password="new1"))
            try:
                assert await asyncio.to_thread(begun.wait, 5)
                menu = await asyncio.wait_for(asyncio.to_thread(shop.ask, MENU), 5)
                assert menu.status == 200
                assert not change.done()
            finally:
                go_on.set()
            assert (await change).body == DONE
            assert signs_in(shop, "new1")

    asyncio.run(test())


def test_an_edit_that_was_too_late_is_never_stored(shop: Shop) -> None:
    loop = asyncio.new_event_loop()
    try:
        shop.serve(CATALOG, loop=OnLoop(loop, 0.01))
        before = shop.accounts()
        assert shop.edit(Quote="late") == refusal("LspError", 503)  # as nobody runs the loop
        loop.run_until_complete(asyncio.sleep(0.01))
        assert shop.accounts() == before
    finally:
        loop.close()


def test_a_change_of_the_password_signs_nobody_out(editor: Shop) -> None:
    second = editor.database.players.principal_for("testplayer2")
    sign_in(editor.database.accounts, "testplayer1", "invented1", second)
    signed_in = editor.database.accounts.signed_in(1)
    assert len(signed_in) == 2
    assert editor.edit(Password="new1").body == DONE
    assert editor.database.accounts.signed_in(1) == signed_in


def test_many_edits_leave_few_events_and_their_number(
    editor: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    for number in range(22):
        editor.edit(FirstName=str(number), Email=f"player{number + 3}@example.com", Other="")
    most = {
        "overlay.credentials_changed": 5,  # for each account
        "overlay.fields_left_out": 20,
        "overlay.profile_changed": 20,
    }
    for kind, count in most.items():
        assert len(caught(caplog, kind)) == count
    editor.events.close()
    left_out = [dict(event.fields) for event in caught(caplog, "overlay.events_left_out")]
    assert sorted(left_out, key=lambda each: str(each["kind"])) == [
        {"kind": "overlay.credentials_changed", "count": 17, "field": "email", "account": 1},
        {"kind": "overlay.fields_left_out", "count": 2},
        {"kind": "overlay.profile_changed", "count": 2},
    ]


def test_one_account_does_not_hide_the_change_of_another(
    editor: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    second = editor.database.players.principal_for("testplayer2")
    other = editor.tokens.give(2, second)
    for number in range(30):
        assert editor.edit(Email=f"player{number + 3}@example.com").body == DONE
    assert editor.edit(other, Email="player1@example.com").body == DONE
    events = caught(caplog, "overlay.credentials_changed")
    assert [event.fields["account"] for event in events] == [1] * 5 + [2]
    editor.events.tick(time.monotonic() + 11)
    [event] = caught(caplog, "overlay.events_left_out")
    assert dict(event.fields) == {
        "kind": "overlay.credentials_changed",
        "count": 25,
        "field": "email",
        "account": 1,
    }


def test_what_was_left_out_names_its_account(
    editor: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    other = editor.tokens.give(2, editor.database.players.principal_for("testplayer2"))
    for number in range(7):
        assert editor.edit(Email=f"player{number + 3}@example.com").body == DONE
    for number in range(6):
        assert editor.edit(other, Email=f"player{number + 10}@example.com").body == DONE
    editor.events.close()
    lines = [str(event) for event in caught(caplog, "overlay.events_left_out")]
    left_out = "overlay.credentials_changed left out, each with a new email, of the Ubisoft account"
    assert lines == [
        f"2 more {left_out} 1",
        f"1 more {left_out} 2",
    ]


def test_changes_of_the_address_do_not_hide_one_of_the_password(
    editor: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    for number in range(6):
        assert editor.edit(Email=f"player{number + 3}@example.com").body == DONE
    assert editor.edit(Password="new1").body == DONE
    assert editor.edit(Password="new2", Email="player1@example.com").body == DONE
    changed = [event.fields["fields"] for event in caught(caplog, "overlay.credentials_changed")]
    assert changed == [("email",)] * 5 + [("password",), ("email", "password")]


def test_what_was_left_out_tells_passwords_from_addresses(
    editor: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    for number in range(7):
        assert editor.edit(Password=f"new{number}").body == DONE
    editor.events.close()
    [event] = caught(caplog, "overlay.events_left_out")
    assert (event.fields["field"], event.fields["count"]) == ("password", 2)


# The other calls


@pytest.mark.parametrize("path", ["getHelpSections/ACB/PS3/en-US/", "GETHELPSECTIONS/a/b/c"])
def test_there_is_no_help(shop: Shop, path: str) -> None:
    root = shop.document(path, "", sectionDepthLevel="1")
    assert listed(root) == [("/ArrayOfSectionClient", "")]


@pytest.mark.parametrize("path", ["GetSecureURL", "GetSecureURL/", "getsecureurl/"])
def test_a_secure_url_is_the_url(shop: Shop, path: str) -> None:
    url = "http://192.0.2.10/u/Uplay/a.mp4?b=1&c=<2>"
    root = shop.document(path, "", url=url)
    assert root.tag == "{http://schemas.microsoft.com/2003/10/Serialization/}string"
    assert root.text == url


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", ""),
        ("GET", "UplayUserId"),
        ("GET", "UplayUserId/Secret"),
        ("GET", "UplayUserId/PS3/ACB/en-US//"),
        ("GET", "UplayUserId/PS3/ACB/en-US/Secret"),
        ("GET", "Secret/PS3/ACB/en-US"),
        ("GET", "65536/PS3/ACB/en-US"),
        ("GET", "getHelpSections/ACB/PS3"),
        ("POST", MENU),
        ("GET", "UplayUserId/Rewards/PS3"),
        ("POST", "UplayUserId/Rewards"),
        ("POST", "Secret/Rewards/PS3"),
        ("GET", "UplayUserId/Profile"),
        ("POST", "UplayUserId/UserInfos/Secret"),
        ("POST", "Secret/Profile"),
    ],
)
def test_an_unknown_call_is_404_without_its_path_in_the_log(
    shop: Shop, caplog: pytest.LogCaptureFixture, method: str, path: str
) -> None:
    assert shop.ask(path, method=method) == refusal("InvalidParameter", 404)
    [event] = caught(caplog)
    assert (event.name, event.fields["method"]) == ("overlay.unknown_call", method)
    assert event.fields["segments"] == 5 + len([part for part in path.split("/") if part])
    assert len(event.fields) == 2
    assert "Secret" not in str(event) + repr(event)


def test_what_is_not_the_service_is_an_unknown_call(
    shop: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    request = WebRequest("GET", "/UplayServices/UplayFacade/Other.svc/" + MENU, {})
    assert shop.api.answer(request).status == 404
    assert caught(caplog, "overlay.unknown_call")


def test_the_path_below_the_service_is_found_in_any_case(shop: Shop) -> None:
    root = "/UplayServices/"  # which the listener compares exactly
    below = (BASE + MENU).removeprefix(root)
    for path in root + below.lower(), root + below.upper():
        assert shop.api.answer(WebRequest("GET", path, {}, b"", shop.token)).status == 200


def test_many_requests_leave_few_events_and_their_number(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Each kind has its own limit, so unknown calls do not hide a menu."""
    monkeypatch.setattr(shop.database.units, "entries", fail)
    for _ in range(25):
        shop.ask("UplayUserId")
    for _ in range(22):
        shop.ask(MENU, "")
    for _ in range(8):
        shop.ask(HISTORY)
    for name, most in {
        "overlay.unknown_call": 20,
        "overlay.opened": 20,
        "overlay.storage_failed": 5,
    }.items():
        assert len(caught(caplog, name)) == most
    shop.events.close()
    left_out = [dict(event.fields) for event in caught(caplog, "overlay.events_left_out")]
    assert sorted(left_out, key=lambda each: str(each["kind"])) == [
        {"kind": "overlay.opened", "count": 2},
        {"kind": "overlay.storage_failed", "count": 3},
        {"kind": "overlay.unknown_call", "count": 5},
    ]


def test_two_servers_share_no_count(caplog: pytest.LogCaptureFixture) -> None:
    one, other = OverlayEvents(), OverlayEvents()
    request = WebRequest("GET", BASE, {})
    for number in range(25):
        one.unknown_call(request)
        one.credentials_changed(request, ("email",), 1)
        if number < 5:
            other.unknown_call(request)
            other.credentials_changed(request, ("email",), 1)
    assert len(caught(caplog, "overlay.unknown_call")) == 20 + 5
    assert len(caught(caplog, "overlay.credentials_changed")) == 5 + 5
    other.close()
    assert not caught(caplog, "overlay.events_left_out")
    one.close()
    left_out = [event.fields["count"] for event in caught(caplog, "overlay.events_left_out")]
    assert left_out == [5, 20]


def test_over_http(shop: Shop) -> None:
    shop.loop.busy = True  # as only the thread of the test may use the database
    server = HttpListener("127.0.0.1", 0, {"/UplayServices/": shop.api.answer})
    server.start()
    try:
        status, content_type, body = ask(server, f"{BASE}{MENU}?x=1")
        assert (status, content_type) == (200, "text/xml; charset=utf-8")
        assert fromstring(body).tag == "UplayBootstrap"
        status, content_type, body = ask(server, BASE + HISTORY)
        assert (status, content_type) == (503, "text/xml; charset=utf-8")
        assert fromstring(body).findtext("FaultNum") == "26"
    finally:
        server.stop()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "UplayUserId/PS3/{}/en-US/"),
        ("GET", "UplayUserId/{}/ACB/en-US/"),
        ("GET", "getHelpSections/{}/PS3/en-US/"),
        ("GET", "getHelpSections/ACB/{}/en-US/"),
        ("POST", "UplayUserId/Rewards/{}"),
    ],
)
def test_a_strange_game_or_platform_is_404(shop: Shop, method: str, path: str) -> None:
    """The menu repeats both in every entry, so a long one would make it huge."""
    shop.loop.busy = True  # as only the thread of the test may use the database
    server = HttpListener("127.0.0.1", 0, {"/UplayServices/": shop.api.answer})
    server.start()
    try:
        body = purchase("ACBREWARD02") if method == "POST" else None
        for code in (
            "&" * 15900,
            "A" * 17,
            "A&B",
            "ACB%0A",
            "%0AACB",
            "ACB%00",
            "A%20B",
            "%C3%A9",
            "%E2%84%AA",
        ):
            status, _, answer = ask(server, BASE + path.format(code), method, body)
            assert (status, answer) == (404, refusal("InvalidParameter").body), code[:20]
        assert shop.loop.calls == 0
        for code in "PS3", "ACB", "a-B_" * 4:
            assert ask(server, BASE + path.format(code), method, body)[0] != 404 or (
                method == "POST" and code != "PS3"  # another platform
            )
    finally:
        server.stop()


def test_a_menu_without_the_database_is_a_failure(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The overlay gets one all the same."""
    assert not shop.ask(MENU).failed
    shop.loop.busy = True
    assert not shop.ask(MENU).failed
    shop.loop.busy = False
    monkeypatch.setattr(shop.database.accounts, "of_player", fail)
    answer = shop.ask(MENU)
    assert (answer.status, answer.failed) == (200, True)
