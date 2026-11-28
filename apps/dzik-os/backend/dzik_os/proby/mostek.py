"""Mostek: wiersze `proby` <-> `hos_engine.experiment_engine.Experiment`.

Wzorzec wzięty z `dzik_os.hos_bridge` (zgody): **wiersz w bazie jest
źródłem trwałości, decyzja zapada w Core**. Dzięki temu w aplikacji nie
istnieje ani jedna kopia reguły, którą Core już zna — a to Core jest
warstwą wyższą i tylko on może o nich stanowić.

Czego ten moduł świadomie NIE robi:

* nie sprawdza, czy próbę wolno wystartować — to `ExperimentEngine.launch`;
* nie decyduje, czy punkt odniesienia wystarcza — to `activate`
  (odmowa przy `BaselineQuality.BL0`);
* nie wylicza, czy wynik jest poszukiwawczy — to
  `thresholds_changed_after_launch`, czytane z `launch_thresholds`;
* nie tłumaczy ośmiu kodów wyniku na trzy ani cztery stany — mapowanie na
  język człowieka należy do warstwy prezentacji, a zapis zachowuje kod.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from hos_engine.experiment_engine import (
    BaselineQuality,
    CycleState,
    EvidenceDomain,
    Experiment,
    ExperimentProtocol,
    ExperimentResult,
    Hypothesis,
    MasterTest,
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

from ..models import (
    Proba,
    ProbaObserwacja,
    ProbaZdarzenieBezpieczenstwa,
    new_id,
    now_iso,
)


class BladProby(Exception):
    """Błąd po stronie wejścia aplikacji (422), a nie odmowa Core.

    Odmowa Core NIGDY nie jest wyjątkiem: wraca jako `LaunchDecision`
    albo `TransitionResult` i router zamienia ją na odpowiedź z listą
    powodów. Mieszanie tych dwóch rzeczy zatarłoby różnicę między
    „przysłałeś bzdurę" i „regulamin na to nie pozwala"."""


# --- odczyt: wiersze -> obiekt Core ---------------------------------------


def _hipoteza(dane: dict[str, Any]) -> Hypothesis:
    return Hypothesis(
        statement=dane["statement"],
        direction=dane["direction"],
        horizon_days=int(dane["horizon_days"]),
        id=dane["id"],
        version=int(dane.get("version", 1)),
        created_at=dane["created_at"],
        supersedes=dane.get("supersedes"),
        exploratory=bool(dane.get("exploratory", False)),
    )


def _protokol(dane: dict[str, Any]) -> ExperimentProtocol:
    return ExperimentProtocol(
        description=dane["description"],
        duration_days=int(dane["duration_days"]),
        stop_rules=list(dane.get("stop_rules") or []),
        id=dane["id"],
        version=int(dane.get("version", 1)),
    )


def _metryka(dane: dict[str, Any]) -> Metric:
    return Metric(
        name=dane["name"],
        kind=MetricKind(dane["kind"]),
        unit=dane.get("unit", ""),
        stop_threshold=dane.get("stop_threshold"),
        id=dane["id"],
    )


def _wynik(dane: dict[str, Any]) -> ExperimentResult:
    return ExperimentResult(
        outcome=OutcomeCode(dane["outcome"]),
        summary=dane["summary"],
        exploratory=bool(dane.get("exploratory", False)),
        inconclusive_reason=dane.get("inconclusive_reason"),
        causal_evidence_eligible=bool(dane.get("causal_evidence_eligible", True)),
        id=dane["id"],
        created_at=dane["created_at"],
    )


def wczytaj(db: Session, wiersz: Proba) -> Experiment:
    """Zbuduj obiekt Core z wiersza i jego dzieci.

    Obserwacje i zdarzenia wczytujemy w kolejności zapisu, bo Core liczy na
    nich zgodność źródeł i reakcje na zdarzenia — kolejność jest treścią,
    nie ozdobą."""
    proba = Experiment(
        hypothesis=_hipoteza(json.loads(wiersz.hypothesis_json)),
        protocol=_protokol(json.loads(wiersz.protocol_json)),
        metrics=[_metryka(m) for m in json.loads(wiersz.metrics_json)],
        process_class=ProcessClass(wiersz.process_class),
        owner_id=wiersz.owner_user_id,
        evidence_domain=EvidenceDomain(wiersz.evidence_domain),
        baseline_quality=BaselineQuality(wiersz.baseline_quality),
        state=CycleState(wiersz.state),
        consent_confirmed=bool(wiersz.consent_confirmed),
        id=wiersz.id,
        created_at=wiersz.created_at,
    )
    proba.escalated = bool(wiersz.escalated)
    proba.hypothesis_history = [
        _hipoteza(h) for h in json.loads(wiersz.hypothesis_history_json or "[]")
    ]
    proba.protocol_history = [
        _protokol(p) for p in json.loads(wiersz.protocol_history_json or "[]")
    ]
    if wiersz.launch_thresholds_json:
        proba.launch_thresholds = json.loads(wiersz.launch_thresholds_json)
    if wiersz.result_json:
        proba.result = _wynik(json.loads(wiersz.result_json))

    obserwacje = (
        db.query(ProbaObserwacja)
        .filter(ProbaObserwacja.proba_id == wiersz.id)
        .order_by(ProbaObserwacja.recorded_at, ProbaObserwacja.id)
        .all()
    )
    proba.observations = [
        Observation(
            metric_id=o.metric_id,
            day=o.day,
            value=o.value,
            source=ObservationSource(o.source),
            id=o.id,
            recorded_at=o.recorded_at,
        )
        for o in obserwacje
    ]

    zdarzenia = (
        db.query(ProbaZdarzenieBezpieczenstwa)
        .filter(ProbaZdarzenieBezpieczenstwa.proba_id == wiersz.id)
        .order_by(ProbaZdarzenieBezpieczenstwa.recorded_at, ProbaZdarzenieBezpieczenstwa.id)
        .all()
    )
    proba.safety_events = [
        SafetyEvent(
            severity=SafetySeverity(z.severity),
            description=z.description,
            day=z.day,
            id=z.id,
            recorded_at=z.recorded_at,
            reaction=z.reaction,
        )
        for z in zdarzenia
    ]
    return proba


def master_test_z_wiersza(wiersz: Proba) -> MasterTest:
    """Osiem odpowiedzi bramki wyjaśnialności, odtworzone z wiersza.

    Trzymamy je trwale, a nie tylko w pamięci na czas startu, z dwóch
    powodów: bramka musi być powtarzalna przy wznowieniu, a „Dlaczego?"
    ma pokazać człowiekowi to, co sam napisał, zanim zobaczył wynik."""
    dane = json.loads(wiersz.master_test_json)
    brakujace = [p for p in MasterTest.__dataclass_fields__ if p not in dane]
    if brakujace:
        raise BladProby("test nadrzędny bez pól: " + ", ".join(brakujace))
    return MasterTest(**{p: dane[p] for p in MasterTest.__dataclass_fields__})


# --- zapis: obiekt Core -> wiersze ----------------------------------------


def zapisz(db: Session, wiersz: Proba, proba: Experiment) -> None:
    """Przenieś stan obiektu Core na wiersz.

    `launch_thresholds` zapisujemy TYLKO wtedy, gdy Core je ustawił (robi to
    w `launch`) i **nigdy ich nie nadpisujemy** — ich rozjechanie się z
    progami w `metrics_json` jest jedynym śladem, że próg ruszono po
    starcie. Nadpisanie zatarłoby dowód i uczyniłoby wynik „nieposzukiwawczym"
    wbrew temu, co się stało."""
    wiersz.state = proba.state.value
    wiersz.baseline_quality = proba.baseline_quality.value
    wiersz.evidence_domain = proba.evidence_domain.value
    wiersz.consent_confirmed = proba.consent_confirmed
    wiersz.escalated = proba.escalated
    wiersz.hypothesis_json = json.dumps(asdict(proba.hypothesis), ensure_ascii=False)
    wiersz.protocol_json = json.dumps(asdict(proba.protocol), ensure_ascii=False)
    wiersz.metrics_json = json.dumps(
        [_metryka_do_slownika(m) for m in proba.metrics], ensure_ascii=False
    )
    wiersz.hypothesis_history_json = json.dumps(
        [asdict(h) for h in proba.hypothesis_history], ensure_ascii=False
    )
    wiersz.protocol_history_json = json.dumps(
        [asdict(p) for p in proba.protocol_history], ensure_ascii=False
    )
    if proba.launch_thresholds and not wiersz.launch_thresholds_json:
        wiersz.launch_thresholds_json = json.dumps(proba.launch_thresholds, ensure_ascii=False)
        wiersz.launched_at = now_iso()
    if proba.result is not None:
        wiersz.outcome = proba.result.outcome.value
        wiersz.result_json = json.dumps(_wynik_do_slownika(proba.result), ensure_ascii=False)
    wiersz.updated_at = now_iso()

    znane = {o.id for o in db.query(ProbaObserwacja.id).filter(
        ProbaObserwacja.proba_id == wiersz.id)}
    for o in proba.observations:
        if o.id in znane:
            continue
        db.add(ProbaObserwacja(
            id=o.id, proba_id=wiersz.id, owner_user_id=wiersz.owner_user_id,
            metric_id=o.metric_id, day=o.day, value=o.value,
            source=o.source.value, recorded_at=o.recorded_at,
        ))

    znane_zdarzenia = {z.id for z in db.query(ProbaZdarzenieBezpieczenstwa.id).filter(
        ProbaZdarzenieBezpieczenstwa.proba_id == wiersz.id)}
    for z in proba.safety_events:
        if z.id in znane_zdarzenia:
            continue
        db.add(ProbaZdarzenieBezpieczenstwa(
            id=z.id, proba_id=wiersz.id, owner_user_id=wiersz.owner_user_id,
            severity=z.severity.value, description=z.description, day=z.day,
            reaction=z.reaction, recorded_at=z.recorded_at,
        ))

    # Sesja aplikacji ma `autoflush=False` (db.py), więc świeżo dopisane
    # wiersze byłyby NIEWIDOCZNE dla zapytań do jawnego flush — a zaraz po
    # zapisie czytamy je z powrotem, żeby zwrócić aktualny stan próby.
    db.flush()


def _metryka_do_slownika(m: Metric) -> dict[str, Any]:
    return {"id": m.id, "name": m.name, "kind": m.kind.value,
            "unit": m.unit, "stop_threshold": m.stop_threshold}


def _wynik_do_slownika(w: ExperimentResult) -> dict[str, Any]:
    return {"id": w.id, "outcome": w.outcome.value, "summary": w.summary,
            "exploratory": w.exploratory, "inconclusive_reason": w.inconclusive_reason,
            "causal_evidence_eligible": w.causal_evidence_eligible,
            "created_at": w.created_at}


def utworz_wiersz(
    *,
    owner_user_id: str,
    pytanie: str,
    dziedzina: str,
    hipoteza: Hypothesis,
    protokol: ExperimentProtocol,
    metryki: list[Metric],
    master_test: MasterTest,
    process_class: ProcessClass,
    evidence_domain: EvidenceDomain,
) -> Proba:
    """Nowa próba w stanie DRAFT. Nie startuje jej — start to osobna,
    bramkowana operacja, a szkic ma prawo być niekompletny."""
    return Proba(
        id=new_id("XPR"),
        owner_user_id=owner_user_id,
        pytanie=pytanie,
        dziedzina=dziedzina,
        process_class=process_class.value,
        evidence_domain=evidence_domain.value,
        baseline_quality=BaselineQuality.BL0.value,
        state=CycleState.DRAFT.value,
        consent_confirmed=False,
        hypothesis_json=json.dumps(asdict(hipoteza), ensure_ascii=False),
        protocol_json=json.dumps(asdict(protokol), ensure_ascii=False),
        metrics_json=json.dumps(
            [_metryka_do_slownika(m) for m in metryki], ensure_ascii=False
        ),
        master_test_json=json.dumps(asdict(master_test), ensure_ascii=False),
    )


def do_slownika(db: Session, wiersz: Proba) -> dict[str, Any]:
    """Postać dla interfejsu. Zachowuje KOD wyniku obok etykiety, żeby
    uproszczenie w interfejsie nigdy nie zastąpiło rozróżnienia Core."""
    proba = wczytaj(db, wiersz)
    poszukiwawcza = bool(wiersz.launch_thresholds_json) and _progi_ruszone(proba)
    return {
        "id": wiersz.id,
        "pytanie": wiersz.pytanie,
        "dziedzina": wiersz.dziedzina,
        "stan": wiersz.state,
        "klasa": wiersz.process_class,
        "dziedzina_dowodu": wiersz.evidence_domain,
        "punkt_odniesienia": wiersz.baseline_quality,
        "zgoda": bool(wiersz.consent_confirmed),
        "hipoteza": json.loads(wiersz.hypothesis_json),
        "protokol": json.loads(wiersz.protocol_json),
        "metryki": json.loads(wiersz.metrics_json),
        "progi_ruszone_po_starcie": poszukiwawcza,
        "liczba_obserwacji": len(proba.observations),
        "zdarzenia_bezpieczenstwa": len(proba.safety_events),
        "wynik": json.loads(wiersz.result_json) if wiersz.result_json else None,
        "eskalowana": bool(wiersz.escalated),
        "utworzona": wiersz.created_at,
        "zmieniona": wiersz.updated_at,
    }


def _progi_ruszone(proba: Experiment) -> bool:
    """Pytamy Core, nie liczymy sami."""
    from hos_engine.experiment_engine import ExperimentEngine

    return ExperimentEngine().thresholds_changed_after_launch(proba)
