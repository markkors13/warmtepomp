"""Dauwpunt uit temperatuur en relatieve luchtvochtigheid.

Magnusformule met de constanten van Sonntag (1990), nauwkeurig tot ongeveer
0,1 °C tussen −45 en 60 °C. De thermostaat (VRC 720) geeft wel de
luchtvochtigheid via eBUS, maar geen dauwpunt.

Importeert niets uit Home Assistant, zodat het los te testen is.
"""

from __future__ import annotations

import math

MAGNUS_A = 17.62
MAGNUS_B = 243.12  # °C


def dauwpunt(temperatuur: float | None, vochtigheid: float | None) -> float | None:
    """Dauwpunt in °C; None als een invoer ontbreekt of buiten bereik is."""
    if temperatuur is None or vochtigheid is None:
        return None
    if not 0 < vochtigheid <= 100 or temperatuur <= -MAGNUS_B:
        return None
    gamma = math.log(vochtigheid / 100) + MAGNUS_A * temperatuur / (MAGNUS_B + temperatuur)
    return MAGNUS_B * gamma / (MAGNUS_A - gamma)
