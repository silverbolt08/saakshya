from google import genai

from saakshya.llm.base import Capabilities, LLMError, parse_json_object


class GeminiProvider:
    name = "gemini"

    def __init__(self, settings):
        self.model = settings.gemini_model
        self._key = settings.gemini_api_key  # SecretStr | None; unwrapped only at the client
        self.capabilities = Capabilities(local=False, max_input_tokens=1_000_000, json_schema=True)

    def __repr__(self) -> str:
        return f"GeminiProvider(model={self.model!r})"

    def generate_json(
        self, system: str, prompt: str, schema: dict, *, sensitive: bool = False
    ) -> dict:
        if self._key is None:
            raise LLMError("GEMINI_API_KEY not set")
        try:
            client = genai.Client(api_key=self._key.get_secret_value())
            resp = client.models.generate_content(
                model=self.model,
                contents=prompt,
                config={
                    "system_instruction": system,
                    "response_mime_type": "application/json",
                    "response_json_schema": schema,
                    "temperature": 0,
                    "seed": 0,
                },
            )
            text = resp.text
        except Exception as exc:  # noqa: BLE001
            msg = f"gemini call failed: {type(exc).__name__}"
            raise LLMError(msg) from None  # drop the message: it may echo the key
        return parse_json_object(text)
