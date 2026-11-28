"""Adapter zdarzeń silnika prób do łańcucha audytu aplikacji.

`ExperimentEngine` zapisuje zdarzenia przez luźny protokół `_EventSink`
(samo `append(dict)`) i emituje PŁASKI słownik bez `immutable` i bez
`payload` — pasuje to do `hos_engine.event_store.EventStore` (JSONL), ale
nie do `SQLiteEventStore`, który pilnuje łańcucha haszy i odrzuca zdarzenie
bez `immutable=True`.

Rozwiązaniem NIE jest zmiana Core: to warstwa wyższa i jej kształt
zdarzenia jest jej decyzją. Rozwiązaniem jest ten adapter — tłumaczy
kształt silnika na kanoniczny kształt aplikacji i oddaje go do tego samego
niemutowalnego łańcucha, w którym siedzi reszta audytu.

Zysk jest konkretny: w łańcuchu lądują także **odmowy** bramki startu
(`experiment_launch_refused`), czego wymaga ADR-EXP-004 — odmowa ochrony
musi być widoczna, inaczej jej zignorowanie wyglądałoby jak jej brak.
Wszystkie zdarzenia jednej próby dzielą `correlation_id` równy jej
identyfikatorowi, więc całą jej historię czyta się jednym zapytaniem.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from ..models import new_id

#: Klucze, które silnik wkłada na „płaski" poziom i które są METADANYMI,
#: a nie treścią zdarzenia — reszta wpada do `payload`.
_METADANE = frozenset({"event_type", "at", "owner_id"})


class AdapterZdarzen:
    """Obiekt z `append(dict)` — tyle wymaga protokół `_EventSink` Core."""

    def __init__(self, magazyn: Any) -> None:
        self._magazyn = magazyn

    def append(self, zdarzenie: dict[str, Any]) -> str:
        proba_id = zdarzenie.get("experiment_id") or "nieznana"
        wlasciciel = zdarzenie.get("owner_id") or "SYSTEM"
        payload = {k: v for k, v in zdarzenie.items() if k not in _METADANE}
        return self._magazyn.append(
            {
                "id": new_id("EVT"),
                # Core używa STATE_OBSERVED do czasu dedykowanych typów
                # zdarzeń (DD-003) — nie podmieniamy tego na własny typ,
                # bo to decyzja warstwy wyższej.
                "event_type": zdarzenie.get("event_type", "STATE_OBSERVED"),
                "occurred_at": zdarzenie.get("at") or datetime.now(UTC).isoformat(),
                "actor_id": wlasciciel,
                "subject_ids": [wlasciciel],
                "payload": payload,
                # Cała historia jednej próby pod jednym kluczem korelacji.
                "correlation_id": proba_id,
                "immutable": True,
            }
        )
