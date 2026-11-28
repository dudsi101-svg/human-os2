# ADR-KUSOBIE-001 — KuSobieOS jako nazwana gałąź inicjatywy Human OS

**Status:** przyjęty · **Data:** 2026-11-28 · **Decyzja właściciela inicjatywy**
**Warstwa:** Applications (konsumuje Engine; nie redefiniuje warstw wyższych)

## Kontekst

Aplikacja rozwijana w `apps/dzik-os/` powstała jako narzędzie dla trenera
prowadzącego podopiecznych. Współpraca z trenerem zakończyła się w listopadzie
2026. Kod — ok. 69,5 tys. linii, 2022 testy backendu, bramki CI, wdrożenie
produkcyjne — działa i nie ma powodu, by go porzucać.

Jednocześnie dwa moduły Core, które aplikacja dotąd pomijała
(`hos_engine/experiment_engine.py`, `hos_engine/self_model.py`), opisują coś,
czego na rynku narzędzi rozwojowych nie ma: sprawdzanie hipotez **na sobie**
z uczciwym wynikiem oraz model siebie, który nie udaje wiedzy tam, gdzie jest
tylko przypuszczenie.

## Decyzja

**KuSobieOS jest nazwaną gałęzią inicjatywy Human OS**, nie osobnym produktem
obok niej. Jej zadaniem jest uczynić **wykonalnym dla jednej osoby** to, co
konstytucja deklaruje normatywnie.

Nazwa nie wnosi nowej idei. Nazywa ideę, która w inicjatywie jest od początku:

* **GEN-002 Autorstwo życia**, **GEN-003 Autonomia**, **GEN-012 Malejąca
  niezbędność systemu** (`genome.registry.json`);
* `README.md`: „Human OS does not decide what a person's life should become.
  It helps the person remain the author of that life.";
* `constitution/README.md` §16, wśród metryk dobra użytkownika: „wzrost
  trafności własnych decyzji w czasie, częstość korzystania z prawa do
  odwołania, liczba świadomie odrzuconych rekomendacji, **malejąca częstość
  zależności od systemu przy rosnącej jakości wyników**".

„Ku sobie" jest zatem kierunkiem ruchu, który konstytucja już wyznacza.
KuSobieOS to warstwa aplikacyjna, w której ten ruch da się wykonać i zmierzyć.

## Zakres gałęzi

Pętla, w której człowiek sprawdza rzeczy na sobie i **wie, skąd wie**:
pytanie → punkt odniesienia → protokół z progiem zamkniętym przy starcie →
pomiar → wynik w trzech stanach (zadziałało / nie zadziałało /
**nierozstrzygnięte**) → wpis do modelu siebie jako *zmierzone*, z odnośnikiem
do dni i protokołu → **napięcie** tam, gdzie dwa ustalenia się kłócą.

**Pierwszą dziedziną jest ciało** — trening, żywienie, pomiary, sen i energia
z check-inów. Nie z powodu hierarchii ważności, a dlatego, że tam istnieje
działająca infrastruktura pomiaru i tam próby na jednej osobie mają moc
rozstrzygania. Nawyki, decyzje i wiedza wchodzą na tę samą pętlę później.

## Czym KuSobieOS nie jest

* **Nie diagnozuje i nie leczy.** Wynik próby jest ustaleniem o sobie, nie
  rozpoznaniem. Przy treściach zdrowotnych obowiązuje komunikat o konsultacji
  (wzór wprowadzony w 0.78.0).
* **Nie doradza autorytatywnie.** Propozycja jest zawsze oznaczona jako
  propozycja; rozstrzyga człowiek (zasada propose-only).
* **Nie optymalizuje zaangażowania.** Antymetryki z §16 konstytucji — czas
  w aplikacji, liczba powiadomień, długość passy, liczba interakcji — nie mogą
  definiować powodzenia tej gałęzi i nie wolno ich wprowadzać jako celu.
* **Nie redefiniuje warstw wyższych.** Core (`hos_engine/`, 275 testów) jest
  wyłącznie konsumowany, wzorem `dzik_os/hos_bridge.py`: wiersze w bazie są
  źródłem trwałości, decyzje deleguje się do Core.

## Geny wspierane

GEN-002, GEN-003 (człowiek rozstrzyga, narzędzie tylko pokazuje podstawę),
GEN-004 Świadomy wybór (próg zamknięty **przed** startem — wybór zapada, gdy
wynik jest jeszcze nieznany), GEN-014 Odwracalność (łańcuch `supersedes`,
korekta nigdy nie nadpisuje historii), GEN-015 Transparentność wpływu
(„Dlaczego?" przy każdym wpisie pokazuje całą drogę).

## Geny zagrożone i zabezpieczenia

| Gen | Ryzyko | Zabezpieczenie |
|---|---|---|
| **GEN-012** Malejąca niezbędność | narzędzie trzymające model siebie łatwo czyni się niezbędnym | brak mechanik zaangażowania; eksport całości w otwartym formacie; „nierozstrzygnięte" jako uczciwy wynik, nie zachęta do kolejnej próby; powiadomienia wyłącznie jako konfigurowalna usługa, nigdy jako wezwanie do powrotu |
| **GEN-010** Prywatność | model siebie to najbardziej intymny zbiór, jaki aplikacja zgromadzi | zgoda per dziedzina (istniejący wzór `DOMAIN_HEALTH`); szyfrowanie plików at-rest; łańcuch audytu; usunięcie i eksport na żądanie |
| **GEN-011** Niezawłaszczanie wartości | ustalenia wyprowadzone z czyichś pomiarów muszą zostać jego | bez agregacji międzyosobowej, bez odsprzedaży, bez uczenia czegokolwiek na danych użytkownika |
| **GEN-005** Odpowiedzialność | wynik próby może zostać odczytany jako zalecenie medyczne | jawne ramy niediagnostyczne; bramka zdrowotna; reguły stopu w protokole |

## Relacja do Dzik OS

Ta sama baza kodu, ta sama linia `main`. Rodowód zachowany na gałęzi
`archiwum/dzik-os-0.80.0`, wskazującej commit wdrożonej wersji 0.80.0.
**Panel trenera nie jest usuwany** — jest napisany i przetestowany, a decyzja
o jego flagowaniu należy do właściciela i jest osobną rundą.

Zmieniamy **warstwę widoczną dla ludzi** (teksty, znak, manifest, dokumenty).
Warstwa techniczna — prefiks `DZIK_` w zmiennych i sekretach, nazwa aplikacji
`dzik-os-panel` na Fly, domena poczty, ścieżka `apps/dzik-os/` w CI i obrazie —
**zostaje do osobnej rundy**: jej zmiana oznacza ingerencję w działające
sekrety, integracje i wdrożenie, bez żadnej korzyści dla użytkownika, który
tej warstwy nie widzi. Jedna ryzykowna zmiana naraz.

## Miara powodzenia

Metryki konstytucyjne z §16, nie metryki produktowe. Dla tej gałęzi
w szczególności: **ile prób człowiek doprowadził do końca**, **ile z nich
wyszło „nierozstrzygnięte" i zostało tak zapisanych** (bo to dowód, że
narzędzie nie udaje wiedzy), oraz **malejąca częstość zaglądania przy
rosnącej liczbie rozstrzygniętych pytań o siebie**.

## Co ta decyzja zostawia otwarte

Model finansowy (darmowy rdzeń i co wolno brać za płatne — do rozstrzygnięcia
w ramach `ADR-APP-001`), podłączenie `decision_engine` do decyzji poza ciałem,
relacja do `knowledge_graph` i Mapy Wiedzy (Warstwa 3), rejestracja znaku
towarowego, wreszcie przeniesienie katalogu i prefiksu technicznego.
