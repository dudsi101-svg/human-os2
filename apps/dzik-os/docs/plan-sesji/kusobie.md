# Plan sesji — KuSobieOS: próby na sobie i model siebie (0.81.0)

**Skąd się wzięła ta runda.** Decyzja właściciela z 28.11.2026: współpraca
z trenerem się zakończyła, a produkt zmienia kierunek z aplikacji
trenerskiej na **narzędzie rozwojowe Human OS**. Nazwa widoczna dla ludzi:
**KuSobieOS** — nazwana gałąź inicjatywy Human OS, nie osobny produkt
obok niej (`docs/adr/ADR-KUSOBIE-001-kusobieos-jako-galaz-inicjatywy.md`). Stan przed zmianą zabezpieczony na gałęzi
`archiwum/dzik-os-0.80.0` (ten sam commit co wdrożona wersja 0.80.0) oraz
w paczce źródeł przekazanej właścicielowi.

## Co robimy

Pętlę, w której człowiek **sprawdza rzeczy na sobie i wie, skąd wie**:

1. pytanie o siebie („czy wieczorny trening psuje mi sen?”),
2. punkt odniesienia — ile mierzyć PRZED zmianą i czy ten punkt jest dość dobry,
3. protokół z **progiem zamkniętym w chwili startu**,
4. pomiar na danych, które aplikacja już zbiera,
5. wynik w trzech stanach: zadziałało / nie zadziałało / **nierozstrzygnięte**,
6. ustalenie wpada do modelu siebie jako *zmierzone*, z odnośnikiem do dni,
7. sprzeczne ustalenia pokazujemy jako **napięcie**, nie jako średnią.

Reguły tej pętli są **już napisane i przetestowane** w Core Human OS
(`hos_engine/experiment_engine.py`, `hos_engine/self_model.py`). Ta runda
ich NIE przepisuje — podłącza je wzorem, który w aplikacji już działa dla
zgód i łańcucha audytu (`dzik_os/hos_bridge.py`): wiersze w bazie są
źródłem trwałości, decyzje deleguje się do Core.

## Zakres plików

* `apps/dzik-os/backend/dzik_os/hos_bridge.py` — rozszerzenie mostka
* `apps/dzik-os/backend/dzik_os/proby/` — nowy moduł (serwis, raporty)
* `apps/dzik-os/backend/dzik_os/routers/proby.py`, `routers/model_siebie.py`
* `apps/dzik-os/backend/dzik_os/models.py`, `db.py` (migracja 43), `schemas.py`
* `apps/dzik-os/frontend/src/pages/client/Proby.tsx`, `OMnie.tsx`
* `apps/dzik-os/frontend/src/{proby.ts,nawigacja*}` i teksty nazwy
* dokumenty, CHANGELOG, wersje

## Zabronione

`hos_engine/`, `tests/` w korzeniu (275 testów Core — **tylko używamy**),
`AGENTS.md`, `KOORDYNACJA.md`, `tools/spojnosc.py`, `tools/mutacje*.py`.

## Rezerwacje

* **Wersja 0.81.0.** **Migracja: 43** (ostatnia w `db.py` = 42).
* **Porty E2E:** 8200/8202, a11y 8204.

## Etapy

| # | Etap | Weryfikacja |
|---|---|---|
| 0 | pozycjonowanie: ADR-KUSOBIE-001, CLAUDE.md, ECOSYSTEM.md | przegląd własny: cytaty z konstytucji i genomu zgodne ze źródłem |
| 1 | mostek do `experiment_engine` i `self_model`, model danych, migracja 43 | testy jednostkowe mostka, migracja w obie strony |
| 2 | API + ekran „Próby”: pytanie → punkt odniesienia → protokół → wynik (3 stany) | testy API, E2E pełnej pętli |
| 3 | ekran „O mnie”: zadeklarowane / zmierzone / hipoteza, „Dlaczego?”, pasmo pewności | testy API, E2E, dostępność |
| 4 | wynik próby → wpis w modelu, napięcia, nazwa KuSobieOS w warstwie widocznej | pytest, mutanty, Playwright, a11y, offline |

## Czego pilnują testy (tu najłatwiej o cichą regresję)

* **próg zamknięty przy starcie** — zmiana progu po starcie musi oznaczyć
  próbę jako poszukiwawczą; mutant, który na to pozwala, daje czerwony test;
* **„nierozstrzygnięte” jest wynikiem pierwszej klasy** — mutant zamieniający
  je na „nie zadziałało” musi zostać złapany;
* **zbyt krótki punkt odniesienia blokuje start** próby, a nie tylko ostrzega;
* **hipoteza nigdy nie udaje pomiaru** — wpis `zmierzone` wymaga odnośnika
  do dni pomiaru i do protokołu;
* **model nie nadpisuje historii** — korekta tworzy nową wersję w łańcuchu
  `supersedes`, stara zostaje widoczna;
* **sprzeczność nie jest uśredniana** — dwa kłócące się ustalenia dają
  napięcie, a rozstrzyga je wyłącznie człowiek.

## Co świadomie NIE wchodzi do tej rundy

* **Prefiks `DZIK_`, nazwa aplikacji na Fly (`dzik-os-panel`), domena poczty
  (`mail.dzik-os.com`).** Zmiana oznacza grzebanie w działających sekretach
  i integracjach, czyli ryzyko wyłączenia produkcji bez żadnej korzyści dla
  użytkownika — tej warstwy nikt nie widzi. Zasada właściciela: nie dotykać
  integracji i sekretów przy okazji.
* **Panel trenera nie jest wycinany.** Zostaje w kodzie; jest napisany,
  przetestowany i opłacony, a archiwum i tak istnieje. Decyzja o flagowaniu
  albo wyłączeniu należy do właściciela i jest osobną rundą.
* **AI.** Pętla jest deterministyczna; podsumowania AI to osobna decyzja,
  osobna zgoda i osobny koszt.
