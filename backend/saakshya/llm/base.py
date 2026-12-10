import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from saakshya.models import Document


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

    def generate_json(
        self, system: str, prompt: str, schema: dict, *, sensitive: bool = False
    ) -> dict: ...


def parse_json_object(text: str | None) -> dict:
    try:
        out = json.loads(text or "")
    except (TypeError, ValueError) as exc:
        raise LLMError("model returned non-JSON output") from exc
    if not isinstance(out, dict):
        raise LLMError("model returned JSON that is not an object")
    return out


def guard(provider: LLMProvider, document) -> None:
    """Residency, fail closed: only a public document may go to a non-local model.

    Anything else (internal, confidential, None, an unknown value) is refused.
    """
    from saakshya.domain import Confidentiality

    if document.confidentiality != Confidentiality.public and not provider.capabilities.local:
        raise ResidencyError(
            f"{document.confidentiality!s} document may not be sent to non-local provider "
            f"{provider.name!r}"
        )


def generate_for(
    provider: LLMProvider,
    documents: "Sequence[Document]",
    system: str,
    prompt: str,
    schema: dict,
) -> dict:
    """Residency-checked generation. Extractors MUST call this, never generate_json directly.

    Guards every document, then marks the call sensitive when any document is not public so
    the replay cache keeps its recording out of the public replay directory.
    """
    from saakshya.domain import Confidentiality

    for d in documents:
        guard(provider, d)
    sensitive = any(d.confidentiality != Confidentiality.public for d in documents)
    return provider.generate_json(system, prompt, schema, sensitive=sensitive)
