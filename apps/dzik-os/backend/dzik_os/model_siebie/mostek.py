"""Mostek: wiersze `model_siebie_*` <-> `hos_engine.self_model.SelfModelService`.

Hydratacja jest **per osoba** — do pamięci wchodzą wyłącznie wpisy jednego
człowieka. To nie jest optymalizacja, a warunek prywatności (GEN-010) i
usuwania danych na żądanie: serwis zbudowany na cudzych wierszach
pozwalałby pomyłce w jednym żądaniu dotknąć kogoś innego.

Zapis jest **różnicowy**: dopisujemy nowe wpisy i uaktualniamy status tych,
których Core dotknął. Świadomie NIE używamy
`hos_engine.self_model_store.SQLiteSelfModelStore`, który kasuje i
przepisuje wiersze wszystkich osób naraz — przy serwerze oznacza to utratę
zapisów i wczytywanie cudzych danych. Core zostaje nietknięty.
"""

from __future__ import annotations

import json
from typing import Any

from hos_engine.human_model import EvidenceType, HumanModel, HumanRecord, RecordStatus
from hos_engine.self_model import SelfModelService, Tension, TensionStatus
from sqlalchemy.orm import Session

from .. import hos_bridge
from ..consent_catalog import SYSTEM_GRANTEE
from ..models import NapiecieModeluSiebie, WpisModeluSiebie

#: Jedna dziedzina zgody dla całego modelu siebie w tej rundzie. Rozbicie na
#: dziedziny tematyczne (sen, żywienie, trening) zostaje otwarte — wymaga
#: osobnej kategorii zgody na każdą, a tego nie przesądzamy za właściciela.
DOMENA = "self_model"


def _wiersz_na_wpis(w: WpisModeluSiebie) -> HumanRecord:
    return HumanRecord(
        record_id=w.id,
        subject_id=w.subject_user_id,
        domain=w.domain,
        key=w.key,
        value=json.loads(w.value_json),
        evidence_type=EvidenceType(w.evidence_type),
        confidence=w.confidence,
        source_id=w.source_id,
        created_at=w.created_at,
        status=RecordStatus(w.status),
        supersedes=w.supersedes,
        sensitive=bool(w.sensitive),
        tags=set(json.loads(w.tags_json or "[]")),
        unit=w.unit,
        consent_scope=w.consent_scope,
        valid_from=w.valid_from,
        valid_to=w.valid_to,
        last_confirmed_at=w.last_confirmed_at,
        evidence_refs=tuple(json.loads(w.evidence_refs_json or "[]")),
    )


def wczytaj_serwis(db: Session, subject_id: str) -> SelfModelService:
    """Serwis Core z wpisami JEDNEJ osoby, z podpiętym rejestrem zgód.

    Rejestr zgód podajemy zawsze: bez niego `SelfModelService` w ogóle nie
    bramkuje zapisów (`_authorize_write` wychodzi od razu, gdy nie ma
    rejestru albo odbiorcy). Pominięcie go byłoby cichym wyłączeniem
    ochrony, która w Core już jest."""
    wiersze = (
        db.query(WpisModeluSiebie)
        .filter(WpisModeluSiebie.subject_user_id == subject_id)
        .order_by(WpisModeluSiebie.created_at, WpisModeluSiebie.id)
        .all()
    )
    serwis = SelfModelService(
        model=HumanModel.restore([_wiersz_na_wpis(w) for w in wiersze]),
        consent=hos_bridge.ConsentService.hydrate_many(db, [subject_id]),
        grantee_id=SYSTEM_GRANTEE,
        created_by="KuSobieOS",
        event_store=hos_bridge.event_store(),
    )
    for n in (
        db.query(NapiecieModeluSiebie)
        .filter(NapiecieModeluSiebie.subject_user_id == subject_id)
        .all()
    ):
        serwis.restore_tension(
            Tension(
                n.id, n.subject_user_id, n.record_a, n.record_b, n.note,
                TensionStatus(n.status), n.created_at, resolution=n.resolution,
            )
        )
    return serwis


def zapisz_serwis(
    db: Session,
    subject_id: str,
    serwis: SelfModelService,
    *,
    zrodlo_proby: dict[str, str] | None = None,
) -> None:
    """Przenieś stan serwisu na wiersze — różnicowo, nigdy przez przepisanie.

    `zrodlo_proby` wiąże nowy wpis z próbą, z której się wziął (mapa
    `record_id -> proba_id`). Bez tego wiązania „Dlaczego?" potrafiłoby
    powiedzieć tylko „z czegoś zewnętrznego", a ma powiedzieć z CZEGO."""
    znane = {
        w.id: w
        for w in db.query(WpisModeluSiebie).filter(
            WpisModeluSiebie.subject_user_id == subject_id
        )
    }
    for r in serwis.model.all_records():
        if r.subject_id != subject_id:
            continue
        istniejacy = znane.get(r.record_id)
        if istniejacy is None:
            db.add(WpisModeluSiebie(
                id=r.record_id,
                subject_user_id=r.subject_id,
                domain=r.domain,
                key=r.key,
                value_json=json.dumps(r.value, ensure_ascii=False),
                evidence_type=r.evidence_type.value,
                confidence=r.confidence,
                source_id=r.source_id,
                status=r.status.value,
                supersedes=r.supersedes,
                sensitive=bool(r.sensitive),
                tags_json=json.dumps(sorted(r.tags), ensure_ascii=False),
                evidence_refs_json=json.dumps(list(r.evidence_refs), ensure_ascii=False),
                unit=r.unit,
                consent_scope=r.consent_scope,
                valid_from=r.valid_from,
                valid_to=r.valid_to,
                last_confirmed_at=r.last_confirmed_at,
                zrodlo_proby_id=(zrodlo_proby or {}).get(r.record_id),
                created_at=r.created_at,
            ))
            continue
        # Istniejący wpis zmienia WYŁĄCZNIE status i znaczniki czasu —
        # treść jest niezmienna, a poprawka tworzy nowy wiersz z
        # `supersedes`. Nadpisywanie treści zatarłoby historię.
        istniejacy.status = r.status.value
        istniejacy.valid_to = r.valid_to
        istniejacy.last_confirmed_at = r.last_confirmed_at

    znane_napiecia = {
        n.id: n
        for n in db.query(NapiecieModeluSiebie).filter(
            NapiecieModeluSiebie.subject_user_id == subject_id
        )
    }
    for t in serwis.all_tensions():
        if t.subject_id != subject_id:
            continue
        istniejace = znane_napiecia.get(t.tension_id)
        if istniejace is None:
            db.add(NapiecieModeluSiebie(
                id=t.tension_id, subject_user_id=t.subject_id,
                record_a=t.record_a, record_b=t.record_b, note=t.note,
                status=t.status.value, resolution=t.resolution,
                created_at=t.created_at,
            ))
        else:
            istniejace.status = t.status.value
            istniejace.resolution = t.resolution

    # Sesja ma `autoflush=False` — bez jawnego flush świeże wpisy byłyby
    # niewidoczne dla odczytu w tym samym żądaniu.
    db.flush()


def wpis_do_slownika(r: HumanRecord) -> dict[str, Any]:
    """Postać dla interfejsu. Pasmo pewności zamiast surowej liczby —
    `confidence_band` z Core — bo „0,87" udaje precyzję, której nie ma."""
    from hos_engine.self_model import confidence_band

    return {
        "id": r.record_id,
        "dziedzina": r.domain,
        "temat": r.key,
        "tresc": r.value,
        "rodzaj": r.evidence_type.value,
        "pasmo_pewnosci": confidence_band(r.confidence),
        "stan": r.status.value,
        "zastepuje": r.supersedes,
        "odnosniki": list(r.evidence_refs),
        "potwierdzony": r.last_confirmed_at,
        "wazny_od": r.valid_from,
        "wazny_do": r.valid_to,
        "utworzony": r.created_at,
    }
