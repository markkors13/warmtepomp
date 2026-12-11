"""Warmte en stroom optellen voor een eigen COP.

Afgegeven warmte = doorstroming × (aanvoer − retour) × warmtecapaciteit van
water. Dit meet de waterkant en hangt niet af van de "opbrengst" van Vaillant;
dat is alleen de omgevingswarmte, zonder de stroom die ook als warmte in het
water komt.

Importeert niets uit Home Assistant, zodat het los te testen is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

# kJ per liter per kelvin: 4,178 kJ/(kg·K) × 0,996 kg/l (water rond 30 °C).
WARMTE_PER_LITER_KELVIN = 4.16
# l/h × K × kJ/(l·K) → W: delen door 3600 s/h, keer 1000 J/kJ.
WATT_PER_LH_K = WARMTE_PER_LITER_KELVIN / 3.6
# Langer zonder meting (HA uit, ebusd weg): dat stuk niet meetellen.
MAX_GAT = timedelta(minutes=5)
# Zonder toerentalsensor: de compressor draait boven dit vermogen.
DRAAIT_BOVEN_W = 100.0

SOORTEN = ("verwarming", "warm_water", "koelen")


def soort_van(status: str | None) -> str:
    """Soort uit de statustekst van de buitenunit; stand-by telt als verwarming."""
    tekst = (status or "").lower()
    if tekst.startswith("warm water"):
        return "warm_water"
    if tekst.startswith("cooling"):
        return "koelen"
    return "verwarming"


@dataclass(frozen=True)
class Meting:
    """Momentopname van de invoer. None = onbekend."""

    moment: datetime
    vermogen_w: float | None
    doorstroming_lh: float | None
    aanvoer: float | None
    retour: float | None
    status: str | None = None
    # Toerental; None als er geen toerentalsensor is of hij onbekend is.
    compressor: float | None = None

    @property
    def soort(self) -> str:
        return soort_van(self.status)

    @property
    def draait(self) -> bool:
        if self.compressor is not None:
            return self.compressor > 0
        return self.vermogen_w is not None and self.vermogen_w > DRAAIT_BOVEN_W

    @property
    def warmte_w(self) -> float | None:
        """Afgegeven warmte in W; 0 als de compressor stilstaat.

        Bij stilstand meet ΔT alleen de afwijking tussen de twee sensoren
        (een paar tienden graad), geen warmte. Bij koelen telt de onttrokken
        warmte (retour − aanvoer). Tijdens ontdooien is de waarde negatief.
        """
        if not self.draait:
            return 0.0
        if self.doorstroming_lh is None or self.aanvoer is None or self.retour is None:
            return None
        delta = self.aanvoer - self.retour
        if self.soort == "koelen":
            delta = -delta
        return self.doorstroming_lh * delta * WATT_PER_LH_K


@dataclass
class Tellers:
    """Opgetelde kWh per soort, sinds het begin."""

    warmte: dict[str, float] = field(default_factory=lambda: dict.fromkeys(SOORTEN, 0.0))
    stroom: dict[str, float] = field(default_factory=lambda: dict.fromkeys(SOORTEN, 0.0))
    vorige: Meting | None = None

    def verwerk(self, meting: Meting) -> bool:
        """Tel het stuk sinds de vorige meting op, met de waarden van toen.

        Geeft True als er iets bij kwam. Een stuk telt alleen mee als stroom
        én warmte bekend waren, zodat een gat in de ene de COP niet scheeftrekt.
        """
        vorige, self.vorige = self.vorige, meting
        if vorige is None:
            return False
        duur = meting.moment - vorige.moment
        if duur <= timedelta(0) or duur > MAX_GAT:
            return False
        warmte_w = vorige.warmte_w
        if vorige.vermogen_w is None or warmte_w is None:
            return False
        uren = duur.total_seconds() / 3600
        soort = vorige.soort
        self.stroom[soort] += max(0.0, vorige.vermogen_w) * uren / 1000
        self.warmte[soort] += warmte_w * uren / 1000
        return True

    def naar_dict(self) -> dict[str, Any]:
        return {"warmte": dict(self.warmte), "stroom": dict(self.stroom)}

    @classmethod
    def van_dict(cls, data: dict[str, Any] | None) -> Tellers:
        tellers = cls()
        for naam in ("warmte", "stroom"):
            opgeslagen = (data or {}).get(naam) or {}
            doel = getattr(tellers, naam)
            for soort in SOORTEN:
                try:
                    doel[soort] = float(opgeslagen.get(soort, 0.0))
                except (TypeError, ValueError):
                    doel[soort] = 0.0
        return tellers
