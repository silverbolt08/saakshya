from collections.abc import Callable

from saakshya.llm.base import Capabilities, LLMError


class FakeProvider:
    name = "fake"
    model = "fake"

    def __init__(self, responses: list[dict] | Callable[[str, str, dict], dict], local: bool = True):
        self._responses = responses
        self._i = 0
        self.calls: list[tuple[str, str, dict]] = []
        self.capabilities = Capabilities(local=local, max_input_tokens=1_000_000, json_schema=True)

    def generate_json(
        self, system: str, prompt: str, schema: dict, *, sensitive: bool = False
    ) -> dict:
        self.calls.append((system, prompt, schema))
        if callable(self._responses):
            return self._responses(system, prompt, schema)
        if self._i >= len(self._responses):
            raise LLMError("FakeProvider has no more scripted responses")
        out = self._responses[self._i]
        self._i += 1
        return out
