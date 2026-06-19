from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, Literal

FillMethod = Literal["fill", "select", "check", "upload"]


class ExecutionMode(Enum):
    DRY_RUN = auto()
    REAL = auto()


@dataclass
class FieldLocator:
    selector: str
    fill_method: FillMethod = "fill"
    # Wait for this selector before filling — needed for Livewire-populated dropdowns
    wait_for: str | None = None


@dataclass
class FormDefinition:
    name: str
    url: str  # may contain {placeholders} for url_params
    submit_selector: str
    intercept_pattern: str
    fields: dict[str, FieldLocator]


@dataclass
class FormPayload:
    values: dict[str, Any]


@dataclass
class LoginCredentials:
    username: str
    password: str


@dataclass
class SubmissionResult:
    mode: ExecutionMode
    payload: FormPayload
    intercepted_request: dict | None = None
    response_status: int | None = None
    error: str | None = None

    @property
    def success(self) -> bool:
        return self.error is None
