"""Mostek próby na sobie: trwałość po stronie aplikacji, reguły w Core.

Te testy pilnują dwóch rzeczy naraz. Po pierwsze — że mostek niczego nie
traci w obie strony (wiersz -> obiekt Core -> wiersz). Po drugie, i to jest
ważniejsze — że aplikacja NIE powtarza reguł Core: każda bramka jest
sprawdzana przez wywołanie Core, więc gdyby ktoś kiedyś przepisał regułę do
aplikacji i obie wersje się rozjechały, test pokaże rozjazd.

Dwa testy są celowo napisane pod mutanta, bo tu najłatwiej o cichą
regresję: `test_prog_ruszony...` i `test_progi_startowe_nie_sa_nadpisywane`.
Gdyby zapis nadpisywał progi startowe, wynik każdej próby wyglądałby na
nieposzukiwawczy — czyli dowód na przesunięcie bramki pod wynik znikałby
bez jednego czerwonego testu.
"""

from __future__ import annotations

import json

from conftest import create_user_with_role
from hos_engine.authority import AuthorityRole
from hos_engine.experiment_engine import (
    BaselineQuality,
    CycleState,
    EvidenceDomain,
    ExperimentEngine,
    ExperimentProtocol,
    Hypothesis,
    MasterTest,
    Metric,
    MetricKind,
    Observation,
    ObservationSource,
    OutcomeCode,
    ProcessClass,
)

from dzik_os.db import db_session
from dzik_os.models import (
    NapiecieModeluSiebie,
    Proba,
    ProbaObserwacja,
    ProbaZdarzenieBezpieczenstwa,
    WpisModeluSiebie,
    new_id,
)
from dzik_os.proby import mostek

PELNY_TEST = MasterTest(
    what_it_tests="czy wieczorny trening skraca mi sen",
    why_protocol_admissible="zmiana godziny treningu, bez środków i bez obciążeń ponad zwykłe",
    baseline_reference="14 dni snu przy treningach porannych",
    what_is_measured="długość snu w godzinach, samoocena wyspania 1-5",
    how_harm_is_recognized="sen krótszy niż 5 h przez trzy noce z rzędu",
    when_to_stop="po 21 dniach albo przy regule szkody",
    confounding_factors="wyjazdy, choroba, kawa po 16:00",
    decision_enabled="czy przenieść treningi na rano na stałe",
)


def _metryki() -> list[Metric]:
    return [
        Metric(name="długość snu", kind=MetricKind.OUTCOME, unit="h", id=new_id("MET")),
        Metric(
            name="najkrótsza noc",
            kind=MetricKind.GUARD,
            unit="h",
            stop_threshold=5.0,
            id=new_id("MET"),
        ),
    ]


def _wiersz_proby(owner_id: str, metryki: list[Metric] | None = None) -> Proba:
    return mostek.utworz_wiersz(
        owner_user_id=owner_id,
        pytanie="Czy wieczorny trening psuje mi sen?",
        dziedzina="body",
        hipoteza=Hypothesis(
            statement="trening po 19:00 skraca mój sen o co najmniej 30 minut",
            direction="skrócenie",
            horizon_days=21,
        ),
        protokol=ExperimentProtocol(
            description="trzy tygodnie treningów wieczornych",
            duration_days=21,
            stop_rules=["sen < 5 h trzy noce z rzędu", "choroba"],
        ),
        metryki=metryki if metryki is not None else _metryki(),
        master_test=PELNY_TEST,
        process_class=ProcessClass.XP3_COMPARATIVE,
        evidence_domain=EvidenceDomain.CAUSAL,
    )


def _osoba() -> str:
    return create_user_with_role(
        "proby@example.com", "ProbyHaslo#2026!x", "Osoba badająca", "CLIENT"
    )


def test_mostek_zachowuje_wszystkie_pola_w_obie_strony(client) -> None:
    owner = _osoba()
    with db_session() as db:
        wiersz = _wiersz_proby(owner)
        db.add(wiersz)
        db.flush()
        proba_id = wiersz.id
        metryka_id = json.loads(wiersz.metrics_json)[0]["id"]

    with db_session() as db:
        wiersz = db.get(Proba, proba_id)
        proba = mostek.wczytaj(db, wiersz)
        assert proba.id == proba_id
        assert proba.owner_id == owner
        assert proba.state is CycleState.DRAFT
        assert proba.process_class is ProcessClass.XP3_COMPARATIVE
        assert proba.evidence_domain is EvidenceDomain.CAUSAL
        assert proba.baseline_quality is BaselineQuality.BL0
        assert proba.hypothesis.horizon_days == 21
        assert proba.protocol.stop_rules == ["sen < 5 h trzy noce z rzędu", "choroba"]
        assert [m.kind for m in proba.metrics] == [MetricKind.OUTCOME, MetricKind.GUARD]
        assert proba.guard_metrics()[0].stop_threshold == 5.0

        # Osiem odpowiedzi bramki wyjaśnialności przechowuje się trwale —
        # bramka musi być powtarzalna, a „Dlaczego?” pokazuje to, co człowiek
        # napisał, ZANIM zobaczył wynik.
        assert mostek.master_test_z_wiersza(wiersz).missing() == []

        proba.observations.append(
            Observation(metric_id=metryka_id, day=1, value=7.5, source=ObservationSource.SELF_REPORT)
        )
        mostek.zapisz(db, wiersz, proba)

    with db_session() as db:
        wiersz = db.get(Proba, proba_id)
        proba = mostek.wczytaj(db, wiersz)
        assert len(proba.observations) == 1
        assert proba.observations[0].value == 7.5
        assert proba.observations[0].source is ObservationSource.SELF_REPORT


def test_start_odmawia_i_wymienia_wszystkie_braki(client) -> None:
    """Bramki Core są niezależne i nic ich nie kompensuje (ADR-EXP-002):
    odmowa ma wymienić KAŻDY brak, nie zatrzymać się na pierwszym."""
    owner = _osoba()
    with db_session() as db:
        # Metryka tylko wynikowa (brak ochronnej) i protokół bez reguł stopu.
        wiersz = _wiersz_proby(
            owner, metryki=[Metric(name="sen", kind=MetricKind.OUTCOME, id=new_id("MET"))]
        )
        wiersz.protocol_json = json.dumps(
            {**json.loads(wiersz.protocol_json), "stop_rules": []}, ensure_ascii=False
        )
        db.add(wiersz)
        db.flush()

        proba = mostek.wczytaj(db, wiersz)
        decyzja = ExperimentEngine().launch(
            proba, mostek.master_test_z_wiersza(wiersz), AuthorityRole.OWNER
        )
        assert decyzja.launched is False
        powody = " | ".join(decyzja.reasons)
        assert "consent" in powody
        assert "guard" in powody
        assert "stop rules" in powody
        # Stan nie drgnął: odmowa zatrzymuje operację przed zmianą stanu.
        assert proba.state is CycleState.DRAFT


def test_aktywacja_odmawia_bez_punktu_odniesienia(client) -> None:
    """Punkt odniesienia bramkuje PRZEJŚCIE z pomiaru odniesienia do próby,
    nie samo utworzenie — i więcej późniejszych pomiarów go nie zastąpi."""
    owner = _osoba()
    silnik = ExperimentEngine()
    with db_session() as db:
        wiersz = _wiersz_proby(owner)
        db.add(wiersz)
        db.flush()
        proba = mostek.wczytaj(db, wiersz)
        proba.consent_confirmed = True
        assert silnik.launch(
            proba, mostek.master_test_z_wiersza(wiersz), AuthorityRole.OWNER
        ).launched is True
        assert proba.state is CycleState.BASELINE

        odmowa = silnik.activate(proba)
        assert odmowa.applied is False
        assert "baseline" in " ".join(odmowa.reasons).lower()
        assert proba.state is CycleState.BASELINE

        proba.baseline_quality = BaselineQuality.BL3
        assert silnik.activate(proba).applied is True
        assert proba.state is CycleState.ACTIVE

        mostek.zapisz(db, wiersz, proba)
        db.flush()

    with db_session() as db:
        assert db.get(Proba, wiersz.id).state == "ACTIVE"


def test_nierozstrzygniete_jest_wynikiem_pierwszej_klasy(client) -> None:
    """„Nierozstrzygnięte” nie jest porażką ani stanem przejściowym: ma
    własny stan końcowy, własny powód i zapisuje się jak każdy inny wynik."""
    owner = _osoba()
    silnik = ExperimentEngine()
    with db_session() as db:
        wiersz = _wiersz_proby(owner)
        db.add(wiersz)
        db.flush()
        proba = mostek.wczytaj(db, wiersz)
        proba.consent_confirmed = True
        silnik.launch(proba, mostek.master_test_z_wiersza(wiersz), AuthorityRole.OWNER)
        proba.baseline_quality = BaselineQuality.BL3
        silnik.activate(proba)

        wynik = silnik.conclude(
            proba,
            OutcomeCode.R_UNCERTAIN_ZERO,
            "trzy wyjazdy w trakcie, dane z pięciu nocy nieporównywalne",
            inconclusive_reason="zbyt wiele czynników zakłócających",
        )
        assert proba.state is CycleState.INCONCLUSIVE
        assert wynik.inconclusive_reason == "zbyt wiele czynników zakłócających"

        mostek.zapisz(db, wiersz, proba)
        db.flush()
        zapisane = mostek.do_slownika(db, db.get(Proba, wiersz.id))

    assert zapisane["stan"] == "INCONCLUSIVE"
    # Kod Core zachowany obok etykiety: uproszczenie w interfejsie nie może
    # zastąpić rozróżnienia, które Core robi ośmioma kodami.
    assert zapisane["wynik"]["outcome"] == "R?0"
    assert zapisane["wynik"]["inconclusive_reason"]


def test_prog_ruszony_po_starcie_oznacza_probe_jako_poszukiwawcza(client) -> None:
    """Przesunięcie progu po starcie nie jest zabronione — ale przestaje być
    niewidoczne. Test ma parę: ta sama droga BEZ ruszania progu musi dać
    wynik nieposzukiwawczy, inaczej nie wykryłby mutanta ustawiającego
    flagę na stałe."""
    owner = _osoba()
    silnik = ExperimentEngine()

    def przebieg(*, rusz_prog: bool) -> tuple[bool, bool]:
        with db_session() as db:
            wiersz = _wiersz_proby(owner)
            db.add(wiersz)
            db.flush()
            proba = mostek.wczytaj(db, wiersz)
            proba.consent_confirmed = True
            silnik.launch(proba, mostek.master_test_z_wiersza(wiersz), AuthorityRole.OWNER)
            proba.baseline_quality = BaselineQuality.BL3
            silnik.activate(proba)
            mostek.zapisz(db, wiersz, proba)
            db.flush()

            if rusz_prog:
                proba = mostek.wczytaj(db, wiersz)
                proba.guard_metrics()[0].stop_threshold = 3.0
                mostek.zapisz(db, wiersz, proba)
                db.flush()

            proba = mostek.wczytaj(db, wiersz)
            silnik.conclude(proba, OutcomeCode.R_PLUS, "sen krótszy o 40 minut")
            mostek.zapisz(db, wiersz, proba)
            db.flush()
            widok = mostek.do_slownika(db, db.get(Proba, wiersz.id))
            return widok["wynik"]["exploratory"], widok["progi_ruszone_po_starcie"]

    poszukiwawcza_po_zmianie, zglaszona_po_zmianie = przebieg(rusz_prog=True)
    poszukiwawcza_bez_zmiany, zglaszona_bez_zmiany = przebieg(rusz_prog=False)

    assert poszukiwawcza_po_zmianie is True
    assert zglaszona_po_zmianie is True
    assert poszukiwawcza_bez_zmiany is False
    assert zglaszona_bez_zmiany is False


def test_progi_startowe_nie_sa_nadpisywane_przy_zapisie(client) -> None:
    """Progi z chwili startu są dowodem, nie bieżącym stanem. Mutant
    usuwający warunek „zapisz tylko raz” uczyniłby każdą próbę
    nieposzukiwawczą — ten test łapie go wprost, na danych."""
    owner = _osoba()
    silnik = ExperimentEngine()
    with db_session() as db:
        wiersz = _wiersz_proby(owner)
        db.add(wiersz)
        db.flush()
        proba = mostek.wczytaj(db, wiersz)
        proba.consent_confirmed = True
        silnik.launch(proba, mostek.master_test_z_wiersza(wiersz), AuthorityRole.OWNER)
        mostek.zapisz(db, wiersz, proba)
        db.flush()
        progi_po_starcie = json.loads(db.get(Proba, wiersz.id).launch_thresholds_json)
        stempel_startu = db.get(Proba, wiersz.id).launched_at

        proba = mostek.wczytaj(db, wiersz)
        proba.guard_metrics()[0].stop_threshold = 1.0
        mostek.zapisz(db, wiersz, proba)
        db.flush()

        wiersz_po = db.get(Proba, wiersz.id)
        assert json.loads(wiersz_po.launch_thresholds_json) == progi_po_starcie
        assert wiersz_po.launched_at == stempel_startu
        # Bieżący próg JEST zmieniony — to rozjazd z progiem startowym jest
        # dowodem, a nie brak zmiany.
        assert json.loads(wiersz_po.metrics_json)[1]["stop_threshold"] == 1.0


def test_obserwacje_z_roznych_zrodel_nie_sa_scalane(client) -> None:
    """§4.2 zakazuje cichego łączenia źródeł: pomiar z urządzenia i własna
    ocena zostają osobnymi wierszami, nawet dla tej samej metryki i dnia."""
    owner = _osoba()
    with db_session() as db:
        wiersz = _wiersz_proby(owner)
        db.add(wiersz)
        db.flush()
        metryka_id = json.loads(wiersz.metrics_json)[0]["id"]
        proba = mostek.wczytaj(db, wiersz)
        proba.observations.extend([
            Observation(metric_id=metryka_id, day=3, value=7.0, source=ObservationSource.DEVICE),
            Observation(metric_id=metryka_id, day=3, value=6.0, source=ObservationSource.SELF_REPORT),
        ])
        mostek.zapisz(db, wiersz, proba)
        db.flush()

    with db_session() as db:
        wiersze = db.query(ProbaObserwacja).filter(
            ProbaObserwacja.proba_id == wiersz.id,
            ProbaObserwacja.day == 3,
        ).all()
        assert len(wiersze) == 2
        assert {w.source for w in wiersze} == {"DEVICE", "SELF_REPORT"}
        proba = mostek.wczytaj(db, db.get(Proba, wiersz.id))
        assert len(proba.observations) == 2


def test_usuniecie_konta_czysci_proby_i_model_siebie(client) -> None:
    """Nowe tabele muszą wejść pod trwałe usuwanie konta z 0.79.0 — inaczej
    usunięcie klienta kończy się błędem klucza obcego albo zostawia sieroty
    z najbardziej intymnymi danymi, jakie aplikacja zbiera."""
    from dzik_os.klienci_usuwanie import usun_konto_trwale

    owner = _osoba()
    with db_session() as db:
        wiersz = _wiersz_proby(owner)
        db.add(wiersz)
        db.flush()
        metryka_id = json.loads(wiersz.metrics_json)[0]["id"]
        db.add(ProbaObserwacja(
            id=new_id("OBS"), proba_id=wiersz.id, owner_user_id=owner,
            metric_id=metryka_id, day=1, value=7.0, source="SELF_REPORT",
        ))
        db.add(ProbaZdarzenieBezpieczenstwa(
            id=new_id("SEV"), proba_id=wiersz.id, owner_user_id=owner,
            severity="SE1", description="lekka bezsenność", day=2,
        ))
        wpis_a = WpisModeluSiebie(
            id=new_id("HMR"), subject_user_id=owner, domain="body", key="sen.pora",
            value_json='"wieczór"', evidence_type="OBSERVATION", confidence=0.9,
            source_id=wiersz.id, zrodlo_proby_id=wiersz.id,
        )
        wpis_b = WpisModeluSiebie(
            id=new_id("HMR"), subject_user_id=owner, domain="body", key="sen.pora",
            value_json='"rano"', evidence_type="DECLARATION", confidence=1.0,
            source_id="deklaracja",
        )
        db.add_all([wpis_a, wpis_b])
        db.flush()
        db.add(NapiecieModeluSiebie(
            id=new_id("TNS"), subject_user_id=owner,
            record_a=wpis_a.id, record_b=wpis_b.id, note="pomiar kłóci się z deklaracją",
        ))
        db.flush()

    with db_session() as db:
        usuniete = usun_konto_trwale(db, owner)

    assert usuniete.get("proby") == 1
    assert usuniete.get("proba_obserwacje") == 1
    assert usuniete.get("proba_zdarzenia_bezpieczenstwa") == 1
    assert usuniete.get("model_siebie_wpisy") == 2
    assert usuniete.get("model_siebie_napiecia") == 1

    with db_session() as db:
        assert db.query(Proba).count() == 0
        assert db.query(ProbaObserwacja).count() == 0
        assert db.query(ProbaZdarzenieBezpieczenstwa).count() == 0
        assert db.query(WpisModeluSiebie).count() == 0
        assert db.query(NapiecieModeluSiebie).count() == 0
