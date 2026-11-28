"""Operacje na próbach. Każda bramka należy do Core — tu jest tylko
sklejenie: zgoda z `hos_bridge`, trwałość z `mostek`, audyt z łańcucha.

Dlaczego `consent_confirmed` NIE jest polem z formularza: Core wymaga
potwierdzonej zgody przed startem, a gdyby brał ją z checkboxa przesłanego
razem z próbą, zgoda byłaby deklaracją klienta HTTP, nie stanem rejestru.
Ustawiamy ją WYŁĄCZNIE z odpowiedzi rejestru zgód — kto nie udzielił
zgody, nie wystartuje, choćby przysłał `true`.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from hos_engine.authority import AuthorityRole
from hos_engine.experiment_engine import (
    BaselineQuality,
    EvidenceDomain,
    ExperimentEngine,
    ExperimentProtocol,
    Hypothesis,
    Metric,
    MetricKind,
    Observation,
    ObservationSource,
    OutcomeCode,
    ProcessClass,
    SafetyEvent,
    SafetySeverity,
)
from sqlalchemy.orm import Session

from .. import hos_bridge
from ..consent_catalog import SYSTEM_GRANTEE
from ..models import Proba
from . import mostek
from .audyt import AdapterZdarzen

#: Kategoria zgody, bez której próby nie działają (katalog: SYSTEM, wrażliwa).
ZGODA_KLUCZ = "proby_i_model_siebie"
ZGODA_CEL = "self_model"
ZGODA_DOMENA = "self_model"


def _silnik() -> ExperimentEngine:
    """Silnik z podpiętym łańcuchem audytu — zdarzenia próby (start, ODMOWA
    startu, zakończenie, zdarzenie bezpieczeństwa) trafiają do tego samego
    niemutowalnego łańcucha, co reszta aplikacji.

    Przez adapter, bo Core emituje płaski słownik bez `immutable`, a łańcuch
    haszy go wymaga — i Core nie jest tu do zmieniania (patrz `audyt.py`)."""
    return ExperimentEngine(event_store=AdapterZdarzen(hos_bridge.event_store()))


def ma_zgode(db: Session, subject_id: str) -> bool:
    return hos_bridge.ConsentService.authorize(
        db,
        subject_id=subject_id,
        grantee_id=SYSTEM_GRANTEE,
        purpose=ZGODA_CEL,
        domain=ZGODA_DOMENA,
        action="write",
        sensitive=True,
    )


def utworz(
    db: Session,
    *,
    subject_id: str,
    pytanie: str,
    hipoteza: str,
    kierunek: str,
    horyzont_dni: int,
    protokol_opis: str,
    czas_dni: int,
    reguly_stopu: list[str],
    metryki: list[dict[str, Any]],
    master_test: dict[str, str],
    klasa: str,
    dziedzina: str = "body",
) -> Proba:
    """Szkic próby. Nie startuje jej i nie sprawdza kompletności — szkic ma
    prawo być niekompletny, a kompletności pilnuje bramka startu."""
    try:
        klasa_procesu = ProcessClass(klasa)
    except ValueError as exc:
        raise mostek.BladProby(f"nieznana klasa próby: {klasa}") from exc

    wiersz = mostek.utworz_wiersz(
        owner_user_id=subject_id,
        pytanie=pytanie,
        dziedzina=dziedzina,
        hipoteza=Hypothesis(
            statement=hipoteza, direction=kierunek, horizon_days=horyzont_dni
        ),
        protokol=ExperimentProtocol(
            description=protokol_opis, duration_days=czas_dni, stop_rules=list(reguly_stopu)
        ),
        metryki=[_metryka(m) for m in metryki],
        master_test=_master_test(master_test),
        process_class=klasa_procesu,
        # Dziedzina dowodu nie jest do wyboru przez klienta: XP-6 i tak
        # wpada za zaporę epistemiczną decyzją Core, a reszta startuje
        # jako przyczynowa.
        evidence_domain=EvidenceDomain.CAUSAL,
    )
    db.add(wiersz)
    db.flush()
    return wiersz


def _metryka(dane: dict[str, Any]) -> Metric:
    from ..models import new_id

    try:
        rodzaj = MetricKind(dane["kind"])
    except (KeyError, ValueError) as exc:
        raise mostek.BladProby(f"nieznany rodzaj metryki: {dane.get('kind')}") from exc
    prog = dane.get("stop_threshold")
    if rodzaj is MetricKind.GUARD and prog is None:
        raise mostek.BladProby(
            "metryka ochronna musi mieć próg — inaczej nie ma czego pilnować"
        )
    return Metric(
        name=dane["name"], kind=rodzaj, unit=dane.get("unit", ""),
        stop_threshold=prog, id=new_id("MET"),
    )


def _master_test(dane: dict[str, str]):
    from hos_engine.experiment_engine import MasterTest

    brak = [p for p in MasterTest.__dataclass_fields__ if p not in dane]
    if brak:
        raise mostek.BladProby("test nadrzędny bez pól: " + ", ".join(brak))
    return MasterTest(**{p: str(dane[p]) for p in MasterTest.__dataclass_fields__})


def start(db: Session, wiersz: Proba) -> tuple[bool, list[str]]:
    """Bramka wyjaśnialności i bramki niezależne — w całości po stronie Core.

    Zwracamy `(czy_wystartowala, powody_odmowy)`; odmowa NIE jest wyjątkiem,
    bo to nie błąd człowieka, tylko informacja, czego brakuje."""
    proba = mostek.wczytaj(db, wiersz)
    proba.consent_confirmed = ma_zgode(db, wiersz.owner_user_id)
    decyzja = _silnik().launch(
        proba, mostek.master_test_z_wiersza(wiersz), AuthorityRole.OWNER
    )
    if not decyzja.launched:
        return False, list(decyzja.reasons)
    mostek.zapisz(db, wiersz, proba)
    hos_bridge.record_event(
        db,
        action="SELF_EXPERIMENT_LAUNCHED",
        actor_id=wiersz.owner_user_id,
        subject_ids=[wiersz.owner_user_id],
        payload={"proba_id": wiersz.id, "klasa": wiersz.process_class,
                 "progi_startowe": json.loads(wiersz.launch_thresholds_json or "{}")},
        summary=f"Start próby na sobie: {wiersz.pytanie[:120]}",
    )
    return True, []


def ustaw_punkt_odniesienia(db: Session, wiersz: Proba, jakosc: str) -> None:
    """Jakość punktu odniesienia deklaruje człowiek, a Core decyduje, czy to
    wystarczy do aktywacji. Nie podnosimy jej automatycznie z liczby
    pomiarów: więcej pomiarów PO zmianie nie zastępuje odniesienia PRZED."""
    try:
        wiersz.baseline_quality = BaselineQuality(jakosc).value
    except ValueError as exc:
        raise mostek.BladProby(f"nieznana jakość punktu odniesienia: {jakosc}") from exc


def aktywuj(db: Session, wiersz: Proba) -> tuple[bool, list[str]]:
    proba = mostek.wczytaj(db, wiersz)
    wynik = _silnik().activate(proba)
    if not wynik.applied:
        return False, list(wynik.reasons)
    mostek.zapisz(db, wiersz, proba)
    return True, []


def zapisz_pomiar(
    db: Session, wiersz: Proba, *, metric_id: str, dzien: int, wartosc: float, zrodlo: str
) -> None:
    proba = mostek.wczytaj(db, wiersz)
    if metric_id not in {m.id for m in proba.metrics}:
        raise mostek.BladProby("pomiar wskazuje metrykę, której ta próba nie ma")
    try:
        src = ObservationSource(zrodlo)
    except ValueError as exc:
        raise mostek.BladProby(f"nieznane źródło pomiaru: {zrodlo}") from exc
    _silnik().record_observation(
        proba, Observation(metric_id=metric_id, day=dzien, value=wartosc, source=src)
    )
    mostek.zapisz(db, wiersz, proba)


def zglos_zdarzenie(
    db: Session, wiersz: Proba, *, severity: str, opis: str, dzien: int
) -> tuple[str, list[str]]:
    """Zgłoszenie zdarzenia niepożądanego. Reakcję (wstrzymanie przy SE2,
    zatrzymanie i eskalacja przy SE3/SE4) wymusza Core — aplikacja jej nie
    powtarza i nie ma prawa jej złagodzić."""
    try:
        sev = SafetySeverity(severity)
    except ValueError as exc:
        raise mostek.BladProby(f"nieznana waga zdarzenia: {severity}") from exc
    proba = mostek.wczytaj(db, wiersz)
    wynik = _silnik().report_safety_event(
        proba, SafetyEvent(severity=sev, description=opis, day=dzien)
    )
    mostek.zapisz(db, wiersz, proba)
    hos_bridge.record_event(
        db,
        action="SELF_EXPERIMENT_SAFETY_EVENT",
        actor_id=wiersz.owner_user_id,
        subject_ids=[wiersz.owner_user_id],
        payload={"proba_id": wiersz.id, "waga": sev.value, "stan_po": proba.state.value,
                 "eskalowana": proba.escalated},
        summary=f"Zdarzenie {sev.value} w próbie: {opis[:100]}",
    )
    return proba.state.value, list(wynik.reasons)


def zakoncz(
    db: Session,
    wiersz: Proba,
    *,
    kod: str,
    podsumowanie: str,
    powod_nierozstrzygniecia: str | None = None,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Zakończenie próby. „Nierozstrzygnięte" jest wynikiem pierwszej klasy:
    podanie powodu kieruje próbę do stanu INCONCLUSIVE i nic nie zachęca do
    przedłużania pomiarów, żeby „wyszło"."""
    try:
        kod_wyniku = OutcomeCode(kod)
    except ValueError as exc:
        raise mostek.BladProby(f"nieznany kod wyniku: {kod}") from exc
    proba = mostek.wczytaj(db, wiersz)
    wynik = _silnik().conclude(
        proba, kod_wyniku, podsumowanie, inconclusive_reason=powod_nierozstrzygniecia
    )
    if not hasattr(wynik, "outcome"):
        return None, list(wynik.reasons)
    mostek.zapisz(db, wiersz, proba)
    hos_bridge.record_event(
        db,
        action="SELF_EXPERIMENT_CONCLUDED",
        actor_id=wiersz.owner_user_id,
        subject_ids=[wiersz.owner_user_id],
        payload={"proba_id": wiersz.id, "kod": kod_wyniku.value,
                 "stan": proba.state.value,
                 "poszukiwawcza": wynik.exploratory,
                 "nierozstrzygnieta": powod_nierozstrzygniecia is not None},
        summary=f"Wynik próby {kod_wyniku.value}: {podsumowanie[:100]}",
    )
    return asdict(wynik) | {"outcome": wynik.outcome.value}, []
