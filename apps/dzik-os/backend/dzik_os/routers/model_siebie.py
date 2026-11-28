"""Model siebie (KuSobieOS 0.81.0) — API wyłącznie dla samego siebie.

Podmiot bierzemy z sesji, NIGDY ze ścieżki: nie ma tu identyfikatora
osoby, więc nie ma czego podmienić. Odmowa zgody z Core (`PermissionError`)
to 403 z czytelnym komunikatem — kto nie udzielił zgody na model siebie,
nie zapisze w nim niczego, a to, co już zapisał, nadal może odczytać i
wyeksportować.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..model_siebie import serwis
from ..model_siebie.serwis import BladModelu, BrakWpisu
from ..models import User
from ..schemas import (
    DeklaracjaIn,
    HipotezaIn,
    PoprawkaIn,
    RozstrzygniecieNapieciaIn,
    UstalenieZProbyIn,
)
from ..security import current_user

router = APIRouter(prefix="/api/model-siebie", tags=["model-siebie"])

BRAK_ZGODY = (
    "Bez zgody „Próby na sobie i model siebie” nie zapisujemy nic w modelu. "
    "Udzielisz jej w Profilu → Prywatność i zgody; to, co już zapisane, "
    "pozostaje dostępne i można je wyeksportować."
)


def _zapisz(wywolanie):
    """Jedno miejsce tłumaczenia wyjątków: błąd wejścia to 422, odmowa
    zgody z Core to 403. Zlanie ich w jedno zatarłoby różnicę między
    „przysłałeś bzdurę" i „nie wolno"."""
    try:
        return wywolanie()
    except BrakWpisu as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BladModelu as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=BRAK_ZGODY) from exc


@router.get("")
def widok(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return serwis.widok(db, subject_id=user.id)


@router.get("/wpisy/{record_id}/dlaczego")
def dlaczego(record_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _zapisz(lambda: serwis.dlaczego(db, subject_id=user.id, record_id=record_id))


@router.post("/deklaracje", status_code=201)
def zadeklaruj(
    body: DeklaracjaIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    dane = _zapisz(lambda: serwis.zadeklaruj(
        db, subject_id=user.id, temat=body.temat, tresc=body.tresc))
    db.commit()
    return dane


@router.post("/ustalenia", status_code=201)
def ustalenie(
    body: UstalenieZProbyIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    dane = _zapisz(lambda: serwis.ustalenie_z_proby(
        db, subject_id=user.id, proba_id=body.proba_id,
        temat=body.temat, tresc=body.tresc))
    db.commit()
    return dane


@router.post("/hipotezy", status_code=201)
def hipoteza(
    body: HipotezaIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    dane = _zapisz(lambda: serwis.postaw_hipoteze(
        db, subject_id=user.id, temat=body.temat, tresc=body.tresc,
        pewnosc=body.pewnosc, opiera_sie_na=body.opiera_sie_na,
        alternatywy=body.alternatywy))
    db.commit()
    return dane


@router.post("/wpisy/{record_id}/potwierdz")
def potwierdz(record_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    dane = _zapisz(lambda: serwis.potwierdz(db, subject_id=user.id, record_id=record_id))
    db.commit()
    return dane


@router.post("/wpisy/{record_id}/odrzuc")
def odrzuc(record_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    dane = _zapisz(lambda: serwis.odrzuc(db, subject_id=user.id, record_id=record_id))
    db.commit()
    return dane


@router.post("/wpisy/{record_id}/popraw")
def popraw(
    record_id: str, body: PoprawkaIn,
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    dane = _zapisz(lambda: serwis.popraw(
        db, subject_id=user.id, record_id=record_id, tresc=body.tresc))
    db.commit()
    return dane


@router.post("/wpisy/{record_id}/przedawnij")
def przedawnij(record_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    dane = _zapisz(lambda: serwis.oznacz_przedawniony(
        db, subject_id=user.id, record_id=record_id))
    db.commit()
    return dane


@router.post("/napiecia/wykryj")
def wykryj(user: User = Depends(current_user), db: Session = Depends(get_db)):
    nowe = _zapisz(lambda: serwis.wykryj_napiecia(db, subject_id=user.id))
    db.commit()
    return {"nowe": nowe}


@router.post("/napiecia/{tension_id}/rozstrzygnij")
def rozstrzygnij(
    tension_id: str, body: RozstrzygniecieNapieciaIn,
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    dane = _zapisz(lambda: serwis.rozstrzygnij_napiecie(
        db, subject_id=user.id, tension_id=tension_id,
        rozstrzygniecie=body.rozstrzygniecie))
    db.commit()
    return dane
