"""Rebuilding calls from datagrams."""

import struct
from collections import Counter
from pathlib import Path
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


@pytest.mark.parametrize("direction", [IN, OUT])
def test_a_lost_fragment_drops_the_message_and_not_the_next(direction: Direction) -> None:
    a, b, c = reply(1), reply(2, b"b"), reply(3, b"c")
    sent = fragments(direction, a.encode(), 20)
    after = len(sent) + 1
    rest = fragments(direction, b.encode(), 20, after)
    rest += fragments(direction, c.encode(), 20, after + len(rest))
    envelopes, expected, causes = lost([sent[0], *sent[2:], *rest])
    assert envelopes == [b, c]
    assert expected == [len(a.encode())]
    assert causes == {Cause.LOST, Cause.ORPHAN}


def test_a_lost_fragment_with_nothing_after_it_is_reported() -> None:
    sent = fragments(OUT, reply(1).encode(), 20)
    envelopes, expected, _ = lost([sent[0], *sent[2:]])
    assert (envelopes, expected) == ([], [len(reply(1).encode())])


def test_a_stray_fragment_does_not_fill_a_later_gap() -> None:
    stray = fragments(OUT, reply(1).encode(), 20)[2]
    sent = fragments(OUT, reply(2, b"b").encode(), 20, start=4)
    envelopes, expected, causes = lost([stray, sent[0], sent[1], *sent[3:]])
    assert (envelopes, expected) == ([], [len(reply(2).encode())])
    assert causes == {Cause.LOST, Cause.ORPHAN}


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


@pytest.mark.parametrize(("direction", "start"), [(IN, 65534), (OUT, 65534)])
def test_the_sequence_number_wraps(direction: Direction, start: int) -> None:
    sent = fragments(direction, reply(1).encode(), 20, start)
    assert rebuild(sent) == ([reply(1)], [])
    envelopes, expected, _ = lost([sent[0], *sent[2:]])
    assert (envelopes, expected) == ([], [len(reply(1).encode())])


def test_the_go_server_leaves_out_number_0() -> None:
    one, *rest = pieces(reply(1).encode(), 20)
    sent = numbered(OUT, [one], 65535) + numbered(OUT, rest, start=1)
    assert rebuild(sent) == ([reply(1)], [])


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
