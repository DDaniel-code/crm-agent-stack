"""Records people enter: users, customer forms, contacts and follow-ups."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Role = Literal["viewer", "editor", "admin"]
ROLE_RANK: dict[str, int] = {"viewer": 0, "editor": 1, "admin": 2}
SEGMENTS = ("SMB", "Mid-Market", "Enterprise")
FollowUpKind = Literal["call", "email", "meeting", "note"]

USERNAME_PATTERN = r"^[a-z0-9][a-z0-9._-]{2,31}$"
CUSTOMER_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{2,31}$"
MIN_PASSWORD_LENGTH = 10


def _clean(value: str) -> str:
    return " ".join(value.split())


# ---------------------------------------------------------------- users


class User(BaseModel):
    username: str
    display_name: str
    role: Role
    active: bool = True
    created_at: str | None = None

    def can(self, minimum_role: str) -> bool:
        return ROLE_RANK[self.role] >= ROLE_RANK[minimum_role]


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class LoginResponse(BaseModel):
    token: str
    expires_at: str
    user: User


class UserCreate(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    display_name: str = Field(min_length=1, max_length=80)
    role: Role = "viewer"
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=256)

    @field_validator("username", mode="before")
    @classmethod
    def _lower(cls, value: str) -> str:
        return str(value).strip().lower()


class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    role: Role | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=MIN_PASSWORD_LENGTH, max_length=256)


# ------------------------------------------------------------ customers


class CustomerInput(BaseModel):
    """The fields a person enters for a customer. Derived features are computed, not entered."""

    customer_name: str = Field(default="", max_length=120)
    segment: Literal["SMB", "Mid-Market", "Enterprise"]
    region: str = Field(min_length=1, max_length=40)
    customer_notes: str = Field(default="", max_length=2_000)
    licensed_seats: int = Field(ge=1, le=1_000_000)
    active_seat_ratio_30d: float = Field(ge=0, le=1)
    champion_count: int = Field(ge=0, le=10_000)
    tenure_months: int = Field(ge=0, le=1_200)
    monthly_revenue: float = Field(ge=0, le=1_000_000_000)
    logins_30d: int = Field(ge=0, le=10_000_000)
    usage_change_pct: float = Field(ge=-100, le=10_000)
    support_tickets_90d: int = Field(ge=0, le=100_000)
    nps: int = Field(ge=-100, le=100)
    days_to_renewal: int = Field(ge=0, le=366)
    payment_failures_90d: int = Field(ge=0, le=1_000)
    onboarding_complete: bool

    @field_validator("customer_name", "region", "customer_notes", mode="before")
    @classmethod
    def _tidy(cls, value: object) -> str:
        return _clean(str(value)) if value is not None else ""


class CustomerCreate(CustomerInput):
    customer_id: str | None = Field(default=None, pattern=CUSTOMER_ID_PATTERN)

    @field_validator("customer_id", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        if value is None or not str(value).strip():
            return None
        return str(value).strip()


class CustomerChange(BaseModel):
    id: int
    customer_id: str
    action: Literal["created", "updated"]
    source: Literal["form", "import"]
    import_batch_id: int | None = None
    changes: dict[str, list]
    changed_by: str
    changed_at: str


class ImportRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=2_000_000)
    dry_run: bool = True


class ImportResult(BaseModel):
    dry_run: bool
    filename: str
    row_count: int
    created: list[str]
    updated: list[str]
    unchanged: list[str]
    import_batch_id: int | None = None


class ImportBatch(BaseModel):
    id: int
    filename: str
    content_sha256: str
    row_count: int
    created_count: int
    updated_count: int
    unchanged_count: int
    imported_by: str
    imported_at: str


# ------------------------------------------------- contacts and follow-ups


class ContactInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    title: str = Field(default="", max_length=120)
    email: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=40)
    is_primary: bool = False
    notes: str = Field(default="", max_length=1_000)

    @field_validator("name", "title", "email", "phone", "notes", mode="before")
    @classmethod
    def _tidy(cls, value: object) -> str:
        return _clean(str(value)) if value is not None else ""

    @field_validator("email")
    @classmethod
    def _email_shape(cls, value: str) -> str:
        if value and ("@" not in value or value.startswith("@") or value.endswith("@")):
            raise ValueError("email must look like name@example.com")
        return value


class Contact(ContactInput):
    id: int
    customer_id: str
    created_by: str
    created_at: str
    updated_by: str
    updated_at: str


class FollowUpInput(BaseModel):
    kind: FollowUpKind
    occurred_on: date
    summary: str = Field(min_length=1, max_length=2_000)
    outcome: str = Field(default="", max_length=1_000)
    contact_id: int | None = None
    next_step: str = Field(default="", max_length=500)
    next_step_due: date | None = None

    @field_validator("summary", "outcome", "next_step", mode="before")
    @classmethod
    def _tidy(cls, value: object) -> str:
        return str(value).strip() if value is not None else ""

    @field_validator("next_step_due")
    @classmethod
    def _due_needs_step(cls, value: date | None, info) -> date | None:
        if value is not None and not info.data.get("next_step"):
            raise ValueError("next_step_due needs a next_step")
        return value


class FollowUp(BaseModel):
    id: int
    customer_id: str
    customer_name: str = ""
    contact_id: int | None = None
    contact_name: str = ""
    kind: FollowUpKind
    occurred_on: str
    summary: str
    outcome: str = ""
    next_step: str = ""
    next_step_due: str | None = None
    next_step_done_at: str | None = None
    next_step_done_by: str | None = None
    created_by: str
    created_at: str
