import os
import re
import shutil
import subprocess
from contextlib import closing
from io import BytesIO
from pathlib import Path

import pypdfium2
from langdetect import DetectorFactory, LangDetectException, detect_langs
from PIL import Image, ImageOps, UnidentifiedImageError

DetectorFactory.seed = 0
LANG_NAMES = {"pt": "Português", "en": "Inglês", "ko": "Coreano"}
OCR_LANGUAGES = ("por", "eng", "kor")


def language(text):
    letters = sum(c.isalpha() for c in text)
    if letters < 18:
        return "Indeterminado"
    if len(re.findall(r"[가-힣]", text)) / letters >= 0.2:
        return "Coreano"
    try:
        ranked = detect_langs(text[:16_000])
    except LangDetectException:
        return "Indeterminado"
    return LANG_NAMES.get(ranked[0].lang, "Outro ou indeterminado") if ranked[0].prob >= 0.70 else "Indeterminado"


def configuration():
    command = shutil.which("tesseract")
    if not command:
        return None, ()
    directory = os.environ.get("RAM_TESSDATA", "")
    options = ["--tessdata-dir", str(Path(directory))] if directory else []
    try:
        result = subprocess.run([command, *options, "--list-langs"], check=True,
                                capture_output=True, text=True, timeout=6)
    except (subprocess.SubprocessError, OSError):
        return None, ()
    available = set(result.stdout.splitlines())
    langs = tuple(code for code in OCR_LANGUAGES if code in available)
    return ([command, "stdin", "stdout", *options, "-l", "+".join(langs), "--psm", "3"] if langs else None, langs)


def recognize(image, command):
    if not command:
        return ""
    image = ImageOps.exif_transpose(image)
    image.thumbnail((2400, 2400))
    buffer = BytesIO()
    image.convert("RGB").save(buffer, format="PNG")
    try:
        result = subprocess.run(command, input=buffer.getvalue(), capture_output=True, check=True, timeout=16)
    except (subprocess.SubprocessError, OSError):
        return ""
    return result.stdout.decode("utf-8", errors="replace").strip()


def image_text(data, command):
    try:
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > 25_000_000:
                raise ValueError("A imagem excede o limite de 25 megapixels.")
            return recognize(image, command)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise ValueError("A imagem não pôde ser aberta.") from exc


def pdf_page_text(data, index, command, document=None):
    if not command:
        return ""
    owned = document is None
    if owned:
        document = pypdfium2.PdfDocument(data)
    try:
        with closing(document[index]) as page:
            width, height = page.get_size()
            with closing(page.render(scale=min(2.4, 2200 / max(width, height)))) as bitmap:
                return recognize(bitmap.to_pil(), command)
    finally:
        if owned:
            document.close()
