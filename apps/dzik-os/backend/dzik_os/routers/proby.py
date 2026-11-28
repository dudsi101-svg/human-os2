"""Próby na sobie (KuSobieOS 0.81.0) — API osoby, nie trenera.

Podmiotem jest ZAWSZE zalogowany człowiek: nie ma trasy, którą ktokolwiek
inny prowadziłby próbę za niego ani ją podglądał. Trener zobaczy wynik
tylko wtedy, gdy człowiek osobno udzieli mu dostępu — i tej trasy ta runda
w ogóle nie dodaje.

Odmowa bramki Core NIE jest błędem 4xx „zrobiłeś coś źle": wraca jako
`{"wystartowala": false, "powody": [...]}` z kodem 200, bo to informacja,
czego brakuje, a nie wada żądania. Błędne żądanie (nieznana klasa, metryka
ochronna bez progu) daje 422.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Proba, User
from ..proby import mostek, serwis
from ..schemas import (
    PomiarProbyIn,
    ProbaIn,
    PunktOdniesieniaIn,
    ZakonczenieProbyIn,
    ZdarzenieProbyIn,
)
from ..security import current_user

router = APIRouter(prefix="/api/proby", tags=["proby"])


def _moja(db: Session, proba_id: str, user: User) -> Proba:
    """Jedna brama dostępu dla wszystkich tras: próba musi należeć do
    pytającego. Brak własności zwraca 404, nie 403 — żeby nie potwierdzać
    cudzym identyfikatorem, że taka próba istnieje."""
    wiersz = db.get(Proba, proba_id)
    if wiersz is None or wiersz.owner_user_id != user.id:
        raise HTTPException(status_code=404, detail="Nie ma takiej próby.")
    return wiersz


@router.get("")
def lista(user: User = Depends(current_user), db: Session = Depends(get_db)):
    wiersze = (
        db.query(Proba)
        .filter(Proba.owner_user_id == user.id)
        .order_by(Proba.created_at.desc())
        .all()
    )
    return {
        "zgoda": serwis.ma_zgode(db, user.id),
        "proby": [mostek.do_slownika(db, w) for w in wiersze],
    }


@router.get("/{proba_id}")
def szczegoly(proba_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    wiersz = _moja(db, proba_id, user)
    dane = mostek.do_slownika(db, wiersz)
    # „Dlaczego?” — osiem odpowiedzi, które człowiek napisał PRZED startem.
    dane["test_nadrzedny"] = mostek.master_test_z_wiersza(wiersz).__dict__
    return dane


@router.post("", status_code=201)
def utworz(
    body: ProbaIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    try:
        wiersz = serwis.utworz(
            db,
            subject_id=user.id,
            pytanie=body.pytanie,
            hipoteza=body.hipoteza,
            kierunek=body.kierunek,
            horyzont_dni=body.horyzont_dni,
            protokol_opis=body.protokol_opis,
            czas_dni=body.czas_dni,
            reguly_stopu=body.reguly_stopu,
            metryki=[m.model_dump() for m in body.metryki],
            master_test=body.test_nadrzedny.model_dump(),
            klasa=body.klasa,
            dziedzina=body.dziedzina,
        )
    except mostek.BladProby as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    dane = mostek.do_slownika(db, wiersz)
    db.commit()
    return dane


@router.post("/{proba_id}/start")
def start(proba_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    wiersz = _moja(db, proba_id, user)
    wystartowala, powody = serwis.start(db, wiersz)
    dane = {
        "wystartowala": wystartowala,
        "powody": powody,
        "zgoda": serwis.ma_zgode(db, user.id),
        "proba": mostek.do_slownika(db, wiersz),
    }
    db.commit()
    return dane


@router.post("/{proba_id}/punkt-odniesienia")
def punkt_odniesienia(
    proba_id: str,
    body: PunktOdniesieniaIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    wiersz = _moja(db, proba_id, user)
    try:
        serwis.ustaw_punkt_odniesienia(db, wiersz, body.jakosc)
    except mostek.BladProby as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    dane = mostek.do_slownika(db, wiersz)
    db.commit()
    return dane


@router.post("/{proba_id}/aktywuj")
def aktywuj(proba_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    wiersz = _moja(db, proba_id, user)
    aktywowana, powody = serwis.aktywuj(db, wiersz)
    dane = {
        "aktywowana": aktywowana,
        "powody": powody,
        "proba": mostek.do_slownika(db, wiersz),
    }
    db.commit()
    return dane


@router.post("/{proba_id}/pomiary", status_code=201)
def pomiar(
    proba_id: str,
    body: PomiarProbyIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    wiersz = _moja(db, proba_id, user)
    try:
        serwis.zapisz_pomiar(
            db, wiersz, metric_id=body.metric_id, dzien=body.dzien,
            wartosc=body.wartosc, zrodlo=body.zrodlo,
        )
    except mostek.BladProby as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    dane = mostek.do_slownika(db, wiersz)
    db.commit()
    return dane


@router.post("/{proba_id}/zdarzenia", status_code=201)
def zdarzenie(
    proba_id: str,
    body: ZdarzenieProbyIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    wiersz = _moja(db, proba_id, user)
    try:
        stan, powody = serwis.zglos_zdarzenie(
            db, wiersz, severity=body.waga, opis=body.opis, dzien=body.dzien
        )
    except mostek.BladProby as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    dane = {"stan": stan, "powody": powody, "proba": mostek.do_slownika(db, wiersz)}
    db.commit()
    return dane


@router.post("/{proba_id}/zakoncz")
def zakoncz(
    proba_id: str,
    body: ZakonczenieProbyIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    wiersz = _moja(db, proba_id, user)
    try:
        wynik, powody = serwis.zakoncz(
            db, wiersz, kod=body.kod, podsumowanie=body.podsumowanie,
            powod_nierozstrzygniecia=body.powod_nierozstrzygniecia,
        )
    except mostek.BladProby as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    dane = {
        "zakonczona": wynik is not None,
        "powody": powody,
        "wynik": wynik,
        "proba": mostek.do_slownika(db, wiersz),
    }
    db.commit()
    return dane
