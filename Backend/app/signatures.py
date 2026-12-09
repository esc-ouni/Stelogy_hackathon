from base64 import b64decode, b64encode
from io import BytesIO

from fastapi import HTTPException
from PIL import Image


def normalize_signature_png(value: str | None) -> bytes | None:
    if value is None:
        return None

    error = "The signature image is invalid. Draw it again or upload another image."
    try:
        with Image.open(BytesIO(b64decode(value, validate=True)), formats=["PNG"]) as source:
            if source.width > 720 or source.height > 240 or getattr(source, "is_animated", False):
                raise ValueError(error)
            image = source.convert("RGBA")
            bounds = image.getbbox()
            if not bounds:
                raise ValueError(error)
            image = image.crop(bounds)
            image.info.clear()
            output = BytesIO()
            image.save(output, format="PNG")
            return output.getvalue()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise HTTPException(status_code=422, detail=error) from None


def encode_signature_png(value: bytes | None) -> str | None:
    return b64encode(value).decode("ascii") if value else None
