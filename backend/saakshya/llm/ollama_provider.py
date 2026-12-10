import ollama

from saakshya.llm.base import Capabilities, LLMError, parse_json_object


class OllamaProvider:
    name = "ollama"

    def __init__(self, settings):
        self.model = settings.ollama_model
        self._host = settings.ollama_host
        self.capabilities = Capabilities(local=True, max_input_tokens=32_000, json_schema=True)

    def generate_json(
        self, system: str, prompt: str, schema: dict, *, sensitive: bool = False
    ) -> dict:
        try:
            client = ollama.Client(host=self._host)
            resp = client.chat(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                format=schema,
                options={"temperature": 0, "seed": 0},
            )
            text = resp.message.content
        except Exception as exc:  # noqa: BLE001
            raise LLMError(f"ollama call failed: {type(exc).__name__}") from None
        return parse_json_object(text)
