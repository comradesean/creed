"""The whole server on loopback and free ports, with invented names."""

import asyncio
import http.client
import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from acb import app
from acb.app import App, StartError
from acb.builds import v1_00
from acb.capture import Direction, Replay, read_capture, stop_event_log
from acb.config import Config
from acb.game import Matchmaking
from acb.messages.authentication import Login, LoginReply
from acb.messages.game_info import GetFileListOnGameStorage, GetFileListOnGameStorageReply
from acb.messages.player_stats import ReadPlayerStats, ReadPlayerStatsReply, StatQuery
from acb.messages.secure import Register, RegisterReply
from acb.prudp import (
    Connection,
    Flag,
    PacketType,
    Transport,
    VPort,
    encode_packet,
    open_ticket,
    seal_challenge,
    split,
    unseal,
)
from acb.prudp import Login as Ticket
from acb.rmc import Reply, ReplyEnvelope, Request, RequestEnvelope, decode_envelope
from acb.services import Caller, Dispatcher
from acb.storage import Database

ARCHIVE = v1_00.BUILD.settings_archive
BOOTSTRAP = "/OnlineConfigService.svc/GetOnlineConfig"
SERVER = VPort(3, 1)
SECRET = "invented-secret"


@pytest.fixture(autouse=True)
def _no_log_left_open() -> Iterator[None]:
    yield
    stop_event_log()


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return make_config(tmp_path)


def make_config(folder: Path) -> Config:
    tree = folder / "assets" / "gamesettings" / Path(ARCHIVE).stem
    tree.mkdir(parents=True)
    (tree / "globalparams.xml").write_text("<invented/>", encoding="utf-8")
    return Config(
        login_port=0,
        secure_port=0,
        http_port=0,
        assets=folder / "assets",
        runs=folder / "runs",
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


def sign_in(port: int, name: str = "testplayer1") -> LoginReply:
    player = Player(port)
    with player.socket:
        player.connect()
        return player.call(Login(username=name), LoginReply)


def challenge(login: LoginReply, name: str = "testplayer1") -> bytes:
    key, _, body = open_ticket(login.ticket, login.principal)
    return seal_challenge(Ticket(login.principal, name, key), body, connection_id=1, number=41)


def fetch(port: int, target: str = BOOTSTRAP) -> tuple[int, bytes]:
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as client:
        client.request("GET", target)
        reply = client.getresponse()
        return reply.status, reply.read()


def events(folder: Path) -> str:
    return (folder / "events.log").read_text(encoding="utf-8")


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
    text = events(folder)
    assert folder.parent == config.runs
    for number in ports:
        assert str(number) in next(line for line in shown.splitlines() if "server started" in line)
    assert shown.count("are not kept") == 1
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
    # The command prints the error itself.
    assert capfd.readouterr().err == ""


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
    lines = events(folder).splitlines()
    closed = [line.split(" port ")[1] for line in lines if "closed, the server stopped" in line]
    counts = "calls, 0 packets sent again, 0 given up"
    # The client here acknowledges nothing.
    assert sorted(closed) == [
        f"15 (testplayer1) closed, the server stopped: 0 {counts}, 0 still waiting",
        f"15 (testplayer1) closed, the server stopped: 1 {counts}, 1 still waiting",
    ]
    assert lines[-1].endswith("server stopped")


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
            assert [path.name for path in server.run_folder.iterdir()] == ["events.log"]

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
    assert "RuntimeError" in events(folder)
    assert SECRET not in events(folder)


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


def test_datagrams_that_find_no_room_are_counted(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def test() -> None:
        async with App(config) as server:
            nonlocal folder
            folder = server.run_folder
            send_five(server.login_port)
            while len(taken) < 2:
                await asyncio.sleep(0.01)

    def send_five(port: int) -> None:
        """Keeps the event loop busy meanwhile."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            for number in range(5):
                client.sendto(bytes((number,)), ("127.0.0.1", port))
                time.sleep(0.05)

    folder = Path()
    taken: list[bytes] = []
    monkeypatch.setattr(app, "_MOST_WAITING", 2)
    monkeypatch.setattr(Transport, "receive", lambda self, data, *_: taken.append(data))
    run(test)
    assert taken == [b"\0", b"\1"]
    lines = [line for line in events(folder).splitlines() if "dropped" in line]
    assert len(lines) == 2
    assert "WARNING" in lines[0]
    assert "3 datagrams" in lines[1]


def test_a_thread_that_cannot_start_is_a_start_error(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def test() -> None:
        def start(thread: threading.Thread) -> None:
            if thread.name.startswith("http-"):
                raise RuntimeError("can't start new thread")
            original(thread)

        monkeypatch.setattr(threading.Thread, "start", start)
        with pytest.raises(StartError, match="can't start new thread"):
            await App(config).__aenter__()

    original = threading.Thread.start
    before = set(threading.enumerate())
    run(test)
    assert set(threading.enumerate()) == before


# What a connection's caller is


def connection(vport: int, address: tuple[str, int] = ("192.0.2.7", 3074)) -> Connection:
    return Connection(address, VPort(3, vport), 1, 0.0)


def calls(database: Database) -> app._Calls:
    return app._Calls(Dispatcher([]), database.players)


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


# What stops a start


def no_tree(config: Config) -> Config:
    return replace(config, assets=config.assets / "elsewhere")


def empty_tree(config: Config) -> Config:
    (config.assets / "gamesettings" / Path(ARCHIVE).stem / "globalparams.xml").unlink()
    return config


def long_privacy(config: Config) -> Config:
    (config.assets / "privacy.txt").write_text("x" * 65535, encoding="utf-8")
    return config


def privacy_that_is_no_text(config: Config) -> Config:
    (config.assets / "privacy.txt").write_bytes(b"\xff\xfe\xff")
    return config


def no_key(config: Config) -> Config:
    return replace(config, ticket_trust="enforce")


def runs_is_a_file(config: Config) -> Config:
    config.runs.write_text("", encoding="utf-8")
    return config


BROKEN = [
    (no_tree, "server.assets", Path(ARCHIVE).stem),
    (empty_tree, "server.assets", Path(ARCHIVE).stem),
    (long_privacy, "server.assets", "privacy.txt"),
    (privacy_that_is_no_text, "server.assets", "privacy.txt"),
    (no_key, "server.ticket_trust", "ticket_public.pem"),
    (runs_is_a_file, "server.runs", "runs"),
]


@pytest.mark.parametrize(("damage", "setting", "file"), BROKEN, ids=lambda value: str(value))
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
        f"assets = '{config.assets}'\n",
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
    [line] = done.stderr.splitlines()
    assert line.startswith("error: ")
    assert str(port) in line
