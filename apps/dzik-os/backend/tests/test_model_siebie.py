"""Model siebie: rozróżnienie epistemiczne, historia, napięcia, zgoda.

Tu najłatwiej o cichą regresję, bo wszystkie te własności da się zepsuć bez
żadnego błędu w logach: wystarczy, że hipoteza zapisze się jako pomiar, że
poprawka nadpisze stary wpis albo że sprzeczność zostanie „uporządkowana"
wyborem nowszego wpisu. Każdy z tych testów pilnuje dokładnie jednej z tych
rzeczy i każdy jest napisany tak, żeby mutant go wywrócił.
"""

from __future__ import annotations

from conftest import CLIENT_A, CLIENT_B, login
from test_proby_api import SZKIC, _szkic, _ze_zgoda


def _zakoncz_probe(client, headers) -> str:
    pid = _szkic(client, headers)["id"]
    client.post(f"/api/proby/{pid}/start", headers=headers)
    client.post(f"/api/proby/{pid}/punkt-odniesienia", headers=headers, json={"jakosc": "BL3"})
    client.post(f"/api/proby/{pid}/aktywuj", headers=headers)
    client.post(f"/api/proby/{pid}/zakoncz", headers=headers,
                json={"kod": "R+", "podsumowanie": "sen krótszy o 40 minut"})
    return pid


def test_bez_zgody_nie_zapiszemy_nic_ale_odczyt_dziala(seeded) -> None:
    """Zgoda bramkuje ZAPIS, nie odczyt: to, co już zapisane, musi pozostać
    dostępne i dające się wyeksportować, inaczej wycofanie zgody działałoby
    jak kasowanie danych za plecami człowieka."""
    ha = login(seeded, CLIENT_A)
    r = seeded.post("/api/model-siebie/deklaracje", headers=ha,
                    json={"temat": "sen.pora", "tresc": "wieczór"})
    assert r.status_code == 403
    assert "zgody" in r.json()["detail"]

    widok = seeded.get("/api/model-siebie", headers=ha)
    assert widok.status_code == 200
    assert widok.json()["zadeklarowane"] == []


def test_trzy_rodzaje_wpisow_nie_udaja_siebie(seeded) -> None:
    """Deklaracja, pomiar i hipoteza trafiają do TRZECH osobnych sekcji.
    Mutant, który zapisze hipotezę jako pomiar, wywróci ten test."""
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    pid = _zakoncz_probe(seeded, ha)

    seeded.post("/api/model-siebie/deklaracje", headers=ha,
                json={"temat": "sen.potrzeba", "tresc": "8 godzin"})
    seeded.post("/api/model-siebie/ustalenia", headers=ha,
                json={"proba_id": pid, "temat": "sen.pora_treningu",
                      "tresc": "wieczorny trening skraca sen o 40 minut"})
    seeded.post("/api/model-siebie/hipotezy", headers=ha,
                json={"temat": "sen.kawa", "tresc": "kawa po 16:00 też szkodzi",
                      "pewnosc": 0.5, "opiera_sie_na": [pid]})

    w = seeded.get("/api/model-siebie", headers=ha).json()
    assert [x["temat"] for x in w["zadeklarowane"]] == ["sen.potrzeba"]
    assert [x["temat"] for x in w["zmierzone"]] == ["sen.pora_treningu"]
    assert [x["temat"] for x in w["hipotezy"]] == ["sen.kawa"]
    assert w["zmierzone"][0]["rodzaj"] == "OBSERVATION"
    assert w["hipotezy"][0]["rodzaj"] == "HYPOTHESIS"
    # Interfejs dostaje PASMO, nigdy surowej liczby.
    assert w["hipotezy"][0]["pasmo_pewnosci"] in {"LOW", "MEDIUM", "HIGH"}
    assert "confidence" not in w["hipotezy"][0]


def test_ustalenie_z_niezakonczonej_proby_odpada(seeded) -> None:
    """Wpis „zmierzono" z próby w trakcie byłby pomiarem, którego nikt nie
    dokończył."""
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    pid = _szkic(seeded, ha)["id"]
    r = seeded.post("/api/model-siebie/ustalenia", headers=ha,
                    json={"proba_id": pid, "temat": "sen.pora", "tresc": "x"})
    assert r.status_code == 422
    assert "zakończona" in r.json()["detail"]


def test_cudza_proba_nie_posluzy_za_dowod(seeded) -> None:
    """Inaczej dałoby się wszczepić komuś ustalenie z cudzej próby."""
    ha = login(seeded, CLIENT_A)
    hb = login(seeded, CLIENT_B)
    _ze_zgoda(seeded, ha)
    _ze_zgoda(seeded, hb)
    pid = _zakoncz_probe(seeded, ha)

    r = seeded.post("/api/model-siebie/ustalenia", headers=hb,
                    json={"proba_id": pid, "temat": "sen.pora", "tresc": "x"})
    assert r.status_code == 404


def test_poprawka_nie_nadpisuje_historii(seeded) -> None:
    """Korekta tworzy NOWY wpis z `supersedes`, a stary zostaje widoczny
    w łańcuchu. Mutant nadpisujący treść w miejscu wywróci ten test."""
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    stary = seeded.post("/api/model-siebie/deklaracje", headers=ha,
                        json={"temat": "sen.potrzeba", "tresc": "8 godzin"}).json()

    nowy = seeded.post(f"/api/model-siebie/wpisy/{stary['id']}/popraw", headers=ha,
                       json={"tresc": "7 godzin"}).json()
    assert nowy["id"] != stary["id"]
    assert nowy["zastepuje"] == stary["id"]
    assert nowy["tresc"] == "7 godzin"

    w = seeded.get("/api/model-siebie", headers=ha).json()
    # Poprawka jest AKTEM CZŁOWIEKA, więc Core oznacza nowy wpis jako
    # potwierdzony — nie wraca do „zadeklarowanych”. Stary nie jest już
    # nigdzie aktywny…
    assert [x["tresc"] for x in w["potwierdzone"]] == ["7 godzin"]
    assert w["zadeklarowane"] == []
    assert "8 godzin" not in [x["tresc"] for x in w["zmierzone"] + w["hipotezy"]]

    dlaczego = seeded.get(f"/api/model-siebie/wpisy/{nowy['id']}/dlaczego",
                          headers=ha).json()
    # …ale ŻYJE w historii nowego wpisu.
    assert [h["record_id"] for h in dlaczego["history"]] == [stary["id"]]


def test_odrzucenie_nie_kasuje(seeded) -> None:
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    pid = _zakoncz_probe(seeded, ha)
    h = seeded.post("/api/model-siebie/hipotezy", headers=ha,
                    json={"temat": "sen.kawa", "tresc": "kawa szkodzi",
                          "pewnosc": 0.4, "opiera_sie_na": [pid]}).json()

    odrzucony = seeded.post(f"/api/model-siebie/wpisy/{h['id']}/odrzuc", headers=ha).json()
    assert odrzucony["stan"] == "CONTESTED"
    w = seeded.get("/api/model-siebie", headers=ha).json()
    assert [x["id"] for x in w["odrzucone"]] == [h["id"]]
    assert w["hipotezy"] == []


def test_potwierdzenie_hipotezy_robi_z_niej_deklaracje_z_historia(seeded) -> None:
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    pid = _zakoncz_probe(seeded, ha)
    h = seeded.post("/api/model-siebie/hipotezy", headers=ha,
                    json={"temat": "sen.kawa", "tresc": "kawa szkodzi",
                          "pewnosc": 0.6, "opiera_sie_na": [pid]}).json()

    p = seeded.post(f"/api/model-siebie/wpisy/{h['id']}/potwierdz", headers=ha).json()
    assert p["zastepuje"] == h["id"]
    assert p["potwierdzony"]
    w = seeded.get("/api/model-siebie", headers=ha).json()
    assert [x["id"] for x in w["potwierdzone"]] == [p["id"]]
    assert w["hipotezy"] == []


def test_sprzecznosc_daje_napiecie_i_nie_jest_usredniana(seeded) -> None:
    """Dwa aktywne wpisy o tym samym temacie i różnej treści dają NAPIĘCIE.
    Nie wybieramy nowszego i nie uśredniamy — oba zostają widoczne, a
    rozstrzyga wyłącznie człowiek."""
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    pid = _zakoncz_probe(seeded, ha)

    seeded.post("/api/model-siebie/deklaracje", headers=ha,
                json={"temat": "sen.pora_treningu", "tresc": "wieczór mi nie szkodzi"})
    seeded.post("/api/model-siebie/ustalenia", headers=ha,
                json={"proba_id": pid, "temat": "sen.pora_treningu",
                      "tresc": "wieczorny trening skraca sen o 40 minut"})

    nowe = seeded.post("/api/model-siebie/napiecia/wykryj", headers=ha).json()["nowe"]
    assert len(nowe) == 1
    napiecie = nowe[0]

    w = seeded.get("/api/model-siebie", headers=ha).json()
    assert len(w["napiecia"]) == 1
    # OBA wpisy nadal aktywne — sprzeczność nie usunęła żadnego z nich.
    assert len(w["zadeklarowane"]) == 1
    assert len(w["zmierzone"]) == 1

    # Powtórne wykrycie nie duplikuje napięcia.
    assert seeded.post("/api/model-siebie/napiecia/wykryj", headers=ha).json()["nowe"] == []

    r = seeded.post(f"/api/model-siebie/napiecia/{napiecie['id']}/rozstrzygnij",
                    headers=ha, json={"rozstrzygniecie": "ufam pomiarowi"}).json()
    assert r["stan"] == "RESOLVED_BY_USER"
    assert seeded.get("/api/model-siebie", headers=ha).json()["napiecia"] == []


def test_poprawiony_wpis_nie_jest_sprzecznoscia(seeded) -> None:
    """Ta sama rzecz w nowszej wersji to nie sprzeczność — łańcuch
    `supersedes` już to opisuje. Mutant liczący napięcia bez tego wyjątku
    zasypałby człowieka fałszywymi sprzecznościami po każdej poprawce."""
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    stary = seeded.post("/api/model-siebie/deklaracje", headers=ha,
                        json={"temat": "sen.potrzeba", "tresc": "8 godzin"}).json()
    seeded.post(f"/api/model-siebie/wpisy/{stary['id']}/popraw", headers=ha,
                json={"tresc": "7 godzin"})

    assert seeded.post("/api/model-siebie/napiecia/wykryj", headers=ha).json()["nowe"] == []


def test_dlaczego_pokazuje_z_ktorej_proby(seeded) -> None:
    """„Dlaczego?" ma powiedzieć Z CZEGO, nie „z czegoś zewnętrznego".
    Core nie zna prób, więc wzbogacenie robi aplikacja — i to jest
    sprawdzane tutaj."""
    ha = login(seeded, CLIENT_A)
    _ze_zgoda(seeded, ha)
    pid = _zakoncz_probe(seeded, ha)
    wpis = seeded.post("/api/model-siebie/ustalenia", headers=ha,
                       json={"proba_id": pid, "temat": "sen.pora_treningu",
                             "tresc": "skraca o 40 minut"}).json()

    d = seeded.get(f"/api/model-siebie/wpisy/{wpis['id']}/dlaczego", headers=ha).json()
    assert d["evidence_type"] == "OBSERVATION"
    assert d["confidence_band"] in {"LOW", "MEDIUM", "HIGH"}
    proby = [z for z in d["sources"] if z["kind"] == "proba"]
    assert len(proby) == 1
    assert proby[0]["proba"]["pytanie"] == SZKIC["pytanie"]
    assert proby[0]["proba"]["kod_wyniku"] == "R+"
    assert proby[0]["proba"]["stan"] == "COMPLETED"


def test_cudzy_wpis_jest_nieodnajdywalny(seeded) -> None:
    ha = login(seeded, CLIENT_A)
    hb = login(seeded, CLIENT_B)
    _ze_zgoda(seeded, ha)
    wpis = seeded.post("/api/model-siebie/deklaracje", headers=ha,
                       json={"temat": "sen.potrzeba", "tresc": "8 godzin"}).json()

    for sciezka in ("potwierdz", "odrzuc", "przedawnij"):
        assert seeded.post(f"/api/model-siebie/wpisy/{wpis['id']}/{sciezka}",
                           headers=hb).status_code == 404
    assert seeded.get(f"/api/model-siebie/wpisy/{wpis['id']}/dlaczego",
                      headers=hb).status_code == 404
    assert seeded.get("/api/model-siebie", headers=hb).json()["zadeklarowane"] == []
