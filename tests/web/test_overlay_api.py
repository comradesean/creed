"""What the overlay's web service answers, with the test in the place of the event loop."""

import asyncio
import itertools
import logging
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from xml.etree.ElementTree import Element, fromstring

import pytest
from http_client import ask
from server_log import caught

from acb.formats.catalog import Catalog, CatalogAction, CatalogReward, load_catalog
from acb.game import OverlayTokens, account_id
from acb.log import label
from acb.storage import Database, NewAccount, StorageError
from acb.web import (
    HttpListener,
    LoopBusy,
    OnLoop,
    OverlayApi,
    Response,
    WebRequest,
    close_overlay_events,
    refusal,
)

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


class Here(OnLoop):
    """Does the work at once, on the thread of the test."""

    def __init__(self) -> None:
        self.busy = False

    def call[T](self, work: Callable[[], T]) -> T:
        if self.busy:
            raise LoopBusy
        return work()


class Shop:
    """The service, with a player who has an account and a token."""

    def __init__(self, catalog: Catalog = CATALOG) -> None:
        self.database = Database(None)
        self.tokens = OverlayTokens()
        self.loop = Here()
        self.serve(catalog)
        self.principal = self.database.players.principal_for("testplayer1")
        self.token = self.tokens.give(1, self.principal)

    def serve(self, catalog: Catalog) -> None:
        self.api = OverlayApi(
            self.database, catalog, self.tokens, self.loop, credential_edits=False
        )

    def sign_up(self) -> int:
        new = NewAccount(
            username="testplayer1",
            email="player1@example.com",
            password="invented1",
            country_code="ca",
            language="en",
            opt_in=True,
        )
        account = self.database.accounts.create(new, self.principal).account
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
    close_overlay_events()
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
    close_overlay_events()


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
    root = shop.document("UplayUserId/PS3/Other Game/fr-FR")
    for path, number in {
        "UplayGames/Game/Code": 1,
        "Games/Game/Code": 1,
        "Actions/Achievement/GameCode": 2,
        "Rewards/Reward/GameCode": 2,
    }.items():
        assert fields(root, path) == ["Other Game"] * number
    assert fields(root, "History/UserHistory/GameCode") == ["Other Game"] * 3 + ["UPLAY"]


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
    assert shop.ask(HISTORY) == refused
    [busy] = caught(caplog)
    assert (busy.name, busy.fields["call"]) == ("overlay.refused", "History")
    shop.loop.busy = False
    monkeypatch.setattr(shop.database.units, "entries", fail)
    assert shop.ask(HISTORY) == refused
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
        api = OverlayApi(
            buyer.database, CATALOG, buyer.tokens, OnLoop(loop, 0.01), credential_edits=False
        )
        request = WebRequest("POST", BASE + BUY, {}, purchase("ACBREWARD02"), buyer.token)
        before = buyer.written()
        assert api.answer(request) == refusal("LspError", 503)  # as nobody runs the loop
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
    close_overlay_events()
    left_out = [dict(event.fields) for event in caught(caplog, "overlay.events_left_out")]
    assert sorted(left_out, key=lambda each: str(each["kind"])) == [
        {"kind": "overlay.refused", "count": 5},
        {"kind": "overlay.reward_bought", "count": 3},
    ]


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
        ("POST", "UplayUserId/Profile"),
        ("POST", "UplayUserId/UserInfos"),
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
    close_overlay_events()
    left_out = [dict(event.fields) for event in caught(caplog, "overlay.events_left_out")]
    assert sorted(left_out, key=lambda each: str(each["kind"])) == [
        {"kind": "overlay.opened", "count": 2},
        {"kind": "overlay.storage_failed", "count": 3},
        {"kind": "overlay.unknown_call", "count": 5},
    ]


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
