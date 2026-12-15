"""The release verifier must check physical import location, even on Windows."""

import os
from pathlib import Path

import pytest

from scripts.verify_release import require_venv_import


@pytest.fixture
def import_location(tmp_path):
    prefix = tmp_path / "verification environment"
    base_prefix = tmp_path / "base"
    base_prefix.mkdir()
    module = prefix / "site-packages" / "repolens_brain" / "__init__.py"
    module.parent.mkdir(parents=True)
    module.touch()
    return prefix, base_prefix, module


def test_resolves_both_import_and_venv_paths(import_location):
    prefix, base_prefix, module = import_location
    alias = prefix / ".." / prefix.name
    assert not module.resolve().is_relative_to(alias)
    require_venv_import(module, alias, base_prefix)


@pytest.mark.skipif(os.name != "nt", reason="Windows alternate path spelling")
def test_accepts_windows_venv_alias(import_location):
    prefix, base_prefix, module = import_location
    # The Win32 namespace identifies the same file on volumes without 8.3 names.
    alias = Path("\\\\?\\" + str(prefix))
    assert not module.resolve().is_relative_to(alias)
    assert prefix.samefile(alias)
    require_venv_import(module, alias, base_prefix)


def test_rejects_import_from_similarly_named_sibling(import_location):
    prefix, base_prefix, module = import_location
    foreign = prefix.with_name(prefix.name + "-other") / module.relative_to(prefix)
    foreign.parent.mkdir(parents=True)
    foreign.touch()
    with pytest.raises(RuntimeError, match="did not import from the verification environment"):
        require_venv_import(foreign, prefix, base_prefix)


def test_rejects_base_interpreter_even_through_alias(import_location):
    prefix, _, module = import_location
    with pytest.raises(RuntimeError, match="Expected a fresh virtual environment"):
        require_venv_import(module, prefix, prefix / ".." / prefix.name)
