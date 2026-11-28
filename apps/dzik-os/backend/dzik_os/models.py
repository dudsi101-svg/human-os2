from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def new_id(prefix: str) -> str:
    """Stabilne identyfikatory w konwencji Human OS: HOS-<PREFIX>-<hex12>.
    (Ten sam format co hos_engine.security_identity / hub_entity_registry.)"""
    return f"HOS-{prefix}-" + uuid.uuid4().hex[:12].upper()


def now_iso() -> str:
    """Dokładny MOMENT zdarzenia (created_at/updated_at/paid_at/read_at,
    audyt): zawsze pełny timestamp UTC; do strefy lokalnej przeliczany
    dopiero przy prezentacji. Dat kalendarzowych (YYYY-MM-DD) nigdy nie
    wyliczać z UTC — patrz dzik_os/dates.py (local_today)."""
    return datetime.now(UTC).isoformat()


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(200))
    # Tożsamość Human OS (AXIS A: rodzaj podmiotu). Rola uprawnień to osobna
    # oś (RoleGrant) — nie utożsamiamy typu tożsamości z rolą.
    identity_id: Mapped[str] = mapped_column(String(40), unique=True)
    # PENDING = konto z zaproszenia, czeka na aktywację (klient sam ustawia
    # hasło); ACTIVE / SUSPENDED / DELETED jak dotąd. PENDING nie może się
    # zalogować (login filtruje status == ACTIVE).
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    last_login_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    anonymized_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Konto założone przez trenera z hasłem startowym musi je zmienić przy
    # pierwszym logowaniu (egzekwowane w security.current_user). Historyczny
    # przepływ — nowe konta powstają z zaproszenia (bez hasła startowego).
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    # MFA (TOTP, RFC 6238). Sekret jest potrzebny serwerowi do weryfikacji
    # kodów, więc nie może być hashem; nigdy nie trafia do logów, audytu ani
    # odpowiedzi API (poza jednorazowym zwrotem przy konfiguracji).
    # totp_confirmed_at != NULL oznacza aktywne MFA; totp_last_counter to
    # licznik ostatnio zaakceptowanego okna (ochrona przed replayem kodu).
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    totp_confirmed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    totp_last_counter: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Strefa czasowa użytkownika (IANA, np. "Europe/Warsaw"). NULL = strefa
    # aplikacji (DZIK_TZ). Odczytywana przez dates.tz_for_user() — steruje
    # datami kalendarzowymi i porami przypomnień (migracja nr 14).
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Znacznik obejrzenia okna powitalnego (0.70.0): data pierwszego zamknięcia
    # dwuetapowego samouczka („Pomiń na razie” albo „Rozumiem, zaczynajmy”).
    # NULL = jeszcze nie pokazane. Trzymany na serwerze, żeby działał między
    # urządzeniami; znacznik interfejsu jak last_login_at — nie wchodzi do
    # eksportu danych (migracja nr 37).
    welcome_seen_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class RoleGrant(Base):
    """Domenowe role uprawnień (COACH/CLIENT/ADMIN) — wzorowane na
    hos_engine.authority.RoleGrant: nadanie jest jawne, ograniczone zakresem,
    odwoływalne i nigdy nie jest cichym flipem stanu."""

    __tablename__ = "role_grants"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # COACH / CLIENT / ADMIN
    scope: Mapped[str] = mapped_column(String(100), default="*")
    issued_by: Mapped[str] = mapped_column(String(40))
    valid_from: Mapped[str] = mapped_column(String(40), default=now_iso)
    valid_to: Mapped[str | None] = mapped_column(String(40), nullable=True)
    revoked_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class AuthSession(Base):
    """Sesja uwierzytelnienia. Serwer przechowuje WYŁĄCZNIE hash SHA-256
    tokenu (token_hash) — sam token zna tylko klient; wyciek bazy nie
    pozwala przejąć sesji. Unieważnienie = revoked_at (append-only,
    wiersz nigdy nie jest usuwany)."""

    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    expires_at: Mapped[str] = mapped_column(String(40))
    revoked_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Ostatnie użycie tokenu (rozdzielczość ~5 min — patrz security.current_user);
    # pokazywane na ekranie aktywnych sesji.
    last_used_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ClientInvitation(Base):
    """Zaproszenie do aktywacji konta klienta. Serwer przechowuje WYŁĄCZNIE
    hash SHA-256 tokenu aktywacyjnego (jak AuthSession.token_hash) — sam
    token istnieje tylko w linku przekazanym klientowi. Jednorazowe
    (used_at), anulowalne (cancelled_at), z terminem ważności; nowe
    zaproszenie unieważnia poprzednie aktywne (bez mnożenia tokenów)."""

    __tablename__ = "client_invitations"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    email: Mapped[str] = mapped_column(String(255))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    expires_at: Mapped[str] = mapped_column(String(40))
    used_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    cancelled_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class PasswordResetToken(Base):
    """Token resetu hasła: tylko hash SHA-256, jednorazowy (used_at),
    krótki termin ważności; użycie unieważnia wszystkie sesje konta."""

    __tablename__ = "password_reset_tokens"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    expires_at: Mapped[str] = mapped_column(String(40))
    used_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class MfaRecoveryCode(Base):
    """Kod odzyskiwania MFA — przechowywany wyłącznie jako hash SHA-256;
    jednorazowy (used_at); regeneracja unieważnia wszystkie poprzednie."""

    __tablename__ = "mfa_recovery_codes"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    used_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class MfaChallenge(Base):
    """Krok pośredni logowania z MFA: poprawne hasło wydaje krótkotrwały
    token wyzwania (tu tylko jego hash SHA-256); dopiero poprawny kod TOTP
    lub kod odzyskiwania wymienia wyzwanie na pełną sesję. Jednorazowe."""

    __tablename__ = "mfa_challenges"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    expires_at: Mapped[str] = mapped_column(String(40))
    used_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class CoachClientRelationship(Base):
    __tablename__ = "coach_client_relationships"
    __table_args__ = (UniqueConstraint("coach_id", "client_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE/PAUSED/ENDED
    started_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    ended_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_by: Mapped[str] = mapped_column(String(40))


class ProfileField(Base):
    """Profil klienta jako pola z pełną proweniencją — każde pole ma źródło,
    autora, datę, wersję, cel przetwarzania i status aktualności.
    Append-only: nowa wartość = nowy wiersz z wyższą wersją (brak cichego
    nadpisywania)."""

    __tablename__ = "profile_fields"
    __table_args__ = (
        UniqueConstraint("client_id", "field_key", "version"),
        Index("ix_profile_current", "client_id", "field_key", "is_current"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    field_key: Mapped[str] = mapped_column(String(80))
    value: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(40))  # CLIENT_DECLARED / COACH_ENTERED / IMPORT
    author_id: Mapped[str] = mapped_column(String(40))
    purpose: Mapped[str] = mapped_column(String(120), default="coaching")
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class Goal(Base):
    __tablename__ = "goals"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    kind: Mapped[str] = mapped_column(String(20), default="MAIN")  # MAIN / SECONDARY
    target_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE/DONE/DROPPED
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    version: Mapped[int] = mapped_column(Integer, default=1)


class TrainingPlan(Base):
    __tablename__ = "training_plans"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=True
    )  # NULL => szablon trenera
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE/ARCHIVED
    current_version_no: Mapped[int] = mapped_column(Integer, default=0)
    is_template: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class TrainingPlanVersion(Base):
    """Wersje planu są niemutowalne. Nowa wersja wymaga powodu zmiany;
    poprzednie wersje pozostają dostępne (zasada Human OS: brak cichego
    nadpisywania, pełna historia)."""

    __tablename__ = "training_plan_versions"
    __table_args__ = (UniqueConstraint("plan_id", "version_no"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("training_plans.id"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    # Struktura dni/ćwiczeń: {"days": [{"name", "weekday", "exercises":
    # [{"name","sets","reps","weight","tempo","rest","comment","video_url"}]}]}
    content_json: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    # Pochodzenie kopii (0.58.0): z jakiego szablonu i jego wersji powstała
    # ta wersja. Kopia jest niezależna — to tylko zapis, skąd się wzięła.
    source_template_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_template_version_no: Mapped[int | None] = mapped_column(Integer, nullable=True)


class WorkoutSession(Base):
    __tablename__ = "workout_sessions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    plan_version_id: Mapped[str] = mapped_column(ForeignKey("training_plan_versions.id"))
    day_index: Mapped[int] = mapped_column(Integer)
    performed_on: Mapped[str] = mapped_column(String(40))  # YYYY-MM-DD
    status: Mapped[str] = mapped_column(String(20), default="DONE")  # DONE / PARTIAL / SKIPPED
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    pain_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    pain_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class WorkoutEntry(Base):
    __tablename__ = "workout_entries"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("workout_sessions.id"), index=True)
    exercise_index: Mapped[int] = mapped_column(Integer)
    exercise_name: Mapped[str] = mapped_column(String(300))
    result: Mapped[str | None] = mapped_column(Text, nullable=True)  # np. "3x8 @ 80kg"
    # Strukturalny zapis serii: [{"weight_kg": 80, "reps": 8}, ...] —
    # obok tekstowego `result` (kompatybilność wstecz); umożliwia wykresy
    # objętości i szacowanego 1RM bez parsowania tekstu.
    sets_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_id: Mapped[str | None] = mapped_column(ForeignKey("files.id"), nullable=True)
    # --- Cardio (migracja nr 39; wszystkie pola opcjonalne — wpisy siłowe
    # sprzed rundy mają NULL). Wpis cardio nie ma serii: czas, RPE (CR10),
    # tętno średnie (dana zdrowotna klienta o sobie), dystans i urządzenie
    # wybrane w dniu treningu. Rekordy osobiste pomijają te wpisy.
    duration_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_hr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rpe: Mapped[int | None] = mapped_column(Integer, nullable=True)
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    machine: Mapped[str | None] = mapped_column(String(40), nullable=True)


class NutritionPlan(Base):
    __tablename__ = "nutrition_plans"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")
    current_version_no: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class NutritionPlanVersion(Base):
    __tablename__ = "nutrition_plan_versions"
    __table_args__ = (UniqueConstraint("plan_id", "version_no"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("nutrition_plans.id"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    # {"kcal", "protein_g", "fat_g", "carbs_g", "sections":
    #  [{"title","body"}], "meals":[{"name","description","swaps"}]}
    content_json: Mapped[str] = mapped_column(Text)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"), nullable=True)
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    source_template_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_template_version_no: Mapped[int | None] = mapped_column(Integer, nullable=True)


class NutritionTemplate(Base):
    """Szablon diety trenera (0.54.0): roboczy snapshot BEZ wersjonowania —
    wersjonowanie (i cała historia) zaczyna się dopiero na planie klienta,
    do którego szablon jest kopiowany. Świadomie osobna tabela zamiast
    `NutritionPlan(client_id=NULL)`: zapytania kliencie pozostają nietknięte,
    a migracja jest czysto addytywna."""

    __tablename__ = "nutrition_templates"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    # Ta sama struktura co NutritionPlanVersion.content_json — kopiowanie
    # do klienta nie wymaga żadnej translacji.
    content_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ScheduleItem(Base):
    """Element harmonogramu. System wyłącznie przechowuje i przypomina plan
    świadomie wprowadzony przez człowieka (author_id + author_note) — nigdy
    nie dobiera ani nie zwiększa dawkowania (patrz docs/PERMISSIONS.md §5.5)."""

    __tablename__ = "schedule_items"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(30))  # TRENING/POSILEK/NAWODNIENIE/REGENERACJA/
    # SUPLEMENT/POMIAR/RAPORT/PLATNOSC/INNE
    time_of_day: Mapped[str | None] = mapped_column(String(20), nullable=True)  # "07:30"
    days_of_week: Mapped[str] = mapped_column(String(30), default="1,2,3,4,5,6,7")
    instruction: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    end_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    author_id: Mapped[str] = mapped_column(String(40))
    author_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE/PAUSED/ENDED
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    version: Mapped[int] = mapped_column(Integer, default=1)


class Reminder(Base):
    __tablename__ = "reminders"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    text: Mapped[str] = mapped_column(Text)
    due_date: Mapped[str] = mapped_column(String(40))
    created_by: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE/DONE/CANCELLED
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class WeeklyCheckin(Base):
    __tablename__ = "weekly_checkins"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    week_start: Mapped[str] = mapped_column(String(40))  # YYYY-MM-DD (poniedziałek)
    payload_json: Mapped[str] = mapped_column(Text)  # odpowiedzi formularza
    status: Mapped[str] = mapped_column(String(20), default="SUBMITTED")  # SUBMITTED/REVIEWED
    revision: Mapped[int] = mapped_column(Integer, default=1)
    submitted_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    coach_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reviewed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Ocena raportu przez trenera (1-5) — subiektywna notatka trenera o
    # jakości/kompletności RAPORTU, nie ocena wartości klienta jako osoby
    # (zasada Human OS: system nigdy nie rankinguje ludzi). Opcjonalna,
    # widoczna dla klienta obok odpowiedzi.
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Liczba zdjęć zadeklarowana przy wysyłce (migracja 12). Raport z
    # mniejszą liczbą zapisanych zdjęć jest jawnie CZĘŚCIOWY — stan widoczny
    # dla klienta i trenera, do dokończenia przez /checkins/{id}/photos.
    # NULL = raport sprzed migracji lub bez deklaracji (traktowany jako
    # kompletny — bez retroaktywnej reinterpretacji starych wierszy).
    photos_expected: Mapped[int | None] = mapped_column(Integer, nullable=True)


class IdempotencyKey(Base):
    """Klucz idempotencji operacji zapisu (migracja 12): powtórka żądania
    z tym samym kluczem (podwójne kliknięcie, retry po przerwaniu sieci)
    zwraca zapisany wynik zamiast tworzyć duplikat. request_hash chroni
    przed ponownym użyciem klucza z INNĄ treścią (jawny konflikt 409)."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("user_id", "operation", "idem_key"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    operation: Mapped[str] = mapped_column(String(80))
    idem_key: Mapped[str] = mapped_column(String(80))
    request_hash: Mapped[str] = mapped_column(String(64))
    response_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class CheckinRevision(Base):
    """Poprawki deklaracji klienta zachowują poprzednią treść (append-only)."""

    __tablename__ = "checkin_revisions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    checkin_id: Mapped[str] = mapped_column(ForeignKey("weekly_checkins.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class MetricDefinition(Base):
    __tablename__ = "metric_definitions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    unit: Mapped[str] = mapped_column(String(30))
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class Measurement(Base):
    __tablename__ = "measurements"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(120))  # weight/waist/chest/... lub metric_def id
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(30))
    measured_at: Mapped[str] = mapped_column(String(40))
    source: Mapped[str] = mapped_column(String(40), default="CLIENT_DECLARED")
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class StoredFile(Base):
    __tablename__ = "files"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_path: Mapped[str] = mapped_column(String(500))
    uploaded_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    deleted_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    file_id: Mapped[str] = mapped_column(ForeignKey("files.id"))
    title: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(40), default="INNE")  # DIETA/PLAN/WYNIKI/INNE
    uploaded_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")
    # Migracja nr 20 — tekst przepisany ze skanu (OCR), żeby dokument dało
    # się przeszukać. Zawsze zatwierdzony przez człowieka; oryginał pliku
    # pozostaje nietknięty. NULL = dokument bez przepisanego tekstu.
    ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_engine: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ocr_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ProgressPhoto(Base):
    __tablename__ = "progress_photos"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    file_id: Mapped[str] = mapped_column(ForeignKey("files.id"))
    checkin_id: Mapped[str | None] = mapped_column(ForeignKey("weekly_checkins.id"), nullable=True)
    taken_at: Mapped[str] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Typ ujęcia (PRZOD/BOK/TYL/INNE) i kolejność wybrana przez klienta
    # (migracja 12); NULL = zdjęcie historyczne bez deklaracji.
    pose: Mapped[str | None] = mapped_column(String(20), nullable=True)
    position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class MessageThread(Base):
    __tablename__ = "message_threads"
    __table_args__ = (UniqueConstraint("coach_id", "client_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class Message(Base):
    """Wiadomość w wątku. Statusy doręczenia (model: docs/WIADOMOSCI.md):
    wysłana = istnieje wiersz (created_at), dostarczona = delivered_at
    (urządzenie odbiorcy odebrało ją kanałem SSE lub przez GET wątku),
    przeczytana = read_at (odbiorca miał otwarty wątek). client_msg_id to
    identyfikator nadany przez urządzenie nadawcy — deduplikacja ponowień
    po utracie sieci (unikalny per wątek+autor, patrz migracja nr 13)."""

    __tablename__ = "messages"
    __table_args__ = (
        # Stabilna kolejność i kursor paginacji: (created_at, id).
        Index("ix_messages_thread_created", "thread_id", "created_at", "id"),
        Index(
            "ux_messages_thread_author_client_msg",
            "thread_id",
            "author_id",
            "client_msg_id",
            unique=True,
            sqlite_where=text("client_msg_id IS NOT NULL"),
            postgresql_where=text("client_msg_id IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    thread_id: Mapped[str] = mapped_column(ForeignKey("message_threads.id"), index=True)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    file_id: Mapped[str | None] = mapped_column(ForeignKey("files.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    delivered_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    read_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    client_msg_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class PaymentSchedule(Base):
    __tablename__ = "payment_schedules"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    package_name: Mapped[str] = mapped_column(String(200))
    amount_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(10), default="PLN")
    period: Mapped[str] = mapped_column(String(20), default="MONTHLY")  # MONTHLY/WEEKLY/ONE_OFF
    external_link: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class PaymentRecord(Base):
    """NALEŻNOŚĆ (okres rozliczeniowy) — "co się należy i na kiedy".
    Faktyczne przepływy pieniędzy to osobne, append-only wiersze
    PaymentTransaction; historia przejść statusu to PaymentStatusChange.
    Maszyna stanów: payment_state.ALLOWED_PAYMENT_TRANSITIONS
    (PLANNED/PENDING/IN_PROGRESS/PAID/OVERDUE/FAILED/CANCELLED/
    PARTIALLY_REFUNDED/REFUNDED); statusy sprzed migracji nr 15 są jej
    podzbiorem — patrz docs/PLATNOSCI.md."""

    __tablename__ = "payment_records"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    schedule_id: Mapped[str] = mapped_column(ForeignKey("payment_schedules.id"), index=True)
    due_date: Mapped[str] = mapped_column(String(40))
    amount_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(10), default="PLN")
    status: Mapped[str] = mapped_column(String(20), default="PENDING")
    paid_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    marked_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Moment ręcznego oznaczenia przez trenera (kto = marked_by) — widoczne
    # w UI obu stron (migracja nr 15; dla starych wierszy = paid_at).
    marked_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class PaymentTransaction(Base):
    """Zarejestrowany przepływ pieniędzy / korekta ewidencji — append-only
    (poprawka = nowy wiersz, cofnięcie omyłki = wiersz REVERSAL wskazujący
    reverses_transaction_id; NIC nie jest edytowane ani usuwane).
    document_ref to wyłącznie referencja dokumentu zewnętrznego (numer
    faktury/przelewu) — aplikacja nie generuje faktur."""

    __tablename__ = "payment_transactions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    record_id: Mapped[str] = mapped_column(ForeignKey("payment_records.id"), index=True)
    # MANUAL_PAYMENT (adnotacja ręczna trenera) / PROVIDER_PAYMENT
    # (przyszły operator) / REFUND / ADJUSTMENT (korekta księgowa) /
    # REVERSAL (korekta odwracająca inną transakcję).
    kind: Mapped[str] = mapped_column(String(30))
    # Grosze (int); ADJUSTMENT może być ujemna, pozostałe zawsze > 0.
    amount_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(10), default="PLN")
    document_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reverses_transaction_id: Mapped[str | None] = mapped_column(
        ForeignKey("payment_transactions.id"), nullable=True
    )
    # Ślad przyszłego operatora (NULL dla systemu ręcznego).
    provider: Mapped[str | None] = mapped_column(String(40), nullable=True)
    provider_event_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class PaymentStatusChange(Base):
    """Historia przejść statusu należności — append-only, per rekord
    (kto, kiedy, skąd-dokąd, powód, powiązana transakcja). Obok wpisu w
    łańcuchu audytu Human OS (Receipt) — ta tabela jest tanim, lokalnym
    widokiem historii dla UI."""

    __tablename__ = "payment_status_changes"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    record_id: Mapped[str] = mapped_column(ForeignKey("payment_records.id"), index=True)
    from_status: Mapped[str] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    transaction_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    changed_by: Mapped[str] = mapped_column(String(40))
    changed_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class PaymentAttempt(Base):
    """Próba płatności u operatora online (przygotowana architektura —
    system ręczny jej nie tworzy; wiersze powstają wyłącznie ze zdarzeń
    operatora, patrz payment_events.py)."""

    __tablename__ = "payment_attempts"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    record_id: Mapped[str] = mapped_column(ForeignKey("payment_records.id"), index=True)
    provider: Mapped[str] = mapped_column(String(40))
    provider_session_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="STARTED")
    # STARTED / SUCCEEDED / FAILED / EXPIRED
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class PaymentProviderEvent(Base):
    """Rejestr PRZETWORZONYCH zdarzeń webhook operatora — idempotencja
    (unikalny event_id per operator: powtórka = DUPLICATE bez skutków) i
    ochrona przed złą kolejnością (occurred_at starsze od ostatniego
    przetworzonego dla rekordu = STALE, bez cofania stanu). Zdarzenia z
    błędnym podpisem NIE trafiają do tej tabeli (niezweryfikowany
    event_id mógłby zapchać unikalność) — są tylko logowane i liczone."""

    __tablename__ = "payment_provider_events"
    __table_args__ = (UniqueConstraint("provider", "event_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    provider: Mapped[str] = mapped_column(String(40))
    event_id: Mapped[str] = mapped_column(String(120))
    event_type: Mapped[str] = mapped_column(String(60))
    record_id: Mapped[str | None] = mapped_column(String(40), index=True, nullable=True)
    payload_hash: Mapped[str] = mapped_column(String(64))
    occurred_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    received_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    outcome: Mapped[str] = mapped_column(String(30))  # PROCESSED / STALE / IGNORED
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class ScheduleCompletion(Base):
    """Odhaczenie elementu harmonogramu na dany dzień — adherencja
    (trening/posiłek/suplement/nawodnienie/regenerację itd.), nie tylko
    treningi. Jeden wpis na dzień na element (append przez unique);
    poprawka = nowy POST nadpisujący wiersz (idempotentne 'wykonane')."""

    __tablename__ = "schedule_completions"
    __table_args__ = (UniqueConstraint("schedule_item_id", "completed_on"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    schedule_item_id: Mapped[str] = mapped_column(ForeignKey("schedule_items.id"), index=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    completed_on: Mapped[str] = mapped_column(String(40))  # YYYY-MM-DD
    status: Mapped[str] = mapped_column(String(20), default="DONE")  # DONE / SKIPPED
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class Observation(Base):
    """Dziennik obserwacji klienta — samodzielne, dobrowolne zgłoszenie
    samopoczucia lub reakcji, opcjonalnie powiązane z elementem harmonogramu
    (np. suplementem lub posiłkiem). NIGDY nie jest diagnozą ani
    automatyczną analizą — wyłącznie deklaracja klienta (lub notatka
    trenera) do przeglądu przez człowieka. System tylko rejestruje i
    flaguje NIEPOKOJACE wpisy w panelu trenera; nie interpretuje ich."""

    __tablename__ = "observations"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    occurred_on: Mapped[str] = mapped_column(String(40))  # YYYY-MM-DD
    schedule_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("schedule_items.id"), nullable=True
    )
    category: Mapped[str] = mapped_column(String(30))  # SAMOPOCZUCIE/OBJAW/REAKCJA/INNE
    severity: Mapped[str] = mapped_column(String(20), default="INFO")  # INFO/NIEPOKOJACE
    text: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class DailyNutritionLog(Base):
    """Dzienny log realizacji diety (kalorie/makra/woda) — deklaracja
    klienta, osobna od statycznego celu w NutritionPlanVersion; pozwala
    porównać cel z realizacją w czasie."""

    __tablename__ = "daily_nutrition_logs"
    __table_args__ = (UniqueConstraint("client_id", "logged_on"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    logged_on: Mapped[str] = mapped_column(String(40))  # YYYY-MM-DD
    kcal: Mapped[int | None] = mapped_column(Integer, nullable=True)
    protein_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fat_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    carbs_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    water_l: Mapped[float | None] = mapped_column(Float, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class KnowledgeItem(Base):
    """Baza wiedzy trenera — materiały (artykuł, link, plik), którymi
    trener wspiera podopiecznych; treść dostarcza i za nią odpowiada
    trener (nie jest to porada medyczna systemu). Broadcast: widoczne dla
    wszystkich aktywnie prowadzonych klientów danego trenera — to
    własność trenera, nie dane konkretnego klienta, więc nie przechodzi
    przez resolve_client_access jak dane zdrowotne."""

    __tablename__ = "knowledge_items"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(80), default="Inne")
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_id: Mapped[str | None] = mapped_column(ForeignKey("files.id"), nullable=True)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE/ARCHIVED
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class Exercise(Base):
    """Baza ćwiczeń (know-how trenera) — technika wykonania i efekt, z
    podziałem na partie mięśniowe. Broadcast: własność trenera, widoczna
    dla wszystkich aktywnie prowadzonych klientów (ten sam wzorzec co
    KnowledgeItem) — to nie są dane zdrowotne konkretnego klienta, więc
    nie przechodzi przez resolve_client_access."""

    __tablename__ = "exercises"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(300))
    # NOGI/PLECY/KLATKA/BARKI/RECE/BRZUCH/CALE_CIALO/MOBILNOSC/CARDIO/INNE
    muscle_group: Mapped[str] = mapped_column(String(30))
    how_to: Mapped[str] = mapped_column(Text)
    benefit: Mapped[str | None] = mapped_column(Text, nullable=True)
    equipment: Mapped[str | None] = mapped_column(String(200), nullable=True)
    video_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # --- Rozszerzony opis (migracja nr 19; wszystkie pola opcjonalne, więc
    # ćwiczenia sprzed rozbudowy działają bez zmian: `how_to`/`benefit`
    # zostają polami zgodności wstecznej). ---
    # CSV kluczy ze słownika `muscles.MUSCLE_LABELS` (kontrakt wspólny
    # z rysunkiem sylwetki).
    muscles_primary: Mapped[str | None] = mapped_column(Text, nullable=True)
    muscles_secondary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # POCZATKUJACY/SREDNIOZAAWANSOWANY/ZAAWANSOWANY
    level: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Wzorzec ruchu, patrz `muscles.MOVEMENT_PATTERNS`.
    pattern: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Listy przechowywane jako JSON w kolumnach tekstowych (SQLite/PG bez
    # osobnych tabel — to treść opisowa, nie encje do zapytań).
    steps_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    mistakes_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    cues_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    safety: Mapped[str | None] = mapped_column(Text, nullable=True)
    easier: Mapped[str | None] = mapped_column(Text, nullable=True)
    harder: Mapped[str | None] = mapped_column(Text, nullable=True)
    tempo_hint: Mapped[str | None] = mapped_column(String(200), nullable=True)
    breathing: Mapped[str | None] = mapped_column(String(400), nullable=True)
    # --- Proweniencja wpisu (migracja nr 22; NULL = ćwiczenie sprzed tej
    # migracji, o którym po prostu nie wiemy — nigdy nie udajemy MANUAL). ---
    # MANUAL / TEXT_PARSED / AI_ASSISTED / IMPORTED,
    # patrz exercise_parser.SOURCE_KINDS.
    source_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Nazwa użytego silnika (LOCAL/EXTENDED) — nigdy nazwa dostawcy modelu.
    source_engine: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # --- Import gotowej biblioteki ćwiczeń (migracja nr 24; wszystkie pola
    # opcjonalne — ćwiczenia sprzed migracji mają same NULL-e). ---
    # Nazwa angielska ze źródła; pomaga w wyszukiwaniu („bench press”).
    name_en: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Etykiety ze źródła (JSON w kolumnie tekstowej, jak steps/mistakes/cues).
    # Mieści też „rodzaj ćwiczenia” (wielostawowe/izolowane/…), dla którego
    # nie zakładamy osobnej kolumny.
    tags_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Skąd DOKŁADNIE przyszła pozycja: nazwa biblioteki + data przekazania.
    # Uzupełnia `source_kind="IMPORTED"`, które mówi tylko „z importu”.
    source_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # NOTATKA ROBOCZA TRENERA, nie ocena ćwiczenia: „opis techniki pochodzi
    # z szablonu biblioteki, warto opisać po swojemu”. Widoczna WYŁĄCZNIE w
    # panelu trenera — klient nie dostaje jej w API (routers/exercises.py).
    review_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE/ARCHIVED
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class FoodProduct(Base):
    """Baza produktów spożywczych z makroskładnikami na 100 g — pozwala na
    automatyczne przeliczenie kalorii/makro względem wielkości porcji.
    Broadcast trenera, ten sam wzorzec co Exercise/KnowledgeItem."""

    __tablename__ = "food_products"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(80), default="Inne")
    kcal_100g: Mapped[float] = mapped_column(Float)
    protein_100g: Mapped[float] = mapped_column(Float)
    fat_100g: Mapped[float] = mapped_column(Float)
    carbs_100g: Mapped[float] = mapped_column(Float)
    default_portion_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Migracja nr 18 — wszystkie pola opcjonalne (pełna zgodność wsteczna:
    # produkty sprzed migracji działają dalej z samymi NULL-ami).
    fiber_100g: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Jednostka sztukowa pozwala liczyć porcje bez wagi: „1 jajko M ≈ 55 g”,
    # „1 kromka chleba ≈ 35 g”. Sensowna tylko w parze (nazwa + gramy).
    unit_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    unit_grams: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Skąd pochodzą wartości (np. „tabele wartości odżywczych, wartości
    # uśrednione”) i uwagi („wartości dla produktu ugotowanego”).
    source: Mapped[str | None] = mapped_column(String(200), nullable=True)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Migracja nr 20 — proweniencja wpisu: skąd wzięły się te wartości.
    # NULL = produkt wpisany ręcznie albo z importu CSV (jak dotychczas);
    # "OCR" = wstępnie wypełnione ze zdjęcia etykiety i ZATWIERDZONE przez
    # trenera, z odniesieniem do pliku źródłowego i użytego silnika.
    origin_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    origin_file_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    origin_engine: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE/ARCHIVED
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ConsultSlot(Base):
    """Slot konsultacji trenera. Czas lokalny (DZIK_TZ) jako ISO
    "YYYY-MM-DDTHH:MM" — porównania leksykograficzne działają.
    Rezerwacja jest zawsze odwoływalna (klient do 12 h przed terminem,
    trener w każdej chwili z powiadomieniem) — żadnych kar ani metryk
    za odwołania (zasada Human OS)."""

    __tablename__ = "consult_slots"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    starts_at: Mapped[str] = mapped_column(String(20))  # YYYY-MM-DDTHH:MM
    duration_min: Mapped[int] = mapped_column(Integer, default=30)
    status: Mapped[str] = mapped_column(String(20), default="OPEN")  # OPEN/BOOKED/CANCELLED
    client_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    booked_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class PushSubscription(Base):
    """Subskrypcja Web Push (opt-in użytkownika). Treść powiadomień nigdy
    nie zawiera danych zdrowotnych — tylko neutralne wezwanie do wejścia
    do aplikacji. Wygaśnięte subskrypcje (404/410 od dostawcy) są usuwane."""

    __tablename__ = "push_subscriptions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    endpoint: Mapped[str] = mapped_column(String(1000), unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class Notification(Base):
    """Wspólny model powiadomienia (migracja nr 14) — jedno źródło prawdy
    dla wszystkich kanałów: centrum w aplikacji (ten wiersz), push i e-mail.

    Zasady (docs/POWIADOMIENIA.md):
    - title/body to treść dla CENTRUM (widoczna dopiero po zalogowaniu);
      kanały push/e-mail dostają WYŁĄCZNIE neutralne wezwanie per kategoria
      (nigdy dane zdrowotne, kwoty, nazwy suplementów ani treści wiadomości);
    - dedup_key jest kluczem idempotencji w bazie — restart procesu nie
      może zdublować ani zgubić powiadomienia (UNIQUE(user_id, dedup_key));
    - scheduled_at (UTC) + timezone: termin wyliczony w lokalnej strefie
      odbiorcy w chwili planowania (DST rozstrzyga zoneinfo);
    - source wskazuje obiekt źródłowy (np. schedule_item:...) — zmiana lub
      odwołanie terminu anuluje zaplanowane wiersze po source."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "dedup_key"),
        Index("ix_notifications_user_status", "user_id", "status"),
        Index("ix_notifications_status_scheduled", "status", "scheduled_at"),
        Index("ix_notifications_source", "source"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    # TRENING / SUPLEMENT / HARMONOGRAM / RAPORT / WIADOMOSC / PLATNOSC /
    # DOKUMENT / ZMIANA_PLANU / KONSULTACJA (notifications.CATEGORIES).
    category: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    # Ekran docelowy w aplikacji (klik w push/centrum) — per kategoria.
    url: Mapped[str] = mapped_column(String(300), default="/")
    # SCHEDULED (czeka na termin) / SENT / CANCELLED / SUPPRESSED.
    status: Mapped[str] = mapped_column(String(20), default="SCHEDULED")
    # Powód SUPPRESSED: task_done / preferences / expired / source_gone.
    suppressed_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Kanały, którymi faktycznie doręczono (CSV: "center,push,email").
    channels: Mapped[str | None] = mapped_column(String(60), nullable=True)
    dedup_key: Mapped[str] = mapped_column(String(120))
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scheduled_at: Mapped[str | None] = mapped_column(String(40), nullable=True)  # UTC ISO
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    sent_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    read_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class NotificationPreference(Base):
    """Preferencja użytkownika per kategoria × kanał (PUSH/CENTER/EMAIL).
    Brak wiersza = domyślne: PUSH i CENTER włączone, EMAIL wyłączony."""

    __tablename__ = "notification_preferences"
    __table_args__ = (UniqueConstraint("user_id", "category", "channel"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    category: Mapped[str] = mapped_column(String(20))
    channel: Mapped[str] = mapped_column(String(10))  # PUSH / CENTER / EMAIL
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class NotificationSetting(Base):
    """Ustawienia doręczeń per użytkownik: ciche godziny (czas lokalny,
    zakres może przechodzić przez północ), dni aktywne przypomnień
    harmonogramu i częstotliwość przypomnień o raporcie. Strefa czasowa
    mieszka na users.timezone (czyta ją dates.tz_for_user)."""

    __tablename__ = "notification_settings"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), unique=True, index=True)
    quiet_hours_start: Mapped[str | None] = mapped_column(String(5), nullable=True)  # "22:00"
    quiet_hours_end: Mapped[str | None] = mapped_column(String(5), nullable=True)  # "07:00"
    active_days: Mapped[str] = mapped_column(String(30), default="1,2,3,4,5,6,7")
    # DAILY = przypomnienie o raporcie w każdy zaplanowany dzień;
    # WEEKLY = raz w tygodniu (klucz idempotencji per tydzień ISO).
    raport_frequency: Mapped[str] = mapped_column(String(10), default="DAILY")
    # Motyw aplikacji (0.74.0, migracja 40): "ciemny" | "czerwony" | NULL
    # (= domyślny ciemny). Preferencja wyglądu, klasa D0 (Warstwa 4 modelu
    # użytkownika) — bez zgody, bez śladu audytu; wchodzi do eksportu danych
    # razem z resztą wiersza. Trzymana tu, bo to jedyny wiersz „ustawień
    # użytkownika” z gotowym GET/PUT — a nie nowa tabela dla jednego pola.
    theme: Mapped[str | None] = mapped_column(String(20), nullable=True)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ConsentRecord(Base):
    """Rejestr zgód — trwała warstwa dla kontraktu
    hos_engine.consent.ConsentRegistry (patrz hos_bridge.ConsentService).
    Cofnięcie nie usuwa wiersza; ustawia revoked_at (pełna historia wersji).

    Od migracji nr 10 każda zgoda należy do jednej kategorii z
    consent_catalog.CONSENT_CATEGORIES (odrębne, jednoznaczne cele —
    RODO). Wiersze z category=NULL to historyczne zgody parasolowe
    coaching/health_data sprzed podziału — interpretowane zgodnie z ich
    pierwotnym, szerokim zakresem (patrz ConsentService._hydrate)."""

    __tablename__ = "consents"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    subject_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)  # czyje dane
    grantee_id: Mapped[str] = mapped_column(String(40))  # kto dostaje dostęp (user/system/AI)
    purpose: Mapped[str] = mapped_column(String(120))  # np. "coaching"
    domain: Mapped[str] = mapped_column(String(120))  # np. "health_data"
    actions: Mapped[str] = mapped_column(String(200), default="read")  # CSV akcji
    allow_sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_text_version: Mapped[str] = mapped_column(String(20), default="1.0")
    granted_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    expires_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    revoked_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Zgoda zarejestrowana przy onboardingu przez trenera czeka na jawne
    # potwierdzenie podmiotu w aplikacji (confirmed_at); zgody nadawane
    # samodzielnie przez podmiot są potwierdzone od razu.
    confirmed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Klucz kategorii z consent_catalog (NULL = historyczna zgoda parasolowa).
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Podstawa prawna zapisana w chwili udzielenia (historia — treść
    # katalogu może się zmieniać, wiersz pamięta swoją).
    legal_basis: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Źródło wpisu: SUBJECT (podmiot danych osobiście) /
    # ONBOARDING_DECLARATION (deklaracja z onboardingu, czeka na
    # potwierdzenie podmiotu) / SEED (dane demo).
    source: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Jawna ODMOWA zgody opcjonalnej (historia decyzji negatywnej) —
    # wiersz z denied_at nigdy nie autoryzuje dostępu.
    denied_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class Challenge(Base):
    """Wspólne wyzwanie (moduł PRYWATNY — wyłącznie zaproszeni; publicznych
    wyzwań nie ma). Jednostka wyniku jest zawsze NEUTRALNA (liczba treningów,
    minuty aktywności…) — nigdy masa ciała ani inne dane zdrowotne; dane
    zdrowotne w ogóle nie wchodzą do modułu wyzwań (docs/WYZWANIA.md).

    Zgodność z konstytucją Human OS: system nie rankinguje ludzi domyślnie —
    ranking jest OPT-IN per uczestnik (ChallengeParticipant.ranking_opt_in,
    domyślnie WYŁĄCZONY); domyślny widok to własny postęp względem celu +
    zagregowany postęp grupy bez nazwisk."""

    __tablename__ = "challenges"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), default="GROUP")  # INDIVIDUAL / GROUP
    organizer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)  # zasady
    unit: Mapped[str] = mapped_column(String(20))  # klucz z NEUTRAL_UNITS (challenges.py)
    goal_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    starts_on: Mapped[str] = mapped_column(String(10))  # YYYY-MM-DD (strefa wyzwania)
    ends_on: Mapped[str] = mapped_column(String(10))
    # Dzień wpisu liczony ZAWSZE wg strefy wyzwania (uczciwe naliczanie
    # niezależnie od strefy urządzenia uczestnika).
    timezone: Mapped[str] = mapped_column(String(50))
    visibility: Mapped[str] = mapped_column(String(20), default="INVITE_ONLY")
    status: Mapped[str] = mapped_column(String(20), default="DRAFT")
    # DRAFT / ACTIVE / FINISHED / CANCELLED
    max_entries_per_day: Mapped[int] = mapped_column(Integer, default=5)
    # Trwałe wycofanie udziału usuwa wyniki uczestnika — agregaty grupy są
    # od tej pory jawnie oznaczone jako skorygowane (integralność historii
    # zapewnia audyt, nie trzymanie danych osoby).
    aggregates_adjusted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    finished_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    cancelled_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ChallengeParticipant(Base):
    """Udział w wyzwaniu — zawsze dobrowolny (zaproszenie → przyjęcie /
    odrzucenie). Widoczność wyniku jednostkowego wyłącznie po świadomej
    decyzji uczestnika (share_result), ranking opt-in i domyślnie wyłączony,
    pseudonim per wyzwanie (alias)."""

    __tablename__ = "challenge_participants"
    __table_args__ = (UniqueConstraint("challenge_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="INVITED")
    # INVITED / ACTIVE / DECLINED / LEFT / REMOVED / WITHDRAWN
    alias: Mapped[str | None] = mapped_column(String(80), nullable=True)
    share_result: Mapped[bool] = mapped_column(Boolean, default=False)
    ranking_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)
    # Świadoma decyzja przy dołączaniu: „zaliczaj moje odhaczone treningi"
    # (jedyna kategoria źródłowa; nigdy dane zdrowotne). Gdy włączona,
    # wpisy ręczne/wskazywanie treningów są zablokowane (brak podwójnego
    # naliczania).
    auto_count_workouts: Mapped[bool] = mapped_column(Boolean, default=False)
    invited_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    invited_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    joined_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    declined_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    left_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    removed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    withdrawn_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ChallengeEntry(Base):
    """Wpis wyniku do wyzwania — wyłącznie dane świadomie przeznaczone do
    wyzwania (jawne zgłoszenie). Idempotencja: client_entry_id (ponowienia
    z urządzenia) i workout_session_id (jeden trening zgłaszany raz).
    Korekta = nowy wiersz (corrects_entry_id) — stary dostaje status
    CORRECTED, historia nigdy nie jest nadpisywana."""

    __tablename__ = "challenge_entries"
    __table_args__ = (
        Index("ix_challenge_entries_participant", "participant_id", "entry_date"),
        Index(
            "ux_challenge_entries_workout",
            "challenge_id",
            "workout_session_id",
            unique=True,
            sqlite_where=text("workout_session_id IS NOT NULL"),
            postgresql_where=text("workout_session_id IS NOT NULL"),
        ),
        Index(
            "ux_challenge_entries_client_id",
            "participant_id",
            "client_entry_id",
            unique=True,
            sqlite_where=text("client_entry_id IS NOT NULL"),
            postgresql_where=text("client_entry_id IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id"), index=True)
    participant_id: Mapped[str] = mapped_column(
        ForeignKey("challenge_participants.id"), index=True
    )
    entry_date: Mapped[str] = mapped_column(String(10))  # YYYY-MM-DD (strefa wyzwania)
    value: Mapped[float] = mapped_column(Float)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="MANUAL")  # MANUAL / WORKOUT
    workout_session_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE / CORRECTED
    corrects_entry_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    client_entry_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ChallengeBlock(Base):
    """Blokada między uczestnikami wyzwania: strony przestają wzajemnie
    widzieć swoje aliasy i wyniki (agregat grupy pozostaje bez zmian)."""

    __tablename__ = "challenge_blocks"
    __table_args__ = (UniqueConstraint("challenge_id", "blocker_id", "blocked_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id"), index=True)
    blocker_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    blocked_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ChallengeReport(Base):
    """Zgłoszenie uczestnika do organizatora wyzwania (moderacja organizatora
    + audyt). Organizator moderuje wyłącznie wyzwania, które prowadzi."""

    __tablename__ = "challenge_reports"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id"), index=True)
    reporter_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reported_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="OPEN")  # OPEN / RESOLVED
    # REMOVED / ALIAS_RESET / DISMISSED
    resolution: Mapped[str | None] = mapped_column(String(20), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    resolved_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class OnboardingSession(Base):
    """Konwersacyjny onboarding klienta — jedna rozmowa.

    Rozmowę można przerwać i wznowić: stan (bieżący krok, odpowiedzi)
    żyje w bazie, nie w przeglądarce. Status prowadzi przez dwie odrębne
    akceptacje wymagane przez Konstytucję Human OS: NAJPIERW klient
    zatwierdza podsumowanie swoich danych, POTEM trener zatwierdza je
    jako podstawę planu. Model nie zatwierdza niczego."""

    __tablename__ = "onboarding_sessions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    # Który scenariusz prowadzi tę sesję: 'start' (rozmowa startowa,
    # onboarding_flow.STEPS) albo 'deep' (głęboki wywiad, interview_flow).
    # Jedna tabela, dwa przepływy — mechanizm jest wspólny (migracja 26).
    flow: Mapped[str] = mapped_column(String(20), default="start")
    # IN_PROGRESS / SUMMARY_READY / CLIENT_APPROVED / COACH_APPROVED / ABANDONED
    status: Mapped[str] = mapped_column(String(20), default="IN_PROGRESS")
    # Jak powstało ostatnie podsumowanie: FORM (deterministycznie) albo
    # AI_DRAFT (wersja robocza modelu, zawsze edytowalna przez klienta).
    summary_mode: Mapped[str] = mapped_column(String(20), default="FORM")
    # Powód trybu formularza (brak zgody / brak dostawcy / limit / odrzucone
    # wyjście modelu) — pokazywany wprost, nigdy jako błąd techniczny.
    summary_mode_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_step_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Rozmowa dotknęła objawu z listy alarmowej (onboarding_flow) — trener
    # widzi to jako sygnał „wstrzymaj plan do konsultacji", nie jako ocenę.
    safety_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    safety_flag_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ai_rejections: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    summary_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    client_approved_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    applied_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    coach_approved_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    coach_approved_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    abandoned_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class OnboardingAnswer(Base):
    """Odpowiedź klienta na jeden krok rozmowy — append-only.

    Poprawienie odpowiedzi tworzy NOWĄ wersję; poprzednia zostaje jako
    historia (sprzeczne odpowiedzi są widoczne, nie nadpisane). Świadome
    pominięcie ma `skipped=True` i pustą wartość — pominięcie nigdy nie
    udaje odpowiedzi."""

    __tablename__ = "onboarding_answers"
    __table_args__ = (
        UniqueConstraint("session_id", "step_id", "version"),
        Index("ix_onboarding_answers_current", "session_id", "step_id", "is_current"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("onboarding_sessions.id"), index=True
    )
    step_id: Mapped[str] = mapped_column(String(40))
    topic: Mapped[str] = mapped_column(String(80))
    value: Mapped[str] = mapped_column(Text, default="")
    skipped: Mapped[bool] = mapped_column(Boolean, default=False)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    # Odpowiedź trafiła na listę objawów alarmowych — NIE jest wysyłana do
    # dostawcy modelu (to sprawa człowieka, nie modelu).
    safety_flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    safety_signals: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class OnboardingSummaryItem(Base):
    """Jedno pole podsumowania rozmowy przed zapisem do profilu.

    `origin` mówi wprost, skąd wzięła się wartość: DETERMINISTIC (wprost
    z odpowiedzi klienta), AI_DRAFT (propozycja modelu) albo CLIENT_EDITED
    (klient poprawił). `confidence` i `needs_confirmation` niosą poziom
    niepewności per pole — trener widzi go zanim cokolwiek zatwierdzi."""

    __tablename__ = "onboarding_summary_items"
    __table_args__ = (
        UniqueConstraint("session_id", "field_key", "version"),
        Index("ix_onboarding_summary_current", "session_id", "field_key", "is_current"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("onboarding_sessions.id"), index=True
    )
    field_key: Mapped[str] = mapped_column(String(80))
    value: Mapped[str] = mapped_column(Text, default="")
    step_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    origin: Mapped[str] = mapped_column(String(20), default="DETERMINISTIC")
    confidence: Mapped[str] = mapped_column(String(10), default="HIGH")
    needs_confirmation: Mapped[bool] = mapped_column(Boolean, default=False)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    coach_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class AIUsageCounter(Base):
    """Kontrola kosztów wywołań modelu: liczba wywołań i tokenów per
    użytkownik, dzień i funkcja. Bez treści rozmowy — same liczby."""

    __tablename__ = "ai_usage_counters"
    __table_args__ = (UniqueConstraint("user_id", "usage_date", "feature"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    usage_date: Mapped[str] = mapped_column(String(10), index=True)
    feature: Mapped[str] = mapped_column(String(40))
    calls: Mapped[int] = mapped_column(Integer, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class OcrTask(Base):
    """Zadanie przepisania tekstu ze zdjęcia (OCR) — migracja nr 20.

    Wynik jest ZAWSZE propozycją: dopóki człowiek go nie zatwierdzi, nie
    powstaje żaden produkt, dokument ani plan. Wiersz niesie proweniencję
    (plik źródłowy + użyty silnik), a `text`/`proposal_json` to dane
    osobowe (bywa, że zdrowotne) — objęte eksportem i usunięciem konta,
    nigdy w logach ani metrykach."""

    __tablename__ = "ocr_tasks"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    # Podmiot danych (właściciel pliku i wyniku), nie zawsze zlecający.
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    created_by: Mapped[str] = mapped_column(String(40), index=True)
    file_id: Mapped[str] = mapped_column(ForeignKey("files.id"))
    purpose: Mapped[str] = mapped_column(String(20))  # PRODUKT/PLAN/DOKUMENT
    document_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # PENDING (w kolejce) / RUNNING / DONE / FAILED / CANCELLED
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    # LOCAL (silnik na serwerze) / EXTENDED (model widzenia).
    engine: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Dlaczego akurat ten tryb (np. brak zgody funkcje_ai) — komunikat dla
    # człowieka, nigdy błąd techniczny.
    mode_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposal_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    chars: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Co powstało po zatwierdzeniu (id produktu albo dokumentu).
    result_ref: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    started_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class AssistantTask(Base):
    """Zadanie asystenta trenera (migracja nr 23) — wspólna tabela dla
    WSZYSTKICH zadań warstwy `coach_assistant` (dziś: szkic planu).

    Zadanie jest ZAWSZE propozycją: wynik trafia obok edytora i nic się nie
    zapisuje, dopóki trener sam nie wstawi go do planu i nie zapisze wersji
    z powodem zmiany. `input_json` jest ZREDAGOWANE — trzyma wyłącznie
    parametry zadania (dni, sprzęt, poziom, cel, czas sesji) i informację,
    czy dane klienta były w ogóle użyte; nigdy treści urazów, nazwisk ani
    e-maili. `provenance_json` (zapisywana przy zatwierdzeniu przez trenera)
    mówi, że wynik powstał z pomocą asystenta i jakim silnikiem."""

    __tablename__ = "assistant_tasks"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    # Klucz zadania z rejestru (coach_assistant.REGISTRY), np. PLAN_DRAFT.
    task_key: Mapped[str] = mapped_column(String(40), index=True)
    # Właściciel zadania — zawsze trener (asystent nie działa dla klienta).
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    # Klient, którego dotyczy zadanie (opcjonalnie) — sam identyfikator,
    # bez jego danych.
    client_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # PENDING / RUNNING / DONE / FAILED / CANCELLED
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    input_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # MODEL (dostawca modelu) / LOCAL (ścieżka lokalna, bez modelu).
    engine: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Dlaczego akurat ten tryb — komunikat dla człowieka, nigdy błąd.
    mode_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    idem_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Proweniencja zapisana w chwili, gdy trener zatwierdził propozycję.
    approved_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    provenance_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_ref: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    started_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class Receipt(Base):
    """Pokwitowanie operacji o wysokim znaczeniu: wiąże odpowiedź API z
    niemutowalnym zdarzeniem w łańcuchu audytu Human OS (event_hash)."""

    __tablename__ = "receipts"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(40), unique=True)
    event_hash: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(80))
    actor_id: Mapped[str] = mapped_column(String(40), index=True)
    subject_id: Mapped[str] = mapped_column(String(40), index=True)
    summary: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ImportSnapshot(Base):
    """Punkt przywracania sprzed importu z pliku — „cofnij ten import".

    POWÓD ISTNIENIA: plany i diety mają niemutowalną historię wersji, ale
    **ćwiczenia jej nie mają**. Import w trybie ZASTAP nadpisuje opis
    techniki napisany przez trenera i bez tej tabeli nie dałoby się go
    odzyskać — jeden zły plik kasowałby pracę bezpowrotnie. Migawka
    zdejmowana PRZED zapisem zamyka tę dziurę.

    `payload_json` niesie stan sprzed importu wyłącznie tych pozycji,
    których import dotknął: dla każdej `{"id", "created": bool, "before":
    {pole: wartość}}`. Pozycje utworzone przez import mają `created=true`
    i pusty `before` — cofnięcie je ARCHIWIZUJE (status ARCHIVED), nigdy
    nie kasuje, zgodnie z zasadą „historia zostaje".

    To NIE jest kopia zapasowa bazy (od tego jest `backup.py`) — to wąski,
    krótkotrwały punkt cofnięcia jednej operacji trenera."""

    __tablename__ = "import_snapshots"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # EXERCISES / TEMPLATES
    source_ref: Mapped[str] = mapped_column(String(200))
    mode: Mapped[str] = mapped_column(String(20))
    rows: Mapped[int] = mapped_column(Integer, default=0)
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    # Cofnięcie jest jednorazowe: raz cofnięty import nie da się cofnąć
    # drugi raz (inaczej przywracałby stan sprzed cudzych późniejszych
    # zmian, o których ta migawka nic nie wie).
    restored_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


# --- Wiedza (0.56.0, migracja 28) -------------------------------------------


class WiedzaArtykul(Base):
    """Karta wiedzy — JEDNA REWIZJA artykułu. Rewizje są niezmienne po
    publikacji: zmiana tworzy nową rewizję (`article_id` ten sam,
    `revision` + 1). Treść ogólna nigdy nie zawiera danych osoby —
    zdanie „W Twoim planie…” pochodzi wyłącznie z resolvera.

    Statusy: draft → in_review → published → retired (plik 04 pakietu).
    Publikacja wymaga prawdziwego recenzenta (`reviewer_id` = konto
    trenera), daty recenzji i daty kolejnego przeglądu — serwer odmawia
    bez nich. Pełna treść (kroki, szczegóły, ograniczenia, aliasy, tagi,
    źródła, media) w `tresc_json` zgodnie ze schematem `article`."""

    __tablename__ = "wiedza_artykuly"
    __table_args__ = (UniqueConstraint("article_id", "revision"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    article_id: Mapped[str] = mapped_column(String(80), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    category: Mapped[str] = mapped_column(String(20), index=True)
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str] = mapped_column(Text)
    exercise_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    tresc_json: Mapped[str] = mapped_column(Text)
    review_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    reviewer_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reviewed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)   # YYYY-MM-DD
    next_review_at: Mapped[str | None] = mapped_column(String(40), nullable=True)  # YYYY-MM-DD
    # Zamiennik redakcyjny po wycofaniu (article_id) — pokazywany przy 410.
    zamiennik_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class WiedzaPowiazanie(Base):
    """Powiązanie typu elementu planu (lub konkretnego `exercise_id`
    konfiguratora) z kartą. `target_key='*'` = wiedza ogólna typu."""

    __tablename__ = "wiedza_powiazania"
    __table_args__ = (UniqueConstraint("target_type", "target_key", "article_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    target_type: Mapped[str] = mapped_column(String(60), index=True)
    target_key: Mapped[str] = mapped_column(String(120), index=True)
    article_id: Mapped[str] = mapped_column(String(80), index=True)
    role: Mapped[str] = mapped_column(String(40))  # general_education / instruction


class WiedzaSlad(Base):
    """Ślad decyzji (DecisionTrace) — niezmienny zapis z CHWILI decyzji,
    prywatny (dane klienta). Zapisuje go WŁAŚCICIEL decyzji w tej samej
    transakcji co nową wersję planu: konfigurator (engine), trener
    (professional). Nigdy nie jest odtwarzany po fakcie dla starych
    planów — brak śladu to poprawny wynik `missing_trace`.

    Przechowuje tylko fakty potrzebne do wyjaśnienia (z jednostką i
    czasem obserwacji); surowy wywiad zdrowotny nigdy tu nie trafia."""

    __tablename__ = "wiedza_slady"
    __table_args__ = (
        Index("ix_wiedza_slady_cel", "owner_id", "plan_id", "plan_revision",
              "target_type", "target_id"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    plan_kind: Mapped[str] = mapped_column(String(20))  # training / nutrition
    plan_id: Mapped[str] = mapped_column(String(40), index=True)
    plan_revision: Mapped[int] = mapped_column(Integer)
    target_type: Mapped[str] = mapped_column(String(60))
    target_id: Mapped[str] = mapped_column(String(200))
    decision_origin: Mapped[str] = mapped_column(String(20))  # engine/professional/user
    rule_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    rule_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    data_quality: Mapped[str] = mapped_column(String(20))
    facts_json: Mapped[str] = mapped_column(Text)
    outcome_code: Mapped[str] = mapped_column(String(60))
    outcome_value_json: Mapped[str] = mapped_column(Text)
    reason_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    article_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class WiedzaZakladka(Base):
    """Zapisany materiał — wskazuje `article_id`, nie rewizję (otwiera
    najnowszą publikację). Para (właściciel, artykuł) unikalna."""

    __tablename__ = "wiedza_zakladki"
    __table_args__ = (UniqueConstraint("owner_id", "article_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    article_id: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class WiedzaOdczyt(Base):
    """Stan czytania: otwarcie NIE oznacza zrozumienia ani ukończenia —
    `explicitly_completed_at` ustawia tylko jawne działanie użytkownika."""

    __tablename__ = "wiedza_odczyty"
    __table_args__ = (UniqueConstraint("owner_id", "article_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    article_id: Mapped[str] = mapped_column(String(80))
    last_opened_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    explicitly_completed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class WiedzaOpinia(Base):
    """Odpowiedź na „Czy to wyjaśnienie pomogło?” — tak/nie + opcjonalna
    notatka. Pomocność liczy się z tych odpowiedzi (plik 09), z
    zastrzeżeniem dobrowolnego doboru."""

    __tablename__ = "wiedza_opinie"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    article_id: Mapped[str] = mapped_column(String(80))
    revision: Mapped[int] = mapped_column(Integer)
    useful: Mapped[bool] = mapped_column(Boolean)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class WiedzaUstawienia(Base):
    """Ustawienia Wiedzy użytkownika: odmowa personalizacji feedu
    (K29) — po odmowie „Dla Ciebie” pokazuje ręcznie uporządkowane
    podstawy, a przyciski „Dlaczego?” pozostają dostępne."""

    __tablename__ = "wiedza_ustawienia"

    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    personalizacja: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


# --- Kulinaria (0.57.0, migracja 29) ----------------------------------------


class KulinariaReceptura(Base):
    """Stan publikacji receptury z biblioteki 300 wariantów. Sam plik
    pakietu ma wszystkie receptury jako szkice; publikacja to JAWNA
    decyzja trenera zapisana tutaj: status, przegląd (test kuchenny,
    przegląd dietetyczny, recenzent, termin), zatwierdzone warianty
    porcji. Produkcyjny solver nie widzi niczego innego (D26)."""

    __tablename__ = "kulinaria_receptury"
    __table_args__ = (UniqueConstraint("recipe_id", "revision"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    recipe_id: Mapped[str] = mapped_column(String(80), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft/published/retired
    review_json: Mapped[str] = mapped_column(Text, default="{}")
    validated_variants_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_by: Mapped[str] = mapped_column(String(40))
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


# --- Panel trenera: szkice, zestawy zmian, outbox (0.58.0, migracja 30) -------


class PlanDraft(Base):
    """Szkic zmian planu (treningowego albo diety): edycja robocza trenera,
    której klient NIE widzi. Jeden aktywny szkic na plan; operacje po
    stabilnych `id` elementów z wymaganą rewizją (konflikt = 409, nigdy
    ciche nadpisanie). `base_content_json` to migawka wersji bazowej
    z nadanymi `id` — względem niej liczone są różnice."""

    __tablename__ = "plan_drafts"
    __table_args__ = (Index("ix_plan_drafts_plan_status", "plan_kind", "plan_id", "status"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    plan_kind: Mapped[str] = mapped_column(String(20))  # training / nutrition
    plan_id: Mapped[str] = mapped_column(String(40), index=True)
    client_id: Mapped[str | None] = mapped_column(String(40), nullable=True)  # NULL = szablon
    coach_id: Mapped[str] = mapped_column(String(40), index=True)
    base_version_no: Mapped[int] = mapped_column(Integer)
    base_content_json: Mapped[str] = mapped_column(Text)
    content_json: Mapped[str] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE/PUBLISHED/DISCARDED
    created_by: Mapped[str] = mapped_column(String(40))
    updated_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ChangeSet(Base):
    """Opublikowany zestaw zmian: stara i nowa wersja, różnice strukturalne,
    deterministyczne podsumowanie i notatka trenera. Kolejna publikacja
    tworzy kolejny wiersz — poprzednie podsumowania zostają."""

    __tablename__ = "change_sets"
    __table_args__ = (Index("ix_change_sets_plan", "plan_kind", "plan_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    plan_kind: Mapped[str] = mapped_column(String(20))
    plan_id: Mapped[str] = mapped_column(String(40), index=True)
    client_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    old_version_no: Mapped[int] = mapped_column(Integer)
    new_version_no: Mapped[int] = mapped_column(Integer)
    diff_json: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    author_id: Mapped[str] = mapped_column(String(40))
    published_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    # Wpis centrum klienta utworzony z outboxu (NULL = jeszcze nie doręczono
    # albo plan bez klienta).
    notification_id: Mapped[str | None] = mapped_column(String(40), nullable=True)


class OutboxEvent(Base):
    """Trwałe zdarzenie do doręczenia (publikacja planu → wpis klienta).
    Zapisywane w TEJ SAMEJ transakcji co wersja i ChangeSet; procesor
    ponawia po awarii. UNIQUE(event_type, aggregate_id, recipient_id)
    = jedno zdarzenie na odbiorcę, a dedup_key powiadomienia = jeden wpis."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint("event_type", "aggregate_id", "recipient_id"),
        Index("ix_outbox_events_status_next", "status", "next_attempt_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(40))  # PLAN_PUBLISHED
    aggregate_id: Mapped[str] = mapped_column(String(40))  # change_set id
    recipient_id: Mapped[str] = mapped_column(String(40), index=True)
    payload_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="PENDING")  # PENDING/DELIVERED/FAILED
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    delivered_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


# ---------------------------------------------------------------------------
# Zakładka „Wywiad” (0.59.0, migracja 31)
# ---------------------------------------------------------------------------


class InterviewDraft(Base):
    """Szkic formularza wywiadu — jeden na (klient, typ). Zapis częściowy
    z rewizją (409 przy konflikcie, nigdy ciche nadpisanie). Po przesłaniu
    szkic zostaje jako podstawa „Aktualizuj odpowiedzi”; `dirty` mówi, czy
    od ostatniej wersji coś się zmieniło. `answers_json`: pytanie →
    {value, skipped, entered_by, at}."""

    __tablename__ = "interview_drafts"
    __table_args__ = (UniqueConstraint("client_id", "typ"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    typ: Mapped[str] = mapped_column(String(20))  # wstepny / gleboki
    definition_version: Mapped[int] = mapped_column(Integer, default=1)
    answers_json: Mapped[str] = mapped_column(Text, default="{}")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    dirty: Mapped[bool] = mapped_column(Boolean, default=True)
    # SELF (klient sam) / WSPOLNIE (trener uzupełnia razem z klientem) /
    # MIGRACJA (przeniesione z rozmowy startowej lub głębokiego wywiadu).
    collection_mode: Mapped[str] = mapped_column(String(20), default="SELF")
    created_by: Mapped[str] = mapped_column(String(40))
    updated_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    last_submission_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_session_id: Mapped[str | None] = mapped_column(String(40), nullable=True)


class InterviewSubmission(Base):
    """Przesłana, NIEZMIENNA wersja wywiadu (kolejne przesłanie = kolejny
    `version_no`). Odpowiedzi z autorstwem per pytanie; `migrated` oznacza
    wersję historyczną przeniesioną z sesji rozmowy (bez sztucznego
    przeglądu trenera)."""

    __tablename__ = "interview_submissions"
    __table_args__ = (
        UniqueConstraint("client_id", "typ", "version_no"),
        Index("ix_interview_submissions_client_typ", "client_id", "typ"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    coach_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    typ: Mapped[str] = mapped_column(String(20))
    version_no: Mapped[int] = mapped_column(Integer)
    definition_version: Mapped[int] = mapped_column(Integer, default=1)
    answers_json: Mapped[str] = mapped_column(Text)
    progress_json: Mapped[str] = mapped_column(Text, default="{}")
    submitted_by: Mapped[str] = mapped_column(String(40))
    submitted_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    collection_mode: Mapped[str] = mapped_column(String(20), default="SELF")
    migrated: Mapped[bool] = mapped_column(Boolean, default=False)
    source_session_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    safety_flag: Mapped[bool] = mapped_column(Boolean, default=False)


class InterviewReview(Base):
    """Przegląd trenera JEDNEJ wersji: REVIEWED albo NEEDS_CLARIFICATION.
    Notatka wewnętrzna nigdy nie trafia do API klienta ani eksportu.
    Kolejna wersja wymaga kolejnego przeglądu — ten zostaje w historii."""

    __tablename__ = "interview_reviews"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("interview_submissions.id"), index=True
    )
    coach_id: Mapped[str] = mapped_column(String(40), index=True)
    outcome: Mapped[str] = mapped_column(String(30))  # REVIEWED / NEEDS_CLARIFICATION
    internal_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    migrated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ClarificationRequest(Base):
    """Prośba trenera o doprecyzowanie wskazanych pytań danej wersji.
    OPEN do czasu kolejnego przesłania (rozstrzyga `resolved_by_submission_id`)."""

    __tablename__ = "clarification_requests"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    typ: Mapped[str] = mapped_column(String(20))
    submission_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    coach_id: Mapped[str] = mapped_column(String(40))
    question_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    message: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="OPEN")  # OPEN / RESOLVED
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    resolved_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    resolved_by_submission_id: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ClientFactRevision(Base):
    """Rewizja wspólnego faktu klienta (cel, ograniczenia, alergie,
    dostępność, sprzęt…) z pochodzeniem: typ formularza, wersja, pytanie,
    autor, czas. Append-only; `is_current` wskazuje aktualną."""

    __tablename__ = "client_fact_revisions"
    __table_args__ = (
        Index("ix_client_fact_revisions_current", "client_id", "fact_key", "is_current"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    fact_key: Mapped[str] = mapped_column(String(80))
    value: Mapped[str] = mapped_column(Text, default="")
    source_type: Mapped[str] = mapped_column(String(40))  # wywiad_wstepny / wywiad_gleboki / migracja
    source_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    question_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    author_id: Mapped[str] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class PlanReviewTask(Base):
    """„Wymaga sprawdzenia”: zmiana faktu istotnego dla aktywnego planu
    (cel, ograniczenia, alergie, dostępność, sprzęt) po przesłaniu nowej
    wersji wywiadu. Otwarte zadanie blokuje publikację zależnej wersji
    planu (409 INTERVIEW_REVIEW_REQUIRED); rozstrzyga je trener jawnie.
    Plan aktywny NIE jest przepisywany automatycznie."""

    __tablename__ = "plan_review_tasks"
    __table_args__ = (Index("ix_plan_review_tasks_plan", "plan_kind", "plan_id", "status"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    coach_id: Mapped[str] = mapped_column(String(40), index=True)
    plan_kind: Mapped[str] = mapped_column(String(20))  # training / nutrition
    plan_id: Mapped[str] = mapped_column(String(40))
    submission_id: Mapped[str] = mapped_column(String(40))
    changed_facts_json: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(20), default="OPEN")  # OPEN / RESOLVED
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    resolved_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)


# ---------------------------------------------------------------------------
# Szablony diet ze skalowaniem (0.60.0, migracja 32) — moduł równoległy do
# planów żywieniowych; tabele z prefiksem diet_. Specyfikacja:
# docs/diet-module/instrukcja_szablony_diet.md §8.
# ---------------------------------------------------------------------------


class DietProduct(Base):
    """Produkt bazy modułu diet: makro na 100 g, grupa zamienników, tagi
    przygotowania, alergeny, wykluczenia dietetyczne, domyślna klasa
    skalowania. `kcal_100` = 4·P + 9·F + 4·W; wartość źródłowa w `kcal_usda`.
    Produkty spoza seeda dodaje wyłącznie admin z jawnym `source`."""

    __tablename__ = "diet_products"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name_pl: Mapped[str] = mapped_column(String(200), unique=True)
    category: Mapped[str] = mapped_column(String(60))
    substitution_group: Mapped[str] = mapped_column(String(80), default="")
    kcal_100: Mapped[float] = mapped_column(Float)
    kcal_usda: Mapped[float | None] = mapped_column(Float, nullable=True)
    protein_100: Mapped[float] = mapped_column(Float)
    fat_100: Mapped[float] = mapped_column(Float)
    carbs_100: Mapped[float] = mapped_column(Float)
    fiber_100: Mapped[float] = mapped_column(Float, default=0.0)
    cooking_tags: Mapped[str] = mapped_column(String(200), default="")  # CSV: smażenie,pieczenie,*
    allergens: Mapped[str] = mapped_column(String(200), default="")
    diet_exclusions: Mapped[str] = mapped_column(String(200), default="")  # meat,dairy,lactose,…
    default_scaling: Mapped[str] = mapped_column(String(20), default="LINIOWY")
    source: Mapped[str] = mapped_column(String(120), default="")
    source_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    source_desc: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class DietProfile(Base):
    """Profil diety (np. „Standard zbilansowana”) z makro bazowym w % kcal."""

    __tablename__ = "diet_profiles"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    base_p_pct: Mapped[float] = mapped_column(Float)
    base_f_pct: Mapped[float] = mapped_column(Float)
    base_c_pct: Mapped[float] = mapped_column(Float)
    diet_tags: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class DietTemplateWeek(Base):
    """Odsłona tygodnia profilu (variant_no 1–5): kaloryczność bazowa,
    zakres ważności, status DRAFT / PUBLISHED. Edycja odsłony nigdy nie
    zmienia przypisanych diet (migawka w `DietAssigned`)."""

    __tablename__ = "diet_template_weeks"
    __table_args__ = (UniqueConstraint("profile_id", "variant_no"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("diet_profiles.id"), index=True)
    variant_no: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(200), default="")
    base_kcal: Mapped[int] = mapped_column(Integer, default=2000)
    kcal_min: Mapped[int] = mapped_column(Integer, default=1400)
    kcal_max: Mapped[int] = mapped_column(Integer, default=3200)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT")  # DRAFT / PUBLISHED
    created_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    #: Biblioteka po audycie 14.09 (0.64.0): pochodzenie, notatki autora biblioteki
    #: (suplementy jako informacja, sód), wynik audytu i skrót pliku źródłowego
    #: (podmiana treści przy imporcie, gdy plik się zmienił).
    derived_from: Mapped[str | None] = mapped_column(String(120), nullable=True)
    supplements_note: Mapped[str] = mapped_column(Text, default="")  # JSON: lista tekstów
    sodium_note: Mapped[str] = mapped_column(Text, default="")
    audit_json: Mapped[str] = mapped_column(Text, default="{}")
    source_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class DietTemplateDay(Base):
    __tablename__ = "diet_template_days"
    __table_args__ = (UniqueConstraint("week_id", "day_no"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    week_id: Mapped[str] = mapped_column(ForeignKey("diet_template_weeks.id"), index=True)
    day_no: Mapped[int] = mapped_column(Integer)


class DietTemplateMeal(Base):
    """Posiłek szablonu: slot, udział kcal dnia (ułamek), elastyczny (domyka
    resztę dnia), przepis, tagi."""

    __tablename__ = "diet_template_meals"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    day_id: Mapped[str] = mapped_column(ForeignKey("diet_template_days.id"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    slot: Mapped[str] = mapped_column(String(40))  # śniadanie / obiad / przekąska / kolacja
    name: Mapped[str] = mapped_column(String(200))
    kcal_share: Mapped[float] = mapped_column(Float)
    flexible: Mapped[bool] = mapped_column(Boolean, default=False)
    recipe_steps: Mapped[str] = mapped_column(Text, default="")
    prep_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tags: Mapped[str] = mapped_column(String(200), default="")
    #: Alergeny posiłku (CSV, z alergenów produktów — audyt 14.09).
    allergens: Mapped[str] = mapped_column(String(300), default="")


class DietTemplateIngredient(Base):
    """Składnik posiłku z regułami skalowania. NULL = „użyj domyślnych klasy”
    (`CLASS_DEFAULTS` silnika); `scaling_class` NULL = domyślna klasa
    produktu. `unit_g` obowiązkowe dla DYSKRETNY."""

    __tablename__ = "diet_template_ingredients"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    meal_id: Mapped[str] = mapped_column(ForeignKey("diet_template_meals.id"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    product_id: Mapped[str] = mapped_column(ForeignKey("diet_products.id"), index=True)
    base_grams: Mapped[float] = mapped_column(Float)
    scaling_class: Mapped[str | None] = mapped_column(String(20), nullable=True)
    macro_role: Mapped[str] = mapped_column(String(8), default="NONE")  # P / C / F / NONE
    min_factor: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_factor: Mapped[float | None] = mapped_column(Float, nullable=True)
    round_step: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit_step: Mapped[float | None] = mapped_column(Float, nullable=True)
    group_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    swappable: Mapped[bool] = mapped_column(Boolean, default=True)


class DietAssigned(Base):
    """Dieta przypisana klientowi: cel, MIGAWKA wyniku silnika
    (`computed_plan_json`) i `overrides_json` (korekty trenera, wymiany
    klienta, „przypisz mimo ostrzeżeń”). Ponowne przypisanie = nowy wiersz
    z kolejnym `version`; poprzedni ARCHIVED."""

    __tablename__ = "diet_assigned"
    __table_args__ = (Index("ix_diet_assigned_client_status", "client_id", "status"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    week_id: Mapped[str] = mapped_column(ForeignKey("diet_template_weeks.id"), index=True)
    target_kcal: Mapped[int] = mapped_column(Integer)
    target_p: Mapped[float] = mapped_column(Float)
    target_f: Mapped[float] = mapped_column(Float)
    target_c: Mapped[float] = mapped_column(Float)
    body_weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    macro_mode: Mapped[str] = mapped_column(String(20), default="profile")
    exclusions_json: Mapped[str] = mapped_column(Text, default="[]")
    computed_plan_json: Mapped[str] = mapped_column(Text)
    overrides_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE / ARCHIVED
    version: Mapped[int] = mapped_column(Integer, default=1)
    swaps_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class DietSwapEvent(Base):
    """Wymiana produktu przez klienta (historia dla trenera)."""

    __tablename__ = "diet_swap_events"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    assigned_diet_id: Mapped[str] = mapped_column(ForeignKey("diet_assigned.id"), index=True)
    day_no: Mapped[int] = mapped_column(Integer)
    meal_id: Mapped[str] = mapped_column(String(40))
    ingredient_id: Mapped[str] = mapped_column(String(40))
    from_product_id: Mapped[str] = mapped_column(String(40))
    to_product_id: Mapped[str] = mapped_column(String(40))
    from_grams: Mapped[float] = mapped_column(Float)
    to_grams: Mapped[float] = mapped_column(Float)
    actor_id: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class CalorieEstimate(Base):
    """Bilans kaloryczny — jedna wersja na przesłanie wywiadu
    „zapotrzebowanie”. Wejścia i wynik zapisane w chwili liczenia: zmiana
    wzorów NIE zmienia historii (`formulas_version`, specyfikacja §6.3).

    Dwa pokolenia wierszy żyją obok siebie:

    * `formulas_version = "0.62.0-pal"` — wyniki sprzed wyrównania do
      specyfikacji 1.0 (PPM × PAL). Kolumny `ppm`/`pal`/`cpm`/`korekta_pct`/
      `kcal` mają wartości, kolumny 1.0 są puste. Nie są przeliczane (brak
      danych wejściowych) — decyzja właściciela z 14.09.
    * `formulas_version = "2026-09-13.1"` — bilans wg specyfikacji 1.0:
      oba PPM, rozbicie CPM (NEAT, trening, TEF), zakres, cel, makro, flagi.
      Dla zgodności wstecz `ppm` = użyte PPM, `cpm` = CPM, `kcal` = cel
      kaloryczny, a `pal` = CPM/PPM (efektywny współczynnik aktywności —
      silnik 1.0 nie używa jednego mnożnika PAL; mnożnik NEAT jest
      w `neat_multiplier`).

    `hidden_for_client`: flaga zaburzeń odżywiania z wywiadu — liczby widzi
    tylko trener, dopóki nie odblokuje po rozmowie. Ukrycie wyniku przed
    osobą niepełnoletnią wynika z `flags_json` i NIE jest odwracalne tą
    drogą (wymaga zgody opiekuna, nie rozmowy). Nadpisanie trenera trzyma
    kto/kiedy/dlaczego."""

    __tablename__ = "calorie_estimates"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    submission_id: Mapped[str] = mapped_column(String(40), unique=True)
    version_no: Mapped[int] = mapped_column(Integer)
    inputs_json: Mapped[str] = mapped_column(Text)
    ppm: Mapped[int] = mapped_column(Integer)
    pal: Mapped[float] = mapped_column(Float)
    cpm: Mapped[int] = mapped_column(Integer)
    korekta_pct: Mapped[int] = mapped_column(Integer)
    kcal: Mapped[int] = mapped_column(Integer)
    podstawienie_json: Mapped[str] = mapped_column(Text, default="[]")
    ostrzezenia_json: Mapped[str] = mapped_column(Text, default="[]")
    # --- bilans wg specyfikacji 1.0 (migracja 42; puste dla wierszy 0.62.0-pal) ---
    formulas_version: Mapped[str] = mapped_column(String(30), default="0.62.0-pal")
    ppm_mifflin: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ppm_katch: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ppm_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ppm_source: Mapped[str | None] = mapped_column(String(30), nullable=True)
    neat_multiplier: Mapped[float | None] = mapped_column(Float, nullable=True)
    training_kcal_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tef: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cpm_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cpm_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_kcal: Mapped[int | None] = mapped_column(Integer, nullable=True)
    macro_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    tempo_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    flags_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_weekly_change_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    bmi: Mapped[float | None] = mapped_column(Float, nullable=True)
    hidden_for_client: Mapped[bool] = mapped_column(Boolean, default=False)
    unhidden_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    unhidden_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    override_kcal: Mapped[int | None] = mapped_column(Integer, nullable=True)
    override_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    override_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class Habit(Base):
    """Nawyk podopiecznego (0.63.0): rusztowanie z terminem, nie streak.
    Proweniencja: `author_id` (trener albo klient). Postęp liczony przy
    odczycie (`dzik_os.nawyki`); GRADUATED = absolutorium (utrwalony),
    ARCHIVED = wymieniony/usunięty (historia odhaczeń zostaje)."""

    __tablename__ = "habits"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    days_of_week: Mapped[str] = mapped_column(String(30), default="1,2,3,4,5,6,7")
    target_days: Mapped[int] = mapped_column(Integer, default=66)
    author_id: Mapped[str] = mapped_column(String(40))
    author_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_on: Mapped[str] = mapped_column(String(40))  # YYYY-MM-DD
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE / GRADUATED / ARCHIVED
    graduated_on: Mapped[str | None] = mapped_column(String(40), nullable=True)
    #: Klient przyjął absolutorium („Zostaw tak jak jest”) — karta zwija się do jednej linii.
    ack_on: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class HabitCompletion(Base):
    """Odhaczenie nawyku na dzień — jeden wpis na (nawyk, dzień); cofnięcie
    usuwa wpis (idempotentne w obie strony)."""

    __tablename__ = "habit_completions"
    __table_args__ = (UniqueConstraint("habit_id", "completed_on"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    habit_id: Mapped[str] = mapped_column(ForeignKey("habits.id"), index=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    completed_on: Mapped[str] = mapped_column(String(40))  # YYYY-MM-DD
    status: Mapped[str] = mapped_column(String(20), default="DONE")
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ExerciseRecord(Base):
    """Rekord osobisty (0.66.0, spec Monitoring/Postępy §11.1) — WYŁĄCZNIE
    względem własnej historii klienta. Pełna historia: pobity rekord dostaje
    `superseded_at` (data pobicia), nie jest nadpisywany. Wiersze są
    przeliczane deterministycznie z serii (`postepy.rekordy`) przy zapisie
    sesji i w backfillu, więc korekta serii cofa rekord sama z siebie.
    `exercise_key` = znormalizowana nazwa ćwiczenia (wariant = osobne
    ćwiczenie); `set_ref` = "<id wpisu>:<indeks serii>"."""

    __tablename__ = "exercise_records"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    exercise_key: Mapped[str] = mapped_column(String(300), index=True)
    exercise_name: Mapped[str] = mapped_column(String(300))
    # WEIGHT / REPS_AT_WEIGHT / SET_VOLUME / SESSION_VOLUME / E1RM (miejsce na TIME/DISTANCE)
    record_type: Mapped[str] = mapped_column(String(20))
    value: Mapped[float] = mapped_column(Float)
    secondary_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    set_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    achieved_on: Mapped[str] = mapped_column(String(40))  # YYYY-MM-DD
    previous_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    equaled_on: Mapped[str | None] = mapped_column(String(40), nullable=True)
    superseded_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class TrainingWeekAggregate(Base):
    """Agregat tygodnia treningowego (0.66.0, §11.2): tonaż, serie per grupa
    mięśniowa, sesje wykonane i zaplanowane — liczony przy zapisie sesji
    i w backfillu, nie od zera przy każdym wejściu w zakładkę."""

    __tablename__ = "training_week_aggregates"
    __table_args__ = (UniqueConstraint("client_id", "week_start"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    week_start: Mapped[str] = mapped_column(String(40))  # poniedziałek, YYYY-MM-DD
    sessions_count: Mapped[int] = mapped_column(Integer, default=0)
    planned_count: Mapped[int] = mapped_column(Integer, default=0)
    tonnage_kg: Mapped[float] = mapped_column(Float, default=0.0)
    sets_by_group_json: Mapped[str] = mapped_column(Text, default="{}")
    session_days_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class PlanWeekdayChoice(Base):
    """Dni treningowe (0.71.0): nakładka klienta na dni tygodnia planu
    trenera — jeden wiersz per (klient, plan). `choices_json` = lista
    `{day_key, weekday|null}` (klucz = `day.id` wersji albo `idx:<n>`).
    Wersje planu pozostają niemutowalne; to preferencja klienta, nadpisywana
    kolejnym zapisem (zdarzenie audytu `PLAN_WEEKDAYS_SET` zostaje).
    `author_id` = klient albo trener z relacją i zgodą."""

    __tablename__ = "plan_weekday_choices"
    __table_args__ = (UniqueConstraint("client_id", "plan_id"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("training_plans.id"), index=True)
    choices_json: Mapped[str] = mapped_column(Text, default="[]")
    author_id: Mapped[str] = mapped_column(String(40))
    author_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    version: Mapped[int] = mapped_column(Integer, default=1)


class ExerciseBlock(Base):
    """Blok rozgrzewki, aerobów (cardio) albo rozciągania (0.73.0, CARDIO od
    0.76.0) — byt katalogowy trenera, broadcast jak `Exercise` (nie dane
    klienta). `kind` WARMUP/CARDIO/STRETCH, `level` (POCZATKUJACY/
    SREDNIOZAAWANSOWANY/ZAAWANSOWANY; NULL dla rozciągania — bez poziomów),
    `variant` G/D/C (góra/dół/całe ciało; dla CARDIO nie dotyczy — kolumna
    jest NOT NULL od migracji 39, więc blok CARDIO ma pusty napis, a API
    zwraca `null`), `items_json` = lista `{exercise_id|null, name, dose,
    note}` (dla CARDIO pozycje opisowe bez karty), `cardio_json` (migracja
    41) = preset `CardioIn` policzony silnikiem bez danych klienta — tylko
    dla CARDIO, cel dominujący w `goal_mix`. Pozycja planu niesie migawkę
    treści bloku, więc archiwizacja (`status` ARCHIVED, nigdy kasowanie) nie
    psuje planów. `source` mówi, skąd treść: „wbudowany — do przeglądu
    trenera” albo „trener”."""

    __tablename__ = "exercise_blocks"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    coach_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    level: Mapped[str | None] = mapped_column(String(30), nullable=True)
    variant: Mapped[str] = mapped_column(String(4))
    name: Mapped[str] = mapped_column(String(300))
    duration_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    items_json: Mapped[str] = mapped_column(Text, default="[]")
    cardio_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(120), default="trener")
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE/ARCHIVED
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


# ---------------------------------------------------------------------------
# KuSobieOS (0.81.0) — próby na sobie i model siebie.
#
# Tabele są TRWAŁOŚCIĄ, nie logiką: reguły należą do Core Human OS
# (`hos_engine.experiment_engine`, `hos_engine.self_model`) i są z niego
# wołane przez `proby/mostek.py`. Ten sam wzorzec, co zgody w `hos_bridge`:
# wiersz jest źródłem trwałości, decyzja zapada w Core.
#
# Kolumny `*_json` niosą struktury, których kształtem włada Core (hipoteza,
# protokół, metryki, test nadrzędny, wynik). Nie rozbijamy ich na kolumny,
# bo wtedy aplikacja zaczęłaby współdecydować o kształcie — a nie ma do tego
# prawa (warstwa niższa nie redefiniuje wyższej). Rozbite na kolumny jest
# tylko to, po czym naprawdę filtrujemy albo co musi być sprawdzalne bez
# deserializacji.
# ---------------------------------------------------------------------------


class Proba(Base):
    """Jedna próba na sobie (N-of-1). Odpowiada `hos_engine.experiment_engine
    .Experiment`; `state` to `CycleState`, `process_class` to `ProcessClass`,
    `outcome` to `OutcomeCode` (osiem kodów — NIE trzy, w tym osobne R- dla
    „zaszkodziło", którego nie wolno zrównać z brakiem efektu).

    `pytanie` to sformułowanie człowieka („czy wieczorny trening psuje mi
    sen?") — wejście do interfejsu. Hipoteza w `hypothesis_json` jest jego
    sprowadzeniem do zdania sprawdzalnego i ma własną historię wersji.

    `launch_thresholds_json` zapisujemy w chwili startu i NIGDY nie
    aktualizujemy: różnica wobec bieżących progów w `metrics_json` jest
    jedynym dowodem, że próg ruszono po starcie, a Core na tej podstawie
    oznacza wynik jako poszukiwawczy."""

    __tablename__ = "proby"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    pytanie: Mapped[str] = mapped_column(Text)
    dziedzina: Mapped[str] = mapped_column(String(40), default="body")
    process_class: Mapped[str] = mapped_column(String(30))
    evidence_domain: Mapped[str] = mapped_column(String(20))
    baseline_quality: Mapped[str] = mapped_column(String(10), default="BL0")
    state: Mapped[str] = mapped_column(String(20), default="DRAFT", index=True)
    consent_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    hypothesis_json: Mapped[str] = mapped_column(Text)
    protocol_json: Mapped[str] = mapped_column(Text)
    metrics_json: Mapped[str] = mapped_column(Text)
    master_test_json: Mapped[str] = mapped_column(Text)
    hypothesis_history_json: Mapped[str] = mapped_column(Text, default="[]")
    protocol_history_json: Mapped[str] = mapped_column(Text, default="[]")
    launch_thresholds_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    launched_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(10), nullable=True)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ProbaObserwacja(Base):
    """Pomiar w próbie. `source` to `ObservationSource` — §4.2 źródła zakazuje
    ich cichego łączenia, więc pomiar z urządzenia i pomiar z własnej oceny
    pozostają osobnymi wierszami na zawsze, nawet dla tej samej metryki i
    tego samego dnia. `day` jest numerem dnia protokołu, nie datą: protokół
    może zacząć się kiedy indziej, niż został zapisany."""

    __tablename__ = "proba_obserwacje"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    proba_id: Mapped[str] = mapped_column(ForeignKey("proby.id"), index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    metric_id: Mapped[str] = mapped_column(String(40), index=True)
    day: Mapped[int] = mapped_column(Integer)
    value: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(20))
    recorded_at: Mapped[str] = mapped_column(String(40), default=now_iso)

    __table_args__ = (Index("ix_proba_obs_metryka_dzien", "proba_id", "metric_id", "day"),)


class ProbaZdarzenieBezpieczenstwa(Base):
    """Zdarzenie niepożądane w próbie (`SafetyEvent`). `severity` to
    `SafetySeverity` SE0–SE4; Core sam wymusza reakcję (SE2 → wstrzymanie,
    SE3/SE4 → zatrzymanie i eskalacja), a `reaction` zapisuje, co się
    faktycznie stało. Append-only: zdarzenia nie są edytowane ani usuwane."""

    __tablename__ = "proba_zdarzenia_bezpieczenstwa"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    proba_id: Mapped[str] = mapped_column(ForeignKey("proby.id"), index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    severity: Mapped[str] = mapped_column(String(10))
    description: Mapped[str] = mapped_column(Text)
    day: Mapped[int] = mapped_column(Integer)
    reaction: Mapped[str] = mapped_column(String(200), default="")
    recorded_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class WpisModeluSiebie(Base):
    """Jeden wpis w modelu siebie. Odwzorowuje `hos_engine.human_model
    .HumanRecord`, bo to Core włada jego semantyką.

    Rozróżnienie, które jest całym sensem tej tabeli, niesie
    `evidence_type`: DECLARATION (powiedziałeś to o sobie), OBSERVATION
    (zmierzono), HYPOTHESIS (przypuszczenie, wymaga wskazania na czym się
    opiera). Hipoteza NIGDY nie udaje pomiaru — `evidence_refs_json` jest
    przy OBSERVATION i HYPOTHESIS obowiązkowe i wskazuje na próbę albo
    wypowiedź, z której wpis się wziął.

    Korekta nie nadpisuje: tworzy nowy wiersz z `supersedes`, a stary
    dostaje `status` SUPERSEDED i zostaje widoczny. Odrzucenie przez
    człowieka daje CONTESTED, nigdy usunięcie.

    Magazyn `hos_engine.self_model_store.SQLiteSelfModelStore` celowo NIE
    jest tu użyty: jego `save_snapshot` kasuje i przepisuje wiersze
    WSZYSTKICH osób naraz, co dla narzędzia jednoosobowego jest w porządku,
    a dla serwera oznacza utratę zapisów przy równoległości i wczytywanie
    cudzych danych do pamięci. Core zostaje nietknięty; trwałość robimy
    po stronie aplikacji, per osoba — co jest też warunkiem usuwania i
    eksportu danych na żądanie jednej osoby."""

    __tablename__ = "model_siebie_wpisy"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    subject_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    domain: Mapped[str] = mapped_column(String(40), index=True)
    key: Mapped[str] = mapped_column(String(120))
    value_json: Mapped[str] = mapped_column(Text)
    evidence_type: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[float] = mapped_column(Float)
    source_id: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)
    supersedes: Mapped[str | None] = mapped_column(String(40), nullable=True)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_refs_json: Mapped[str] = mapped_column(Text, default="[]")
    unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    consent_scope: Mapped[str | None] = mapped_column(String(60), nullable=True)
    valid_from: Mapped[str | None] = mapped_column(String(40), nullable=True)
    valid_to: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_confirmed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    zrodlo_proby_id: Mapped[str | None] = mapped_column(
        ForeignKey("proby.id"), nullable=True, index=True
    )
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class NapiecieModeluSiebie(Base):
    """Sprzeczność między dwoma wpisami (`hos_engine.self_model.Tension`).
    Sprzeczność jest informacją, nie błędem do wygładzenia: nie uśredniamy
    wpisów i nie wybieramy „nowszego". Rozstrzyga wyłącznie człowiek, a
    `resolution` zapisuje czym rozstrzygnął."""

    __tablename__ = "model_siebie_napiecia"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    subject_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    record_a: Mapped[str] = mapped_column(ForeignKey("model_siebie_wpisy.id"))
    record_b: Mapped[str] = mapped_column(ForeignKey("model_siebie_wpisy.id"))
    note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="OPEN", index=True)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)

    __table_args__ = (UniqueConstraint("record_a", "record_b", name="uq_napiecie_para"),)
