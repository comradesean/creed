from acb.messages.sony_np import LookupSceNpIdsReply, SceNpId


def test_an_identity_is_36_bytes_inside_a_qbuffer() -> None:
    identity = SceNpId(
        name=b"testplayer1".ljust(16, b"\0"),
        terminator=b"\0",
        padding=b"\1\2\3",
        opt=b"\4" * 8,
        reserved=b"\5" * 8,
    )
    encoded = identity.encode()
    assert len(encoded) == 36
    reply = LookupSceNpIdsReply.decode(LookupSceNpIdsReply(npids={1: encoded}).encode())
    assert SceNpId.decode(reply.npids[1]) == identity
