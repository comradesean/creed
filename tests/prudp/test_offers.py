"""What we offer in the answer to a SYN, and what clients do with such an offer."""

from __future__ import annotations

from typing import TYPE_CHECKING

from acb.capture import Direction
from acb.prudp import Flag, PacketType, split
from acb.prudp.offers import Offers
from acb.wire import DecodeError

if TYPE_CHECKING:
    from conftest import Replayed

ADDRESS = "192.0.2.1", 3074


def test_an_offer_is_good_for_two_to_four_minutes() -> None:
    offers = Offers()
    offer = offers.make(ADDRESS, 1200.0)
    assert offers.is_ours(offer, ADDRESS, 1200.0)
    assert offers.is_ours(offer, ADDRESS, 1439.9)
    assert not offers.is_ours(offer, ADDRESS, 1440.0)
    late = offers.make(ADDRESS, 1319.9)
    assert offers.is_ours(late, ADDRESS, 1439.9)


def test_an_offer_is_for_its_address_and_its_server() -> None:
    offers = Offers()
    offer = offers.make(ADDRESS, 1200.0)
    assert not offers.is_ours(offer, (ADDRESS[0], 3075), 1200.0)
    assert not offers.is_ours(offer, ("192.0.2.2", ADDRESS[1]), 1200.0)
    assert not offers.is_ours(offer ^ 1, ADDRESS, 1200.0)
    assert not offers.is_ours(0, ADDRESS, 1200.0)
    assert not Offers().is_ours(offer, ADDRESS, 1200.0)


def test_every_recorded_connect_carries_the_offer_back(captured_files: list[Replayed]) -> None:
    connects = 0
    for file in captured_files:
        offered: dict[object, int] = {}
        for datagram in file.file.records:
            try:
                packets = [packet for packet, _ in split(datagram.data)]
            except DecodeError:
                continue
            for packet in packets:
                if datagram.direction == Direction.OUTBOUND:
                    if packet.type == PacketType.SYN:
                        offered[datagram.peer, packet.dest] = packet.connection_signature
                elif packet.type == PacketType.CONNECT and Flag.ACK not in packet.flags:
                    connects += 1
                    # Not the numbers themselves: these files are private.
                    assert packet.signature == offered[datagram.peer, packet.source], file.path.name
    assert connects
