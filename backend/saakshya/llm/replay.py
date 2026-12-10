import hashlib
import json
import os
import tempfile
from pathlib import Path

from saakshya.llm.base import LLMProvider, ReplayMiss


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class ReplayProvider:
    """Record/replay wrapper around a real provider (never calls it in replay mode).

    Files: <replay_dir>/<provider>/<key>.json; calls marked sensitive use the sibling
    directory `private_dir` instead (gitignored; defaults to the sibling replay_private/). The API key is never stored.
    Name, model and capabilities always come from the inner provider.
    """

    def __init__(
        self,
        inner: LLMProvider,
        replay_dir: Path,
        mode: str,
        private_dir: Path | None = None,
    ):
        if mode not in ("record", "replay"):
            raise ValueError(f"mode must be record or replay, got {mode!r}")
        self.inner = inner
        self.replay_dir = Path(replay_dir)
        self.private_dir = (
            Path(private_dir) if private_dir is not None else self.replay_dir.parent / "replay_private"
        )
        self.mode = mode
        self.name, self.model, self.capabilities = inner.name, inner.model, inner.capabilities

    def _key(self, system: str, prompt: str, schema: dict) -> str:
        blob = _canon(
            {
                "provider": self.name,
                "model": self.model,
                "system": system,
                "prompt": prompt,
                "schema": schema,
            }
        )
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def _read(self, path: Path) -> dict | None:
        """Recorded response, None if the file is absent or unparsable."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            resp = data["response"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return resp if isinstance(resp, dict) else None

    def generate_json(
        self, system: str, prompt: str, schema: dict, *, sensitive: bool = False
    ) -> dict:
        key = self._key(system, prompt, schema)
        base = self.private_dir if sensitive else self.replay_dir
        path = base / self.name / f"{key}.json"
        hit = self._read(path)
        if hit is not None:
            return hit
        if self.mode == "replay":
            raise ReplayMiss(f"no usable recorded response: {path}")
        out = self.inner.generate_json(system, prompt, schema, sensitive=sensitive)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = _canon(
            {
                "provider": self.name,
                "model": self.model,
                "local": self.capabilities.local,
                "response": out,
            }
        )
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return out
