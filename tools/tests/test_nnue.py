"""Tests for making network files."""

import struct

import pytest

from nnue import FEATURE_WEIGHTS, PAYLOAD_SIZE, WEIGHTS, fnv1a, pack


def payload_with(index, value):
    payload = bytearray(PAYLOAD_SIZE)
    struct.pack_into("<h", payload, 2 * index, value)
    return bytes(payload)


def test_header_describes_the_payload():
    payload = payload_with(3, -505)
    network = pack(payload)
    assert network[32:] == payload
    assert network[:24] == bytes.fromhex("43454e4e 01000000 80000000 ff00 4000 9001 0000 40030300")
    assert network[24:32] == fnv1a(payload).to_bytes(8, "little")


def test_the_scale_is_in_the_header():
    payload = bytes(PAYLOAD_SIZE)
    assert pack(payload, 240)[16:18] == (240).to_bytes(2, "little")
    for scale in (0, 1001):
        with pytest.raises(ValueError, match="scale"):
            pack(payload, scale)


def test_checksum_matches_the_published_test_vectors():
    assert fnv1a(b"") == 0xCBF29CE484222325
    assert fnv1a(b"foobar") == 0x85944171F73967E8


def test_wrong_size_is_rejected():
    with pytest.raises(ValueError, match="expected 197440 bytes"):
        pack(bytes(PAYLOAD_SIZE - 64))


@pytest.mark.parametrize(
    ("index", "value"),
    [(0, 506), (FEATURE_WEIGHTS - 1, -506), (FEATURE_WEIGHTS, 128), (WEIGHTS - 2, -128)],
)
def test_weights_that_could_overflow_are_rejected(index, value):
    with pytest.raises(ValueError, match="beyond"):
        pack(payload_with(index, value))


def test_the_output_bias_can_be_large():
    assert pack(payload_with(WEIGHTS - 1, -32768))
