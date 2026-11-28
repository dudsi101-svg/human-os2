"""API prób na sobie: zgoda, własność, pełna pętla, bezpieczeństwo.

Najważniejszy test w tym pliku to `test_slownik_schematow_zgadza_sie_z_core`.
Schematy wejścia wypisują dopuszczalne wartości jako `Literal`, żeby zły
napis odpadł na granicy z czytelnym komunikatem — ale to kopia słownika,
którego właścicielem jest Core. Kopia bez testu rozjechałaby się po cichu
przy pierwszej zmianie w silniku: aplikacja odrzucałaby wartość, którą Core
zna, albo przyjmowała taką, której nie zna.
"""

from __future__ import annotations

from conftest import CLIENT_A, CLIENT_B, login
from hos_engine.experiment_engine import (
    BaselineQuality,
    MetricKind,
    ObservationSource,
    OutcomeCode,
    ProcessClass,
    SafetySeverity,
)

TEST_NADRZEDNY = {
    "what_it_tests": "czy wieczorny trening skraca mi sen",
    "why_protocol_admissible": "przesunięcie godziny treningu, bez środków",
    "baseline_reference": "dwa tygodnie snu przy treningach porannych",
    "what_is_measured": "długość snu w godzinach",
    "how_harm_is_recognized": "sen krótszy niż 5 h trzy noce z rzędu",
    "when_to_stop": "po 21 dniach albo przy regule szkody",
    "confounding_factors": "wyjazdy, choroba, kawa po 16:00",
    "decision_enabled": "czy przenieść treningi na rano na stałe",
}

SZKIC = {
    "pytanie": "Czy wieczorny trening psuje mi sen?",
    "hipoteza": "trening po 19:00 skraca mój sen o co najmniej 30 minut",
    "kierunek": "skrócenie",
    "horyzont_dni": 21,
    "protokol_opis": "trzy tygodnie treningów wieczornych",
    "czas_dni": 21,
    "reguly_stopu": ["sen < 5 h trzy noce z rzędu"],
    "metryki": [
        {"name": "długość snu", "kind": "OUTCOME", "unit": "h"},
        {"name": "najkrótsza noc", "kind": "GUARD", "unit": "h", "stop_threshold": 5.0},
    ],
    "test_nadrzedny": TEST_NADRZEDNY,
    "klasa": "XP-3",
}


def _ze_zgoda(client, headers) -> None:
    r = client.post("/api/me/consents", headers=headers,
                    json={"category": "proby_i_model_siebie"})
    assert r.status_code == 201, r.text


def _szkic(client, headers, **nadpisania) -> dict:
    r = client.post("/api/proby", headers=headers, json={**SZKIC, **nadpisania})
    assert r.status_code == 201, r.text
    return r.json()


def test_slownik_schematow_zgadza_sie_z_core() -> None:
    from dzik_os.schemas import (
        MetrykaProbyIn,
        PomiarProbyIn,
        ProbaIn,
        PunktOdniesieniaIn,
        ZakonczenieProbyIn,
        ZdarzenieProbyIn,
    )

    def dozwolone(model, pole) -> set[str]:
        import typing
        adnotacja = model.model_fields[pole].annotation
        # Pole opcjonalne (`X | None`) — wyłuskujemy Literal z unii.
        for kandydat in (adnotacja, *typing.get_args(adnotacja)):
            if typing.get_origin(kandydat) is typing.Literal:
                return set(typing.get_args(kandydat))
        raise AssertionError(f"{model.__name__}.{pole} nie jest Literalem")

    assert dozwolone(ProbaIn, "klasa") == {c.value for c in ProcessClass}
    assert dozwolone(MetrykaProbyIn, "kind") == {k.value for k in MetricKind}
    assert dozwolone(PunktOdniesieniaIn, "jakosc") == {b.value for b in BaselineQuality}
    assert dozwolone(PomiarProbyIn, "zrodlo") == {s.value for s in ObservationSource}
    assert dozwolone(ZdarzenieProbyIn, "waga") == {s.value for s in SafetySeverity}
    assert dozwolone(ZakonczenieProbyIn, "kod") == {o.value for o in OutcomeCode}


def test_bez_zgody_proba_nie_startuje(seeded) -> None:
    """Zgoda nie jest polem z formularza. Kto jej nie udzielił, nie
    wystartuje — a odmowa mówi, czego brakuje, i nie jest błędem 4xx."""
    ha = login(seeded, CLIENT_A)
    proba = _szkic(seeded, ha)
    assert seeded.get("/api/proby", headers=ha).json()["zgoda"] is False

    r = seeded.post(f"/api/proby/{proba['id']}/start", headers=ha)
    assert r.status_code == 200
    dane = r.json()
    assert dane["wystartowala"] is False
    assert any("consent" in p for p in dane["powody"])
    assert dane["proba"]["stan"] == "DRAFT"


def test_pelna_petla_przez_api(seeded) -> None:
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    proba = _szkic(seeded, ha)
    pid = proba["id"]

    start = seeded.post(f"/api/proby/{pid}/start", headers=ha).json()
    assert start["wystartowala"] is True
    assert start["proba"]["stan"] == "BASELINE"

    # Punkt odniesienia BL0 blokuje aktywację — i więcej pomiarów PO zmianie
    # go nie zastąpi.
    odmowa = seeded.post(f"/api/proby/{pid}/aktywuj", headers=ha).json()
    assert odmowa["aktywowana"] is False
    assert odmowa["proba"]["stan"] == "BASELINE"

    seeded.post(f"/api/proby/{pid}/punkt-odniesienia", headers=ha, json={"jakosc": "BL3"})
    aktywna = seeded.post(f"/api/proby/{pid}/aktywuj", headers=ha).json()
    assert aktywna["aktywowana"] is True
    assert aktywna["proba"]["stan"] == "ACTIVE"

    metryka = aktywna["proba"]["metryki"][0]["id"]
    r = seeded.post(f"/api/proby/{pid}/pomiary", headers=ha,
                    json={"metric_id": metryka, "dzien": 1, "wartosc": 6.5,
                          "zrodlo": "SELF_REPORT"})
    assert r.status_code == 201
    assert r.json()["liczba_obserwacji"] == 1

    koniec = seeded.post(f"/api/proby/{pid}/zakoncz", headers=ha,
                         json={"kod": "R+", "podsumowanie": "sen krótszy o 40 minut"}).json()
    assert koniec["zakonczona"] is True
    assert koniec["proba"]["stan"] == "COMPLETED"
    assert koniec["wynik"]["outcome"] == "R+"
    assert koniec["wynik"]["exploratory"] is False

    # „Dlaczego?" — osiem odpowiedzi zapisanych PRZED startem.
    szczegoly = seeded.get(f"/api/proby/{pid}", headers=ha).json()
    assert szczegoly["test_nadrzedny"]["when_to_stop"]
    assert len(szczegoly["test_nadrzedny"]) == 8


def test_nierozstrzygniete_przez_api(seeded) -> None:
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    pid = _szkic(seeded, ha)["id"]
    seeded.post(f"/api/proby/{pid}/start", headers=ha)
    seeded.post(f"/api/proby/{pid}/punkt-odniesienia", headers=ha, json={"jakosc": "BL2"})
    seeded.post(f"/api/proby/{pid}/aktywuj", headers=ha)

    koniec = seeded.post(f"/api/proby/{pid}/zakoncz", headers=ha, json={
        "kod": "R?0",
        "podsumowanie": "trzy wyjazdy w trakcie, dane nieporównywalne",
        "powod_nierozstrzygniecia": "zbyt wiele czynników zakłócających",
    }).json()
    assert koniec["zakonczona"] is True
    assert koniec["proba"]["stan"] == "INCONCLUSIVE"
    assert koniec["wynik"]["inconclusive_reason"]


def test_zdarzenie_se3_zatrzymuje_probe_i_eskaluje(seeded) -> None:
    """Reakcję na zdarzenie wymusza Core: SE3 to natychmiastowe zatrzymanie
    i eskalacja. Aplikacja nie ma prawa tego złagodzić."""
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    pid = _szkic(seeded, ha)["id"]
    seeded.post(f"/api/proby/{pid}/start", headers=ha)
    seeded.post(f"/api/proby/{pid}/punkt-odniesienia", headers=ha, json={"jakosc": "BL3"})
    seeded.post(f"/api/proby/{pid}/aktywuj", headers=ha)

    r = seeded.post(f"/api/proby/{pid}/zdarzenia", headers=ha,
                    json={"waga": "SE3", "opis": "kołatanie serca w nocy", "dzien": 4})
    assert r.status_code == 201
    dane = r.json()
    assert dane["stan"] == "STOPPED"
    assert dane["proba"]["eskalowana"] is True
    assert dane["proba"]["zdarzenia_bezpieczenstwa"] == 1


def test_cudza_proba_jest_nieodnajdywalna(seeded) -> None:
    """404, nie 403: cudzy identyfikator nie może potwierdzić, że taka
    próba istnieje."""
    ha = login(seeded, CLIENT_A)
    hb = login(seeded, CLIENT_B)
    _ze_zgoda(seeded, ha)
    pid = _szkic(seeded, ha)["id"]

    assert seeded.get(f"/api/proby/{pid}", headers=hb).status_code == 404
    assert seeded.post(f"/api/proby/{pid}/start", headers=hb).status_code == 404
    assert seeded.post(f"/api/proby/{pid}/aktywuj", headers=hb).status_code == 404
    assert seeded.post(f"/api/proby/{pid}/pomiary", headers=hb, json={
        "metric_id": "HOS-MET-X", "dzien": 1, "wartosc": 1.0}).status_code == 404
    # Lista pokazuje wyłącznie własne próby.
    assert seeded.get("/api/proby", headers=hb).json()["proby"] == []


def test_metryka_ochronna_bez_progu_odpada_na_wejsciu(seeded) -> None:
    ha = login(seeded, CLIENT_A)
    r = seeded.post("/api/proby", headers=ha, json={
        **SZKIC,
        "metryki": [{"name": "najkrótsza noc", "kind": "GUARD", "unit": "h"}],
    })
    assert r.status_code == 422
    assert "próg" in r.text


def test_proba_bez_regul_stopu_nie_startuje(seeded) -> None:
    """Bramki Core są niezależne i nic ich nie kompensuje: sama zgoda i
    metryka ochronna nie wystarczą, gdy protokół nie mówi, kiedy przerwać."""
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    pid = _szkic(seeded, ha, reguly_stopu=[])["id"]
    dane = seeded.post(f"/api/proby/{pid}/start", headers=ha).json()
    assert dane["wystartowala"] is False
    assert any("stop rules" in p for p in dane["powody"])


def test_odmowa_startu_trafia_do_lancucha_audytu(seeded) -> None:
    """ADR-EXP-004: odmowa ochrony MUSI być widoczna — zignorowanie odmowy
    nie może wyglądać jak jej brak. Sprawdzamy też, że adapter zdarzeń nie
    psuje łańcucha haszy: po zapisie przez silnik łańcuch musi się dalej
    weryfikować."""
    import json as jsonlib

    from dzik_os.hos_bridge import event_store, verify_audit_chain

    ha = login(seeded, CLIENT_A)
    pid = _szkic(seeded, ha)["id"]  # bez zgody — start musi odmówić
    assert seeded.post(f"/api/proby/{pid}/start", headers=ha).json()["wystartowala"] is False

    wiersze = event_store().connection.execute(
        "SELECT payload, correlation_id FROM events WHERE correlation_id = ?", (pid,)
    ).fetchall()
    rodzaje = [jsonlib.loads(w[0]).get("payload_kind") for w in wiersze]
    assert "experiment_launch_refused" in rodzaje

    # Powód odmowy jest w ładunku, nie tylko w odpowiedzi HTTP.
    odmowa = next(jsonlib.loads(w[0]) for w in wiersze
                  if jsonlib.loads(w[0]).get("payload_kind") == "experiment_launch_refused")
    assert any("consent" in r for r in odmowa["reasons"])

    assert verify_audit_chain() is True


def test_historia_proby_jest_pod_jednym_kluczem_korelacji(seeded) -> None:
    """Wszystkie zdarzenia jednej próby dzielą `correlation_id` równy jej
    identyfikatorowi — całą historię czyta się jednym zapytaniem."""
    from dzik_os.hos_bridge import event_store, verify_audit_chain

    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    pid = _szkic(seeded, ha)["id"]
    seeded.post(f"/api/proby/{pid}/start", headers=ha)
    seeded.post(f"/api/proby/{pid}/punkt-odniesienia", headers=ha, json={"jakosc": "BL3"})
    seeded.post(f"/api/proby/{pid}/aktywuj", headers=ha)
    seeded.post(f"/api/proby/{pid}/zakoncz", headers=ha,
                json={"kod": "R0", "podsumowanie": "bez różnicy"})

    ile = event_store().connection.execute(
        "SELECT COUNT(*) FROM events WHERE correlation_id = ?", (pid,)
    ).fetchone()[0]
    # start + aktywacja + zakończenie to minimum trzy zdarzenia silnika.
    assert ile >= 3
    assert verify_audit_chain() is True
