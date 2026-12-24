"""The command-line verbs of the application."""

from __future__ import annotations

import pytest

from epy_dynamo._core._schemas._config import (
    ConfigError,
)
from epy_dynamo.dynamo import main


def test_version(capsys):
    assert main(["--version"]) == 0
    assert "epy_dynamo" in capsys.readouterr().out


def test_register(capsys):
    assert main(["--register"]) == 0
    output = capsys.readouterr().out
    assert "claims no document type" in output
    assert "epy_dynamo.dynamo" in output


def test_unregister(capsys):
    assert main(["--unregister"]) == 0
    assert "epy_dynamo" in capsys.readouterr().out


def test_run_needs_a_real_document(tmp_path):
    with pytest.raises(ConfigError):
        main(["--run", str(tmp_path / "nope.epyson")])


def test_verify_needs_a_real_document(tmp_path):
    with pytest.raises(ConfigError):
        main(["--verify", str(tmp_path / "nope.epyson")])
