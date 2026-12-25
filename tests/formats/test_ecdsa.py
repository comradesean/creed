"""The two curves of PSN tickets."""

import hashlib

import pytest
from psn_tickets import Key, der, psn_key, rpcn_key

from acb.formats.ecdsa import SECP192R1, SECP224K1, Curve, read_public_key, write_public_key

CURVES = [SECP192R1, SECP224K1]

# NIST CAVP, "186-3 ECDSA Test Vectors", file SigVer.rsp (CAVS 11.0, Wed Mar 16 16:16:55 2011),
# section [P-192,SHA-1], its fourth and fifth case. P-192 is NIST's name for secp192r1.
CHANGED = (
    (
        "a71f34071adf6f2423e431bb89c0ddf886b9e845ae8086fcfeb4f2f92c8160a5"
        "f7f4a5a0fcfcfb3dc4ec2203feabe5d7bfeb5796e4b05a434e7f1969895ab5b6"
        "e14fd9f378d2ba6838fb22b60c30848041db05fa0637916ea3367f91ba22e449"
        "1f2bc39692af0d2779df1fcadcbec27427216b4ad365a7354d0ea29ca7405902"
    ),
    0xE0639C2BCCA7D6FF0A461FAD25A308068281A7A766594505,
    0xBBA2C15ABBFEBBC07D56E7E7938B852E55BD4156CB8BB485,
    0x56BD4DAA093DD0AA7553E6484C551D3D59D9C297A9B48ED2,
    0xB9DDA8AA39D6BE8064A916186DBE91FDE9E9343377F01B10,
)
PASSES = (
    (
        "bf826447a665165a837ed32a13c49e3b57a9e9bce263d1492bcc418b0eefd409"
        "3032b62ecd27f1a2031af454077f7858f1e3970050e9b44b98b388b27f3487fd"
        "f27adcaae07dc7ab1913dd7983a9744063dd01e976cb818cc7c3a838b50bc555"
        "88d41240d97b714d2c2dab550814724250a5a478ad445e154bc8950f8f1aaa37"
    ),
    0x72A83B1EE3F83034324DB4377663C933B4799564B2335BEA,
    0x76B0C9874B94DAFF7E78881D22E5FCD53A3EA2AFD0D118F4,
    0x161E7D162DBEEB5F8D3393DF65FB6A136AD867DDD3B85CA0,
    0x301CDF1284766043F9A0CC1EB2F2A21538DD8E618CC46FF3,
)


# The case that fails proves only that `verify` can say no to a good key and a signature in range.
# It would also fail with a typing error in a number above, so it does not prove that the message
# was the reason. The test after this one does, as it starts from the case that passes: a typing
# error in that one would be noticed.
@pytest.mark.parametrize(("vector", "passes"), [(CHANGED, False), (PASSES, True)])
def test_secp192r1_against_published_vectors(
    vector: tuple[str, int, int, int, int], passes: bool
) -> None:
    message, x, y, r, s = vector
    # So the first case does not fail because of its key.
    assert SECP192R1.on_curve((x, y))
    digest = hashlib.sha1(bytes.fromhex(message)).digest()
    assert SECP192R1.verify((x, y), digest, der(r, s)) is passes


@pytest.mark.parametrize("changed", ["message", "r", "s"])
def test_a_published_vector_with_one_change_fails(changed: str) -> None:
    text, x, y, r, s = PASSES
    message = bytes.fromhex(text)
    for bit in 0, 7, 100, 190:
        flip = 1 << bit
        one, two = r ^ flip if changed == "r" else r, s ^ flip if changed == "s" else s
        data = message
        if changed == "message":
            data = (int.from_bytes(message) ^ flip).to_bytes(len(message))
        assert (data, one, two) != (message, r, s)
        assert 0 < one < SECP192R1.n and 0 < two < SECP192R1.n  # not refused for its range
        assert not SECP192R1.verify((x, y), hashlib.sha1(data).digest(), der(one, two))


@pytest.mark.parametrize("curve", CURVES, ids=lambda curve: curve.name)
def test_the_curve(curve: Curve) -> None:
    g, n = curve.g, curve.n
    assert curve.on_curve(g)
    assert curve.multiply(0, g) is None
    assert curve.multiply(n, g) is None
    assert curve.multiply(n + 1, g) == g
    minus = curve.multiply(n - 1, g)
    assert minus == (g[0], curve.p - g[1])
    assert curve.add(g, minus) is None
    assert curve.add(None, g) == curve.add(g, None) == g
    assert curve.multiply(5, None) is None
    step = None
    for times in range(1, 40):
        step = curve.add(step, g)
        assert step is not None and curve.on_curve(step)
        assert curve.multiply(times, g) == step


@pytest.fixture(params=[psn_key, rpcn_key], ids=["secp192r1", "secp224k1"])
def key(request: pytest.FixtureRequest) -> Key:
    made: Key = request.param()
    return made


def test_a_signature_outside_the_range_is_wrong(key: Key) -> None:
    curve, n = key.curve, key.curve.n
    r, s = key.sign(b"text")
    digest = key.digest(b"text").digest()
    assert curve.verify(key.public, digest, der(r, s))
    # Each is the same number to the arithmetic, or would divide by zero.
    for wrong in (0, s), (r, 0), (n, s), (r, n), (r + n, s), (r, s + n), (0, 0), (n, n):
        assert not curve.verify(key.public, digest, der(*wrong))


def test_a_sum_at_infinity_is_wrong() -> None:
    """With e = -r * d the two halves cancel out."""
    n = SECP192R1.n
    digest = (n - 7 * 5).to_bytes(24)
    public = SECP192R1.multiply(5, SECP192R1.g)
    assert public is not None
    assert not SECP192R1.verify(public, digest, der(7, 1))


def test_a_key_that_is_no_point_verifies_nothing(key: Key) -> None:
    r, s = key.sign(b"text")
    digest = key.digest(b"text").digest()
    x, y = key.public
    for wrong in (x, y ^ 1), (x + key.curve.p, y), (0, 0), (-1, y):
        assert not key.curve.verify(wrong, digest, der(r, s))
        with pytest.raises(ValueError):
            write_public_key(key.curve, wrong)


def test_a_key_is_written_and_read(key: Key) -> None:
    assert read_public_key(key.pem, key.curve) == key.public
    assert key.pem.startswith(b"-----BEGIN PUBLIC KEY-----\n")
    assert all(len(line) <= 64 for line in key.pem.splitlines())


def test_the_key_of_openssl() -> None:
    """The generator, as `openssl ec -pubout` writes it for a key on prime192v1."""
    written = (
        b"-----BEGIN PUBLIC KEY-----\n"
        b"MEkwEwYHKoZIzj0CAQYIKoZIzj0DAQEDMgAEGI2oDrAwkPZ8vyDrQ6GIAPT/Cv2C\n"
        b"/xASBxkrlf/I2nhjEBHtayTN1XP5d6EeeUgR\n"
        b"-----END PUBLIC KEY-----\n"
    )
    assert read_public_key(written, SECP192R1) == SECP192R1.g
    assert write_public_key(SECP192R1, SECP192R1.g) == written


def test_the_key_of_another_curve_is_refused() -> None:
    for mine, other in (SECP192R1, SECP224K1), (SECP224K1, SECP192R1):
        with pytest.raises(ValueError, match=mine.name):
            read_public_key(write_public_key(other, other.g), mine)
