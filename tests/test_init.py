"""The package facade."""

from __future__ import annotations

import epy_dynamo


def test_every_declared_name_is_exported():
    for name in epy_dynamo.__all__:
        assert hasattr(epy_dynamo, name)
