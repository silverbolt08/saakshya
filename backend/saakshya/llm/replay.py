import hashlib
import json
from pathlib import Path

from saakshya.llm.base import Capabilities, LLMProvider, ReplayMiss


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class ReplayProvider:
    """Record/replay wrapper. Files: <replay_dir>/<provider>/<key>.json (the API key is never stored)."""

    def __init__(self, inner: LLMProvider | None, replay_dir: Path, mode: str):
        if mode not in ("record", "replay"):
            raise ValueError(f"mode must be record or replay, got {mode!r}")
        if inner is None and mode == "record":
            raise ValueError("record mode needs an inner provider")
        self.inner = inner
        self.replay_dir = Path(replay_dir)
        self.mode = mode
        if inner is not None:
            self.name, self.model, self.capabilities = inner.name, inner.model, inner.capabilities
        else:
            self.name, self.model = "replay", "replay"
            self.capabilities = Capabilities(local=True, max_input_tokens=1_000_000, json_schema=True)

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

    def _find(self, key: str) -> Path | None:
        if self.inner is not None:
            p = self.replay_dir / self.name / f"{key}.json"
            return p if p.exists() else None
        return next(iter(self.replay_dir.glob(f"*/{key}.json")), None)

    def generate_json(self, system: str, prompt: str, schema: dict) -> dict:
        if self.inner is None:
            # Replay-only: provider/model are unknown, so match the key under each provider dir.
            hit = None
            for d in sorted(p for p in self.replay_dir.glob("*") if p.is_dir()):
                key = self._key_for(d.name, system, prompt, schema)
                if key and (d / f"{key}.json").exists():
                    hit = d / f"{key}.json"
                    break
            if hit is None:
                raise ReplayMiss("no recorded response for this request")
            return self._load(hit)
        key = self._key(system, prompt, schema)
        path = self._find(key)
        if self.mode == "replay":
            if path is None:
                raise ReplayMiss(f"no recorded response {self.name}/{key}")
            return self._load(path)
        if path is not None:
            return self._load(path)
        out = self.inner.generate_json(system, prompt, schema)
        path = self.replay_dir / self.name / f"{key}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            _canon(
                {
                    "provider": self.name,
                    "model": self.model,
                    "local": self.capabilities.local,
                    "response": out,
                }
            ),
            encoding="utf-8",
        )
        return out

    def _key_for(self, provider: str, system: str, prompt: str, schema: dict) -> str | None:
        # The model is part of the key, so try each recorded model for this provider.
        for f in (self.replay_dir / provider).glob("*.json"):
            try:
                meta = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                continue
            blob = _canon(
                {
                    "provider": meta["provider"],
                    "model": meta["model"],
                    "system": system,
                    "prompt": prompt,
                    "schema": schema,
                }
            )
            if hashlib.sha256(blob.encode("utf-8")).hexdigest() == f.stem:
                self.name, self.model = meta["provider"], meta["model"]
                self.capabilities = Capabilities(
                    local=bool(meta["local"]), max_input_tokens=1_000_000, json_schema=True
                )
                return f.stem
        return None

    @staticmethod
    def _load(path: Path) -> dict:
        return json.loads(path.read_text(encoding="utf-8"))["response"]
