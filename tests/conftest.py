"""Laat de pure modules testen zonder Home Assistant geïnstalleerd.

`custom_components/warmtepomp/__init__.py` importeert Home Assistant. Door de
pakketten hier als lege modules te registreren, kunnen pure modules zoals
`legionella` direct geïmporteerd worden zonder dat `__init__.py` draait.
"""

from __future__ import annotations

from pathlib import Path
import sys
import types

ROOT = Path(__file__).resolve().parents[1]


def _pakket(naam: str, pad: Path) -> None:
    if naam in sys.modules:
        return
    module = types.ModuleType(naam)
    module.__path__ = [str(pad)]
    sys.modules[naam] = module


_pakket("custom_components", ROOT / "custom_components")
_pakket("custom_components.warmtepomp", ROOT / "custom_components" / "warmtepomp")


import asyncio
import inspect

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem):
    """Async tests zonder pytest-asyncio: draai ze in een eigen event loop."""
    if inspect.iscoroutinefunction(pyfuncitem.obj):
        argumenten = {
            naam: pyfuncitem.funcargs[naam] for naam in pyfuncitem._fixtureinfo.argnames
        }
        asyncio.run(pyfuncitem.obj(**argumenten))
        return True
    return None
