from dataclasses import dataclass
from typing import Protocol


class LLMError(Exception):
    """Transport failure or non-JSON output from a provider."""


class ReplayMiss(LLMError):
    """Replay mode found no recorded response for this request."""


class ResidencyError(Exception):
    """A non-public document was about to be sent to a non-local model."""


@dataclass(frozen=True)
class Capabilities:
    local: bool
    max_input_tokens: int
    json_schema: bool


class LLMProvider(Protocol):
    name: str
    model: str
    capabilities: Capabilities

    def generate_json(self, system: str, prompt: str, schema: dict) -> dict: ...


def parse_json_object(text: str | None) -> dict:
    import json

    try:
        out = json.loads(text or "")
    except (TypeError, ValueError) as exc:
        raise LLMError("model returned non-JSON output") from exc
    if not isinstance(out, dict):
        raise LLMError("model returned JSON that is not an object")
    return out


def guard(provider: LLMProvider, document) -> None:
    """Residency: internal/confidential documents may only go to a local model."""
    from saakshya.domain import Confidentiality

    if document.confidentiality in {
        Confidentiality.internal,
        Confidentiality.confidential,
    } and not provider.capabilities.local:
        raise ResidencyError(
            f"{document.confidentiality} document may not be sent to non-local provider "
            f"{provider.name!r}"
        )
