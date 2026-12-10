import ollama

from saakshya.llm.base import Capabilities, LLMError, parse_json_object

# qwen2.5:7b on an 8 GB GPU: Ollama defaults to a 2048-token context, so ask for 16k explicitly
# (KV cache about 1 GB). The input budget leaves a quarter of the window for the answer.
NUM_CTX = 16_384
MAX_INPUT_TOKENS = 12_000
# Cap the answer so a model stuck repeating itself ends at the window instead of running on
# (seen with qwen2.5:7b: 9,000+ tokens of repeated items). A capped answer is invalid JSON,
# which the caller treats as an error.
NUM_PREDICT = NUM_CTX - MAX_INPUT_TOKENS


class OllamaProvider:
    name = "ollama"

    def __init__(self, settings):
        self.model = settings.ollama_model
        self._host = settings.ollama_host
        self.capabilities = Capabilities(
            local=True, max_input_tokens=MAX_INPUT_TOKENS, json_schema=True
        )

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
                options={
                    "temperature": 0,
                    "seed": 0,
                    "num_ctx": NUM_CTX,
                    "num_predict": NUM_PREDICT,
                },
            )
            text = resp.message.content
        except Exception as exc:  # noqa: BLE001
            raise LLMError(f"ollama call failed: {type(exc).__name__}") from None
        return parse_json_object(text)
