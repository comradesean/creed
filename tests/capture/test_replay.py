"""Rebuilding calls from datagrams."""

import struct
from collections import Counter
from pathlib import Path
from random import Random
from typing import TYPE_CHECKING

import pytest

from acb.__main__ import main
from acb.capture import Cause, Datagram, Direction, Replay, calls
from acb.prudp import Flag, PacketType, checksum
from acb.rmc import ErrorEnvelope, ReplyEnvelope, RequestEnvelope

if TYPE_CHECKING:
    from conftest import Replayed

# Stream 1 is not encrypted, so a test can write its payloads in the clear.
CLIENT = 0x1F
SERVER = 0x11
DATA = Flag.RELIABLE | Flag.NEED_ACK | Flag.HAS_SIZE
IN = Direction.INBOUND
OUT = Direction.OUTBOUND

REQUEST = RequestEnvelope(protocol=0x18, call_id=7, method=4, body=bytes(range(30)))
REPLY = ReplyEnvelope(protocol=0x18, call_id=7, method=4, body=b"result")


def packet(
    direction: Direction,
    payload: bytes = b"",
    *,
    part: int = 0,
    sequence: int = 1,
    kind: PacketType = PacketType.DATA,
    flags: Flag = DATA,
    client: int = CLIENT,
    peer: str = "peer:1",
) -> Datagram:
    source, dest = (client, SERVER) if direction == IN else (SERVER, client)
    head = struct.pack("<BBBBIH", source, dest, kind | flags << 3, 0, 0, sequence)
    if kind in (PacketType.SYN, PacketType.CONNECT):
        head += bytes(4)
    if kind == PacketType.DATA:
        head += bytes([part])
        payload = b"\x00" + payload  # stored, not compressed
    head += struct.pack("<H", len(payload)) + payload
    return Datagram(0, direction, peer, head + bytes([checksum(head)]))


def syn(direction: Direction = IN) -> Datagram:
    return packet(direction, kind=PacketType.SYN, flags=Flag.HAS_SIZE)


Piece = tuple[bytes, int]  # a fragment's payload and number


def pieces(message: bytes, size: int) -> list[Piece]:
    """A message cut as the game and the Go server cut it: numbered from 1, the last 0."""
    chunks = [message[i : i + size] for i in range(0, len(message), size)]
    return [
        (chunk, 0 if number == len(chunks) else number % 256)
        for number, chunk in enumerate(chunks, 1)
    ]


def numbered(direction: Direction, sent: list[Piece], start: int = 1) -> list[Datagram]:
    """Pieces in the order sent, with consecutive sequence numbers."""
    return [
        packet(direction, payload, part=part, sequence=(start + i) & 0xFFFF)
        for i, (payload, part) in enumerate(sent)
    ]


def fragments(direction: Direction, message: bytes, size: int, start: int = 1) -> list[Datagram]:
    return numbered(direction, pieces(message, size), start)


def reply(call_id: int, fill: bytes = b"a", protocol: int = 0x18) -> ReplyEnvelope:
    return ReplyEnvelope(protocol, call_id, 4, fill * 70)


def rebuild(records: list[Datagram]) -> tuple[list[object], list[Cause]]:
    replay = Replay(records)
    envelopes = [call.envelope for call in replay]
    return envelopes, [problem.cause for problem in replay.problems]


def test_fragments_are_joined() -> None:
    one, two, last = fragments(IN, REQUEST.encode(), 20)
    assert rebuild([one, two, two, last]) == ([REQUEST], [])


def test_the_fragment_number_wraps() -> None:
    long = ReplyEnvelope(0x18, 7, 4, bytes(8000))
    sent = fragments(OUT, long.encode(), 20)
    assert len(sent) > 256
    assert rebuild(sent) == ([long], [])


@pytest.mark.parametrize("protocol", [0x18, 0x32, 0x200])
def test_a_message_that_starts_while_another_is_at_the_wrap(protocol: int) -> None:
    long = ReplyEnvelope(0x18, 1, 4, bytes(8000))
    new = reply(9, b"n", protocol)
    first = pieces(long.encode(), 20)
    sent = first[:256] + pieces(new.encode(), 20) + first[256:]
    assert rebuild(numbered(OUT, sent)) == ([new, long], [])


def test_two_messages_sent_at_once_are_separated() -> None:
    first, second = reply(1), reply(2, b"b")
    one, two = pieces(first.encode(), 20), pieces(second.encode(), 20)
    mixed = one[:2] + [p for pair in zip(two, one[2:], strict=False) for p in pair] + two[-2:]
    assert rebuild(numbered(OUT, mixed)) == ([first, second], [])


def test_two_messages_that_expect_one_number_are_both_given_up() -> None:
    one, two = pieces(reply(1).encode(), 20), pieces(reply(2, b"b").encode(), 20)
    replay = Replay(numbered(OUT, [p for pair in zip(one, two, strict=True) for p in pair]))
    assert list(replay) == []
    ambiguous = [p for p in replay.problems if p.cause == Cause.AMBIGUOUS]
    assert [p.expected for p in ambiguous] == [len(reply(1).encode())] * 2


def test_an_abandoned_message_does_not_take_the_next_ones_fragments() -> None:
    one, two = pieces(reply(1).encode(), 20), pieces(reply(2, b"b").encode(), 20)
    envelopes, causes = rebuild(numbered(OUT, one[:1] + two))
    assert envelopes == []
    assert causes.count(Cause.AMBIGUOUS) == 2


def lost(records: list[Datagram]) -> tuple[list[object], list[int | None], set[Cause]]:
    """The calls, the lengths of the messages given up as lost, and every cause."""
    replay = Replay(records)
    envelopes = [call.envelope for call in replay]
    expected = [p.expected for p in replay.problems if p.cause == Cause.LOST]
    return envelopes, expected, {p.cause for p in replay.problems}


def not_rebuilt(replay: Replay) -> list[int | None]:
    return [p.expected for p in replay.problems if p.cause == Cause.NOT_REBUILT]


@pytest.mark.parametrize("direction", [IN, OUT])
def test_no_long_message_is_rebuilt_after_a_lost_fragment(direction: Direction) -> None:
    a, b, c = reply(1), reply(2, b"b"), reply(3, b"c")
    sent = fragments(direction, a.encode(), 20)
    after = len(sent) + 1
    rest = fragments(direction, b.encode(), 20, after)
    rest += fragments(direction, c.encode(), 20, after + len(rest))
    replay = Replay([sent[0], *sent[2:], *rest])
    assert list(replay) == []
    assert [p.expected for p in replay.problems if p.cause == Cause.LOST] == [len(a.encode())]
    assert not_rebuilt(replay) == [len(b.encode()), len(c.encode())]


@pytest.mark.parametrize(
    ("order", "dropped"),
    [
        # A and B collide, then C starts while B is still arriving
        ("A B A C B C B C B C B C A A A", None),
        # A's second fragment is lost, and the same again
        ("A B A C B C B C B C B C", 2),
    ],
)
def test_the_tail_of_a_given_up_message_is_not_taken(order: str, dropped: int | None) -> None:
    messages = {"A": reply(1), "B": reply(2, b"b"), "C": reply(3, b"c")}
    waiting = {name: pieces(message.encode(), 20) for name, message in messages.items()}
    records = numbered(OUT, [waiting[name].pop(0) for name in order.split()])
    replay = Replay([r for i, r in enumerate(records) if i != dropped])
    assert list(replay) == []
    assert not_rebuilt(replay) == [len(messages["C"].encode())]


def broken_stream() -> list[Datagram]:
    """A long message with a fragment lost: sequence numbers 1 to 5, without 2."""
    one, _, *rest = fragments(OUT, reply(1).encode(), 20)
    return [one, *rest]


def test_a_stream_that_does_not_begin_at_1_rebuilds_no_long_message() -> None:
    """A's first fragment is the packet missing: B would take the next one of A's."""
    one, two = pieces(reply(1).encode(), 20), pieces(reply(2, b"b").encode(), 20)
    records = numbered(OUT, [one[0], two[0], one[1], one[2], two[1], two[2], two[3], two[4]])
    replay = Replay(records[1:])
    assert list(replay) == []
    assert not_rebuilt(replay) == [len(reply(2).encode())]


@pytest.mark.parametrize("direction", [IN, OUT])
def test_a_long_message_on_a_late_stream_is_reported(direction: Direction) -> None:
    sent = fragments(direction, reply(1).encode(), 20, start=40)
    replay = Replay(sent)
    assert list(replay) == []
    assert not_rebuilt(replay) == [len(reply(1).encode())]
    late = Replay([packet(direction, REPLY.encode(), sequence=40)])
    assert [call.envelope for call in late] == [REPLY]
    assert late.problems == []


def test_the_servers_first_numbers_may_be_unreliable_ones() -> None:
    """Early Go servers drew both kinds from one counter."""
    small = packet(OUT, REPLY.encode(), flags=Flag.NEED_ACK | Flag.HAS_SIZE, sequence=1)
    records = [small, *fragments(OUT, reply(1).encode(), 20, start=2)]
    assert rebuild(records) == ([REPLY, reply(1)], [])


def test_a_server_may_keep_its_numbers_across_a_syn() -> None:
    """Early Go servers did not start again from 1."""
    a, b = reply(1), reply(2, b"b")
    before = fragments(OUT, a.encode(), 20)
    after = fragments(OUT, b.encode(), 20, start=len(before) + 1)
    assert rebuild([*before, syn(OUT), *after]) == ([a, b], [])
    assert rebuild([*before, syn(OUT), syn(OUT), *after]) == ([a, b], [])
    envelopes, causes = rebuild([*before, syn(OUT), *after[1:]])
    assert envelopes == [a]
    assert Cause.ORPHAN in causes or Cause.LOST in causes


def test_single_packet_calls_pass_after_a_loss() -> None:
    single = packet(OUT, REPLY.encode(), sequence=6)
    envelopes, causes = rebuild([*broken_stream(), single])
    assert envelopes == [REPLY]
    assert causes == [Cause.LOST]


def test_a_syn_restores_rebuilding() -> None:
    again = fragments(OUT, reply(2, b"b").encode(), 20)
    envelopes, causes = rebuild([*broken_stream(), syn(OUT), *again])
    assert envelopes == [reply(2, b"b")]
    assert causes == [Cause.LOST]


def test_an_unreadable_fragment_counts_as_lost() -> None:
    one, two, *rest = fragments(OUT, reply(1).encode(), 20)
    # The same header and number, with a payload that claims to be compressed and is not.
    head = two.data[:9] + struct.pack("<H", 4) + b"\x01bad"
    bad = Datagram(0, OUT, "peer:1", head + bytes([checksum(head)]))
    later = fragments(OUT, reply(2, b"b").encode(), 20, start=6)
    replay = Replay([one, bad, *rest, *later])
    assert list(replay) == []
    causes = [p.cause for p in replay.problems]
    assert causes == [Cause.BAD_PACKET, Cause.LOST, Cause.NOT_REBUILT]


def random_session(random: Random) -> tuple[list[ReplyEnvelope], list[Datagram]]:
    """Long messages sent one to three at once, with small unreliable ones between.

    The unreliable ones are numbered from 0x8000, so none stands in for a lost packet.
    """
    messages = [
        reply(number, bytes([96 + number]))
        if random.random() < 0.9
        else ReplyEnvelope(0x18, number, 4, bytes(6000))  # long enough for the number to wrap
        for number in range(1, random.randint(2, 5))
    ]
    waiting = [pieces(message.encode(), 20) for message in messages]
    active: list[list[Piece]] = []
    sent: list[Piece] = []
    at_once = random.randint(1, 3)
    while waiting or active:
        while waiting and len(active) < at_once:
            active.append(waiting.pop(0))
        chosen = random.choice(active)
        sent.append(chosen.pop(0))
        if not chosen:
            active.remove(chosen)
    records = numbered(OUT, sent)
    for unreliable in range(random.randrange(3)):
        small = packet(
            OUT, REPLY.encode(), flags=Flag.NEED_ACK | Flag.HAS_SIZE, sequence=0x8000 + unreliable
        )
        records.insert(random.randrange(len(records) + 1), small)
    return messages, records


@pytest.mark.parametrize("drops", [0, 1, 3])
def test_every_call_that_comes_out_was_sent(drops: int) -> None:
    random = Random(drops)
    whole = 0
    for _ in range(150):
        messages, records = random_session(random)
        for _ in range(drops):
            del records[random.randrange(len(records))]
        sent = {message.encode() for message in [*messages, REPLY]}
        replay = Replay(records)
        found = [call.envelope.encode() for call in replay]  # type: ignore[union-attr]
        assert set(found) <= sent
        whole += not replay.problems
    assert whole > 0 or drops  # not true only because nothing ever comes out


def test_a_lost_fragment_with_nothing_after_it_is_reported() -> None:
    sent = fragments(OUT, reply(1).encode(), 20)
    envelopes, expected, _ = lost([sent[0], *sent[2:]])
    assert (envelopes, expected) == ([], [len(reply(1).encode())])


def test_a_stray_fragment_stops_long_messages() -> None:
    stray = fragments(OUT, reply(1).encode(), 20)[2]
    sent = fragments(OUT, reply(2, b"b").encode(), 20, start=4)
    replay = Replay([stray, *sent])
    assert list(replay) == []
    assert [p.cause for p in replay.problems] == [Cause.ORPHAN, Cause.NOT_REBUILT]


def test_a_lost_whole_packet_is_reported() -> None:
    records = [packet(IN, REQUEST.encode()), packet(IN, REPLY.encode(), sequence=3)]
    assert rebuild(records) == ([REQUEST, REPLY], [Cause.LOST])


def test_two_server_packets_may_be_sent_in_the_wrong_order() -> None:
    one, two = pieces(reply(1).encode(), 20), pieces(reply(2, b"b").encode(), 30)
    mixed = [*one[:2], two[0], one[2], two[1], one[3], two[2], *one[4:]]
    sent = numbered(OUT, mixed)
    sent[3], sent[4] = sent[4], sent[3]
    assert rebuild(sent) == ([reply(2, b"b"), reply(1)], [])


def test_client_packets_are_not_reordered() -> None:
    sent = fragments(IN, REQUEST.encode(), 20)
    envelopes, expected, _ = lost([sent[0], sent[2], sent[1]])
    # one packet skipped over, then one that goes back
    assert (envelopes, expected) == ([], [len(REQUEST.encode()), None])


def test_an_unreliable_packet_may_use_a_number_of_the_servers() -> None:
    """Early Go servers drew both kinds from one counter."""
    one, *rest = pieces(reply(1).encode(), 20)
    small = packet(OUT, REPLY.encode(), flags=Flag.NEED_ACK | Flag.HAS_SIZE, sequence=2)
    sent = [*numbered(OUT, [one]), small, *numbered(OUT, rest, start=3)]
    assert rebuild(sent) == ([REPLY, reply(1)], [])


def up_to(direction: Direction, last: int) -> list[Datagram]:
    """A stream's life until a sequence number, in packets that carry nothing."""
    return [packet(direction, kind=PacketType.PING, sequence=n) for n in range(1, last + 1)]


@pytest.mark.parametrize("direction", [IN, OUT])
def test_the_sequence_number_wraps(direction: Direction) -> None:
    before = up_to(direction, 65533)
    sent = fragments(direction, reply(1).encode(), 20, start=65534)
    assert rebuild(before + sent) == ([reply(1)], [])
    envelopes, expected, _ = lost([*before, sent[0], *sent[2:]])
    assert (envelopes, expected) == ([], [len(reply(1).encode())])


def test_the_go_server_leaves_out_number_0() -> None:
    one, *rest = pieces(reply(1).encode(), 20)
    sent = numbered(OUT, [one], 65535) + numbered(OUT, rest, start=1)
    assert rebuild(up_to(OUT, 65534) + sent) == ([reply(1)], [])


def test_a_message_too_long_is_reported_once() -> None:
    long = ReplyEnvelope(0x18, 1, 4, bytes(1 << 20))
    sent = fragments(OUT, long.encode(), 4096)
    assert rebuild([*sent, packet(OUT, REPLY.encode(), sequence=len(sent) + 1)]) == (
        [REPLY],
        [Cause.TOO_LONG],
    )


@pytest.mark.parametrize("message", [REPLY.encode() + b"x", REPLY.encode()[:-1]])
def test_a_wrong_length_prefix_is_an_unreadable_call(message: bytes) -> None:
    assert rebuild([packet(IN, message)]) == ([], [Cause.BAD_CALL])


def test_a_syn_drops_a_half_received_call() -> None:
    one = fragments(IN, REQUEST.encode(), 20)[0]
    replay = Replay([one, syn(), packet(IN, REPLY.encode())])
    assert [call.envelope for call in replay] == [REPLY]
    [problem] = replay.problems
    assert (problem.cause, problem.direction) == (Cause.CUT_BY_SYN, IN)
    assert (problem.size, problem.expected) == (20, len(REQUEST.encode()))


def test_a_message_the_records_end_in_is_reported() -> None:
    assert rebuild(fragments(IN, REQUEST.encode(), 20)[:-1]) == ([], [Cause.UNFINISHED])


def test_a_fragment_of_no_message_is_reported() -> None:
    assert rebuild(fragments(IN, REQUEST.encode(), 20)[1:2]) == ([], [Cause.ORPHAN])


def test_bad_packets_are_reported() -> None:
    good = packet(IN, REPLY.encode())
    wrong_sum = Datagram(0, IN, "peer:1", good.data[:-1] + bytes([good.data[-1] ^ 1]))
    assert rebuild([wrong_sum]) == ([REPLY], [Cause.BAD_CHECKSUM])  # still used
    short = Datagram(0, IN, "peer:1", good.data[:-3])
    assert rebuild([short]) == ([], [Cause.BAD_PACKET])


def test_the_packets_before_a_bad_tail_are_used() -> None:
    good, tail = packet(IN, REQUEST.encode()), packet(IN, REPLY.encode(), sequence=2).data[:-3]
    replay = Replay([Datagram(0, IN, "peer:1", good.data + tail)])
    assert [call.envelope for call in replay] == [REQUEST]
    assert [(p.cause, p.size) for p in replay.problems] == [(Cause.BAD_PACKET, len(tail))]
    no_method = struct.pack("<IB", 1, 0x8B)  # a request that stops after its protocol
    assert rebuild([packet(IN, no_method)]) == ([], [Cause.BAD_CALL])


def test_a_resent_call_counts_once_until_a_syn() -> None:
    sent = packet(IN, REQUEST.encode())
    assert rebuild([sent, sent]) == ([REQUEST], [])
    assert rebuild([sent, syn(), sent]) == ([REQUEST, REQUEST], [])


def test_acknowledgements_carry_no_calls() -> None:
    ack = packet(IN, b"junk", flags=Flag.ACK | Flag.HAS_SIZE)
    assert rebuild([ack]) == ([], [])


def test_a_reply_finds_its_request() -> None:
    error = ErrorEnvelope(0x18, 7, 0x80010001)
    later = RequestEnvelope(0x18, 7, 9, b"")  # a restarted client reuses call ids
    others = [
        packet(IN, RequestEnvelope(0x18, 7, 1, b"").encode(), peer="peer:2"),
        packet(IN, RequestEnvelope(0x18, 7, 2, b"").encode(), client=0x2E),
        packet(IN, RequestEnvelope(0x19, 7, 3, b"").encode(), sequence=2),
    ]
    found = list(
        calls(
            [
                packet(IN, REQUEST.encode()),
                *others,
                packet(OUT, REPLY.encode()),
                packet(IN, later.encode(), sequence=3),
                packet(OUT, error.encode(), sequence=2),
            ]
        )
    )
    assert [call.request for call in found] == [None] * 4 + [REQUEST, None, later]


def test_a_client_reply_finds_the_servers_request() -> None:
    found = list(calls([packet(OUT, REQUEST.encode()), packet(IN, REPLY.encode())]))
    assert found[1].request == REQUEST


def test_a_syn_forgets_unanswered_requests() -> None:
    found = list(calls([packet(IN, REQUEST.encode()), syn(), packet(OUT, REPLY.encode())]))
    assert found[1].request is None


def test_decode_lists_the_calls(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    other = RequestEnvelope(0x71, 8, 5, b"\xab")
    records = [
        packet(IN, REQUEST.encode()),
        packet(OUT, REPLY.encode()),
        packet(IN, other.encode(), sequence=2),
        *fragments(IN, REQUEST.encode(), 20, start=3)[:1],
    ]
    data = b"ACBCAP01"
    for r in records:
        data += struct.pack("<QBI", r.time_ns, r.direction, len(r.peer)) + r.peer.encode()
        data += struct.pack("<I", len(r.data)) + r.data
    path = tmp_path / "test.acbcap"
    path.write_bytes(data)

    main(["decode", str(path), "--protocol", "0x18", "--method", "4"])
    output = capsys.readouterr()
    listed = output.out.splitlines()
    assert len(listed) == 2
    assert "request PERSISTENT_STORE method=4 call=7" in listed[0]
    assert listed[0].endswith(REQUEST.body.hex())
    assert "reply" in listed[1] and listed[1].endswith(b"result".hex())
    assert "private" in output.err
    assert "problem: inbound peer:1: unfinished" in output.err


def test_the_help_of_decode_says_that_it_prints_private_contents(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        main(["decode", "--help"])
    shown = " ".join(capsys.readouterr().out.split())
    assert "prints private contents: names, tickets and passwords" in shown


def test_all_captures(captured_files: list["Replayed"]) -> None:
    unreadable = [f.path.name for f in captured_files if f.file.problem is not None]
    assert unreadable == ["20260811-160137-rdv.acbcap", "20260811-162152-rdv.acbcap"]

    inbound_requests = sum(
        call.direction == IN and isinstance(call.envelope, RequestEnvelope)
        for f in captured_files
        for call in f.calls
    )
    assert inbound_requests == 6486

    causes = Counter(p.cause for f in captured_files for p in f.problems)
    assert causes[Cause.BAD_CHECKSUM] == 0
    # One client request, its second fragment never recorded: the client resent the first
    # for some seconds and then started again with a SYN.
    assert causes == {Cause.CUT_BY_SYN: 1}
    [cut] = [(f.path.name, p) for f in captured_files for p in f.problems]
    assert cut[0] == "20260811-190203-rdv.acbcap"
    assert (cut[1].direction, cut[1].size, cut[1].expected) == (IN, 963, 1033)
