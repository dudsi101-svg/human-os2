"""Operacje na modelu siebie. Reguły epistemiczne należą do Core.

Trzy wejścia i jedna zasada: **hipoteza nigdy nie udaje pomiaru**.
`zadeklaruj` zapisuje to, co człowiek o sobie mówi. `ustalenie_z_proby`
zapisuje to, co wyszło z zakończonej próby — jako OBSERVATION, z
odnośnikiem do tej próby. `postaw_hipoteze` wymaga wskazania, na czym
hipoteza się opiera, i zostaje hipotezą do chwili, gdy człowiek ją
potwierdzi.

Cyklem życia włada wyłącznie człowiek: potwierdzenie, odrzucenie,
poprawka i oznaczenie jako przedawnione. Nic z tego nie kasuje historii —
poprawka tworzy nowy wpis z `supersedes`, a odrzucenie daje CONTESTED.
"""

from __future__ import annotations

import json
from typing import Any

from hos_engine.human_model import EvidenceType, RecordStatus
from sqlalchemy.orm import Session

from ..models import Proba
from . import mostek


class BladModelu(Exception):
    """Błąd wejścia aplikacji (422). Odmowa zgody z Core to `PermissionError`
    i router zamienia ją na 403 z własnym komunikatem — nie mieszamy tych
    dwóch rzeczy, bo znaczą co innego."""


class BrakWpisu(BladModelu):
    """Wpis, próba albo napięcie nie istnieje ALBO nie należy do pytającego.

    Jeden wyjątek na oba przypadki i 404 w odpowiedzi — celowo: rozróżnienie
    „nie ma" od „jest, ale nie twoje" samo w sobie potwierdzałoby cudzym
    identyfikatorem, że taki wpis istnieje."""


def _klucz(temat: str) -> str:
    temat = temat.strip()
    if not temat:
        raise BladModelu("temat wpisu nie może być pusty")
    return temat


def zadeklaruj(
    db: Session, *, subject_id: str, temat: str, tresc: Any, wrazliwy: bool = True
) -> dict[str, Any]:
    serwis = mostek.wczytaj_serwis(db, subject_id)
    rec = serwis.declare(
        subject_id=subject_id, domain=mostek.DOMENA, key=_klucz(temat),
        value=tresc, message_id=f"deklaracja:{subject_id}", sensitive=wrazliwy,
    )
    mostek.zapisz_serwis(db, subject_id, serwis)
    return mostek.wpis_do_slownika(rec)


def ustalenie_z_proby(
    db: Session, *, subject_id: str, proba_id: str, temat: str, tresc: Any
) -> dict[str, Any]:
    """Wynik zakończonej próby wchodzi do modelu jako POMIAR.

    Dwie bramki, obie istotne. Próba musi należeć do tej osoby — inaczej
    można by wszczepić komuś ustalenie z cudzej próby. I musi być
    ZAKOŃCZONA: wpis „zmierzono" z próby w trakcie byłby pomiarem, którego
    nikt nie dokończył."""
    wiersz = db.get(Proba, proba_id)
    if wiersz is None or wiersz.owner_user_id != subject_id:
        raise BrakWpisu("nie ma takiej próby")
    if wiersz.result_json is None:
        raise BladModelu(
            "próba nie została zakończona — nie ma z czego zapisać ustalenia"
        )

    serwis = mostek.wczytaj_serwis(db, subject_id)
    rec = serwis.observe(
        subject_id=subject_id, domain=mostek.DOMENA, key=_klucz(temat),
        value=tresc, message_id=proba_id, sensitive=True,
    )
    mostek.zapisz_serwis(db, subject_id, serwis, zrodlo_proby={rec.record_id: proba_id})
    return mostek.wpis_do_slownika(rec)


def postaw_hipoteze(
    db: Session,
    *,
    subject_id: str,
    temat: str,
    tresc: Any,
    pewnosc: float,
    opiera_sie_na: list[str],
    alternatywy: list[str] | None = None,
) -> dict[str, Any]:
    if not opiera_sie_na:
        raise BladModelu("hipoteza musi wskazać, na czym się opiera")
    serwis = mostek.wczytaj_serwis(db, subject_id)
    try:
        rec = serwis.hypothesize(
            subject_id=subject_id, domain=mostek.DOMENA, key=_klucz(temat),
            value=tresc, confidence=pewnosc, supported_by=list(opiera_sie_na),
            alternatives=list(alternatywy or []), sensitive=True,
        )
    except ValueError as exc:
        raise BladModelu(str(exc)) from exc
    mostek.zapisz_serwis(db, subject_id, serwis)
    return mostek.wpis_do_slownika(rec)


# --- cykl życia: wyłącznie człowiek ---------------------------------------


def _wlasny(serwis, subject_id: str, record_id: str):
    try:
        rec = serwis.model.get(record_id)
    except KeyError as exc:
        raise BrakWpisu("nie ma takiego wpisu") from exc
    if rec.subject_id != subject_id:
        raise BrakWpisu("nie ma takiego wpisu")
    return rec


def potwierdz(db: Session, *, subject_id: str, record_id: str) -> dict[str, Any]:
    serwis = mostek.wczytaj_serwis(db, subject_id)
    _wlasny(serwis, subject_id, record_id)
    rec = serwis.confirm(
        record_id, subject_id=subject_id, message_id=f"potwierdzenie:{subject_id}"
    )
    mostek.zapisz_serwis(db, subject_id, serwis)
    return mostek.wpis_do_slownika(rec)


def odrzuc(db: Session, *, subject_id: str, record_id: str) -> dict[str, Any]:
    serwis = mostek.wczytaj_serwis(db, subject_id)
    _wlasny(serwis, subject_id, record_id)
    rec = serwis.reject(record_id, subject_id=subject_id)
    mostek.zapisz_serwis(db, subject_id, serwis)
    return mostek.wpis_do_slownika(rec)


def popraw(db: Session, *, subject_id: str, record_id: str, tresc: Any) -> dict[str, Any]:
    serwis = mostek.wczytaj_serwis(db, subject_id)
    _wlasny(serwis, subject_id, record_id)
    rec = serwis.correct(
        record_id, subject_id=subject_id, value=tresc,
        message_id=f"poprawka:{subject_id}",
    )
    mostek.zapisz_serwis(db, subject_id, serwis)
    return mostek.wpis_do_slownika(rec)


def oznacz_przedawniony(db: Session, *, subject_id: str, record_id: str) -> dict[str, Any]:
    serwis = mostek.wczytaj_serwis(db, subject_id)
    _wlasny(serwis, subject_id, record_id)
    rec = serwis.mark_outdated(record_id, subject_id=subject_id)
    mostek.zapisz_serwis(db, subject_id, serwis)
    return mostek.wpis_do_slownika(rec)


# --- napięcia -------------------------------------------------------------


def wykryj_napiecia(db: Session, *, subject_id: str) -> list[dict[str, Any]]:
    """Sprzeczność jest informacją, nie błędem do wygładzenia.

    Reguła jest deterministyczna i wąska celowo: dwa AKTYWNE wpisy o tym
    samym temacie i różnej treści. Nie zgadujemy sprzeczności znaczeniowych
    i nie rozstrzygamy ich — to robi wyłącznie człowiek. Nie wybieramy też
    „nowszego": wpis nowszy nie jest z definicji prawdziwszy, a wybranie go
    za człowieka ukryłoby właśnie to, co warto zobaczyć."""
    serwis = mostek.wczytaj_serwis(db, subject_id)
    aktywne = [
        r for r in serwis.model.records_of(subject_id, RecordStatus.ACTIVE)
        # Wpisy zastąpione poprawką NIE są sprzecznością — to ta sama rzecz
        # w nowszej wersji, a łańcuch `supersedes` już to opisuje.
        if r.evidence_type is not EvidenceType.AI_INFERENCE
    ]
    juz_znane = {
        frozenset((t.record_a, t.record_b)) for t in serwis.all_tensions()
    }
    zastapione = {r.supersedes for r in serwis.model.all_records() if r.supersedes}

    nowe: list[dict[str, Any]] = []
    for i, a in enumerate(aktywne):
        for b in aktywne[i + 1:]:
            if a.key != b.key or a.domain != b.domain:
                continue
            if a.value == b.value:
                continue
            if a.record_id in zastapione or b.record_id in zastapione:
                continue
            para = frozenset((a.record_id, b.record_id))
            if para in juz_znane:
                continue
            t = serwis.record_tension(
                subject_id=subject_id, record_a=a.record_id, record_b=b.record_id,
                note=(f"„{a.key}”: {json.dumps(a.value, ensure_ascii=False)} "
                      f"({a.evidence_type.value}) kłóci się z "
                      f"{json.dumps(b.value, ensure_ascii=False)} "
                      f"({b.evidence_type.value})"),
            )
            juz_znane.add(para)
            nowe.append(_napiecie_do_slownika(t))
    mostek.zapisz_serwis(db, subject_id, serwis)
    return nowe


def rozstrzygnij_napiecie(
    db: Session, *, subject_id: str, tension_id: str, rozstrzygniecie: str
) -> dict[str, Any]:
    serwis = mostek.wczytaj_serwis(db, subject_id)
    if tension_id not in {t.tension_id for t in serwis.all_tensions()}:
        raise BrakWpisu("nie ma takiego napięcia")
    t = serwis.resolve_tension(
        tension_id, subject_id=subject_id, resolution=rozstrzygniecie
    )
    mostek.zapisz_serwis(db, subject_id, serwis)
    return _napiecie_do_slownika(t)


def _napiecie_do_slownika(t) -> dict[str, Any]:
    return {
        "id": t.tension_id,
        "wpis_a": t.record_a,
        "wpis_b": t.record_b,
        "opis": t.note,
        "stan": t.status.value,
        "rozstrzygniecie": t.resolution,
        "utworzone": t.created_at,
    }


# --- prezentacja ----------------------------------------------------------


def widok(db: Session, *, subject_id: str) -> dict[str, Any]:
    """Podział epistemiczny z Core. Wpisy wrażliwe pokazujemy, bo podmiot
    patrzy na SIEBIE — ukrywanie ich przed właścicielem byłoby absurdem,
    a przed kimkolwiek innym i tak nie ma tu ścieżki."""
    serwis = mostek.wczytaj_serwis(db, subject_id)
    v = serwis.living_view(subject_id, include_sensitive=True)
    return {
        "potwierdzone": [mostek.wpis_do_slownika(r) for r in v["confirmed"]],
        "zadeklarowane": [mostek.wpis_do_slownika(r) for r in v["declared"]],
        "zmierzone": [mostek.wpis_do_slownika(r) for r in v["observations"]],
        "hipotezy": [mostek.wpis_do_slownika(r) for r in v["hypotheses"]],
        "odrzucone": [mostek.wpis_do_slownika(r) for r in v["rejected"]],
        "przedawnione": [mostek.wpis_do_slownika(r) for r in v["outdated"]],
        "napiecia": [_napiecie_do_slownika(t) for t in v["tensions"]],
    }


def dlaczego(db: Session, *, subject_id: str, record_id: str) -> dict[str, Any]:
    """„Skąd to wiesz?" — provenance z Core, wzbogacone o treść próby.

    Core oznacza odnośnik, którego nie zna, jako zewnętrzny. Dla nas taki
    odnośnik to zwykle PRÓBA, więc dopowiadamy, która to była i czym się
    skończyła. Bez tego „Dlaczego?" mówiłoby „z czegoś zewnętrznego",
    a ma mówić z czego."""
    serwis = mostek.wczytaj_serwis(db, subject_id)
    _wlasny(serwis, subject_id, record_id)
    dane = serwis.why(record_id)
    for zrodlo in dane["sources"]:
        wiersz = db.get(Proba, zrodlo["ref"])
        if wiersz is None or wiersz.owner_user_id != subject_id:
            continue
        wynik = json.loads(wiersz.result_json) if wiersz.result_json else None
        zrodlo["kind"] = "proba"
        zrodlo["proba"] = {
            "id": wiersz.id,
            "pytanie": wiersz.pytanie,
            "stan": wiersz.state,
            "kod_wyniku": wynik["outcome"] if wynik else None,
            "poszukiwawcza": bool(wynik and wynik.get("exploratory")),
            "nierozstrzygnieta": bool(wynik and wynik.get("inconclusive_reason")),
        }
    return dane
