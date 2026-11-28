from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from .exercise_parser import ENGINES as PARSER_ENGINES
from .exercise_parser import MAX_INPUT_CHARS as PARSER_MAX_INPUT_CHARS
from .exercise_parser import SOURCE_KINDS
from .muscles import EXERCISE_LEVELS, MOVEMENT_PATTERNS, validate_muscle_keys


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=10, max_length=200)


class ProfileFieldIn(BaseModel):
    field_key: str = Field(min_length=1, max_length=80)
    value: str = Field(max_length=5000)
    purpose: str = Field(default="coaching", max_length=120)
    sensitive: bool = False


class OnboardingAnswerIn(BaseModel):
    """Odpowiedź na JEDEN krok rozmowy startowej.

    `skipped=True` to świadome pominięcie pytania (zapisywane jawnie) —
    nigdy nie udajemy pominięcia pustą wartością. Treść jest walidowana
    dodatkowo po stronie serwera regułami kroku
    (`onboarding_flow.validate_answer`)."""

    step_id: str = Field(min_length=1, max_length=40)
    value: str = Field(default="", max_length=2000)
    skipped: bool = False


class OnboardingSummaryItemIn(BaseModel):
    field_key: str = Field(min_length=1, max_length=80)
    value: str = Field(max_length=2000)


class OnboardingSummaryIn(BaseModel):
    """Poprawki klienta w podsumowaniu przed zatwierdzeniem."""

    items: list[OnboardingSummaryItemIn] = Field(default_factory=list, max_length=60)


class OnboardingCoachApproveIn(BaseModel):
    """Zatwierdzenie podsumowania przez trenera. `confirmed_fields` to pola,
    które trener potwierdził po rozmowie z klientem (pola oznaczone
    niepewnością wymagają tego wprost)."""

    confirmed_fields: list[str] = Field(default_factory=list, max_length=60)
    note: str | None = Field(default=None, max_length=2000)


class GoalIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    kind: str = Field(default="MAIN", pattern="^(MAIN|SECONDARY)$")
    target_date: str | None = None


class BlockItemIn(BaseModel):
    """Pozycja bloku rozgrzewki/rozciągania: nazwa, dawka („3 min”, „2×10”,
    „20 s/str.”), notatka, miękkie odniesienie do bazy ćwiczeń."""

    name: str = Field(min_length=1, max_length=300)
    dose: str | None = Field(default=None, max_length=60)
    note: str | None = Field(default=None, max_length=300)
    exercise_id: str | None = Field(default=None, max_length=40)


class BlockSnapshotIn(BaseModel):
    """Migawka treści bloku zapisywana w wersji planu (0.73.0) — archiwizacja
    bloku w katalogu nie zmienia opublikowanego planu. Blok CARDIO (0.76.0)
    nie ma wariantu (`variant` = None); rozgrzewka/rozciąganie muszą go mieć."""

    name: str = Field(min_length=1, max_length=300)
    kind: str = Field(pattern="^(WARMUP|STRETCH|CARDIO)$")
    level: str | None = Field(default=None, pattern="^(POCZATKUJACY|SREDNIOZAAWANSOWANY|ZAAWANSOWANY)$")
    variant: str | None = Field(default=None, pattern="^(G|D|C)$")
    duration_min: int | None = Field(default=None, ge=1, le=60)
    items: list[BlockItemIn] = Field(default=[], max_length=20)

    @model_validator(mode="after")
    def _wariant_wg_rodzaju(self) -> BlockSnapshotIn:
        if self.kind == "CARDIO":
            self.variant = None
        elif self.variant is None:
            raise ValueError("migawka bloku rozgrzewki/rozciągania wymaga wariantu (G/D/C)")
        return self


def _zakres(lo_min: int, hi_max: int, *, nazwa: str):
    """Walidator zakresu [lo, hi]: obie liczby w granicach, lo ≤ hi."""
    def _v(v):
        if v is None:
            return None
        if not isinstance(v, (list, tuple)) or len(v) != 2:
            raise ValueError(f"{nazwa}: zakres to para liczb")
        lo, hi = v
        for x in (lo, hi):
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not (lo_min <= x <= hi_max):
                raise ValueError(f"{nazwa}: wartości w zakresie {lo_min}–{hi_max}")
        if lo > hi:
            raise ValueError(f"{nazwa}: dolna granica większa od górnej")
        return [round(lo), round(hi)]
    return _v


class CardioStructureIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str = Field(pattern="^(ciagla|tempo|interwaly)$")
    rounds: int = Field(ge=1, le=30)
    work_min: int = Field(ge=0, le=180)
    rest_min: int = Field(ge=0, le=60)
    label: str = Field(min_length=1, max_length=120)
    total_min: int = Field(ge=1, le=600)


class CardioPrescriptionIn(BaseModel):
    """Wynik silnika zapisywany w pozycji planu (0.73.0) — kształt sprawdzany,
    bo treść wersji trafia do klienta bez dalszej walidacji (pusty albo
    absurdalny obiekt wywracałby widok planu). Nieznane klucze są pomijane."""

    model_config = ConfigDict(extra="ignore")

    hr_pct_range: list[int]
    hr_pct_rest_range: list[int] | None = None
    hrr_pct_range: list[int] | None = None
    hr_bpm_range: list[int] | None = None
    hr_bpm_rest_range: list[int] | None = None
    hrmax_estimate: int | None = Field(default=None, ge=100, le=230)
    hrmax_error_bpm: int | None = Field(default=None, ge=0, le=30)
    hrr_used: bool = False
    rpe_range: list[int]
    rpe_rest_range: list[int] | None = None
    talk_test: str = Field(default="", max_length=120)
    duration_min: int = Field(ge=1, le=600)
    structure: CardioStructureIn
    machine_params: list[dict] = Field(default=[], max_length=5)
    kcal_estimate: int | None = Field(default=None, ge=0, le=5000)
    caveats: list[str] = Field(default=[], max_length=12)

    _v_hr = field_validator("hr_pct_range", "hr_pct_rest_range", mode="before")(_zakres(30, 100, nazwa="% tętna maks."))
    _v_hrr = field_validator("hrr_pct_range", mode="before")(_zakres(0, 100, nazwa="% rezerwy tętna"))
    _v_bpm = field_validator("hr_bpm_range", "hr_bpm_rest_range", mode="before")(_zakres(30, 230, nazwa="ud./min"))
    _v_rpe = field_validator("rpe_range", "rpe_rest_range", mode="before")(_zakres(1, 10, nazwa="RPE"))

    @field_validator("caveats")
    @classmethod
    def _caveats(cls, v: list[str]) -> list[str]:
        if any(not isinstance(x, str) or len(x) > 300 for x in v):
            raise ValueError("zastrzeżenia: teksty do 300 znaków")
        return v

    @field_validator("machine_params")
    @classmethod
    def _params(cls, v: list[dict]) -> list[dict]:
        if len(json.dumps(v, ensure_ascii=False)) > 4000:
            raise ValueError("machine_params: za duży obiekt")
        return v


class CardioIn(BaseModel):
    """Pozycja cardio z suwakami (0.73.0). `goal_mix` = wagi celów (suma 1,
    sprawdzana przez silnik — nie normalizowana po cichu), `machines` = lista
    dozwolonych urządzeń (klient wybiera w dniu treningu), `prescription` =
    wynik silnika (trener mógł nadpisać liczby — `overridden_by_coach`),
    `trace` = fakty do śladu `H_CARDIO`. Blok zdrowotny NIGDY tu nie trafia."""

    goal_mix: dict[str, float]
    level: str = Field(pattern="^(POCZATKUJACY|SREDNIOZAAWANSOWANY|ZAAWANSOWANY)$")
    machines: list[str] = Field(min_length=1, max_length=5)
    prescription: CardioPrescriptionIn
    trace: dict = Field(default_factory=dict)
    model_version: str = Field(default="cardio_model_v1", max_length=40)
    overridden_by_coach: list[str] = Field(default=[], max_length=20)

    @field_validator("trace")
    @classmethod
    def _trace(cls, v: dict) -> dict:
        if len(json.dumps(v, ensure_ascii=False)) > 4000:
            raise ValueError("trace: za duży obiekt")
        return v

    @field_validator("goal_mix")
    @classmethod
    def _wagi(cls, v: dict[str, float]) -> dict[str, float]:
        from .cardio import model as cardio_model

        try:
            return cardio_model.waliduj_wagi(v)
        except cardio_model.BladWejscia as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("machines")
    @classmethod
    def _urzadzenia(cls, v: list[str]) -> list[str]:
        from .cardio import model as cardio_model

        try:
            return cardio_model.waliduj_urzadzenia(v)
        except cardio_model.BladWejscia as exc:
            raise ValueError(str(exc)) from exc


class ExerciseIn(BaseModel):
    """Pozycja ćwiczenia w wersji planu (treść JSON, bez migracji).

    `exercise_id` to MIĘKKIE odniesienie do bazy ćwiczeń trenera: nazwa
    jest zawsze zapisana w planie, więc zarchiwizowanie ćwiczenia w bazie
    nie psuje istniejących planów — znika tylko link do karty."""

    #: Stabilna tożsamość elementu w szkicach i zestawach zmian (0.58.0);
    #: brak = wersja sprzed szkiców (identyfikator nada pierwszy szkic).
    id: str | None = Field(default=None, max_length=40)
    name: str = Field(min_length=1, max_length=300)
    exercise_id: str | None = Field(default=None, max_length=40)
    sets: str | None = Field(default=None, max_length=40)
    reps: str | None = Field(default=None, max_length=40)
    weight: str | None = Field(default=None, max_length=40)
    tempo: str | None = Field(default=None, max_length=40)
    rest: str | None = Field(default=None, max_length=40)
    comment: str | None = Field(default=None, max_length=1000)
    video_url: str | None = Field(default=None, max_length=500)
    #: Docelowy zapas powtórzeń (np. „2–3"). Zapis tekstowy, bo w praktyce
    #: podaje się zakres, nie liczbę. Klient widzi to jako cel serii.
    target_rir: str | None = Field(default=None, max_length=20)
    #: Kod modelu progresji z `plan_templates_data.PROGRESSION_MODELS`
    #: (np. „PRG-DOUBLE"). Reguła jest OPISEM dla człowieka — aplikacja
    #: niczego na jej podstawie nie przelicza ani nie podnosi automatycznie.
    #: Pole jest wolne: trener może wpisać własny kod albo zostawić puste.
    progression: str | None = Field(default=None, max_length=40)
    #: Rodzaj pozycji (0.73.0): brak/`strength` = ćwiczenie siłowe jak dotąd;
    #: `warmup_block` / `stretch_block` = blok z katalogu bloków trenera
    #: (`block_id` miękko + migawka `block`); `cardio` = sesja cardio z
    #: suwakami (`cardio`). Stare plany bez `kind` działają bez zmian.
    kind: str | None = Field(default=None, pattern="^(strength|warmup_block|stretch_block|cardio)$")
    block_id: str | None = Field(default=None, max_length=40)
    block: BlockSnapshotIn | None = None
    cardio: CardioIn | None = None

    @model_validator(mode="after")
    def _rodzaj_spojny(self) -> ExerciseIn:
        if self.kind in ("warmup_block", "stretch_block") and self.block is None:
            raise ValueError("pozycja bloku wymaga migawki treści bloku (block)")
        if self.kind == "cardio" and self.cardio is None:
            raise ValueError("pozycja cardio wymaga obiektu cardio")
        # Pozycja cardio z bloku (0.76.0): obok `cardio` może nieść `block_id` + migawkę,
        # ale wyłącznie bloku CARDIO — migawka rozgrzewki przy cardio to pomyłka.
        if self.kind == "cardio" and self.block is not None and self.block.kind != "CARDIO":
            raise ValueError("pozycja cardio może nieść migawkę tylko bloku CARDIO")
        if self.kind == "warmup_block" and self.block is not None and self.block.kind != "WARMUP":
            raise ValueError("pozycja rozgrzewki wymaga migawki bloku WARMUP")
        if self.kind == "stretch_block" and self.block is not None and self.block.kind != "STRETCH":
            raise ValueError("pozycja rozciągania wymaga migawki bloku STRETCH")
        return self


class PlanDayIn(BaseModel):
    id: str | None = Field(default=None, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    weekday: int | None = Field(default=None, ge=1, le=7)
    exercises: list[ExerciseIn] = []


class PlanVersionIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    days: list[PlanDayIn] = []


#: Nowe, opcjonalne klucze pozycji (0.73.0) — pomijane w zrzucie, gdy puste,
#: żeby treść wersji planów bez bloków/cardio była bajt w bajt jak dotąd.
_KLUCZE_POZYCJI_0_73 = ("kind", "block_id", "block", "cardio")


def dni_do_zapisu(days: list[PlanDayIn]) -> list[dict]:
    """`model_dump()` dni z pozycjami; klucze `kind`/`block_id`/`block`/`cardio`
    tylko wtedy, gdy są ustawione."""
    out = []
    for d in days:
        dd = d.model_dump()
        for ex in dd.get("exercises") or []:
            for k in _KLUCZE_POZYCJI_0_73:
                if ex.get(k) is None:
                    ex.pop(k, None)
        out.append(dd)
    return out


class PlanCreateIn(BaseModel):
    client_id: str | None = None  # None => szablon
    title: str = Field(min_length=1, max_length=300)
    version: PlanVersionIn


class CopyToClientIn(BaseModel):
    """Opcjonalne ciało `copy-to` (0.76.0): bloki dokładane do KAŻDEGO dnia
    kopii szablonu (maks. 3, po jednym na rodzaj — sprawdza `cardio.bloki`)."""

    blocks: list[str] = Field(default=[], max_length=6)


class PlanDayStubIn(BaseModel):
    """Dzień planu „z samych bloków”: nazwa + opcjonalny dzień tygodnia."""

    name: str = Field(min_length=1, max_length=200)
    weekday: int | None = Field(default=None, ge=1, le=7)


class PlanFromBlocksIn(BaseModel):
    """Plan klienta zbudowany z bloków bez szablonu (0.76.0): 1–7 dni, 1–3
    bloki (po jednym na rodzaj); każdy dzień = wybrane bloki."""

    title: str = Field(min_length=1, max_length=300)
    days: list[PlanDayStubIn] = Field(min_length=1, max_length=7)
    blocks: list[str] = Field(min_length=1, max_length=6)
    reason: str | None = Field(default=None, max_length=2000)


class WorkoutSetIn(BaseModel):
    """Seria: ciężar w polu `weight_kg` w jednostce `unit` (kg albo lb —
    normalizacja do kilogramów przy zapisie, §8.2.6), `warmup` = seria
    rozgrzewkowa wykluczona z rekordów (§8.2.4; decyzja właściciela 14.09)."""

    weight_kg: float = Field(ge=0, le=1000)
    reps: int = Field(ge=0, le=200)
    warmup: bool = False
    unit: str = Field(default="kg", pattern="^(kg|lb)$")


class WorkoutEntryIn(BaseModel):
    exercise_index: int = Field(ge=0)
    exercise_name: str = Field(max_length=300)
    result: str | None = Field(default=None, max_length=1000)
    # Strukturalne serie (opcjonalne, obok/zamiast tekstowego wyniku).
    sets: list[WorkoutSetIn] = Field(default=[], max_length=30)
    comment: str | None = Field(default=None, max_length=1000)
    file_id: str | None = None
    # Cardio (0.73.0): wpis bez serii — czas, RPE (CR10 1–10), tętno średnie
    # (opcjonalnie), dystans, urządzenie wybrane w dniu treningu.
    duration_min: int | None = Field(default=None, ge=1, le=600)
    avg_hr: int | None = Field(default=None, ge=30, le=230)
    rpe: int | None = Field(default=None, ge=1, le=10)
    distance_km: float | None = Field(default=None, ge=0, le=500)
    machine: str | None = Field(default=None, pattern="^(rowerek|bieznia|bieznia_skos|steper|wioslarz)$")


class WorkoutSessionIn(BaseModel):
    plan_version_id: str
    day_index: int = Field(ge=0)
    performed_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    status: str = Field(default="DONE", pattern="^(DONE|PARTIAL|SKIPPED)$")
    comment: str | None = Field(default=None, max_length=2000)
    pain_flag: bool = False
    pain_note: str | None = Field(default=None, max_length=2000)
    entries: list[WorkoutEntryIn] = []


class SupplementIn(BaseModel):
    """Pozycja suplementacji w planie żywieniowym.

    Trener personalny NIE jest lekarzem ani dietetykiem klinicznym: system
    wyłącznie PRZECHOWUJE zalecenie wprowadzone przez człowieka i wymaga
    jawnej proweniencji (`source`) — nigdy sam nie dobiera preparatu ani
    dawki. Pola `purpose`, `dose` i `timing` są obowiązkowe, żeby w planie
    nie lądowała naga nazwa preparatu bez celu i sposobu przyjmowania."""

    name: str = Field(min_length=1, max_length=200)
    dose: str = Field(min_length=1, max_length=120)
    timing: str = Field(min_length=1, max_length=200)
    purpose: str = Field(min_length=1, max_length=300)
    # Podstawa zalecenia: kto je wydał i na jakiej podstawie (np. „zalecenie
    # lekarza z 2026-07-12", „wynik badań", „konsultacja dietetyczna").
    source: str = Field(min_length=1, max_length=300)
    id: str | None = Field(default=None, max_length=40)
    form: str | None = Field(default=None, max_length=60)
    duration: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)
    # Deklaracja trenera, że preparat był konsultowany ze specjalistą.
    specialist_consulted: bool = False


class NutritionVersionIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    kcal: int | None = Field(default=None, ge=0, le=20000)
    protein_g: int | None = Field(default=None, ge=0, le=2000)
    fat_g: int | None = Field(default=None, ge=0, le=2000)
    carbs_g: int | None = Field(default=None, ge=0, le=4000)
    sections: list[dict] = []  # [{"title","body"}]
    meals: list[dict] = []  # [{"name","description","swaps"}]
    supplements: list[SupplementIn] = Field(default_factory=list, max_length=40)
    document_id: str | None = None


class NutritionCreateIn(BaseModel):
    client_id: str
    title: str = Field(min_length=1, max_length=300)
    version: NutritionVersionIn


class SupplementReminderIn(BaseModel):
    """Prośba o przypomnienie dla JEDNEJ pozycji suplementacji. Dawka
    i sposób przyjmowania są brane z planu (po nazwie) — tutaj wskazujemy
    tylko, o której i w jakie dni przypominać."""

    name: str = Field(min_length=1, max_length=200)
    time_of_day: str = Field(pattern=r"^\d{2}:\d{2}$")
    days_of_week: str = Field(default="1,2,3,4,5,6,7", max_length=30)


class SupplementRemindersIn(BaseModel):
    entries: list[SupplementReminderIn] = Field(min_length=1, max_length=40)


class ScheduleItemIn(BaseModel):
    client_id: str
    name: str = Field(min_length=1, max_length=300)
    category: str = Field(
        pattern="^(TRENING|POSILEK|NAWODNIENIE|REGENERACJA|SUPLEMENT|POMIAR|RAPORT|PLATNOSC|INNE)$"
    )
    time_of_day: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    days_of_week: str = Field(default="1,2,3,4,5,6,7", max_length=30)
    instruction: str | None = Field(default=None, max_length=2000)
    start_date: str | None = None
    end_date: str | None = None
    author_note: str | None = Field(default=None, max_length=2000)


# Subiektywne skale raportu tygodniowego (1-5).
CHECKIN_SCALE_KEYS = (
    "diet_adherence", "energy", "sleep", "hunger", "stress", "recovery",
)

# Stany odpowiedzi na pytanie skalowe — rozróżnialne w modelu danych:
# * ANSWERED        — świadomie wybrana wartość 1-5 (w tym neutralne 3),
# * SKIPPED         — świadome pominięcie pytania (bez wartości),
# * NOT_APPLICABLE  — pytanie nie dotyczy tego tygodnia (bez wartości),
# * brak klucza     — brak odpowiedzi (NO_ANSWER; także wszystkie raporty
#                     sprzed wprowadzenia scale_states — bez reinterpretacji).
CHECKIN_SCALE_STATES = ("ANSWERED", "SKIPPED", "NOT_APPLICABLE")


class CheckinPhotoIn(BaseModel):
    """Zdjęcie raportu: plik + typ ujęcia + kolejność wybrana przez klienta."""

    file_id: str = Field(min_length=1, max_length=40)
    pose: str | None = Field(default=None, pattern="^(PRZOD|BOK|TYL|INNE)$")
    position: int | None = Field(default=None, ge=0, le=100)


class CheckinIn(BaseModel):
    week_start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    weight_kg: float | None = Field(default=None, ge=0, le=500)
    measurements: dict[str, float] = {}
    trainings_done: int | None = Field(default=None, ge=0, le=21)
    diet_adherence: int | None = Field(default=None, ge=1, le=5)
    energy: int | None = Field(default=None, ge=1, le=5)
    sleep: int | None = Field(default=None, ge=1, le=5)
    hunger: int | None = Field(default=None, ge=1, le=5)
    stress: int | None = Field(default=None, ge=1, le=5)
    recovery: int | None = Field(default=None, ge=1, le=5)
    # Stan każdej odpowiedzi skalowej (patrz CHECKIN_SCALE_STATES).
    # None = klient bez rozróżniania stanów (stare wersje formularza) —
    # wartości interpretowane jak dotychczas, bez oznaczenia świadomości.
    scale_states: dict[str, str] | None = None
    pain_note: str | None = Field(default=None, max_length=2000)
    comment: str | None = Field(default=None, max_length=5000)
    questions: str | None = Field(default=None, max_length=5000)
    photo_ids: list[str] = []
    # Nowy kształt zdjęć (typ ujęcia + kolejność); photo_ids zostaje dla
    # kompatybilności wstecznej.
    photos: list[CheckinPhotoIn] = []
    # Zadeklarowana liczba zdjęć raportu: mniej zapisanych = raport jawnie
    # CZĘŚCIOWY (dokończenie przez POST /checkins/{id}/photos).
    photos_expected: int | None = Field(default=None, ge=0, le=50)
    # Klucz idempotencji: powtórka żądania (double-click, retry po utracie
    # odpowiedzi) zwraca zapisany wynik zamiast tworzyć rewizję.
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)

    @model_validator(mode="after")
    def _validate_scale_states(self) -> CheckinIn:
        """Spójność wartości skal ze stanami odpowiedzi. Reguły działają
        tylko przy podanym scale_states — stare klienty (bez pola) wysyłają
        wartości jak dotychczas."""
        if self.scale_states is None:
            return self
        for key, state in self.scale_states.items():
            if key not in CHECKIN_SCALE_KEYS:
                raise ValueError(f"Nieznane pytanie skalowe: {key}")
            if state not in CHECKIN_SCALE_STATES:
                raise ValueError(f"Nieznany stan odpowiedzi: {state}")
            value = getattr(self, key)
            if state == "ANSWERED" and value is None:
                raise ValueError(f"Odpowiedź ANSWERED wymaga wartości 1-5: {key}")
            if state in ("SKIPPED", "NOT_APPLICABLE") and value is not None:
                raise ValueError(
                    f"Pominięte pytanie nie może mieć wartości: {key}"
                )
        for key in CHECKIN_SCALE_KEYS:
            if getattr(self, key) is not None and key not in self.scale_states:
                raise ValueError(
                    f"Wartość skali bez zadeklarowanego stanu odpowiedzi: {key}"
                )
        return self


class CheckinPhotosAttachIn(BaseModel):
    """Dokończenie częściowego raportu: dopięcie zapisanych zdjęć i/lub
    świadome zamknięcie deklaracji (set_expected) bez brakujących plików."""

    photos: list[CheckinPhotoIn] = []
    set_expected: int | None = Field(default=None, ge=0, le=50)


class CheckinReviewIn(BaseModel):
    coach_response: str = Field(min_length=1, max_length=10000)
    # Ocena RAPORTU (kompletność/jakość zapisu), nie oceną osoby — opcjonalna.
    rating: int | None = Field(default=None, ge=1, le=5)


class MeasurementIn(BaseModel):
    kind: str = Field(min_length=1, max_length=120)
    value: float
    unit: str = Field(default="kg", max_length=30)
    measured_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class MetricDefinitionIn(BaseModel):
    client_id: str
    name: str = Field(min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=30)


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=10000)
    file_id: str | None = None
    # Identyfikator nadany przez urządzenie nadawcy (np. UUID) — ponowienie
    # tego samego żądania po utracie sieci nie tworzy duplikatu wiadomości.
    client_msg_id: str | None = Field(
        default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )


class PaymentScheduleIn(BaseModel):
    client_id: str
    package_name: str = Field(min_length=1, max_length=200)
    amount_cents: int = Field(gt=0)
    currency: str = Field(default="PLN", max_length=10)
    period: str = Field(default="MONTHLY", pattern="^(MONTHLY|WEEKLY|ONE_OFF)$")
    first_due_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    external_link: str | None = Field(default=None, max_length=500)


class PaymentStatusIn(BaseModel):
    """Ogólna zmiana statusu należności — WYŁĄCZNIE statusy administracyjne
    (payment_state.ADMINISTRATIVE_TARGETS). Statusy pieniężne (PAID,
    REFUNDED, ...) mają dedykowane endpointy rejestrujące transakcję —
    frontend nie może dowolnie ustawić „opłacona"."""

    status: str = Field(pattern="^(PENDING|OVERDUE|CANCELLED)$")
    note: str | None = Field(default=None, max_length=1000)


class PaymentMarkPaidIn(BaseModel):
    """Ręczne oznaczenie „opłacona": tworzy transakcję MANUAL_PAYMENT
    (kto/kiedy widoczne w UI) + przejście statusu. document_ref to numer
    dokumentu zewnętrznego (faktura/przelew) — bez generatora faktur."""

    amount_cents: int | None = Field(default=None, gt=0)  # domyślnie kwota należności
    currency: str | None = Field(default=None, max_length=10)
    note: str | None = Field(default=None, max_length=1000)
    document_ref: str | None = Field(default=None, max_length=120)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


class PaymentRefundIn(BaseModel):
    """Zwrot (pełny lub częściowy) — zawsze w groszach, w walucie należności."""

    amount_cents: int = Field(gt=0)
    currency: str | None = Field(default=None, max_length=10)
    note: str | None = Field(default=None, max_length=1000)
    document_ref: str | None = Field(default=None, max_length=120)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


class PaymentAdjustIn(BaseModel):
    """Korekta księgowa (dodatnia lub ujemna, nigdy 0) — nowy wpis,
    nie edycja; wymaga powodu."""

    amount_cents: int
    currency: str | None = Field(default=None, max_length=10)
    reason: str = Field(min_length=1, max_length=1000)
    document_ref: str | None = Field(default=None, max_length=120)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)

    @model_validator(mode="after")
    def _nonzero(self) -> PaymentAdjustIn:
        if self.amount_cents == 0:
            raise ValueError("Korekta nie może wynosić 0")
        return self


class PaymentReverseIn(BaseModel):
    """Korekta odwracająca omyłkową transakcję — ślad zostaje (append-only)."""

    reason: str = Field(min_length=1, max_length=1000)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


class ReminderIn(BaseModel):
    client_id: str
    text: str = Field(min_length=1, max_length=1000)
    due_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class RelationshipIn(BaseModel):
    """Zaproszenie klienta: wyłącznie niezbędne dane (e-mail + imię).
    Hasła nie podaje nikt poza samym klientem — konto aktywuje jednorazowy
    link (POST /api/auth/activate)."""

    client_email: EmailStr
    client_name: str = Field(min_length=1, max_length=200)
    #: Jak doręczyć link aktywacyjny. "email" (domyślnie, zachowanie sprzed
    #: 0.79.0) wysyła wiadomość; "link" NIE wysyła nic i zwraca link
    #: trenerowi do przekazania własną drogą — bo nie każdy klient odbiera
    #: pocztę, którą podał, a trener i tak jest tu osobą zapraszającą.
    delivery: Literal["email", "link"] = "email"


class InvitationDeliveryIn(BaseModel):
    """Sposób doręczenia przy ponownym wysłaniu zaproszenia."""

    delivery: Literal["email", "link"] = "email"


class ActivationInspectIn(BaseModel):
    token: str = Field(min_length=16, max_length=200)


class ActivateAccountIn(BaseModel):
    token: str = Field(min_length=16, max_length=200)
    password: str = Field(min_length=10, max_length=200)


class PasswordResetRequestIn(BaseModel):
    email: EmailStr


class PasswordResetConfirmIn(BaseModel):
    token: str = Field(min_length=16, max_length=200)
    new_password: str = Field(min_length=10, max_length=200)


class MfaVerifyIn(BaseModel):
    """Drugi krok logowania: token wyzwania + kod TOTP (6 cyfr) albo kod
    odzyskiwania (XXXXX-XXXXX)."""

    mfa_token: str = Field(min_length=16, max_length=200)
    code: str = Field(min_length=6, max_length=20)


class MfaCodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class ConsentGrantIn(BaseModel):
    """Udzielenie zgody JEDNEJ kategorii z katalogu (consent_catalog).
    Cel/zakres/wrażliwość/podstawa prawna wynikają z katalogu — klient
    wskazuje kategorię i (dla kategorii trenerskich) odbiorcę."""

    category: str = Field(min_length=1, max_length=40)
    grantee_id: str | None = None  # wymagane dla kategorii trenerskich
    actions: str = Field(default="read,write", max_length=200)


class ConsentDeclineIn(BaseModel):
    """Jawna odmowa zgody OPCJONALNEJ (zapisywana z historią)."""

    category: str = Field(min_length=1, max_length=40)
    grantee_id: str | None = None


class DeletionRequestIn(BaseModel):
    password: str
    confirm: str = Field(pattern="^USUŃ MOJE DANE$")


class GoalStatusIn(BaseModel):
    status: str = Field(pattern="^(ACTIVE|DONE|DROPPED)$")


class ScheduleCompletionIn(BaseModel):
    completed_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    status: str = Field(default="DONE", pattern="^(DONE|SKIPPED)$")
    note: str | None = Field(default=None, max_length=1000)


class ObservationIn(BaseModel):
    occurred_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    schedule_item_id: str | None = None
    category: str = Field(pattern="^(SAMOPOCZUCIE|OBJAW|REAKCJA|INNE)$")
    severity: str = Field(default="INFO", pattern="^(INFO|NIEPOKOJACE)$")
    text: str = Field(min_length=1, max_length=5000)


class NutritionLogIn(BaseModel):
    logged_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    kcal: int | None = Field(default=None, ge=0, le=20000)
    protein_g: int | None = Field(default=None, ge=0, le=2000)
    fat_g: int | None = Field(default=None, ge=0, le=2000)
    carbs_g: int | None = Field(default=None, ge=0, le=4000)
    water_l: float | None = Field(default=None, ge=0, le=20)
    note: str | None = Field(default=None, max_length=1000)


class KnowledgeItemIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    category: str = Field(default="Inne", max_length=80)
    body: str | None = Field(default=None, max_length=20000)
    external_url: str | None = Field(default=None, max_length=500)
    file_id: str | None = None
    pinned: bool = False


class DocumentIn(BaseModel):
    client_id: str
    file_id: str
    title: str = Field(min_length=1, max_length=300)
    category: str = Field(default="INNE", pattern="^(DIETA|PLAN|WYNIKI|INNE)$")


class ExerciseLibraryItemIn(BaseModel):
    """Wejście edytora bazy ćwiczeń. Pola rozszerzonego opisu są
    opcjonalne — stare ćwiczenia (tylko `how_to`/`benefit`) nadal
    zapisują się i wyświetlają bez zmian."""

    name: str = Field(min_length=1, max_length=300)
    muscle_group: str = Field(
        pattern="^(NOGI|PLECY|KLATKA|BARKI|RECE|BRZUCH|CALE_CIALO|MOBILNOSC|CARDIO|INNE)$"
    )
    how_to: str = Field(min_length=1, max_length=5000)
    benefit: str | None = Field(default=None, max_length=2000)
    equipment: str | None = Field(default=None, max_length=200)
    video_url: str | None = Field(default=None, max_length=500)
    muscles_primary: list[str] = Field(default_factory=list, max_length=12)
    muscles_secondary: list[str] = Field(default_factory=list, max_length=12)
    level: str | None = None
    pattern: str | None = None
    steps: list[str] = Field(default_factory=list, max_length=12)
    mistakes: list[str] = Field(default_factory=list, max_length=12)
    cues: list[str] = Field(default_factory=list, max_length=8)
    safety: str | None = Field(default=None, max_length=2000)
    easier: str | None = Field(default=None, max_length=1000)
    harder: str | None = Field(default=None, max_length=1000)
    tempo_hint: str | None = Field(default=None, max_length=200)
    breathing: str | None = Field(default=None, max_length=400)
    # Proweniencja (migracja nr 22). Pominięte = NULL, czyli „nie wiemy” —
    # nie podstawiamy MANUAL za trenera, który nic nie zadeklarował.
    source_kind: str | None = None
    source_engine: str | None = None
    # Import biblioteki (migracja nr 24). `review_reason` jest edytowalne,
    # bo trener musi móc je zdjąć, gdy opisze ćwiczenie po swojemu.
    name_en: str | None = Field(default=None, max_length=300)
    tags: list[str] = Field(default_factory=list, max_length=12)
    source_ref: str | None = Field(default=None, max_length=200)
    review_reason: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _check_dictionaries(self):
        unknown = validate_muscle_keys(
            [*self.muscles_primary, *self.muscles_secondary]
        )
        if unknown:
            raise ValueError(
                "Nieznane partie mięśniowe: " + ", ".join(sorted(set(unknown)))
            )
        if self.level is not None and self.level not in EXERCISE_LEVELS:
            raise ValueError(f"Nieznany poziom: {self.level}")
        if self.pattern is not None and self.pattern not in MOVEMENT_PATTERNS:
            raise ValueError(f"Nieznany wzorzec ruchu: {self.pattern}")
        if self.source_kind is not None and self.source_kind not in SOURCE_KINDS:
            raise ValueError(f"Nieznane źródło wpisu: {self.source_kind}")
        if self.source_engine is not None and self.source_engine not in PARSER_ENGINES:
            raise ValueError(f"Nieznany silnik: {self.source_engine}")
        if self.source_engine is not None and self.source_kind not in (
            "TEXT_PARSED", "AI_ASSISTED"
        ):
            # Silnik bez źródła (przy wpisie ręcznym albo przy imporcie
            # gotowej biblioteki) byłby proweniencją, która nie trzyma się
            # kupy — import niczego nie „czyta”, tylko przepisuje.
            raise ValueError("Silnik można podać wyłącznie dla wpisu z opisu")
        for label, values, limit in (
            ("kroków techniki", self.steps, 600),
            ("błędów", self.mistakes, 400),
            ("wskazówek", self.cues, 300),
            ("tagów", self.tags, 60),
        ):
            for value in values:
                if not value.strip():
                    raise ValueError(f"Pusta pozycja na liście {label}")
                if len(value) > limit:
                    raise ValueError(f"Za długa pozycja na liście {label}")
        return self


class ExerciseDescriptionIn(BaseModel):
    """Wklejony opis ćwiczenia do przeczytania („Uzupełnij z opisu”).

    Endpoint niczego nie zapisuje — zwraca propozycję pól, którą trener
    ogląda, poprawia i dopiero potem zapisuje zwykłym zapisem ćwiczenia."""

    description: str = Field(min_length=1, max_length=PARSER_MAX_INPUT_CHARS)


class FoodProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    category: str = Field(default="Inne", max_length=80)
    kcal_100g: float = Field(ge=0, le=1000)
    protein_100g: float = Field(ge=0, le=110)
    fat_100g: float = Field(ge=0, le=110)
    carbs_100g: float = Field(ge=0, le=110)
    default_portion_g: float | None = Field(default=None, ge=0, le=5000)
    # Pola z migracji nr 18 — wszystkie opcjonalne; pominięcie ich w żądaniu
    # zachowuje zachowanie sprzed rozbudowy katalogu (zgodność wsteczna).
    fiber_100g: float | None = Field(default=None, ge=0, le=110)
    unit_name: str | None = Field(default=None, max_length=60)
    unit_grams: float | None = Field(default=None, gt=0, le=5000)
    source: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=300)


class OcrTaskIn(BaseModel):
    """Zlecenie przepisania tekstu ze zdjęcia.

    `client_id` podaje trener, gdy zdjęcie dotyczy danych klienta (wtedy
    podmiotem danych i właścicielem wyniku jest klient). `document_id`
    dotyczy wyłącznie zastosowania DOKUMENT (tekst przy skanie)."""

    file_id: str = Field(min_length=1, max_length=40)
    purpose: str = Field(pattern="^(PRODUKT|PLAN|DOKUMENT)$")
    client_id: str | None = Field(default=None, max_length=40)
    document_id: str | None = Field(default=None, max_length=40)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


class OcrApproveIn(BaseModel):
    """Zatwierdzenie propozycji przez CZŁOWIEKA — dopiero tu cokolwiek
    powstaje. `product` dla etykiety produktu, `text` dla skanu dokumentu;
    zastosowanie PLAN nie zapisuje nic po stronie serwera (tekst trafia do
    edytora planu/diety i zapisuje go dopiero trener jako wersję planu)."""

    product: FoodProductIn | None = None
    text: str | None = Field(default=None, max_length=20000)


class AssistantTaskIn(BaseModel):
    """Zlecenie zadania asystenta trenera.

    `task_key` musi być kluczem z rejestru (`coach_assistant.REGISTRY`);
    `input` waliduje dopiero schemat tego zadania — tutaj jest surowym
    słownikiem, żeby dołożenie kolejnego zadania nie wymagało zmiany tej
    klasy. `idempotency_key` chroni przed podwójnym kliknięciem: powtórka
    zwraca to samo zadanie, nie tworzy drugiego."""

    task_key: str = Field(min_length=1, max_length=40)
    input: dict = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


class AssistantAppliedIn(BaseModel):
    """Potwierdzenie trenera, że wstawił propozycję do planu — TU zapisuje
    się proweniencja. Sam zapis planu idzie zwykłą, wersjonowaną ścieżką
    (`POST /api/plans...`), a nie tym endpointem."""

    plan_id: str | None = Field(default=None, max_length=40)
    version_no: int | None = Field(default=None, ge=1, le=100000)
    note: str | None = Field(default=None, max_length=500)


class PortionCalcIn(BaseModel):
    """Kalkulator porcji: gramy ALBO liczba sztuk (jednostka produktu).
    Podanie obu naraz jest błędem — wynik ma być jednoznaczny."""

    product_id: str = Field(min_length=1, max_length=40)
    grams: float | None = Field(default=None, ge=0, le=10000)
    units: float | None = Field(default=None, ge=0, le=100)


class DietWizardIn(BaseModel):
    """Wejście kreatora diety: cel kcal + PROCENTOWY rozkład makro,
    liczba posiłków dziennie, liczba dni (dzień albo tydzień), preferencje
    i budżet czasu na posiłek. Wynik to deterministyczna, regułowa
    propozycja z całego aktywnego katalogu trenera — „propose-only":
    plan powstaje dopiero świadomym działaniem trenera (POST /nutrition)."""

    target_kcal: int = Field(ge=800, le=8000)
    protein_percent: int = Field(ge=5, le=60)
    fat_percent: int = Field(ge=10, le=60)
    carbs_percent: int = Field(ge=5, le=75)
    meals_per_day: int = Field(default=3, ge=2, le=6)
    days: int = Field(default=1, ge=1, le=7)
    excluded_categories: list[str] = Field(default_factory=list, max_length=16)
    excluded_product_ids: list[str] = Field(default_factory=list, max_length=100)
    preferred_product_ids: list[str] = Field(default_factory=list, max_length=40)
    max_prep_minutes: int | None = Field(default=None, ge=5, le=180)

    @model_validator(mode="after")
    def _suma_procentow(self) -> DietWizardIn:
        suma = self.protein_percent + self.fat_percent + self.carbs_percent
        if not 99 <= suma <= 101:
            raise ValueError(
                f"Rozkład makro musi sumować się do 100% (jest {suma}%)."
            )
        return self


class DietSuggestionIn(BaseModel):
    """Wejście kompozytora diety: cel kcal/makro + katalog produktów
    WYBRANYCH PRZEZ TRENERA. Wynik to przejrzysta arytmetyka (podział celu
    na gramaturę), nigdy autonomiczna generacja diety przez AI — zgodnie z
    zasadą Human OS „propose-only”, plan nadal wymaga ręcznego wpisania
    przez trenera do NutritionPlanVersion."""

    target_kcal: int = Field(ge=0, le=20000)
    target_protein_g: int = Field(default=0, ge=0, le=2000)
    target_fat_g: int = Field(default=0, ge=0, le=2000)
    target_carbs_g: int = Field(default=0, ge=0, le=4000)
    product_ids: list[str] = Field(min_length=1, max_length=40)


# --- Próby na sobie (KuSobieOS 0.81.0) -------------------------------------
#
# Słownik wartości (klasa próby, rodzaj metryki, źródło pomiaru, waga
# zdarzenia, kod wyniku, jakość punktu odniesienia) należy do Core i jest tu
# wypisany jako `Literal` WYŁĄCZNIE po to, by zły napis odpadł na granicy z
# czytelnym komunikatem, zamiast lecieć w głąb i wywalić się na enumie.
# Jedynym źródłem prawdy pozostaje `hos_engine.experiment_engine`, a test
# `test_slownik_schematow_zgadza_sie_z_core` pilnuje, żeby te listy nie
# rozjechały się z silnikiem.


class MetrykaProbyIn(BaseModel):
    """Metryka próby. OUTCOME to to, co sprawdzasz; GUARD pilnuje szkody i
    MUSI mieć próg — inaczej nie ma czego pilnować (bramkę trzyma serwis)."""

    name: str = Field(min_length=1, max_length=120)
    kind: Literal["OUTCOME", "PROCESS", "GUARD"]
    unit: str = Field(default="", max_length=20)
    stop_threshold: float | None = None


class TestNadrzednyIn(BaseModel):
    """Osiem odpowiedzi bramki wyjaśnialności. Każda musi być niepusta —
    Core odmawia startu przy brakach, a człowiek pisze je ZANIM zobaczy
    wynik, więc stają się też treścią „Dlaczego?”."""

    what_it_tests: str = Field(min_length=1, max_length=600)
    why_protocol_admissible: str = Field(min_length=1, max_length=600)
    baseline_reference: str = Field(min_length=1, max_length=600)
    what_is_measured: str = Field(min_length=1, max_length=600)
    how_harm_is_recognized: str = Field(min_length=1, max_length=600)
    when_to_stop: str = Field(min_length=1, max_length=600)
    confounding_factors: str = Field(min_length=1, max_length=600)
    decision_enabled: str = Field(min_length=1, max_length=600)


class ProbaIn(BaseModel):
    """Szkic próby. XP-8 jest w słowniku Core niedopuszczalna i Core odrzuca
    ją przy starcie — nie wycinamy jej tutaj, żeby odmowa padła z jednego
    miejsca i z jego uzasadnieniem."""

    pytanie: str = Field(min_length=3, max_length=400)
    hipoteza: str = Field(min_length=3, max_length=600)
    kierunek: str = Field(min_length=1, max_length=120)
    horyzont_dni: int = Field(ge=1, le=365)
    protokol_opis: str = Field(min_length=3, max_length=2000)
    czas_dni: int = Field(ge=1, le=365)
    reguly_stopu: list[str] = Field(default=[], max_length=10)
    metryki: list[MetrykaProbyIn] = Field(min_length=1, max_length=8)
    test_nadrzedny: TestNadrzednyIn
    klasa: Literal["XP-0", "XP-1", "XP-2", "XP-3", "XP-4", "XP-5", "XP-6", "XP-7", "XP-8"]
    dziedzina: str = Field(default="body", max_length=40)


class PunktOdniesieniaIn(BaseModel):
    jakosc: Literal["BL0", "BL1", "BL2", "BL3", "BL4", "BL5"]


class PomiarProbyIn(BaseModel):
    metric_id: str = Field(min_length=1, max_length=40)
    dzien: int = Field(ge=0, le=365)
    wartosc: float
    zrodlo: Literal["SELF_REPORT", "DEVICE", "LAB", "MODEL_PREDICTION", "EXPERT"] = "SELF_REPORT"


class ZdarzenieProbyIn(BaseModel):
    waga: Literal["SE0", "SE1", "SE2", "SE3", "SE4"]
    opis: str = Field(min_length=1, max_length=1000)
    dzien: int = Field(ge=0, le=365)


class ZakonczenieProbyIn(BaseModel):
    """`powod_nierozstrzygniecia` jest jedynym przełącznikiem między wynikiem
    rozstrzygniętym i nierozstrzygniętym — jego podanie kieruje próbę do
    stanu INCONCLUSIVE. „Nierozstrzygnięte" nie jest porażką i nic nie
    zachęca do przedłużania pomiarów, żeby „wyszło"."""

    kod: Literal["R+", "R?+", "R0", "R?0", "R-", "R±", "RL", "RW"]
    podsumowanie: str = Field(min_length=1, max_length=2000)
    powod_nierozstrzygniecia: str | None = Field(default=None, max_length=600)


# --- Model siebie (KuSobieOS 0.81.0) --------------------------------------


class DeklaracjaIn(BaseModel):
    """To, co człowiek o sobie mówi. `tresc` jest dowolna (liczba, napis,
    obiekt), bo model siebie nie narzuca kształtu temu, co ktoś o sobie wie."""

    temat: str = Field(min_length=1, max_length=120)
    tresc: Any


class UstalenieZProbyIn(BaseModel):
    """Ustalenie z ZAKOŃCZONEJ próby — zapisze się jako pomiar, nie jako
    deklaracja, i poniesie odnośnik do tej próby."""

    proba_id: str = Field(min_length=1, max_length=40)
    temat: str = Field(min_length=1, max_length=120)
    tresc: Any


class HipotezaIn(BaseModel):
    """Hipoteza MUSI wskazać, na czym się opiera — Core odrzuca bezpodstawną.
    `pewnosc` jest liczbą 0–1 dla Core, ale interfejsowi oddajemy wyłącznie
    pasmo (niskie/średnie/wysokie): „0,87" udaje precyzję, której nie ma."""

    temat: str = Field(min_length=1, max_length=120)
    tresc: Any
    pewnosc: float = Field(ge=0.0, le=1.0)
    opiera_sie_na: list[str] = Field(min_length=1, max_length=20)
    alternatywy: list[str] = Field(default=[], max_length=10)


class PoprawkaIn(BaseModel):
    tresc: Any


class RozstrzygniecieNapieciaIn(BaseModel):
    rozstrzygniecie: str = Field(min_length=1, max_length=1000)
