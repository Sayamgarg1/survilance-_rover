"""Secure image upload processing: format allowlist, size cap, random name, EXIF stripping."""

import io
from pathlib import Path
import secrets
from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import get_settings

settings = get_settings()

ALLOWED_FORMATS: dict[str, tuple[str, str]] = {
    "JPEG": (".jpg", "image/jpeg"),
    "PNG": (".png", "image/png"),
}


class UploadValidationError(ValueError):
    """Raised when an uploaded attachment violates size or type constraints."""


def save_pil_image_cleanly(
    pil_image: Image.Image,
    fmt: str,
    subdir: str = "",
) -> tuple[str, str]:
    """Strip all metadata from a PIL Image and save with a random filename inside UPLOAD_DIR."""
    ext, mime_type = ALLOWED_FORMATS[fmt]
    oriented = ImageOps.exif_transpose(pil_image)
    if fmt == "JPEG":
        target = oriented.convert("RGB")
    else:
        target = (
            oriented.convert("RGBA")
            if oriented.mode in {"RGBA", "LA", "P"}
            else oriented.convert("RGB")
        )

    clean_image = Image.frombytes(target.mode, target.size, target.tobytes())

    target_dir = settings.upload_dir / subdir if subdir else settings.upload_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    random_name = f"{secrets.token_hex(16)}{ext}"
    relative_name = f"{subdir}/{random_name}" if subdir else random_name

    dest_path = (target_dir / random_name).resolve()
    if settings.upload_dir.resolve() not in dest_path.parents:
        raise UploadValidationError("Invalid storage path.")

    if fmt == "JPEG":
        clean_image.save(dest_path, format="JPEG", quality=88, optimize=True)
    else:
        clean_image.save(dest_path, format="PNG", optimize=True)

    return relative_name, mime_type


async def process_and_save_image(
    file: UploadFile | None,
    subdir: str = "",
) -> tuple[str | None, str | None]:
    """Validate JPG/PNG <= 3 MB, strip EXIF/metadata, save with random name outside web root."""
    if file is None or not file.filename or not file.filename.strip():
        return None, None

    max_bytes = settings.max_upload_bytes
    chunks: list[bytes] = []
    total = 0

    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise UploadValidationError("Image file exceeds the 3 MB maximum limit.")
        chunks.append(chunk)

    raw_bytes = b"".join(chunks)
    if not raw_bytes:
        raise UploadValidationError("Uploaded file is empty.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as probe:
            fmt = (probe.format or "").upper()
            probe.verify()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise UploadValidationError("Invalid or unsupported image. Only JPG and PNG are accepted.") from exc

    if fmt not in ALLOWED_FORMATS:
        raise UploadValidationError("Only JPG and PNG images are allowed.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            return save_pil_image_cleanly(img, fmt, subdir=subdir)
    except UploadValidationError:
        raise
    except Exception as exc:
        raise UploadValidationError("Could not process image safely.") from exc


def get_safe_upload_path(filename: str) -> Path | None:
    """Resolve stored upload relative filename strictly inside UPLOAD_DIR."""
    if not filename or "\\" in filename or ".." in filename:
        return None
    parts = Path(filename).parts
    if any(p in {"", ".", ".."} for p in parts):
        return None
    upload_root = settings.upload_dir.resolve()
    candidate = (upload_root / filename).resolve()
    if upload_root not in candidate.parents or not candidate.is_file():
        return None
    return candidate
