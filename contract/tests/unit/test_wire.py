"""Wire framing (contract/docs/contract.md)."""

from __future__ import annotations

import pytest

from contract import wire


def test_encode_decode_round_trip_is_compact():
    message = {"op": "state", "n": 1.5, "nested": {"a": [1, 2]}}
    data = wire.encode(message)
    assert b" " not in data
    assert wire.decode(data) == message


def test_encode_rejects_nan():
    with pytest.raises(ValueError):
        wire.encode({"x": float("nan")})


@pytest.mark.parametrize("data", [b"[1]", b"3", b'"s"', b"null"])
def test_decode_rejects_non_object(data):
    with pytest.raises(ValueError, match="not a JSON object"):
        wire.decode(data)
