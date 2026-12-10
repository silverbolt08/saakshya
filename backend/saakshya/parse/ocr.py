import logging
from functools import lru_cache
from pathlib import Path

import pytesseract
from PIL import Image
from pydantic import BaseModel
from pytesseract import Output

from saakshya.parse.types import WordBox
from saakshya.settings import get_settings

logger = logging.getLogger(__name__)


class OcrResult(BaseModel):
    text: str
    words: list[WordBox]  # coordinates in image pixels
    mean_confidence: float  # 0-100, mean over words with conf >= 0


def _configure() -> None:
    cmd = get_settings().tesseract_cmd
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd


def _tessdata_config() -> str:
    d = get_settings().tessdata_dir
    # Forward slashes and no quotes: pytesseract splits with shlex(posix=False) on Windows,
    # which keeps quote characters in the argument, so a path with a space cannot be passed.
    if d and " " in d.as_posix():
        raise ValueError(f"tessdata_dir must not contain a space (cannot be passed unquoted): {d}")
    return f"--tessdata-dir {d.as_posix()}" if d else ""


@lru_cache
def _installed_langs(cmd: str | None, config: str = "") -> frozenset[str]:
    return frozenset(pytesseract.get_languages(config=config))


def available_langs() -> set[str]:
    """Installed Tesseract languages; cached per tesseract command (one subprocess, not one per page)."""
    _configure()
    return set(_installed_langs(get_settings().tesseract_cmd, _tessdata_config()))


def ocr_image(image_path: Path, langs: str = "eng+hin") -> OcrResult:
    _configure()
    requested = [lang for lang in langs.split("+") if lang]
    have = available_langs()
    usable = [lang for lang in requested if lang in have]
    dropped = [lang for lang in requested if lang not in have]
    if not usable:
        raise RuntimeError(
            f"No requested OCR language is installed: wanted {requested}, "
            f"installed {sorted(have)}"
        )
    if dropped:
        logger.warning("OCR languages not installed, skipping: %s", ", ".join(dropped))

    with Image.open(image_path) as img:
        data = pytesseract.image_to_data(
            img, lang="+".join(usable), output_type=Output.DICT, config=_tessdata_config()
        )

    words: list[WordBox] = []
    confs: list[float] = []
    for i, raw in enumerate(data["text"]):
        text = raw.strip()
        conf = float(data["conf"][i])
        if not text or conf < 0:
            continue
        x, y = data["left"][i], data["top"][i]
        words.append(
            WordBox(text=text, x0=x, y0=y, x1=x + data["width"][i], y1=y + data["height"][i])
        )
        confs.append(conf)
    mean = sum(confs) / len(confs) if confs else 0.0
    return OcrResult(text=" ".join(w.text for w in words), words=words, mean_confidence=mean)
