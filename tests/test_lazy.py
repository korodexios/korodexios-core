"""The package loads only what is asked for, and still offers every name it did."""

from __future__ import annotations

import subprocess
import sys

import pytest

import korodexios_core
import korodexios_core.cli
import korodexios_core.kernel


def test_importing_the_package_does_not_load_the_chassis() -> None:
    probe = "import sys, korodexios_core; print('korodexios_core.kernel.chassis' in sys.modules)"
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "False"


@pytest.mark.parametrize("package", [korodexios_core, korodexios_core.kernel, korodexios_core.cli])
def test_every_public_name_still_resolves(package: object) -> None:
    for name in package.__all__:  # type: ignore[attr-defined]
        assert getattr(package, name) is not None, name
