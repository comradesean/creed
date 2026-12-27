"""The whole server on loopback and free ports, with invented names."""

import asyncio
import gc
import http.client
import json
import logging
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager, closing
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from xml.etree import ElementTree

import pytest
from psn_tickets import (
    OTHER_TITLE,
    PSN_ISSUER,
    TITLE,
    psn_key,
    psn_ticket,
    rpcn_key,
    rpcn_ticket,
    write_keys,
)
from server_log import ALL_IN_FILE, caught, entries
from server_log import log_text as events
from ubi_accounts import sign_in as sign_in_to

from acb import app
from acb.__main__ import main
from acb.app import App
from acb.builds import GameBuild, v1_00, v1_05
from acb.capture import Direction, Replay, read_capture
from acb.config import Config
from acb.game import Matchmaking, OnlinePlayer, OverlayTokens, TemplarRules
from acb.log import STATUS_FILE, Levels, LogSettings, Who, label, stop_logging
from acb.log.writer import FileSink, Writer
from acb.messages import Url
from acb.messages.authentication import Login, LoginReply
from acb.messages.common import SessionKey, SessionProperty, StatValue, VariantType
from acb.messages.game_info import GetFileListOnGameStorage, GetFileListOnGameStorageReply
from acb.messages.game_session import (
    AddParticipants,
    AddParticipantsReply,
    CreateSession,
    CreateSessionReply,
    MigrateSession,
    MigrateSessionReply,
    SearchSessions,
    SearchSessionsReply,
    SessionSearchResult,
)
from acb.messages.nat_traversal import (
    InitiateProbe,
    RequestProbeInitiation,
    RequestProbeInitiationReply,
)
from acb.messages.persistent_store import GetItem, GetItemReply
from acb.messages.player_stats import (
    ReadPlayerStats,
    ReadPlayerStatsReply,
    SendPlayerStats,
    StatQuery,
    SubmittedPart,
    SubmittedStatistic,
)
from acb.messages.secure import Register, RegisterEx, RegisterExReply, RegisterReply
from acb.messages.ubi_account import (
    CreateAccount,
    CreateAccountReply,
    GetAccount,
    GetAccountReply,
    LinkAccount,
    LinkAccountReply,
    UbiAccount,
)
from acb.messages.uplay_win import (
    GetRewards,
    GetRewardsReply,
    GetUserToken,
    GetUserTokenReply,
)
from acb.ports import GamePort, PortCalls
from acb.prudp import (
    Budget,
    Connection,
    Flag,
    PacketType,
    Standing,
    Transport,
    UdpPort,
    VPort,
    encode_packet,
    open_ticket,
    seal_challenge,
    split,
    unseal,
)
from acb.prudp import Login as Ticket
from acb.rmc import ErrorEnvelope, Reply, ReplyEnvelope, Request, RequestEnvelope, decode_envelope
from acb.services import Caller, Dispatcher, GradeUpdates, StorageFailures
from acb.sim import scenario
from acb.sim.client import Refused, SimulatedClient
from acb.sim.link import LossyLink
from acb.startup import StartError
from acb.storage import (
    Accounts,
    Database,
    NewAccount,
    OwnedReward,
    Players,
    StorageError,
    TemplarWeeks,
    hash_password,
)
from acb.web import HttpListener, Response, Route, WebRequest
from acb.wire import AnyValue

ARCHIVE = v1_00.BUILD.settings_archive
ARCHIVE_1_05 = v1_05.BUILD.settings_archive
BOOTSTRAP = "/OnlineConfigService.svc/GetOnlineConfig"
SERVER = VPort(3, 1)
SECRET = "invented-secret"


@pytest.fixture(autouse=True)
def _no_log_left_open() -> Iterator[None]:
    yield
    stop_logging()


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return make_config(tmp_path)


#: What the overlay cannot do without, with an empty catalog.
OVERLAY_FILES = (
    "Packages/1.0.1/Main.pkg",
    "Packages/1.0.1/Main.pkz.cpf",
    "UPlay10/Localized/en-us.xml",
    "Games/Common/iconList.xml",
    "Games/ACB/caroussel/UplayPanel.jpg",
    "Games/ACB/gameImg/logo.jpg",
)


def make_config(folder: Path) -> Config:
    for archive in (ARCHIVE, ARCHIVE_1_05):
        tree = folder / "assets" / "gamesettings" / Path(archive).stem
        tree.mkdir(parents=True)
        (tree / "globalparams.xml").write_text("<invented/>", encoding="utf-8")
    catalog = folder / "assets" / "uplay" / "catalog.json"
    catalog.parent.mkdir()
    catalog.write_text('{"rewards": [], "actions": []}', encoding="utf-8")
    news = folder / "assets" / "news.json"
    news.write_text('{"version": 1, "items": []}', encoding="utf-8")
    for name in OVERLAY_FILES:
        file = folder / "data" / "content" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"invented")
    return Config(
        login_port=0,
        secure_port=0,
        http_port=0,
        assets=folder / "assets",
        runs=folder / "runs",
        data=folder / "data",
        ticket_trust="off",  # there is no key in these assets
        logging=ALL_IN_FILE,
    )


def run(test: Callable[[], Awaitable[None]]) -> None:
    async def limited() -> None:
        await asyncio.wait_for(test(), 20)

    asyncio.run(limited())


class Player:
    """Just enough of a client for a connection. It repeats nothing: loopback loses nothing."""

    def __init__(self, port: int, vport: int = 15, client: socket.socket | None = None) -> None:
        self.socket = client or socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.settimeout(5)
        self.server = ("127.0.0.1", port)
        self.vport = VPort(3, vport)
        self.sequence = 1

    def send(self, kind: PacketType, flags: Flag, payload: bytes = b"") -> None:
        packet = encode_packet(
            self.vport,
            SERVER,
            kind,
            flags | Flag.NEED_ACK,
            session_id=1,
            sequence=0 if kind == PacketType.SYN else self.sequence,
            connection_signature=self.server[1] << 16 | 0x7F000001,
            payload=payload,
        )
        self.socket.sendto(packet, self.server)

    def receive(self, kind: PacketType, *, ack: bool) -> bytes:
        while True:
            for packet, _ in split(self.socket.recv(65535)):
                if packet.type == kind and (Flag.ACK in packet.flags) == ack:
                    return unseal(packet)

    def connect(self, payload: bytes = b"") -> bytes:
        self.send(PacketType.SYN, Flag(0))
        self.receive(PacketType.SYN, ack=True)
        self.send(PacketType.CONNECT, Flag.RELIABLE | Flag.HAS_SIZE, payload)
        return self.receive(PacketType.CONNECT, ack=True)

    def call[R: Reply](self, request: Request, reply: type[R]) -> R:
        self.sequence += 1
        envelope = RequestEnvelope(
            request.protocol, self.sequence, request.method, request.encode()
        )
        self.send(PacketType.DATA, Flag.RELIABLE | Flag.HAS_SIZE, envelope.encode())
        answer = decode_envelope(self.receive(PacketType.DATA, ack=False))
        assert isinstance(answer, ReplyEnvelope)
        assert answer.call_id == self.sequence
        return reply.decode(answer.body)

    def refusal(self, request: Request) -> int:
        self.sequence += 1
        envelope = RequestEnvelope(
            request.protocol, self.sequence, request.method, request.encode()
        )
        self.send(PacketType.DATA, Flag.RELIABLE | Flag.HAS_SIZE, envelope.encode())
        answer = decode_envelope(self.receive(PacketType.DATA, ack=False))
        assert isinstance(answer, ErrorEnvelope)
        assert answer.call_id == self.sequence
        return answer.code


def sign_in(port: int, name: str = "testplayer1") -> LoginReply:
    player = Player(port)
    with player.socket:
        player.connect()
        return player.call(Login(username=name), LoginReply)


def challenge(login: LoginReply, name: str = "testplayer1") -> bytes:
    key, _, body = open_ticket(login.ticket, login.principal)
    return seal_challenge(Ticket(login.principal, name, key), body, connection_id=1, number=41)


def fetch(
    port: int,
    target: str = BOOTSTRAP,
    headers: Mapping[str, str] | None = None,
    body: bytes | None = None,
) -> tuple[int, bytes]:
    """With a `body` it is a POST."""
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as client:
        method = "GET" if body is None else "POST"
        client.request(method, target, body, headers=dict(headers or {}))
        reply = client.getresponse()
        return reply.status, reply.read()


def test_it_serves_http_and_both_udp_ports(
    config: Config, capfd: pytest.CaptureFixture[str]
) -> None:
    folder, ports = Path(), (0, 0, 0)

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder, ports
            folder = server.run_folder
            ports = (server.login_port, server.secure_port, server.http_port)
            assert len(set(ports)) == 3
            target = f"{BOOTSTRAP}?psnTicket={SECRET}"
            status, body = await asyncio.to_thread(fetch, server.http_port, target)
            assert status == 200
            station = f'"SandboxUrlPS3","Values":["prudp:/address=127.0.0.1;port={ports[0]}"]'
            assert station.encode() in body
            login = await asyncio.to_thread(sign_in, server.login_port)
            assert login.principal == 65536
            assert login.connection_url.params["address"] == "127.0.0.1"
            assert login.connection_url.params["port"] == str(ports[1])
            secure = Player(server.secure_port)
            with secure.socket:
                assert await asyncio.to_thread(secure.connect) == b""

    run(test)
    shown = capfd.readouterr().err
    text = (folder / "events.jsonl").read_text(encoding="ascii")
    assert folder.parent == config.runs
    for number in ports:
        assert str(number) in next(line for line in shown.splitlines() if "server started" in line)
    assert f"0 players in {config.data / 'acb.sqlite'}" in shown
    assert shown.splitlines()[-1].endswith("server stopped")
    assert SECRET not in shown + text


def free_ports() -> tuple[int, int, int]:
    udp = socket.AF_INET, socket.SOCK_DGRAM
    with socket.socket(*udp) as one, socket.socket(*udp) as two, socket.socket() as three:
        for each in (one, two, three):
            each.bind(("127.0.0.1", 0))
        return one.getsockname()[1], two.getsockname()[1], three.getsockname()[1]


@pytest.mark.parametrize("taken_by", ["127.0.0.1", "::"])
@pytest.mark.parametrize("which", ["login_port", "secure_port", "http_port"])
def test_a_busy_port_is_named_and_nothing_stays_open(
    config: Config,
    hold_port: Callable[..., socket.socket],
    which: str,
    taken_by: str,
    capfd: pytest.CaptureFixture[str],
) -> None:
    async def test() -> None:
        with pytest.raises(StartError) as caught:
            await App(taken).__aenter__()
        assert f"server.{which}" in str(caught.value)
        assert str(getattr(taken, which)) in str(caught.value)
        assert "\n" not in str(caught.value)

    login, secure, web = free_ports()
    taken = replace(config, login_port=login, secure_port=secure, http_port=web)
    before = set(threading.enumerate())
    kind = socket.SOCK_STREAM if which == "http_port" else socket.SOCK_DGRAM
    with hold_port(kind, taken_by, getattr(taken, which)):
        run(test)
        assert set(threading.enumerate()) == before
        assert not logging.getLogger("acb").handlers
        for name in {"login_port", "secure_port", "http_port"} - {which}:
            kind = socket.SOCK_STREAM if name == "http_port" else socket.SOCK_DGRAM
            with socket.socket(socket.AF_INET, kind) as probe:
                probe.bind(("127.0.0.1", getattr(taken, name)))
    # The command prints the error as well.
    [line] = capfd.readouterr().err.splitlines()
    assert "ERROR" in line
    assert f"server.{which}" in line


def test_stopping_leaves_no_thread(config: Config) -> None:
    async def test() -> None:
        before = set(threading.enumerate())
        async with App(config) as server:
            assert len(threading.enumerate()) > len(before)
            silent = socket.create_connection(("127.0.0.1", server.http_port))
        silent.close()
        assert set(threading.enumerate()) == before
        assert not logging.getLogger("acb").handlers
        # The same ports, at once.
        again = replace(
            config,
            login_port=server.login_port,
            secure_port=server.secure_port,
            http_port=server.http_port,
        )
        async with App(again) as second:
            assert second.run_folder != server.run_folder

    run(test)


def test_a_ticket_from_the_login_port_opens_the_secure_port(config: Config) -> None:
    async def test() -> None:
        async with App(config) as server:
            login = await asyncio.to_thread(sign_in, server.login_port)
            await asyncio.to_thread(enter, server.secure_port, login)

    def enter(port: int, login: LoginReply) -> None:
        player = Player(port)
        with player.socket:
            assert player.connect(challenge(login)) == bytes((4, 0, 0, 0, 42, 0, 0, 0))
            registered = player.call(Register(urls=[]), RegisterReply)
            own_port = player.socket.getsockname()[1]
            assert registered.public_url.params["port"] == str(own_port)
            files = player.call(
                GetFileListOnGameStorage(name=ARCHIVE), GetFileListOnGameStorageReply
            )
            assert files.files[0].size > 0
            stats = player.call(
                ReadPlayerStats(players=[], queries=[StatQuery(statistic=1, parts=[1])]),
                ReadPlayerStatsReply,
            )
            [container] = stats.containers
            assert (container.principal, container.player_name) == (65536, "testplayer1")
            assert container.statistics[0].parts[0].value.int32 == 1000

    run(test)


def test_who_never_registers_can_do_nothing(config: Config) -> None:
    """In strict mode, also with the server's own ticket for the name."""
    key = rpcn_key()
    (config.assets / "ticket_public.pem").write_bytes(key.pem)
    earned = StatValue(int32=250, type_tag=VariantType.INT32)
    parts = [SubmittedPart(part=1, value=earned, write_policy=0)]
    result = SendPlayerStats(statistics=[SubmittedStatistic(statistic=1, parts=parts)])
    stats = ReadPlayerStats(queries=[StatQuery(statistic=1, parts=[1])])
    folder = Path()

    def forge(port: int, login: LoginReply) -> None:
        player = Player(port)
        with player.socket:
            player.connect(challenge(login))
            forged = AnyValue("SonyNPTicket", rpcn_ticket(rpcn_key()))
            for request in result, stats, RegisterEx(urls=[], login_data=forged), stats:
                assert player.refusal(request) == 0x80010009
            for _ in range(20):
                player.refusal(stats)

    def play(port: int, login: LoginReply) -> int:
        player = Player(port)
        with player.socket:
            player.connect(challenge(login))
            genuine = AnyValue("SonyNPTicket", rpcn_ticket(key))
            player.call(RegisterEx(urls=[], login_data=genuine), RegisterExReply)
            [container] = player.call(stats, ReadPlayerStatsReply).containers
            value: int = container.statistics[0].parts[0].value.int32
            return value

    async def test() -> None:
        async with App(replace(config, ticket_trust="enforce")) as server:
            nonlocal folder
            folder = server.run_folder
            login = await asyncio.to_thread(sign_in, server.login_port)
            await asyncio.to_thread(forge, server.secure_port, login)
            login = await asyncio.to_thread(sign_in, server.login_port)
            assert await asyncio.to_thread(play, server.secure_port, login) == 1000

    run(test)
    found = entries(folder)
    told = [each for each in found if each["event"] == "player.not_vouched_for"]
    assert len(told) == 10
    assert {(each["player"], each["level"]) for each in told} == {("testplayer1", "WARNING")}
    [left_out] = [each for each in found if each["event"] == "player.not_vouched_for_left_out"]
    assert left_out["count"] == 13


def test_the_titles_decide_which_tickets_count(config: Config) -> None:
    key = rpcn_key()
    (config.assets / "ticket_public.pem").write_bytes(key.pem)
    folders = []

    def play(port: int, login: LoginReply) -> None:
        player = Player(port)
        with player.socket:
            player.connect(challenge(login))
            foreign = AnyValue("SonyNPTicket", rpcn_ticket(key))
            for _ in range(7):
                assert player.refusal(RegisterEx(urls=[], login_data=foreign)) == 0x80010009
            genuine = AnyValue("SonyNPTicket", rpcn_ticket(key, title=OTHER_TITLE))
            player.call(RegisterEx(urls=[], login_data=genuine), RegisterExReply)

    async def test() -> None:
        async with App(replace(config, ticket_trust="enforce", titles=(OTHER_TITLE,))) as server:
            folders.append(server.run_folder)
            login = await asyncio.to_thread(sign_in, server.login_port)
            await asyncio.to_thread(play, server.secure_port, login)

    run(test)
    found = entries(folders[0])
    [started] = [each for each in found if each["event"] == "server.started"]
    assert started["titles"] == [OTHER_TITLE]
    told = [each for each in found if each["event"] == "player.psn_ticket_of_another_title"]
    assert [each["title"] for each in told] == [TITLE] * 5
    assert len([each for each in found if each["event"] == "call.refused"]) == 5
    [left_out] = [each for each in found if each["event"] == "player.refusals_left_out"]
    assert (left_out["count"], left_out["address"]) == (2, "127.0.0.1")


def test_a_psn_key_lies_beside_the_database(config: Config) -> None:
    assert config.data is not None
    (config.assets / "ticket_public.pem").write_bytes(rpcn_key().pem)
    key = psn_key()
    write_keys(config.data / "psn_keys", PSN_ISSUER.hex(), key)

    def play(port: int, login: LoginReply) -> None:
        player = Player(port)
        with player.socket:
            player.connect(challenge(login))
            genuine = AnyValue("SonyNPTicket", psn_ticket(key))
            player.call(RegisterEx(urls=[], login_data=genuine), RegisterExReply)

    async def test() -> None:
        async with App(replace(config, ticket_trust="enforce")) as server:
            login = await asyncio.to_thread(sign_in, server.login_port)
            await asyncio.to_thread(play, server.secure_port, login)

    run(test)


def test_the_key_from_a_recording_lets_a_playstation_in(config: Config, tmp_path: Path) -> None:
    (config.assets / "ticket_public.pem").write_bytes(rpcn_key().pem)
    key = psn_key()
    stranger = psn_key()
    stranger_issuer = bytes.fromhex("90a1b2c4")
    folders = []

    def play(port: int, login: LoginReply, logins: list[tuple[bytes, bool]]) -> None:
        for data, admitted in logins:
            player = Player(port)
            with player.socket:
                player.connect(challenge(login))
                request = RegisterEx(urls=[], login_data=AnyValue("SonyNPTicket", data))
                if admitted:
                    player.call(request, RegisterExReply)
                else:
                    assert player.refusal(request) == 0x80010009

    async def test(config: Config, logins: list[tuple[bytes, bool]]) -> None:
        async with App(config) as server:
            folders.append(server.run_folder)
            login = await asyncio.to_thread(sign_in, server.login_port)
            await asyncio.to_thread(play, server.secure_port, login, logins)

    # Somebody else registers as well, with two tickets of a key of their own.
    own = [psn_ticket(key, serial=n) for n in (1, 2)]
    forged = [psn_ticket(stranger, serial=n, issuer=stranger_issuer) for n in (3, 4)]
    recorded = [(data, True) for data in (own[0], forged[0], own[1], forged[1])]
    run(lambda: test(replace(config, traffic_log=True), recorded))
    settings = tmp_path / "acb.toml"
    settings.write_text("[server]\ndata = 'data'\n", encoding="utf-8")
    command = ["psn-key", "--config", str(settings), str(folders[0] / "traffic.acbcap")]
    with pytest.raises(SystemExit):
        main(command)
    assert not (tmp_path / "data" / "psn_keys").exists()
    main([*command, "--issuer", PSN_ISSUER.hex()])
    later = [(psn_ticket(key, serial=5), True), (psn_ticket(stranger, serial=6), False)]
    later.append((psn_ticket(stranger, serial=7, issuer=stranger_issuer), False))
    run(lambda: test(replace(config, ticket_trust="enforce"), later))
    checked = [e for e in entries(folders[1]) if e["event"] == "player.psn_ticket_checked"]
    results = [(each["signature"], each["admitted"]) for each in checked]
    assert results == [("valid", True), ("invalid", False), ("foreign_issuer", False)]


def test_the_app_keeps_players_between_two_runs(config: Config) -> None:
    def experience(port: int, login: LoginReply) -> int:
        player = Player(port)
        with player.socket:
            player.connect(challenge(login, "testplayer2"))
            request = ReadPlayerStats(queries=[StatQuery(statistic=1, parts=[1])])
            [container] = player.call(request, ReadPlayerStatsReply).containers
            assert (container.principal, container.player_name) == (65537, "testplayer2")
            value: int = container.statistics[0].parts[0].value.int32
            return value

    async def test() -> None:
        async with App(config) as server:
            await asyncio.to_thread(sign_in, server.login_port)
            await asyncio.to_thread(sign_in, server.login_port, "testplayer2")
        async with App(replace(config, starting_xp=5)) as server:
            login = await asyncio.to_thread(sign_in, server.login_port, "testplayer2")
            assert login.principal == 65537
            assert await asyncio.to_thread(experience, server.secure_port, login) == 1000
            [started] = [e for e in entries(server.run_folder) if e["event"] == "server.started"]
            assert started["players"] == 2

    run(test)


def test_a_resent_result_is_added_once(config: Config) -> None:
    """The game sends the same packet again if it hears nothing."""

    def play(port: int, login: LoginReply) -> int:
        earned = StatValue(int32=250, type_tag=VariantType.INT32)
        parts = [SubmittedPart(part=1, value=earned, write_policy=0)]
        result = SendPlayerStats(statistics=[SubmittedStatistic(statistic=1, parts=parts)])
        call = RequestEnvelope(result.protocol, 2, result.method, result.encode()).encode()
        player = Player(port)
        with player.socket:
            player.connect(challenge(login))
            player.sequence = 2
            for _ in range(2):
                player.send(PacketType.DATA, Flag.RELIABLE | Flag.HAS_SIZE, call)
                player.receive(PacketType.DATA, ack=True)
            request = ReadPlayerStats(queries=[StatQuery(statistic=1, parts=[1])])
            [container] = player.call(request, ReadPlayerStatsReply).containers
            total: int = container.statistics[0].parts[0].value.int32
            return total

    async def test() -> None:
        async with App(config) as server:
            login = await asyncio.to_thread(sign_in, server.login_port)
            assert await asyncio.to_thread(play, server.secure_port, login) == 1250
            stored = [e for e in entries(server.run_folder) if e["event"] == "statistics.stored"]
            assert [(e["experience"], e["total"]) for e in stored] == [(250, 1250)]

    run(test)


def test_the_templar_grades_of_missed_weeks_are_made_at_the_start(config: Config) -> None:
    assert config.data
    today = datetime.now(UTC).date()
    monday = today - timedelta(today.weekday() + 21)
    with closing(Database(config.data / "acb.sqlite")) as database:
        database.templar_weeks(TemplarRules()).begin(monday)

    def seen(folder: Path) -> list[str]:
        known = ("server.started", "grades.updated")
        return [each["event"] for each in entries(folder) if each["event"] in known]

    async def test() -> None:
        async with App(config) as server:
            assert seen(server.run_folder) == ["grades.updated"] * 2 + ["server.started"]
        async with App(config) as server:
            assert seen(server.run_folder) == ["server.started"]

    run(test)


def test_templar_grades_that_cannot_be_made_stop_the_start(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(self: TemplarWeeks) -> None:
        raise StorageError("disk is full")

    async def test() -> None:
        with pytest.raises(StartError, match=r"^server\.data: .*disk is full"):
            await App(config).__aenter__()

    monkeypatch.setattr(TemplarWeeks, "last_turned", fail)
    run(test)


def test_the_passes_look_after_the_templar_grades(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def test() -> None:
        async with App(config):
            while len(times) < 2:
                await asyncio.sleep(0.01)

    def tick(self: GradeUpdates, now: float) -> None:
        times.append(now)
        raise RuntimeError(SECRET)

    times: list[float] = []
    monkeypatch.setattr(GradeUpdates, "tick", tick)
    before = time.monotonic()
    run(test)
    assert before <= times[0] < times[1] <= time.monotonic()


def test_a_database_in_memory_is_gone_after_the_run(config: Config, tmp_path: Path) -> None:
    async def test() -> None:
        for _ in range(2):
            async with App(replace(config, data=None)) as server:
                login = await asyncio.to_thread(sign_in, server.login_port)
                assert login.principal == 65536
                [started] = [
                    e for e in entries(server.run_folder) if e["event"] == "server.started"
                ]
                assert (started["players"], started["database"]) == (0, "memory")

    run(test)
    assert not list(tmp_path.rglob("*.sqlite*"))


def test_storage_failures_are_counted_by_the_passes_and_at_the_stop(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = Path()

    tick = StorageFailures.tick

    def ten_seconds_later(self: StorageFailures, now: float) -> None:
        tick(self, now + 10)

    def fail(self: Players, name: str, *, starting_xp: int = 0) -> int:
        raise StorageError("database is locked")

    def log_in(port: int) -> None:
        player = Player(port)
        with player.socket:
            player.connect()
            for _ in range(3):
                player.sequence += 1
                request = Login(username="testplayer1")
                envelope = RequestEnvelope(
                    request.protocol, player.sequence, request.method, request.encode()
                )
                player.send(PacketType.DATA, Flag.RELIABLE | Flag.HAS_SIZE, envelope.encode())
                player.receive(PacketType.DATA, ack=False)

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            await asyncio.to_thread(log_in, server.login_port)
            monkeypatch.setattr(StorageFailures, "tick", ten_seconds_later)
            while not left_out(folder):
                await asyncio.sleep(0.05)
            monkeypatch.undo()
            monkeypatch.setattr(Players, "principal_for", fail)
            await asyncio.to_thread(log_in, server.login_port)

    def left_out(folder: Path) -> list[int]:
        name = "server.storage_failures_left_out"
        return [each["count"] for each in entries(folder) if each["event"] == name]

    monkeypatch.setattr(Players, "principal_for", fail)
    run(test)
    assert left_out(folder) == [2, 2]
    failed = [each for each in entries(folder) if each["event"] == "server.storage_failed"]
    assert [each["call"] for each in failed] == ["Login", "Login"]


def test_one_matchmaking_with_the_setting_for_both_ports(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[bool] = []

    def matchmaking(*, cross_mode: bool) -> Matchmaking:
        made.append(cross_mode)
        return Matchmaking(cross_mode=cross_mode)

    monkeypatch.setattr(app, "Matchmaking", matchmaking)

    async def test() -> None:
        async with App(replace(config, cross_mode=True)):
            assert made == [True]

    run(test)


def test_a_stop_logs_what_became_of_each_connection(config: Config) -> None:
    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            login = await asyncio.to_thread(sign_in, server.login_port)
            secure = Player(server.secure_port)
            with secure.socket:
                await asyncio.to_thread(secure.connect, challenge(login))

    folder = Path()
    run(test)
    found = entries(folder)
    closed = [entry for entry in found if entry["event"] == "connection.closed"]
    names = ("player", "vport", "reason", "calls", "sent_again", "given_up", "still_waiting")
    # The client here acknowledges nothing.
    assert sorted(tuple(entry[name] for name in names) for entry in closed) == [
        ("testplayer1", 15, "the server stopped", 0, 0, 0, 0),
        ("testplayer1", 15, "the server stopped", 1, 0, 0, 1),
    ]
    assert found[-1]["event"] == "server.stopped"


def test_each_connection_of_a_sign_in_has_its_own_number(config: Config) -> None:
    """Also a second one of the same client on the same port."""
    folder = Path()

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            login = await asyncio.to_thread(sign_in, server.login_port)
            secure = Player(server.secure_port)
            with secure.socket:
                await asyncio.to_thread(secure.connect, challenge(login))
                secure.sequence = 1
                await asyncio.to_thread(secure.connect, challenge(login))
                await asyncio.to_thread(secure.call, Register(urls=[]), RegisterReply)

    run(test)
    found = entries(folder)
    opened = [entry for entry in found if entry["event"] == "connection.opened"]
    # The name is known from the ticket on the second port, and after the Login on the first.
    known = [(entry["connection"], entry.get("player")) for entry in opened]
    assert known == [(1, None), (2, "testplayer1"), (3, "testplayer1")]
    calls = [entry for entry in found if entry["event"] == "call.answered"]
    assert [(entry["connection"], entry["call"]) for entry in calls] == [
        (1, "Login"),
        (3, "Register"),
    ]
    closed = [entry for entry in found if entry["event"] == "connection.closed"]
    assert sorted((entry["connection"], entry["player"]) for entry in closed) == [
        (1, "testplayer1"),
        (2, "testplayer1"),
        (3, "testplayer1"),
    ]


def test_a_departure_names_the_player_whose_session_ends(config: Config) -> None:
    """The connection may have signed in as somebody else since."""
    folder = Path()

    def play(port: int) -> int:
        player = Player(port)
        with player.socket:
            player.connect()
            first = player.call(Login(username="testplayer1"), LoginReply)
            player.call(Register(urls=[]), RegisterReply)
            player.call(CreateSession(type_id=1, properties=LISTED), CreateSessionReply)
            second = player.call(Login(username="testplayer2"), LoginReply)
            assert second.principal != first.principal
            player.send(PacketType.DISCONNECT, Flag(0))
            player.receive(PacketType.DISCONNECT, ack=True)
            return first.principal

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder, principal
            folder = server.run_folder
            principal = await asyncio.to_thread(play, server.login_port)

    principal = 0
    run(test)
    found = entries(folder)
    [gone] = [entry for entry in found if entry["event"] == "player.offline"]
    [closed] = [entry for entry in found if entry["event"] == "connection.closed"]
    assert closed["player"] == "testplayer2"
    assert (gone["player"], gone["principal"]) == ("testplayer1", principal)
    assert (gone["connection"], gone["address"]) == (closed["connection"], closed["address"])


def test_an_error_on_the_event_loop_is_logged_without_its_contents(
    config: Config, capfd: pytest.CaptureFixture[str]
) -> None:
    """asyncio itself would show the message, and the arguments of the callback."""
    folder = Path()

    def fail(argument: str) -> None:
        raise RuntimeError(f"no {argument}")

    async def forgotten() -> None:
        raise ValueError(SECRET)

    async def test() -> None:
        loop = asyncio.get_running_loop()
        earlier = loop.get_exception_handler()
        reports: list[object] = []

        def mine(loop: asyncio.AbstractEventLoop, context: object) -> None:
            reports.append(context)

        loop.set_exception_handler(mine)
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            loop.call_soon(fail, SECRET)
            task = asyncio.create_task(forgotten(), name=SECRET)
            await asyncio.sleep(0.01)
            del task
            gc.collect()
            loop.call_exception_handler({"message": SECRET})
        assert loop.get_exception_handler() is mine
        assert not reports
        loop.set_exception_handler(earlier)

    run(test)
    failed = [entry for entry in entries(folder) if entry["event"] == "server.loop_error"]
    assert [entry["level"] for entry in failed] == ["ERROR"] * 3
    assert "in fail" in failed[0]["trace"]
    assert "in forgotten" in failed[1]["trace"]
    text = (folder / "events.jsonl").read_text(encoding="ascii")
    shown = capfd.readouterr()
    assert shown.err.count("ERROR") == 3
    assert SECRET not in text + shown.err + shown.out


def test_the_loop_gets_its_handler_back_after_a_failed_start(config: Config) -> None:
    async def test() -> None:
        with pytest.raises(StartError):
            await App(no_tree(config)).__aenter__()
        assert asyncio.get_running_loop().get_exception_handler() is None

    run(test)


def test_the_traffic_log_replays(config: Config) -> None:
    folder = Path()

    async def test() -> None:
        async with App(replace(config, traffic_log=True)) as server:
            await asyncio.to_thread(sign_in, server.login_port)
            nonlocal folder
            folder = server.run_folder

    run(test)
    capture = read_capture(folder / "traffic.acbcap")
    assert not capture.problem
    replay = Replay(capture.records)
    request, reply = list(replay)
    assert not replay.problems
    assert isinstance(request.envelope, RequestEnvelope)
    assert request.direction == Direction.INBOUND
    assert Login.decode(request.envelope.body).username == "testplayer1"
    assert isinstance(reply.envelope, ReplyEnvelope)


def test_without_the_setting_there_is_no_traffic_log(config: Config) -> None:
    async def test() -> None:
        async with App(config) as server:
            assert [path.name for path in server.run_folder.iterdir()] == ["events.jsonl"]

    run(test)


def test_a_failure_with_one_datagram_does_not_stop_the_port(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = Path()

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
                client.sendto(SECRET.encode(), ("127.0.0.1", server.login_port))
                while not failed:
                    await asyncio.sleep(0.01)
            await asyncio.to_thread(sign_in, server.login_port)

    def receive(self: Transport, data: bytes, address: tuple[str, int], now: float) -> None:
        if data == SECRET.encode():
            failed.append(True)
            raise RuntimeError(f"cannot take {data!r}")
        original(self, data, address, now)

    failed: list[bool] = []
    original = Transport.receive
    monkeypatch.setattr(Transport, "receive", receive)
    run(test)
    [entry] = [each for each in entries(folder) if each["event"] == "server.step_failed"]
    assert entry["text"] == "a datagram failed: RuntimeError"
    assert "in receive" in entry["trace"]
    assert SECRET not in (folder / "events.jsonl").read_text(encoding="ascii")


def test_a_failing_pass_does_not_end_the_passes(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def test() -> None:
        async with App(config):
            while len(times) < 6:
                await asyncio.sleep(0.01)

    def tick(self: Transport, now: float) -> None:
        times.append(now)
        raise RuntimeError(SECRET)

    times: list[float] = []
    monkeypatch.setattr(Transport, "tick", tick)
    before = time.monotonic()
    run(test)
    assert before <= times[0] <= times[-1] <= time.monotonic()
    assert times[-1] - times[0] >= 0.15  # two passes later, for two ports


def test_a_failing_look_at_the_sessions_does_not_end_the_passes(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def test() -> None:
        async with App(config):
            while len(passes) < 2:
                await asyncio.sleep(0.01)

    def tick(self: Matchmaking) -> None:
        passes.append(None)
        raise RuntimeError(SECRET)

    passes: list[None] = []
    monkeypatch.setattr(Matchmaking, "tick", tick)
    run(test)


def test_datagrams_that_find_no_room_are_counted(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            send_five(server.login_port)
            while not taken:
                await asyncio.sleep(0.01)

    def send_five(port: int) -> None:
        """Keeps the event loop busy meanwhile."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            for number in range(5):
                client.sendto(bytes((number,)), ("127.0.0.1", port))
                time.sleep(0.05)

    folder = Path()
    taken: list[bytes] = []
    monkeypatch.setattr("acb.prudp.arrivals._MOST_OF_STRANGERS", 1)
    monkeypatch.setattr(Transport, "receive", lambda self, data, *_: taken.append(data))
    run(test)
    assert taken == [b"\0"]
    found = [each for each in entries(folder) if "dropped" in each["text"]]
    assert [(each["event"], each["level"], each["count"]) for each in found] == [
        ("server.datagrams_waiting", "WARNING", 1),
        ("server.datagrams_dropped", "WARNING", 4),
    ]


@pytest.mark.parametrize("name", ["http-", "acb-log"])
def test_a_thread_that_cannot_start_is_a_start_error(
    config: Config, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    async def test() -> None:
        def start(thread: threading.Thread) -> None:
            if thread.name.startswith(name):
                raise RuntimeError("can't start new thread")
            original(thread)

        monkeypatch.setattr(threading.Thread, "start", start)
        with pytest.raises(StartError, match="can't start new thread"):
            await App(config).__aenter__()

    original = threading.Thread.start
    before = set(threading.enumerate())
    run(test)
    assert set(threading.enumerate()) == before


# The log


def test_the_start_tells_the_settings(config: Config, tmp_path: Path) -> None:
    levels = Levels(logging.WARNING, {"server": logging.INFO})
    settings = LogSettings(levels, Levels(), keep_runs=7, run_megabytes=8)

    async def test() -> None:
        async with App(replace(config, logging=settings, ticket_trust="off")) as server:
            [started] = [e for e in entries(server.run_folder) if e["event"] == "server.started"]
            assert (started["area"], started["level"]) == ("server", "INFO")
            expected = {
                "login_port": server.login_port,
                "secure_port": server.secure_port,
                "http_port": server.http_port,
                "listen": "127.0.0.1",
                "told_address": "127.0.0.1",
                "run_folder": str(server.run_folder),
                "database": str(tmp_path / "data" / "acb.sqlite"),
                "players": 0,
                "console_levels": "WARNING, server INFO",
                "file_levels": "INFO",
                "keep_runs": 7,
                "run_megabytes": 8,
                "traffic_log": False,
                "ticket_trust": "off",
                "credential_edits": False,
                "templar_update": "monday 00:00",
            }
            assert {name: started[name] for name in expected} == expected
            assert started["python"].startswith("3.")
            assert "\n" not in started["python"]
            # No other path, which could hold the name of the owner.
            paths = {name: str(started.pop(name)) for name in ("run_folder", "database")}
            others = dict(started)
            for path in paths.values():
                others["text"] = others["text"].replace(path, "")
            assert not [each for each in others.values() if str(config.runs.parent) in str(each)]

    run(test)


def test_the_reason_of_a_failed_start_is_in_the_file(
    config: Config, hold_port: Callable[..., socket.socket]
) -> None:
    async def test() -> None:
        with pytest.raises(StartError) as caught:
            await App(taken).__aenter__()
        reasons.append(str(caught.value))

    reasons: list[str] = []
    port = hold_port(socket.SOCK_DGRAM, "127.0.0.1").getsockname()[1]
    taken = replace(config, login_port=port, logging=LogSettings())
    run(test)
    [folder] = config.runs.iterdir()
    [entry] = [each for each in entries(folder) if each["event"] == "server.not_started"]
    assert (entry["level"], entry["area"]) == ("ERROR", "server")
    assert reasons[0] in entry["text"]
    assert str(port) in entry["text"]


def test_an_unexpected_error_at_the_start_is_in_the_file(
    config: Config, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    def fail() -> None:
        raise ZeroDivisionError(SECRET)

    monkeypatch.setattr(app, "TicketOffice", fail)

    async def test() -> None:
        with pytest.raises(ZeroDivisionError, match=SECRET):
            await App(config).__aenter__()

    run(test)
    [folder] = config.runs.iterdir()
    [entry] = entries(folder)
    assert (entry["event"], entry["level"]) == ("server.not_started", "ERROR")
    assert entry["text"].endswith(": ZeroDivisionError")
    assert "in fail" in entry["trace"]
    assert SECRET not in json.dumps(entry) + capfd.readouterr().err


def ends(config: Config, error: BaseException | None) -> list[dict[str, Any]]:
    """The events of the area "server" after the start, of an `App` that ends by `error`."""

    async def test() -> None:
        async with App(config):
            if error:
                raise error

    try:
        asyncio.run(test())
    except BaseException as caught:  # noqa: BLE001 - whatever the test gives
        assert caught is error or isinstance(caught, asyncio.CancelledError)
    [folder] = config.runs.iterdir()
    found = [each for each in entries(folder) if each["area"] == "server"]
    return found[1:]  # without `server.started`


def test_a_crash_is_no_normal_stop(config: Config) -> None:
    [failed] = ends(config, RuntimeError(SECRET))
    assert (failed["event"], failed["level"]) == ("server.failed", "ERROR")
    assert failed["text"].endswith(": RuntimeError")
    assert "in test" in failed["trace"]
    assert SECRET not in json.dumps(failed)


@pytest.mark.parametrize("error", [None, asyncio.CancelledError(), KeyboardInterrupt()], ids=repr)
def test_a_cancelled_run_is_a_normal_stop(config: Config, error: BaseException | None) -> None:
    [stopped] = ends(config, error)
    assert (stopped["event"], stopped["level"]) == ("server.stopped", "INFO")


def test_a_part_that_cannot_be_closed_is_no_normal_stop(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(self: Database) -> None:
        close(self)
        raise error

    close, error = Database.close, RuntimeError(SECRET)
    monkeypatch.setattr(Database, "close", fail)

    async def test() -> None:
        async with App(config):
            pass

    with pytest.raises(RuntimeError, match=SECRET):
        asyncio.run(test())
    [folder] = config.runs.iterdir()
    assert entries(folder)[-1]["event"] == "server.failed"


def test_a_flood_of_bad_datagrams_does_not_fill_the_log(config: Config) -> None:
    folder, port = Path(), 0

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder, port
            folder, port = server.run_folder, server.login_port
            await asyncio.to_thread(flood, port)
            # Each is answered in turn, so all before it were looked at.
            await asyncio.to_thread(sign_in, port)

    def flood(port: int) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            for _ in range(200):
                client.sendto(b"\x3f", ("127.0.0.1", port))

    run(test)
    found = entries(folder)
    assert len([each for each in found if each["event"] == "packet.unreadable"]) == 20
    [left_out] = [each for each in found if each["event"] == "port.events_left_out"]
    # A PC that is busy with something else looks at fewer: the port drops what it has no time for.
    dropped = sum(each["count"] for each in found if each["event"] == "server.datagrams_dropped")
    assert (left_out["port"], left_out["count"] + dropped) == (port, 180)
    assert found[0]["event"] == "server.started"


@pytest.fixture
def budgets(monkeypatch: pytest.MonkeyPatch) -> list[Budget]:
    """The budgets that servers make from now on."""
    made: list[Budget] = []

    def make() -> Budget:
        made.append(Budget())
        return made[-1]

    monkeypatch.setattr(app, "Budget", make)
    return made


class _FakeUdp:
    """The socket of a `GamePort` whose datagrams a test hands over itself."""

    number = 21030

    def close(self) -> None:
        pass


@dataclass
class _Taker:
    """In the place of a `Transport`: notes what it is given."""

    fails: bool = False
    strangers: set[str] = field(default_factory=set)
    taken: list[tuple[bytes, str]] = field(default_factory=list)
    too_long_ones: list[int] = field(default_factory=list)

    def standing(self, address: tuple[str, int]) -> Standing:
        return Standing.NEWCOMER if address[0] in self.strangers else Standing.KNOWN

    def too_long(self, data: bytes, address: tuple[str, int], now: float) -> bool:
        if len(data) > 4096:
            self.too_long_ones.append(len(data))
        return len(data) > 4096

    def receive(self, data: bytes, address: tuple[str, int], now: float) -> None:
        self.taken.append((data, address[0]))
        if self.fails:
            raise RuntimeError

    def close(self) -> None:
        pass


FLOODER, HONEST = ("192.0.2.1", 3074), ("192.0.2.2", 3074)


def fake_port(taker: _Taker, budget: Budget | None = None) -> GamePort:
    """To be called on a running loop. `_deliver` then plays the receiver's thread."""
    if budget is None:
        budget = Budget()
    loop = asyncio.get_running_loop()
    return GamePort(cast(UdpPort, _FakeUdp()), cast(Transport, taker), budget, loop)


async def take_all(port: GamePort) -> None:
    """Lets the loop run until nothing waits any more."""
    while len(port._waiting):
        await asyncio.sleep(0)


def test_one_address_has_a_quarter_of_the_places(caplog: pytest.LogCaptureFixture) -> None:
    async def test() -> None:
        port = fake_port(taker)
        # The loop does nothing meanwhile.
        for number in range(1100):
            port._deliver(b"%d" % number, FLOODER)
        port._deliver(b"honest", HONEST)
        assert not taker.taken
        await take_all(port)
        port.close()

    taker = _Taker()
    run(test)
    # The one who waits longest is first, and then has used more than the other.
    assert taker.taken[:2] == [(b"0", FLOODER[0]), (b"honest", HONEST[0])]
    assert taker.taken[2:] == [(b"%d" % n, FLOODER[0]) for n in range(1, 1024)]
    [event] = caught(caplog, "port.address_over_share")
    assert event.who == Who(address=FLOODER[0])
    [dropped] = caught(caplog, "server.datagrams_dropped")
    assert dropped.fields["count"] == 76
    assert not caught(caplog, "server.datagrams_waiting")  # there were places for others


def test_who_has_no_connection_gives_way_to_who_has_one(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def test() -> None:
        port = fake_port(taker)
        for _ in range(300):
            port._deliver(b"", FLOODER)
        port._deliver(b"honest", HONEST)
        await take_all(port)
        port._deliver(b"", FLOODER)  # there is room again
        await take_all(port)
        port.close()

    taker = _Taker(strangers={FLOODER[0]})
    run(test)
    assert [host for _, host in taker.taken] == [HONEST[0]] + [FLOODER[0]] * 129
    assert caught(caplog, "port.address_over_share")
    [dropped] = caught(caplog, "server.datagrams_dropped")
    assert dropped.fields["count"] == 172


def test_what_an_address_loses_does_not_hide_a_full_queue(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def test() -> None:
        port = fake_port(_Taker())
        for _ in range(1025):
            port._deliver(b"", FLOODER)
        for host in range(4096 - 1024 + 1):
            port._deliver(b"", (f"198.51.{host >> 8}.{host & 255}", 3074))
        port.close()

    run(test)
    [event] = caught(caplog, "server.datagrams_waiting")
    assert event.fields["count"] == 4096


def test_what_waits_cannot_be_long(caplog: pytest.LogCaptureFixture) -> None:
    async def test() -> None:
        port = fake_port(taker)
        port._deliver(bytes(65_507), FLOODER)  # the most that UDP carries
        port._deliver(bytes(4097), HONEST)
        port._deliver(bytes(4096), HONEST)
        assert len(port._waiting) == port._waiting.held(HONEST[0]) == 1
        await asyncio.sleep(0)
        port.close()

    taker = _Taker()
    run(test)
    assert taker.taken == [(bytes(4096), HONEST[0])]
    assert taker.too_long_ones == [65_507, 4097]  # which logs them
    assert not caught(caplog, "server.datagrams_dropped")


@pytest.mark.parametrize("fails", [False, True])
def test_the_places_are_given_back(fails: bool) -> None:
    async def test() -> None:
        port = fake_port(taker)
        for _ in range(3):
            for _ in range(1100):
                port._deliver(b"", FLOODER)
            await take_all(port)
            assert not len(port._waiting)
        assert len(taker.taken) == 3 * 1024
        port._deliver(b"", FLOODER)
        port.close()
        assert not len(port._waiting)

    taker = _Taker(fails)
    run(test)


def test_the_places_are_counted_right_while_both_threads_work() -> None:
    async def test() -> None:
        port = fake_port(taker)
        await asyncio.to_thread(deliver, port)
        await take_all(port)
        assert not len(port._waiting)
        assert len(taker.taken) + port._dropped == 20_000

    def deliver(port: GamePort) -> None:
        for number in range(20_000):
            port._deliver(b"", (f"192.0.2.{number % 3}", 3074))

    taker = _Taker()
    run(test)


def test_many_datagrams_wake_the_loop_once(monkeypatch: pytest.MonkeyPatch) -> None:
    async def test() -> None:
        loop = asyncio.get_running_loop()
        wake = loop.call_soon_threadsafe

        def count_it(*args: Any) -> asyncio.Handle:
            woken.append(args[0])
            return wake(*args)

        monkeypatch.setattr(loop, "call_soon_threadsafe", count_it)
        port = fake_port(taker)
        for round_ in range(1, 4):
            for _ in range(500):
                port._deliver(b"", FLOODER)
            for _ in range(5):
                await asyncio.sleep(0)
            await take_all(port)
            await asyncio.sleep(0)
            assert len(taker.taken) == 500 * round_
            assert len(woken) == round_

    woken: list[object] = []
    taker = _Taker(fails=True)
    monkeypatch.setattr("acb.ports._TAKING", 60.0)
    run(test)


def test_what_waits_at_one_port_leaves_the_other_its_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    async def test() -> None:
        flooded, other = fake_port(taker), fake_port(taker)
        for _ in range(100):
            flooded._deliver(b"", FLOODER)
        other._deliver(b"honest", HONEST)
        await take_all(flooded)
        await take_all(other)

    taker = _Taker()
    monkeypatch.setattr("acb.ports._TAKING", 0.0)
    run(test)
    assert len(taker.taken) == 101
    assert taker.taken.index((b"honest", HONEST[0])) < 5


def test_whoever_used_least_is_taken_first(monkeypatch: pytest.MonkeyPatch) -> None:
    async def test() -> None:
        budget = Budget()
        port = fake_port(taker, budget)
        budget.spend(FLOODER[0], 0.5, time.monotonic())
        budget.spend(HONEST[0], 0.1, time.monotonic())
        for _ in range(3):
            port._deliver(b"", FLOODER)
        port._deliver(b"", HONEST)
        port._deliver(b"", ("192.0.2.3", 3074))
        await take_all(port)
        port.close()

    taker = _Taker()
    run(test)
    assert [host for _, host in taker.taken] == ["192.0.2.3", HONEST[0]] + [FLOODER[0]] * 3


@pytest.mark.parametrize("fails", [1, 3])
def test_a_loop_that_cannot_be_woken_once_is_woken_later(
    fails: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def test() -> None:
        loop = asyncio.get_running_loop()
        wake = loop.call_soon_threadsafe

        def fail(*args: Any) -> asyncio.Handle:
            tries.append(None)
            if len(tries) <= fails:
                raise RuntimeError
            return wake(*args)

        monkeypatch.setattr(loop, "call_soon_threadsafe", fail)
        port = fake_port(taker)
        for _ in range(fails):
            with pytest.raises(RuntimeError):  # which the receiver's thread logs
                port._deliver(b"lost", HONEST)
        port._deliver(b"later", HONEST)
        for _ in range(5):
            await asyncio.sleep(0)
        port.close()

    tries: list[None] = []
    taker = _Taker()
    run(test)
    assert taker.taken == [(b"lost", HONEST[0])] * fails + [(b"later", HONEST[0])]


def test_an_address_over_its_budget_costs_the_loop_nothing() -> None:
    async def test() -> None:
        budget = Budget()
        port = fake_port(taker, budget)
        budget.spend(FLOODER[0], 50.0, time.monotonic())
        for _ in range(10):
            port._deliver(b"", FLOODER)
        port._deliver(b"honest", HONEST)
        assert len(port._waiting) == 1
        assert budget.refused == 10
        await asyncio.sleep(0)
        port.close()

    taker = _Taker()
    run(test)
    assert taker.taken == [(b"honest", HONEST[0])]


@pytest.mark.parametrize("method", ["allows", "spend"])
@pytest.mark.parametrize("fails", [1, 100])
def test_a_failing_budget_does_not_make_a_port_deaf(
    method: str, fails: int, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def test() -> None:
        budget = Budget()
        port = fake_port(taker, budget)
        original = getattr(budget, method)

        def fail(*args: Any) -> Any:
            if threading.current_thread() is loop_thread and args[0] == HONEST[0]:
                calls.append(None)
                if len(calls) <= fails:
                    raise RuntimeError
            return original(*args)

        loop_thread = threading.current_thread()
        monkeypatch.setattr(budget, method, fail)
        for number in range(100):
            await asyncio.to_thread(port._deliver, b"%d" % number, HONEST)
            await take_all(port)
        port._deliver(b"other", FLOODER)
        await take_all(port)
        assert not len(port._waiting)
        port.close()

    taker = _Taker()
    calls: list[None] = []
    run(test)
    lost = fails if method == "allows" else 0
    assert taker.taken[:-1] == [(b"%d" % n, HONEST[0]) for n in range(lost, 100)]
    assert taker.taken[-1] == (b"other", FLOODER[0])
    failed = caught(caplog, "server.step_failed")
    assert [each.error for each in failed] == ["RuntimeError"] * min(fails, 5)
    left_out = caught(caplog, "server.datagram_failures_left_out")
    assert [each.fields["count"] for each in left_out] == ([95] if fails == 100 else [])


def test_strangers_do_not_hide_that_all_places_are_taken(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def test() -> None:
        strangers = {f"192.0.2.{number}" for number in range(256)} | {"192.0.3.1"}
        port = fake_port(_Taker(strangers=strangers))
        for host in strangers:
            port._deliver(b"", (host, 3074))
        for number in range(4097):
            port._deliver(b"", (f"198.51.{number >> 8}.{number & 255}", 3074))
        port._deliver(b"", ("192.0.3.1", 3074))
        port.close()

    run(test)
    events = caught(caplog, "server.datagrams_waiting")
    assert [event.fields["count"] for event in events] == [256, 4096]


def test_what_waits_when_the_budget_ends_is_dropped() -> None:
    async def test() -> None:
        budget = Budget()
        port = fake_port(taker, budget)
        port._deliver(b"", FLOODER)
        budget.spend(FLOODER[0], 50.0, time.monotonic())
        await asyncio.sleep(0)
        assert (budget.refused, len(port._waiting)) == (1, 0)
        port.close()

    taker = _Taker()
    run(test)
    assert not taker.taken


def test_only_the_secure_port_keeps_players_and_not_tracking(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def test() -> None:
        async with App(config) as server:
            assert keeps == {server.login_port: (False, 105), server.secure_port: (True, 105)}

    def make(*args: Any, **kwargs: Any) -> Transport:
        keeps[kwargs["port"]] = kwargs["keeps_players"], kwargs["shared_principal"]
        return Transport(*args, **kwargs)

    keeps: dict[int, tuple[bool, int]] = {}
    monkeypatch.setattr(app, "Transport", make)
    run(test)


def test_a_dropped_request_is_answered_later(config: Config, budgets: list[Budget]) -> None:
    def play(port: int) -> None:
        player = Player(port)
        with player.socket:
            player.connect()
            player.sequence += 1
            login = Login(username="testplayer1")
            request = RequestEnvelope(
                login.protocol, player.sequence, login.method, login.encode()
            ).encode()
            [budget] = budgets
            budget.spend("127.0.0.1", 5.5, time.monotonic())  # it is below zero for 2.5 s
            player.send(PacketType.DATA, Flag.RELIABLE | Flag.HAS_SIZE, request)
            player.socket.settimeout(1)
            with pytest.raises(TimeoutError):
                player.socket.recv(65535)
            assert budget.refused == 1
            time.sleep(2)
            player.socket.settimeout(5)
            player.send(PacketType.DATA, Flag.RELIABLE | Flag.HAS_SIZE, request)
            player.receive(PacketType.DATA, ack=True)
            answer = decode_envelope(player.receive(PacketType.DATA, ack=False))
            assert isinstance(answer, ReplyEnvelope)
            assert LoginReply.decode(answer.body).principal == 65536
            assert budget.refused == 1

    async def test() -> None:
        async with App(config) as server:
            await asyncio.to_thread(play, server.login_port)

    run(test)


def test_both_ports_charge_one_budget_also_after_an_error(
    config: Config, monkeypatch: pytest.MonkeyPatch, budgets: list[Budget]
) -> None:
    async def test() -> None:
        async with App(config) as server:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
                for port in (server.login_port, server.secure_port):
                    client.sendto(b"\0", ("127.0.0.1", port))
                while len(spent) < 2:
                    await asyncio.sleep(0.01)

    def receive(self: Transport, *_: object) -> None:
        clock[0] += 5
        raise RuntimeError

    def spend(self: Budget, host: str, seconds: float, now: float) -> None:
        spent.append((host, seconds))

    clock = [100.0]
    spent: list[tuple[str, float]] = []
    # Of the module `time`, `acb.ports` uses only these two.
    times = SimpleNamespace(perf_counter=lambda: clock[0], monotonic=time.monotonic)
    monkeypatch.setattr("acb.ports.time", times)
    monkeypatch.setattr(Transport, "receive", receive)
    monkeypatch.setattr(Budget, "spend", spend)
    run(test)
    assert len(budgets) == 1
    assert spent == [("127.0.0.1", 5.0)] * 2


def test_a_flood_from_one_address_leaves_the_others(
    config: Config, monkeypatch: pytest.MonkeyPatch, budgets: list[Budget]
) -> None:
    folder = Path()

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            flooder = asyncio.create_task(asyncio.to_thread(flood, server.login_port))
            try:
                while not budgets[0].refused:
                    await asyncio.sleep(0.05)
                before = budgets[0].refused
                address = scenario.ServerAddress("127.0.0.1", server.http_port)
                await scenario.reach_menu(address, good_link(), lambda _: None)
                assert budgets[0].refused > before  # the flood went on
            finally:
                over.set()
                await flooder

    def flood(port: int) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.bind(("127.0.0.2", 0))
            end = time.monotonic() + 15  # so that a server without a budget fails soon
            while not over.is_set() and time.monotonic() < end:
                client.sendto(b"\0", ("127.0.0.1", port))
                time.sleep(0.001)
        over.set()

    def receive(self: Transport, data: bytes, address: tuple[str, int], now: float) -> None:
        """What the flood sends keeps the event loop busy, as a slow call does."""
        if address[0] == "127.0.0.2":
            if not over.is_set():
                time.sleep(0.1)
        else:
            original(self, data, address, now)

    over = threading.Event()
    original = Transport.receive
    monkeypatch.setattr(Transport, "receive", receive)
    run(test)
    [event] = [each for each in entries(folder) if each["event"] == "port.address_over_budget"]
    assert (event["level"], event["area"]) == ("WARNING", "connection")
    assert event["address"] == "127.0.0.2"


def test_eight_simulated_players_at_one_address(config: Config, budgets: list[Budget]) -> None:
    folder = Path()

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            address = scenario.ServerAddress("127.0.0.1", server.http_port)
            await asyncio.gather(
                *(
                    scenario.reach_menu(address, good_link(), reports.append, f"testplayer{number}")
                    for number in range(1, 9)
                )
            )

    reports: list[str] = []
    run(test)
    assert len([line for line in reports if "reached the multiplayer menu" in line]) == 8
    assert budgets[0].refused == 0
    found = entries(folder)
    limits = {"port.address_over_budget", "port.address_over_share", "connection.no_place"}
    assert not limits & {each["event"] for each in found}
    assert not [each for each in found if each["event"].endswith("events_left_out")]
    assert "gave way" not in {each.get("reason") for each in found}


def test_the_stop_tells_how_many_addresses_were_left_out(
    config: Config, budgets: list[Budget]
) -> None:
    folder = Path()

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            now = time.monotonic()
            for number in range(1, 8):
                budgets[0].spend(f"192.0.2.{number}", 50.0, now)
                budgets[0].allows(f"192.0.2.{number}", now)

    run(test)
    [left_out] = [e for e in entries(folder) if e["event"] == "port.budget_events_left_out"]
    assert left_out["count"] == 2


def test_starts_that_fail_delete_no_log(
    config: Config, hold_port: Callable[..., socket.socket]
) -> None:
    good = [config.runs / f"2026-01-0{day}-10-00-00" for day in (1, 2, 3)]
    for folder in good:
        folder.mkdir(parents=True)
        (folder / "events.jsonl").touch()
    port = hold_port(socket.SOCK_DGRAM, "127.0.0.1").getsockname()[1]
    taken = replace(config, login_port=port, logging=LogSettings(keep_runs=len(good)))

    async def test() -> None:
        for _ in range(4):
            with pytest.raises(StartError):
                await App(taken).__aenter__()

    run(test)
    assert len(list(config.runs.iterdir())) == 7
    assert [folder for folder in good if not (folder / "events.jsonl").exists()] == []


def test_a_start_cleans_up_and_logs_it(config: Config) -> None:
    old = [config.runs / f"2026-01-0{day}-10-00-00" for day in (1, 2, 3)]
    for folder in old:
        folder.mkdir(parents=True)
        (folder / "events.jsonl").touch()
    (old[0] / "traffic.acbcap").touch()

    async def test() -> None:
        async with App(replace(config, logging=LogSettings(keep_runs=2))) as server:
            assert sorted(config.runs.iterdir()) == [old[0], old[2], server.run_folder]
            found = entries(server.run_folder)
            [cleaned] = [each for each in found if each["event"] == "server.runs_cleaned"]
            assert cleaned["count"] == 1

    run(test)
    assert (old[0] / "events.jsonl").exists()


def test_a_failed_clean_up_does_not_stop_the_start(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(runs: Path, current: Path) -> list[Path]:
        raise PermissionError

    monkeypatch.setattr("acb.log.runs._older", refuse)

    async def test() -> None:
        async with App(config) as server:
            found = entries(server.run_folder)
            [failed] = [each for each in found if each["event"] == "server.runs_not_listed"]
            assert failed["level"] == "WARNING"

    run(test)


def test_without_a_log_file_there_is_no_start(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: FileSink) -> None:
        raise PermissionError(13, "denied")

    monkeypatch.setattr(FileSink, "open", refuse)

    async def test() -> None:
        with pytest.raises(StartError, match=r"server\.runs.*denied"):
            await App(config).__aenter__()

    run(test)
    assert not logging.getLogger("acb").handlers


def test_a_log_that_is_not_written_in_time_does_not_fail_the_stop(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def late(writer: Writer, deadline: float) -> bool:
        stop(writer, deadline)
        return False

    stop = Writer.stop
    monkeypatch.setattr(Writer, "stop", late)
    folder = Path()

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder

    run(test)
    assert entries(folder)[-1]["text"] == "server stopped"


# Who is online


#: Public, with eight slots.
PROPERTIES = {3: 8, 4: 0, 0x65: 7, 0x66: 0, 0x67: 1, 0x6B: 1, 0x6C: 4, 0x6E: 1, 0x70: 0}
LISTED = [SessionProperty(id=key, value=value) for key, value in PROPERTIES.items()]


@pytest.fixture
def silence(monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """Makes one second of silence the end of a connection, from the call on. Not from the start,
    or a slow sign-in of the next player would end those who wait for it."""
    monkeypatch.setattr("acb.prudp.transport._SILENCE_CHECK", 0.2)
    return lambda: monkeypatch.setattr("acb.prudp.transport._MAX_SILENCE", 1.0)


@asynccontextmanager
async def console(server: App, name: str) -> AsyncIterator[scenario.Player]:
    """A simulated player who is registered and has its settings archive."""
    address = scenario.ServerAddress("127.0.0.1", server.http_port)
    async with scenario.signed_in(address, good_link(), lambda _: None, name) as player:
        await player.register()
        await player.download()
        yield player


def good_link() -> LossyLink:
    return LossyLink(0, duplicate=0, reorder=0, seed=1)


async def host_session(host: scenario.Player, *others: scenario.Player) -> SessionKey:
    key = (await host.ask(CreateSession(type_id=1, properties=LISTED), CreateSessionReply)).key
    everybody = [player.principal for player in (host, *others)]
    await host.ask(AddParticipants(key=key, public_participants=everybody), AddParticipantsReply)
    return key


async def search(player: scenario.Player) -> list[SessionSearchResult]:
    request = SearchSessions(type_id=1, query_mode=1)
    return (await player.ask(request, SearchSessionsReply)).sessions


async def until(condition: Callable[[], bool], *alive: scenario.Player) -> None:
    """Waits, while these players go on talking to the server."""
    while not condition():
        for player in alive:
            await search(player)
        await asyncio.sleep(0.05)


def is_closed(server: App, client: SimulatedClient, vport: int, reason: str) -> bool:
    end = ("connection.closed", f"127.0.0.1:{client.address[1]}", vport, reason)
    return any(
        (each["event"], each.get("address"), each.get("vport"), each.get("reason")) == end
        for each in entries(server.run_folder)
    )


def problems(folder: Path) -> list[str]:
    """The warnings and errors, without those of the simulated ticket."""
    expected = "PSN ticket of 31 bytes cannot be read"
    return [
        line
        for line in events(folder).splitlines()
        if ("WARNING" in line or "ERROR" in line) and expected not in line
    ]


def test_a_silent_host_disappears_from_the_search(
    config: Config, silence: Callable[[], None]
) -> None:
    async def test() -> None:
        async with (
            App(config) as server,
            console(server, "testplayer1") as host,
            console(server, "testplayer2") as guest,
        ):
            key = await host_session(host)
            assert [found.key for found in await search(guest)] == [key]
            host.client.vanish()
            silence()
            await until(lambda: not list(server.matchmaking.sessions), guest)
            assert await search(guest) == []
            assert server.matchmaking.players.find(host.principal) is None
            assert server.matchmaking.players.find(guest.principal) is not None
            assert len(problems(server.run_folder)) == 1
            [gone] = [e for e in entries(server.run_folder) if e["event"] == "player.offline"]
            assert (gone["level"], gone["area"]) == ("WARNING", "player")
            assert (gone["principal"], gone["reason"]) == (host.principal, "silent")
            assert (gone["ended"], gone["left"]) == ([key.session_id], [])

    run(test)


def test_a_goodbye_ends_the_session_at_once(config: Config) -> None:
    async def test() -> None:
        async with (
            App(config) as server,
            console(server, "testplayer1") as host,
            console(server, "testplayer2") as guest,
        ):
            await host_session(host)
            assert len(await search(guest)) == 1
            await host.client.close()
            assert await search(guest) == []
            assert problems(server.run_folder) == []
            [gone] = [e for e in entries(server.run_folder) if e["event"] == "player.offline"]
            assert (gone["level"], gone["reason"]) == ("INFO", "disconnected")
            assert (gone["player"], gone["ended"], gone["left"]) == ("testplayer1", [1], [])

    run(test)


def test_a_guest_takes_over_from_a_silent_host(config: Config, silence: Callable[[], None]) -> None:
    async def test() -> None:
        async with (
            App(config) as server,
            console(server, "testplayer1") as host,
            console(server, "testplayer2") as guest,
            console(server, "testplayer3") as third,
        ):
            key = await host_session(host, guest)
            [session] = server.matchmaking.sessions
            host.client.vanish()
            silence()
            await until(lambda: session.host is None, guest, third)
            assert await search(third) == []
            await guest.ask(MigrateSession(key=key), MigrateSessionReply)
            [found] = await search(third)
            assert (found.key, found.host_principal) == (key, guest.principal)
            assert session.public == [guest.principal]

    run(test)


def test_a_session_that_nobody_takes_over_ends_by_itself(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def test() -> None:
        async with (
            App(config) as server,
            console(server, "testplayer1") as host,
            console(server, "testplayer2") as guest,
        ):
            await host_session(host, guest)
            [session] = server.matchmaking.sessions
            await host.client.close()
            assert list(server.matchmaking.sessions) == [session]
            assert session.host is None
            monkeypatch.setattr("acb.game.sessions.LONGEST_WAIT", 0.3)
            # Nobody calls anything from here on.
            while list(server.matchmaking.sessions):
                await asyncio.sleep(0.05)
            assert server.matchmaking.players.find(guest.principal) is not None
            assert problems(server.run_folder) == []

    run(test)


def test_the_end_of_the_old_connection_leaves_the_new_session(
    config: Config, silence: Callable[[], None]
) -> None:
    async def test() -> None:
        async with (
            App(config) as server,
            console(server, "testplayer1") as old,
            console(server, "testplayer2") as guest,
        ):
            await host_session(old)
            old.client.vanish()
            async with console(server, "testplayer1") as new:
                assert new.principal == old.principal
                assert new.client.address != old.client.address
                assert await search(guest) == []
                key = await host_session(new)
                before = problems(server.run_folder)
                silence()
                await until(lambda: is_closed(server, old.client, 15, "silent"), new, guest)
                assert [found.key for found in await search(guest)] == [key]
                assert problems(server.run_folder) == before
                # The old registration ended when the new one came, and not once more.
                found = [e for e in entries(server.run_folder) if e["event"] == "player.offline"]
                assert [(e["player"], e["reason"], e["ended"]) for e in found] == [
                    ("testplayer1", "registered again on another connection", [1])
                ]
                [closed] = [
                    e
                    for e in entries(server.run_folder)
                    if (e["event"], e.get("reason")) == ("connection.closed", "silent")
                    and e["vport"] == 15
                ]
                assert found[0]["connection"] == closed["connection"]
                assert found[0]["address"] == closed["address"]
                player = server.matchmaking.players.find(new.principal)
                assert player is not None
                assert player.public_url.port == new.client.address[1]

    run(test)


def test_the_login_port_does_not_touch_sessions(
    config: Config, silence: Callable[[], None]
) -> None:
    async def test() -> None:
        async with (
            App(config) as server,
            console(server, "testplayer1") as host,
            console(server, "testplayer2") as guest,
        ):
            await host_session(host, guest)
            [session] = server.matchmaking.sessions
            tracking = SimulatedClient("127.0.0.1", server.login_port, good_link(), 14)
            await tracking.connect()
            await tracking.call(Login(username="Tracking"))
            again = SimulatedClient("127.0.0.1", server.login_port, good_link(), beside=tracking)
            await again.connect()
            await again.call(Login(username="testplayer1"))
            await again.close()
            tracking.vanish()
            silence()
            await until(lambda: is_closed(server, tracking, 14, "silent"), host, guest)
            assert is_closed(server, again, 15, "disconnected")
            assert list(server.matchmaking.sessions) == [session]
            assert session.host == host.principal
            assert session.public == [host.principal, guest.principal]
            assert problems(server.run_folder) == []

    run(test)


def test_stopping_the_server_closes_everything_quietly(config: Config) -> None:
    folder = Path()

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            async with (
                console(server, "testplayer1") as host,
                console(server, "testplayer2") as guest,
            ):
                await host_session(host, guest)
                await asyncio.sleep(0.2)  # for the last acknowledgements
                await server.__aexit__(None, None, None)
                assert list(server.matchmaking.sessions) == []

    run(test)
    assert problems(folder) == []
    text = events(folder)
    assert text.count("is offline, the server stopped") == 2
    assert text.splitlines()[-1].endswith("server stopped")


def test_the_server_calls_a_player_and_numbers_its_calls(config: Config) -> None:
    def introduce(caller: Player, principal: int) -> None:
        target = Url("prudp", {"PID": str(principal)})
        caller.call(RequestProbeInitiation(target_urls=[target]), RequestProbeInitiationReply)

    def next_call(player: Player, number: int) -> InitiateProbe:
        """Those before it, and the replies, come again, as this client acknowledges nothing."""
        while True:
            envelope = decode_envelope(player.receive(PacketType.DATA, ack=False))
            if isinstance(envelope, RequestEnvelope) and envelope.call_id >= number:
                assert (envelope.call_id, envelope.protocol, envelope.method) == (number, 3, 2)
                return InitiateProbe.decode(envelope.body)

    def talk(login_port: int, port: int) -> None:
        one, two, three = (Player(port) for _ in range(3))
        with one.socket, two.socket, three.socket:
            principals = []
            for number, player in enumerate((one, two, three), 1):
                name = f"testplayer{number}"
                login = sign_in(login_port, name)
                principals.append(login.principal)
                player.connect(challenge(login, name))
                address = Url("prudp", {"address": f"192.0.2.{number}", "port": "3074"})
                player.call(Register(urls=[address]), RegisterReply)
            introduce(one, principals[1])
            assert next_call(two, 1).url.address == "192.0.2.1"
            introduce(three, principals[1])
            assert next_call(two, 2).url.address == "192.0.2.3"
            introduce(one, principals[2])
            assert next_call(three, 1).url.address == "192.0.2.1"

    async def test() -> None:
        async with App(config) as server:
            await asyncio.to_thread(talk, server.login_port, server.secure_port)
            assert "ERROR" not in events(server.run_folder)

    run(test)


# The overlay


def test_get_user_token_gives_a_token(config: Config) -> None:
    async def test() -> None:
        async with App(config) as server, console(server, "testplayer1") as player:
            token = (await player.ask(GetUserToken(), GetUserTokenReply)).token
            assert server.overlay_tokens.player(token) == player.principal
            [given] = [e for e in entries(server.run_folder) if e["event"] == "overlay.token_given"]
            assert (given["area"], given["level"]) == ("overlay", "INFO")
            assert (given["token_label"], given["player"]) == (label(token), "testplayer1")

    run(test)


def test_with_enforce_only_a_valid_ticket_gets_a_token(config: Config) -> None:
    key = rpcn_key()
    (config.assets / "ticket_public.pem").write_bytes(key.pem)
    tokens = []

    def ask_twice(port: int, login: LoginReply) -> None:
        player = Player(port)
        with player.socket:
            player.connect(challenge(login))
            tokens.append(player.call(GetUserToken(), GetUserTokenReply).token)
            genuine = AnyValue("SonyNPTicket", rpcn_ticket(key))
            player.call(RegisterEx(urls=[], login_data=genuine), RegisterExReply)
            tokens.append(player.call(GetUserToken(), GetUserTokenReply).token)

    async def test() -> None:
        async with App(replace(config, ticket_trust="enforce")) as server:
            login = await asyncio.to_thread(sign_in, server.login_port)
            await asyncio.to_thread(ask_twice, server.secure_port, login)
            assert tokens[0] == ""
            assert server.overlay_tokens.player(tokens[1]) == login.principal

    run(test)


@pytest.mark.parametrize("silent", [True, False], ids=["silent", "goodbye"])
def test_a_lost_connection_ends_the_token(
    config: Config, silence: Callable[[], None], silent: bool
) -> None:
    async def test() -> None:
        async with (
            App(config) as server,
            console(server, "testplayer1") as lost,
            console(server, "testplayer2") as other,
        ):
            token = (await lost.ask(GetUserToken(), GetUserTokenReply)).token
            kept = (await other.ask(GetUserToken(), GetUserTokenReply)).token
            tokens = server.overlay_tokens
            assert tokens.player(token) == lost.principal
            if silent:
                lost.client.vanish()
                silence()
            else:
                await lost.client.close()
            await until(lambda: tokens.player(token) is None, other)
            reason = "silent" if silent else "disconnected"
            assert is_closed(server, lost.client, 15, reason)
            assert tokens.player(kept) == other.principal

    run(test)


def test_a_token_ends_when_its_connection_stands_for_somebody_else(config: Config) -> None:
    key = rpcn_key()
    (config.assets / "ticket_public.pem").write_bytes(key.pem)
    proven = RegisterEx(urls=[], login_data=AnyValue("SonyNPTicket", rpcn_ticket(key)))
    found = []

    def play(port: int, login: LoginReply, tokens: OverlayTokens) -> None:
        player = Player(port)

        def give() -> str:
            token: str = player.call(GetUserToken(), GetUserTokenReply).token
            assert tokens.player(token) == login.principal
            return token

        with player.socket:
            player.connect(challenge(login))
            player.call(Register(urls=[]), RegisterReply)
            token = give()
            player.call(Register(urls=[]), RegisterReply)  # nothing was proved before either
            player.call(proven, RegisterExReply)
            found.append(tokens.player(token))
            player.call(proven, RegisterExReply)
            found.append(tokens.player(token))
            player.call(Register(urls=[]), RegisterReply)
            found.append(tokens.player(token))
            token = give()
            player.call(Login(username="testplayer1"), LoginReply)
            found.append(tokens.player(token))
            player.call(Login(username="testplayer2"), LoginReply)
            found.append(tokens.player(token))

    async def test() -> None:
        async with App(replace(config, ticket_trust="log")) as server:
            login = await asyncio.to_thread(sign_in, server.login_port)
            await asyncio.to_thread(play, server.secure_port, login, server.overlay_tokens)
            pid = login.principal
            assert found == [pid, pid, None, pid, None]

    run(test)


def test_with_enforce_a_refused_registration_ends_the_token(config: Config) -> None:
    key = rpcn_key()
    (config.assets / "ticket_public.pem").write_bytes(key.pem)
    proven = RegisterEx(urls=[], login_data=AnyValue("SonyNPTicket", rpcn_ticket(key)))

    def play(port: int, login: LoginReply, tokens: OverlayTokens) -> None:
        player = Player(port)
        with player.socket:
            player.connect(challenge(login))
            player.call(proven, RegisterExReply)
            token = player.call(GetUserToken(), GetUserTokenReply).token
            assert tokens.player(token) == login.principal
            player.refusal(Register(urls=[]))
            assert tokens.player(token) is None

    async def test() -> None:
        async with App(replace(config, ticket_trust="enforce")) as server:
            login = await asyncio.to_thread(sign_in, server.login_port)
            await asyncio.to_thread(play, server.secure_port, login, server.overlay_tokens)

    run(test)


SERVICE = "/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/XML/UplayUserId"


def test_the_overlay_gets_the_menu_of_its_player(config: Config) -> None:
    async def test() -> None:
        async with App(config) as server, console(server, "testplayer1") as player:

            async def menu(token: str) -> ElementTree.Element:
                target, headers = f"{SERVICE}/PS3/ACB/en-US/", {"Token": token}
                status, body = await asyncio.to_thread(fetch, server.http_port, target, headers)
                assert status == 200
                return ElementTree.fromstring(body)

            form = UbiAccount(
                username="testplayer1", password="invented1", email="player1@example.com"
            )
            reply = await player.ask(CreateAccount(account=form), CreateAccountReply)
            assert reply.problems == []
            token = (await player.ask(GetUserToken(), GetUserTokenReply)).token
            shown = await menu(token)
            assert shown.findtext("User/UserName") == "testplayer1"
            assert shown.findtext("AccountBalance") == str(config.sign_up_units)
            assert shown.findtext("History/UserHistory/Type") == "Grant"
            assert (await menu("invented")).findtext("User/UserName") == ""
            found = entries(server.run_folder)
            opened = [e["player_known"] for e in found if e["event"] == "overlay.opened"]
            assert opened == [True, False]

    run(test)


@pytest.fixture
def shop(config: Config) -> Config:
    """With one reward for 20 units, and 30 for each new account."""
    reward = {
        "code": "ACBREWARD02",
        "name": "Invented Robes",
        "description": "Wear them.",
        "tokenCost": 20,
        "rewardTypeName": "Single Player",
        "gameCode": "AC_BH",
    }
    catalog = config.assets / "uplay" / "catalog.json"
    catalog.write_text(json.dumps({"rewards": [reward], "actions": []}), encoding="utf-8")
    return replace(config, sign_up_units=30)


async def token_of_new_account(player: scenario.Player) -> str:
    form = UbiAccount(username="testplayer1", password="invented1", email="player1@example.com")
    reply = await player.ask(CreateAccount(account=form), CreateAccountReply)
    assert reply.problems == []
    return (await player.ask(GetUserToken(), GetUserTokenReply)).token


def buy(port: int, token: str) -> tuple[int, str | None]:
    """The status, and the balance or the name of the fault."""
    body = (
        b'<BuyRewardRESTXML xmlns="http://tempuri.org/"><accountType>UplayPoint</accountType>'
        b"<rewardCode>ACBREWARD02</rewardCode></BuyRewardRESTXML>"
    )
    status, answer = fetch(port, f"{SERVICE}/Rewards/PS3", {"Token": token}, body)
    root = ElementTree.fromstring(answer)
    return status, root.text if status == 200 else root.findtext("FaultDesc")


def bought(config: Config) -> tuple[list[int], list[OwnedReward]]:
    """What the database of a stopped server has of the only account."""
    with closing(Database(config.data / "acb.sqlite")) as database:
        entries = database.units.entries(1)
        return [entry.delta for entry in entries], database.units.owned(1)


def test_twenty_purchases_at_once_charge_once(shop: Config) -> None:
    answers: list[tuple[int, str | None]] = []
    together = threading.Barrier(20)

    async def test() -> None:
        async with App(shop) as server, console(server, "testplayer1") as player:
            token = await token_of_new_account(player)

            def one() -> None:
                together.wait(5)
                answers.append(buy(server.http_port, token))

            threads = [threading.Thread(target=one) for _ in range(20)]
            for thread in threads:
                thread.start()
            for thread in threads:
                await asyncio.to_thread(thread.join, 10)
            found = [e["event"] for e in entries(server.run_folder)]
            assert found.count("overlay.reward_bought") == 1

    run(test)
    assert answers == [(200, "10")] * 20
    assert bought(shop) == ([-20, 30], [OwnedReward("ACBREWARD02", "PS3")])


@pytest.mark.parametrize("allowed", [False, True])
def test_the_setting_lets_a_player_change_the_password(config: Config, allowed: bool) -> None:
    quote = (
        b"<ArrayOfUserProfileData><UserProfileData><Field>Quote</Field><Value>Invented</Value>"
        b"</UserProfileData></ArrayOfUserProfileData>"
    )
    password = (
        b"<ArrayOfKeyValuePair><KeyValuePair><Key>Password</Key><Value>invented3</Value>"
        b"</KeyValuePair></ArrayOfKeyValuePair>"
    )

    async def test() -> None:
        changed = replace(config, credential_edits=allowed)
        async with App(changed) as server, console(server, "testplayer1") as player:
            headers = {"Token": await token_of_new_account(player)}
            for call, body, expected in (
                ("Profile", quote, 200),
                ("UserInfos", password, 200 if allowed else 400),
            ):
                target = f"{SERVICE}/{call}"
                status, _ = await asyncio.to_thread(fetch, server.http_port, target, headers, body)
                assert status == expected

    run(test)
    with closing(Database(config.data / "acb.sqlite")) as database:
        [account] = database.accounts.all()
        assert account.quote == "Invented"
        [(principal, _)] = database.accounts.signed_in(1)
        found = sign_in_to(database.accounts, "testplayer1", "invented3", principal)
        assert (found is not None) == allowed


def test_an_ended_token_buys_nothing(shop: Config) -> None:
    async def test() -> None:
        async with App(shop) as server, console(server, "testplayer1") as player:
            token = await token_of_new_account(player)
            target, headers = f"{SERVICE}/PS3/ACB/en-US/", {"Token": token}
            status, menu = await asyncio.to_thread(fetch, server.http_port, target, headers)
            assert status == 200
            assert ElementTree.fromstring(menu).findtext("AccountBalance") == "30"
            await player.client.close()
            await until(lambda: server.overlay_tokens.player(token) is None)
            answer = await asyncio.to_thread(buy, server.http_port, token)
            assert answer == (403, "Uplay: UbiAccountNotFound")

    run(test)
    assert bought(shop) == ([30], [])


def test_the_game_is_told_of_the_reward(shop: Config) -> None:
    """It asks at its next start, over a connection of its own."""

    async def rewards(player: scenario.Player) -> list[str]:
        reply = await player.ask(GetRewards(count=100, culture_name="en-US"), GetRewardsReply)
        return [each.code for each in reply.rewards]

    async def test() -> None:
        async with App(shop) as server:
            async with console(server, "testplayer1") as player:
                token = await token_of_new_account(player)
                assert await rewards(player) == []
                answer = await asyncio.to_thread(buy, server.http_port, token)
                assert answer == (200, "10")
            async with console(server, "testplayer1") as player:
                assert await rewards(player) == ["ACBREWARD02"]

    run(test)


def test_no_token_is_logged(config: Config, capfd: pytest.CaptureFixture[str]) -> None:
    """With everything turned on. The recording has it, as it has passwords, but no command
    shows it from there."""
    folder, token = Path(), ""

    async def test() -> None:
        async with App(settings) as server, console(server, "testplayer1") as player:
            nonlocal folder, token
            folder = server.run_folder
            token = (await player.ask(GetUserToken(), GetUserTokenReply)).token
            headers = {"Token": token}
            status, _ = await asyncio.to_thread(fetch, server.http_port, "/u/Uplay/x", headers)
            assert status == 404

    everything = Levels(logging.DEBUG)
    logs = LogSettings(console=everything, file=everything)
    settings = replace(config, traffic_log=True, logging=logs)
    run(test)
    [asked] = [e for e in entries(folder) if e.get("path") == "/u/Uplay/x"]
    assert asked["token_label"] == label(token)
    main(["decode", str(folder / "traffic.acbcap"), "--protocol", "0x78"])
    shown = capfd.readouterr()
    assert "reply UPLAY_WIN method=11" in shown.out
    text = (folder / "events.jsonl").read_text(encoding="ascii")
    assert label(token) in text
    for secret in token, token.encode().hex():
        assert secret not in text + shown.out + shown.err


def test_a_stop_answers_who_waits(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    """Requests that wait for the event loop, while the event loop waits for the listener."""
    ran: list[bool] = []
    answers: list[tuple[int, bytes]] = []

    def wait(request: WebRequest) -> Response:
        return server._on_loop.call(work)

    def work() -> Response:
        ran.append(True)
        return Response(200)

    def open_http(config: Config, routes: Mapping[str, Route], *rest: Any) -> HttpListener:
        return original(config, {**routes, "/wait": wait}, *rest)

    async def test() -> None:
        await server.__aenter__()
        threads = [
            threading.Thread(target=lambda: answers.append(fetch(server.http_port, "/wait")))
            for _ in range(20)
        ]
        for thread in threads:
            thread.start()
        # Without a pause for the event loop, which would do the work.
        limit = time.monotonic() + 4
        while len(server._on_loop._waiting) < 20 and time.monotonic() < limit:
            time.sleep(0.01)  # noqa: ASYNC251
        assert len(server._on_loop._waiting) == 20
        start = time.perf_counter()
        await server.__aexit__(None, None, None)
        assert time.perf_counter() - start < 2
        for thread in threads:
            await asyncio.to_thread(thread.join, 5)

    original = app.open_http
    monkeypatch.setattr(app, "open_http", open_http)
    server = App(config)
    run(test)
    assert answers == [(503, b"")] * 20
    assert not ran


# Passwords, which are checked beside the event loop


class Hashing:
    """In the place of both hashes: each waits until the test lets them go on."""

    def __init__(self) -> None:
        self.begun = 0
        self.release = threading.Event()

    def _wait(self) -> None:
        self.begun += 1
        assert self.release.wait(15)

    def hash_password(self, password: str) -> str:
        self._wait()
        return password  # as its own record

    def password_matches(self, password: str, record: str) -> bool:
        self._wait()
        return password == record


@pytest.fixture
def hashing(monkeypatch: pytest.MonkeyPatch) -> Iterator[Hashing]:
    hashing = Hashing()
    monkeypatch.setattr("acb.services.account.hash_password", hashing.hash_password)
    monkeypatch.setattr("acb.services.account.password_matches", hashing.password_matches)
    yield hashing
    hashing.release.set()


def store_account(config: Config) -> None:
    """The account of testplayer9, whose password is "invented1"."""
    with closing(Database(config.data / "acb.sqlite")) as database:
        principal = database.players.principal_for("testplayer9")
        new = NewAccount("testplayer9", "player9@example.com")
        database.accounts.create(new, principal, "invented1")


LINK = LinkAccount(login="testplayer9", password="invented1")


def new_account(number: int, name: str = "") -> CreateAccount:
    email = f"player{number}@example.com"
    form = UbiAccount(username=name or f"testplayer{number}", password="invented1", email=email)
    return CreateAccount(account=form)


async def has_account(player: scenario.Player) -> bool:
    return (await player.ask(GetAccount(), GetAccountReply)).exists


def of_calls(folder: Path, kind: type[Request]) -> list[str]:
    """The events of the area `call` about these."""
    found = [each for each in entries(folder) if each["area"] == "call"]
    return [each["event"] for each in found if each.get("call") == kind.__name__]


def test_the_loop_runs_during_a_hash(config: Config, hashing: Hashing) -> None:
    store_account(config)

    async def test() -> None:
        async with (
            App(config) as server,
            console(server, "testplayer1") as one,
            console(server, "testplayer2") as two,
        ):
            asked = asyncio.create_task(one.ask(LINK, LinkAccountReply))
            await until(lambda: hashing.begun == 1, two)
            assert not await has_account(two)
            assert not await has_account(one)  # the same connection goes on too
            assert not asked.done()
            hashing.release.set()
            await asked
            assert await has_account(one)
            assert of_calls(server.run_folder, LinkAccount) == ["call.answered"]
            [event] = [
                each
                for each in entries(server.run_folder)
                if (each["event"], each.get("call")) == ("call.answered", "LinkAccount")
            ]
            assert event["player"] == "testplayer1"
            assert 0 < event["waited_ms"] <= event["milliseconds"]
            assert problems(server.run_folder) == []

    run(test)


@pytest.mark.parametrize("goodbye", [True, False], ids=["left", "came back"])
def test_a_player_who_left_during_the_hash(config: Config, hashing: Hashing, goodbye: bool) -> None:
    """Also one who is back at the same address before the hash is done."""
    store_account(config)

    def play(server: App) -> None:
        login = sign_in(server.login_port)
        player = Player(server.secure_port)
        with player.socket:
            player.connect(challenge(login))
            player.sequence += 1
            call = RequestEnvelope(LINK.protocol, 77, LINK.method, LINK.encode()).encode()
            player.send(PacketType.DATA, Flag.RELIABLE | Flag.HAS_SIZE, call)
            player.receive(PacketType.DATA, ack=True)
            limit = time.monotonic() + 10
            while not hashing.begun:
                assert time.monotonic() < limit
                time.sleep(0.01)
            if goodbye:
                player.send(PacketType.DISCONNECT, Flag(0))
                player.receive(PacketType.DISCONNECT, ack=True)
                player = Player(server.secure_port, client=player.socket)
            else:
                player.sequence = 1
                player.connect(challenge(login))
            hashing.release.set()
            while not of_calls(server.run_folder, LinkAccount):
                assert time.monotonic() < limit
                time.sleep(0.01)
            if goodbye:
                player.connect(challenge(login))
            # `call` fails if the reply to another call comes first.
            assert not player.call(GetAccount(), GetAccountReply).exists
            player.call(LINK, LinkAccountReply)
            assert player.call(GetAccount(), GetAccountReply).exists

    async def test() -> None:
        async with App(config) as server:
            await asyncio.to_thread(play, server)
            assert of_calls(server.run_folder, LinkAccount) == ["call.dropped", "call.answered"]
            assert problems(server.run_folder) == []

    run(test)


def test_a_login_as_somebody_else_during_the_hash(config: Config, hashing: Hashing) -> None:
    store_account(config)

    async def test() -> None:
        async with App(config) as server, console(server, "testplayer1") as player:
            asked = asyncio.create_task(player.ask(LINK, LinkAccountReply))
            await until(lambda: hashing.begun == 1, player)
            await player.ask(Login(username="testplayer2"), LoginReply)
            hashing.release.set()
            await until(lambda: bool(of_calls(server.run_folder, LinkAccount)), player)
            assert not await has_account(player)
            await player.ask(Login(username="testplayer1"), LoginReply)
            assert not await has_account(player)
            assert not asked.done()
            asked.cancel()
            assert of_calls(server.run_folder, LinkAccount) == ["call.dropped"]

    run(test)


def test_a_password_changed_during_the_hash(config: Config, hashing: Hashing) -> None:
    store_account(config)

    async def test() -> None:
        async with App(config) as server, console(server, "testplayer1") as player:
            asked = asyncio.create_task(player.ask(LINK, LinkAccountReply))
            await until(lambda: hashing.begun == 1, player)
            with closing(Database(config.data / "acb.sqlite")) as database:  # as the owner does
                database.accounts.set_password(1, "invented3", sign_out=True)
            hashing.release.set()
            with pytest.raises(Refused):
                await asked
            assert not await has_account(player)

    run(test)


def test_two_make_the_same_name_at_once(config: Config, hashing: Hashing) -> None:
    async def test() -> None:
        async with (
            App(config) as server,
            console(server, "testplayer1") as one,
            console(server, "testplayer2") as two,
        ):
            asked = [
                asyncio.create_task(each.ask(new_account(number, "samename"), CreateAccountReply))
                for number, each in enumerate((one, two), 1)
            ]
            await until(lambda: hashing.begun == 1, one)
            await until(lambda: len(server._hashing._waiting) == 1, one)
            hashing.release.set()
            codes = [[each.code for each in (await task).problems] for task in asked]
            assert codes == [[], [8]]
            assert [await has_account(each) for each in (one, two)] == [True, False]

    run(test)


def test_no_room(config: Config, hashing: Hashing, monkeypatch: pytest.MonkeyPatch) -> None:
    """One is hashed and sixteen wait. The next gets the answer of a failing database at once."""
    monkeypatch.setattr("acb.services.account._MOST_ATTEMPTS", 100)
    monkeypatch.setattr("acb.services.dispatcher._MOST_PENDING", 100)  # as of many addresses
    store_account(config)

    async def test() -> None:
        async with App(config) as server, console(server, "testplayer1") as player:
            asked = []
            for number in range(1, 18):
                asked.append(asyncio.create_task(player.ask(LINK, LinkAccountReply)))
                await until(lambda n=number: len(server._hashing._waiting) == n - 1, player)
            assert hashing.begun == 1
            with pytest.raises(Refused) as refused:
                await player.ask(LINK, LinkAccountReply)
            assert refused.value.code == 0x80090004
            reply = await player.ask(new_account(1), CreateAccountReply)
            assert [each.code for each in reply.problems] == [1]
            assert not any(each.done() for each in asked)
            hashing.release.set()
            await asyncio.gather(*asked)
            assert of_calls(server.run_folder, LinkAccount) == [
                "call.no_room",
                *["call.answered"] * 17,
            ]
            assert of_calls(server.run_folder, CreateAccount) == ["call.no_room"]

    run(test)


def test_a_player_who_hangs_up_leaves_no_hash_behind(config: Config, hashing: Hashing) -> None:
    """Of the calls that wait. The one that runs goes on, and the next player has a turn."""
    store_account(config)

    async def test() -> None:
        async with App(config) as server, console(server, "testplayer1") as stays:
            async with console(server, "testplayer2") as leaves:
                asked = []
                for number in range(1, 8):
                    asked.append(asyncio.create_task(leaves.ask(LINK, LinkAccountReply)))
                    await until(lambda n=number: len(server._hashing._waiting) == n - 1, leaves)
                for each in asked:
                    each.cancel()
                await leaves.client.close()
            last = asyncio.create_task(stays.ask(LINK, LinkAccountReply))
            await until(lambda: len(server._hashing._waiting) == 7, stays)
            hashing.release.set()
            await last
            assert hashing.begun == 2
            assert of_calls(server.run_folder, LinkAccount) == [
                *["call.dropped"] * 7,
                "call.answered",
            ]

    run(test)


def test_the_server_stops_during_a_hash(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    store_account(config)
    begun = threading.Event()
    folder = Path()

    def matches(password: str, record: str) -> bool:
        begun.set()
        time.sleep(1)
        return True

    async def test() -> None:
        nonlocal folder
        before = set(threading.enumerate())
        asked = []
        async with App(config) as server:
            folder = server.run_folder
            async with console(server, "testplayer1") as player:
                for _ in range(4):
                    asked.append(asyncio.create_task(player.ask(LINK, LinkAccountReply)))
                await until(lambda: begun.is_set() and len(server._hashing._waiting) == 3, player)
                for each in asked:
                    each.cancel()
                start = time.perf_counter()
                await server.__aexit__(None, None, None)
                assert time.perf_counter() - start < 3
                server._parts = AsyncExitStack()
        # Only the pool of the test's own `to_thread` may be left.
        left = {each for each in threading.enumerate() if "asyncio" not in each.name}
        assert left <= before

    monkeypatch.setattr("acb.services.account.password_matches", matches)
    run(test)
    assert of_calls(folder, LinkAccount) == ["call.dropped"] * 4
    assert not [each for each in entries(folder) if each["level"] == "ERROR"]
    with closing(Database(config.data / "acb.sqlite")) as database:
        assert [name for _, name in database.accounts.signed_in(1)] == ["testplayer9"]


def test_the_budget_has_the_time_on_the_loop_and_not_the_hash(
    config: Config, hashing: Hashing, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_account(config)
    link, spend = Accounts.link, Budget.spend
    spent: list[tuple[str, float]] = []

    def slowly(self: Accounts, *values: Any) -> object:
        time.sleep(1)
        return link(self, *values)

    def noted(self: Budget, host: str, seconds: float, now: float) -> None:
        spent.append((host, seconds))
        spend(self, host, seconds, now)

    async def test() -> None:
        async with App(config) as server, console(server, "testplayer1") as player:
            asked = asyncio.create_task(player.ask(LINK, LinkAccountReply))
            await until(lambda: hashing.begun == 1, player)
            await asyncio.sleep(2)
            hashing.release.set()
            await asked

    monkeypatch.setattr(Accounts, "link", slowly)
    monkeypatch.setattr(Budget, "spend", noted)
    run(test)
    [(host, seconds)] = [each for each in spent if each[1] >= 0.9]
    assert host == "127.0.0.1"
    assert seconds < 1.9


def test_eight_players_at_one_address_sign_in_to_an_account(
    config: Config, monkeypatch: pytest.MonkeyPatch, budgets: list[Budget]
) -> None:
    """At the same moment, with real hashes and all limits of the server as they are."""
    # The game has no limit. A hash took 3.7 seconds on a busy PC, and the last waits for eight.
    monkeypatch.setattr("acb.sim.client._LIMIT", 100.0)
    with closing(Database(config.data / "acb.sqlite")) as database:
        principal = database.players.principal_for("testplayer9")
        new = NewAccount("testplayer9", "player9@example.com")
        database.accounts.create(new, principal, hash_password("invented1"))

    async def one(server: App, number: int) -> None:
        async with console(server, f"testplayer{number}") as player:
            await player.ask(LINK, LinkAccountReply)
            assert await has_account(player)

    async def test() -> None:
        async with App(config) as server:
            await asyncio.gather(*(one(server, number) for number in range(1, 9)))
            assert problems(server.run_folder) == []
            assert of_calls(server.run_folder, LinkAccount) == ["call.answered"] * 8
            assert budgets[0].refused == 0

    asyncio.run(asyncio.wait_for(test(), 120))


# What a connection's caller is


def connection(vport: int, address: tuple[str, int] = ("192.0.2.7", 3074)) -> Connection:
    return Connection(4, address, VPort(3, vport), 1, 0.0, reached=True)


def calls(database: Database, matchmaking: Matchmaking | None = None) -> PortCalls:
    matchmaking = matchmaking or Matchmaking(cross_mode=False)
    failures = StorageFailures()
    return PortCalls(
        Dispatcher([], failures), database.players, matchmaking, OverlayTokens(), failures
    )


def caller(connection: Connection) -> Caller:
    assert isinstance(connection.context, Caller)
    return connection.context


def test_one_session_for_each_address_until_its_last_connection_closes() -> None:
    with closing(Database(None)) as database:
        handler = calls(database)
        player, tracking, next_one = connection(15), connection(14), connection(15)
        other = connection(15, ("192.0.2.8", 3074))
        for each in (player, tracking, other):
            handler.opened(each)
        session = caller(player).session
        assert caller(tracking).session is session
        assert caller(other).session is not session
        handler.closed(player, "silent")
        handler.opened(next_one)
        assert caller(next_one).session is session
        handler.closed(next_one, "silent")
        handler.closed(tracking, "silent")
        handler.opened(player)
        assert caller(player).session is not session


@pytest.mark.parametrize(
    ("given", "known", "expected"),
    [("testplayer1", False, "testplayer1"), ("", True, "testplayer2"), ("", False, "")],
)
def test_the_name_of_an_identified_connection(given: str, known: bool, expected: str) -> None:
    with closing(Database(None)) as database:
        handler = calls(database)
        principal = database.players.principal_for("testplayer2") if known else 70000
        one = connection(15)
        handler.opened(one)
        one.principal, one.name = principal, given
        handler.identified(one)
        assert (caller(one).principal, caller(one).name) == (principal, expected)
        assert one.name == expected


def test_a_name_that_cannot_be_read_leaves_the_player_known_by_number(
    caplog: pytest.LogCaptureFixture,
) -> None:
    database = Database(None)
    handler = calls(database)
    one = connection(15)
    handler.opened(one)
    one.principal = 65536
    database.close()
    handler.identified(one)
    assert (caller(one).principal, caller(one).name) == (65536, "")
    [event] = caught(caplog, "server.storage_failed")
    assert event.fields["call"] == "CONNECT"


@pytest.mark.parametrize(
    ("reason", "level"),
    [
        ("silent", logging.WARNING),
        ("restarted", logging.WARNING),
        ("a reply was never acknowledged", logging.WARNING),
        ("disconnected", logging.INFO),
        ("the server stopped", logging.INFO),
    ],
)
@pytest.mark.parametrize("in_session", [True, False])
def test_how_a_departure_is_logged(
    caplog: pytest.LogCaptureFixture, reason: str, level: int, in_session: bool
) -> None:
    caplog.set_level(logging.INFO, "acb")
    matchmaking = Matchmaking(cross_mode=False)
    player = OnlinePlayer(65536, "testplayer1", [], Url("prudp", {}), lambda _: False)
    with closing(Database(None)) as database:
        handler = calls(database, matchmaking)
        one = connection(15)
        handler.opened(one)
        caller(one).player = player
        matchmaking.arrive(player)
        if in_session:
            matchmaking.sessions.create(player, v1_00.BUILD, 1, LISTED)
        caplog.clear()
        handler.closed(one, reason)
    assert matchmaking.players.find(65536) is None
    assert list(matchmaking.sessions) == []
    shown = [(r.name, r.levelno) for r in caplog.records if r.name != "acb.matchmaking"]
    # Without a session it is no warning, whatever the reason.
    assert shown == [("acb.player", level if in_session else logging.INFO)]
    [event] = caught(caplog, "player.offline")
    assert event.who == Who(4, "192.0.2.7:3074", "testplayer1", 65536)
    ended = (1,) if in_session else ()
    assert dict(event.fields) == {"reason": reason, "ended": ended, "left": ()}
    assert f"is offline, {reason}" in str(event)


# What stops a start


def no_tree(config: Config) -> Config:
    return replace(config, assets=config.assets / "elsewhere")


def empty_tree(config: Config) -> Config:
    (config.assets / "gamesettings" / Path(ARCHIVE).stem / "globalparams.xml").unlink()
    return config


def tree_is_a_file(config: Config) -> Config:
    tree = config.assets / "gamesettings" / Path(ARCHIVE_1_05).stem
    shutil.rmtree(tree)
    tree.write_text("", encoding="utf-8")
    return config


def long_privacy(config: Config) -> Config:
    (config.assets / "privacy.txt").write_text("x" * 65535, encoding="utf-8")
    return config


def privacy_that_is_no_text(config: Config) -> Config:
    (config.assets / "privacy.txt").write_bytes(b"\xff\xfe\xff")
    return config


def damaged_catalog(config: Config) -> Config:
    (config.assets / "uplay" / "catalog.json").write_text("{", encoding="utf-8")
    return config


def damaged_news(config: Config) -> Config:
    (config.assets / "news.json").write_text("{", encoding="utf-8")
    return config


def no_key(config: Config) -> Config:
    return replace(config, ticket_trust="enforce")


def damaged_psn_key(config: Config) -> Config:
    assert config.data
    (config.assets / "ticket_public.pem").write_bytes(rpcn_key().pem)
    (config.data / "psn_keys").mkdir(parents=True)
    (config.data / "psn_keys" / "90a1b2c3.pem").write_bytes(b"hello")
    return replace(config, ticket_trust="log")


def psn_key_with_a_name_that_no_ticket_has(config: Config) -> Config:
    assert config.data
    (config.assets / "ticket_public.pem").write_bytes(rpcn_key().pem)
    write_keys(config.data / "psn_keys", "90A1B2C3", psn_key())
    return replace(config, ticket_trust="log")


def runs_is_a_file(config: Config) -> Config:
    config.runs.write_text("", encoding="utf-8")
    return config


def data_is_a_file(config: Config) -> Config:
    assert config.data
    file = config.data / "file"
    file.write_text("", encoding="utf-8")
    return replace(config, data=file)


def a_newer_database(config: Config) -> Config:
    assert config.data
    with closing(sqlite3.connect(config.data / "acb.sqlite")) as raw:
        raw.execute("PRAGMA user_version = 1000")
    return config


BROKEN = [
    (no_tree, "server.assets", Path(ARCHIVE).stem),
    (no_tree, "server.assets", Path(ARCHIVE_1_05).stem),
    (empty_tree, "server.assets", Path(ARCHIVE).stem),
    (tree_is_a_file, "server.assets", Path(ARCHIVE_1_05).stem),
    (long_privacy, "server.assets", "privacy.txt"),
    (privacy_that_is_no_text, "server.assets", "privacy.txt"),
    (damaged_catalog, "server.assets", "catalog.json"),
    (damaged_news, "server.assets", "news.json"),
    (no_key, "server.ticket_trust", "ticket_public.pem"),
    (damaged_psn_key, "server.ticket_trust", "90a1b2c3.pem"),
    (psn_key_with_a_name_that_no_ticket_has, "server.ticket_trust", "90A1B2C3.pem"),
    (runs_is_a_file, "server.runs", "runs"),
    (data_is_a_file, "server.data", "data"),
    (a_newer_database, "server.data", "acb.sqlite"),
]


@pytest.mark.parametrize(
    ("damage", "setting", "file"), BROKEN, ids=lambda value: getattr(value, "__name__", value)
)
def test_what_cannot_be_used_is_named(
    config: Config, damage: Callable[[Config], Config], setting: str, file: str
) -> None:
    async def test() -> None:
        with pytest.raises(StartError) as caught:
            await App(damage(config)).__aenter__()
        assert setting in str(caught.value)
        assert file in str(caught.value)

    run(test)
    assert not logging.getLogger("acb").handlers


@pytest.mark.parametrize(
    ("served", "missing"),
    [(v1_00.BUILD, v1_05.BUILD), (v1_05.BUILD, v1_00.BUILD)],
    ids=["only 1.0", "only 1.05"],
)
def test_without_the_settings_of_one_version_the_other_is_served(
    config: Config, served: GameBuild, missing: GameBuild
) -> None:
    tree = config.assets / "gamesettings" / Path(missing.settings_archive).stem
    shutil.rmtree(tree)

    async def test() -> None:
        async with App(config) as server:
            [warning] = [e for e in entries(server.run_folder) if e["level"] == "WARNING"]
            assert warning["event"] == "server.settings_missing"
            assert (warning["area"], warning["build"]) == ("server", missing.name)
            assert warning["folder"] == str(tree)
            address = scenario.ServerAddress("127.0.0.1", server.http_port)
            async with scenario.signed_in(address, good_link(), lambda _: None) as player:
                await player.register()
                item = await player.ask(GetItem(name=served.settings_archive), GetItemReply)
                assert item.contents
                with pytest.raises(Refused) as caught:
                    await player.client.call(GetItem(name=missing.settings_archive))
                assert caught.value.code == 0x80010009
            found = entries(server.run_folder)
        [refused] = [each for each in found if each["event"] == "settings.archive_missing"]
        assert refused["file"] == missing.settings_archive

    run(test)


def test_with_the_settings_of_both_versions_nothing_is_missing(config: Config) -> None:
    async def test() -> None:
        async with App(config) as server:
            assert [e for e in entries(server.run_folder) if e["level"] == "WARNING"] == []

    run(test)


def test_without_a_catalog_the_server_starts_with_a_warning(config: Config) -> None:
    file = config.assets / "uplay" / "catalog.json"
    file.unlink()

    async def test() -> None:
        async with App(config) as server:
            found = entries(server.run_folder)
        [warning] = [each for each in found if each["event"] == "server.catalog_missing"]
        assert warning["level"] == "WARNING"
        assert warning["file"] == str(file)

    run(test)


def test_the_news_file_is_looked_at_when_the_server_starts(config: Config) -> None:
    file = config.assets / "news.json"
    file.unlink()

    async def problems() -> list[dict[str, Any]]:
        async with App(config) as server:
            return [each for each in entries(server.run_folder) if "news" in each["event"]]

    async def test() -> None:
        [missing] = await problems()
        assert (missing["event"], missing["level"]) == ("server.news_unusable", "WARNING")
        assert missing["file"] == str(file)
        file.write_text('{"version": 1, "items": [{"title": ""}]}', encoding="utf-8")
        [bad] = await problems()
        assert (bad["event"], bad["level"]) == ("server.news_item_left_out", "WARNING")
        assert (bad["file"], bad["item"]) == (str(file), 1)

    run(test)


def test_an_address_of_another_machine_is_named(config: Config) -> None:
    async def test() -> None:
        with pytest.raises(StartError, match=r"server\.listen.*192\.0\.2\.1"):
            await App(replace(config, listen="192.0.2.1")).__aenter__()

    run(test)


# The command


def settings_file(folder: Path, config: Config) -> Path:
    login, secure, web = free_ports()
    path = folder / "acb.toml"
    path.write_text(
        f"[server]\nlogin_port = {login}\nsecure_port = {secure}\nhttp_port = {web}\n"
        f"assets = '{config.assets}'\nticket_trust = '{config.ticket_trust}'\n",
        encoding="utf-8",
    )
    return path


def test_the_command_runs_until_it_is_interrupted(config: Config, tmp_path: Path) -> None:
    settings = settings_file(tmp_path, config)
    windows = sys.platform == "win32"
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    process = subprocess.Popen(
        [sys.executable, "-m", "acb", "serve", "--config", str(settings)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=flags,
    )
    try:
        assert process.stderr
        shown = process.stderr.readline()
        assert "server started" in shown
        # Windows gives a process in a group of its own no Ctrl-C, but it does give Ctrl-Break.
        os.kill(process.pid, signal.CTRL_BREAK_EVENT if windows else signal.SIGINT)
        out, rest = process.communicate(timeout=20)
    finally:
        process.kill()
        process.wait()
    assert process.returncode == 0, rest
    assert out == ""
    assert rest.splitlines()[-1].endswith("server stopped")
    assert "Traceback" not in rest


def test_the_command_says_in_one_line_why_it_does_not_start(config: Config, tmp_path: Path) -> None:
    settings = settings_file(tmp_path, config)
    port = int(settings.read_text(encoding="utf-8").split("login_port = ")[1].split("\n")[0])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
        other.bind(("127.0.0.1", port))
        done = subprocess.run(
            [sys.executable, "-m", "acb", "serve", "--config", str(settings)],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    assert done.returncode == 1
    # The log says it as well.
    logged, line = done.stderr.splitlines()
    assert "ERROR" in logged
    assert line.startswith("error: ")
    assert str(port) in line


def test_the_start_names_the_missing_files_of_the_overlay_and_serves_the_others(
    config: Config,
) -> None:
    assert config.data
    content = config.data / "content"
    package = content / OVERLAY_FILES[0]
    for name in OVERLAY_FILES[:2]:
        (content / name).unlink()

    async def test() -> None:
        async with App(config) as server:
            found = entries(server.run_folder)
            [missing] = [e for e in found if e["event"] == "server.overlay_files_missing"]
            assert (missing["area"], missing["level"]) == ("server", "WARNING")
            assert missing["count"] == 2
            assert missing["file"] == str(package)
            assert "-m acb overlay build" in missing["text"]
            target = "/u/Uplay/Packages/1.0.1/Main.pkg"
            answer = await asyncio.to_thread(fetch, server.http_port, target)
            assert answer == (404, b"")
            package.write_bytes(b"invented")
            answer = await asyncio.to_thread(fetch, server.http_port, target)
            assert answer == (200, b"invented")

    run(test)


def test_in_memory_there_are_no_files_of_the_overlay(config: Config) -> None:
    async def test() -> None:
        async with App(replace(config, data=None)) as server:
            answer = await asyncio.to_thread(fetch, server.http_port, "/u/Uplay/x")
            assert answer == (404, b"")
            assert problems(server.run_folder) == []

    run(test)


# The live numbers


def live_numbers(server: App) -> dict[str, Any]:
    """On Windows the file cannot be opened in the moment in which it is replaced."""
    limit = time.monotonic() + 10
    while True:
        try:
            found: dict[str, Any] = json.loads((server.run_folder / STATUS_FILE).read_bytes())
            return found
        except (PermissionError, FileNotFoundError):  # the first comes a moment after the start
            assert time.monotonic() < limit
            time.sleep(0.01)


@pytest.fixture
def short_rounds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.status_file._ROUND", 0.2)


@pytest.mark.usefixtures("short_rounds")
def test_the_numbers_of_a_match(config: Config, hashing: Hashing) -> None:
    async def numbers(server: App, *alive: scenario.Player, **expected: int) -> dict[str, Any]:
        def is_there() -> bool:
            found.append(live_numbers(server))
            return expected.items() <= found[-1].items()

        found: list[dict[str, Any]] = []
        await until(is_there, *alive)
        return found[-1]

    async def test() -> None:
        async with App(config) as server:
            nonlocal stopped
            stopped = server
            await until((server.run_folder / STATUS_FILE).exists)
            before = live_numbers(server)
            assert (before["players_online"], before["connections"], before["calls"]) == (0, 0, 0)
            async with console(server, "testplayer1") as host:
                async with console(server, "testplayer2") as guest:
                    await host_session(host, guest)
                    found = await numbers(server, host, guest, players_in_sessions=2)
                    assert (found["players_online"], found["sessions"]) == (2, 1)
                    assert found["connections"] >= 2
                    assert found["players_known"] >= 2
                    assert found["accounts_known"] == 0
                    assert found["calls_last_minute"] == found["calls"] > 10
                    assert found["calls_failed"] == 0
                    assert 0 < found["call_ms_half"] <= found["call_ms_95"]
                    assert "SearchSessions" in {
                        line["call"] for line in entries(server.run_folder) if "call" in line
                    }
                    assert found["web_requests"] == 2
                    assert found["stopped"] is False
                    await asyncio.to_thread(fetch, server.http_port, "/nothing")
                    await numbers(server, host, web_requests=3, web_failed=0)
                    assert (await host.ask(new_account(1), CreateAccountReply)).problems == []
                    await numbers(server, host, guest, accounts_known=1)
                    await guest.client.close()
                await numbers(server, host, players_online=1, players_in_sessions=1)

    stopped: App
    hashing.release.set()
    run(test)
    last = live_numbers(stopped)
    assert last["stopped"] is True
    assert (last["players_online"], last["most_players_online"], last["sessions"]) == (0, 2, 0)
    assert (last["connections"], last["accounts_known"]) == (0, 1)
    assert last["warnings"] >= 2  # for the simulated tickets
    assert (last["errors"], last["log_events_lost"]) == (1, 0)  # the mark of `entries`


@pytest.mark.usefixtures("short_rounds")
def test_the_file_names_nobody(config: Config, hashing: Hashing) -> None:
    async def test() -> None:
        async with App(config) as server:
            nonlocal stopped
            stopped = server
            async with (
                console(server, "testplayer1") as host,
                console(server, "testplayer2") as guest,
            ):
                await host_session(host, guest)
                await host.ask(new_account(1), CreateAccountReply)
                await asyncio.sleep(0.5)
                texts.append(json.dumps(live_numbers(server)))

    stopped: App
    texts: list[str] = []
    hashing.release.set()
    run(test)
    texts.append(json.dumps(live_numbers(stopped)))
    folder = config.runs.parent.name
    for text in texts:
        for private in ("testplayer", "example.com", "127.0.0.1", "65536", "65537", folder, "acb"):
            assert private not in text.lower()
        kinds = [each["kind"] for each in json.loads(text)["slowest_calls"]]
        assert kinds
        assert all(kind.isidentifier() for kind in kinds)


def test_dropped_datagrams_and_a_late_loop_are_in_the_numbers(
    config: Config, monkeypatch: pytest.MonkeyPatch, budgets: list[Budget]
) -> None:
    async def test() -> None:
        async with App(config) as server:
            nonlocal stopped
            stopped = server
            await asyncio.sleep(0.3)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
                for number in range(5):
                    client.sendto(bytes((number,)), ("127.0.0.1", server.login_port))
                time.sleep(1.2)  # noqa: ASYNC251 - the loop stands still, and two find room
            await asyncio.sleep(0.3)
            [budget] = budgets
            budget.spend("127.0.0.1", 100, time.monotonic())
            for _ in range(4):
                assert not budget.allows("127.0.0.1", time.monotonic())

    stopped: App
    monkeypatch.setattr("acb.prudp.arrivals._MOST_OF_STRANGERS", 4)
    run(test)
    last = live_numbers(stopped)
    assert last["datagrams_dropped"] == 7
    assert last["loop_late_ms"] >= 1000


def test_a_failed_start_leaves_no_numbers(config: Config) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
        other.bind(("127.0.0.1", 0))
        busy = replace(config, listen="127.0.0.1", login_port=other.getsockname()[1])

        async def test() -> None:
            with pytest.raises(StartError):
                await App(busy).__aenter__()

        run(test)
    assert not list(config.runs.glob(f"*/{STATUS_FILE}*"))


def test_an_error_in_the_numbers_does_not_end_the_server(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(self: object, now: float) -> None:
        failed.append(now)
        raise RuntimeError(SECRET)

    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            while len(failed) < 3:
                await asyncio.sleep(0.01)

    folder = Path()
    failed: list[float] = []
    monkeypatch.setattr("acb.status_file.StatusRounds.tick", fail)
    monkeypatch.setattr("acb.status_file.StatusRounds.close", fail)
    run(test)
    assert entries(folder)[-1]["event"] == "server.stopped"
