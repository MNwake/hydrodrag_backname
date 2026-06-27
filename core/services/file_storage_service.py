"""Private file storage for waiver evidence (temp sessions and permanent packages)."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from uuid import uuid4

PRIVATE_ROOT = Path("assets/private")
TEMP_PREFIX = "temp-waivers"
PERMANENT_PREFIX = "waivers"

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_SIGNATURE_EXTENSIONS = {".png"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024


class FileStorageService:
    @staticmethod
    def sha256(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    @classmethod
    def _temp_dir(cls, session_id: str) -> Path:
        path = PRIVATE_ROOT / TEMP_PREFIX / session_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    @classmethod
    def _permanent_dir(cls, waiver_id: str) -> Path:
        path = PRIVATE_ROOT / PERMANENT_PREFIX / waiver_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    @classmethod
    def storage_key_temp(cls, session_id: str, filename: str) -> str:
        return f"{TEMP_PREFIX}/{session_id}/{filename}"

    @classmethod
    def storage_key_permanent(cls, waiver_id: str, filename: str) -> str:
        return f"{PERMANENT_PREFIX}/{waiver_id}/{filename}"

    @classmethod
    def get_path(cls, storage_key: str) -> Path:
        return PRIVATE_ROOT / storage_key

    @classmethod
    def validate_image(cls, data: bytes, *, filename: str) -> None:
        if len(data) > MAX_UPLOAD_BYTES:
            raise ValueError("File exceeds maximum allowed size")
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            raise ValueError(f"Unsupported image type: {ext or 'unknown'}")

    @classmethod
    def validate_signature(cls, data: bytes, *, filename: str) -> None:
        if len(data) > MAX_UPLOAD_BYTES:
            raise ValueError("File exceeds maximum allowed size")
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_SIGNATURE_EXTENSIONS:
            raise ValueError("Signature must be a PNG image")

    @classmethod
    def store_temp(cls, session_id: str, filename: str, data: bytes) -> str:
        dest = cls._temp_dir(session_id) / filename
        dest.write_bytes(data)
        return cls.storage_key_temp(session_id, filename)

    @classmethod
    def store_permanent(cls, waiver_id: str, filename: str, data: bytes) -> str:
        dest = cls._permanent_dir(waiver_id) / filename
        dest.write_bytes(data)
        return cls.storage_key_permanent(waiver_id, filename)

    @classmethod
    def promote_temp_to_permanent(
        cls,
        session_id: str,
        waiver_id: str,
        files: dict[str, str],
    ) -> dict[str, str]:
        """Move temp files to permanent storage. keys: logical name, values: temp storage_key."""
        result: dict[str, str] = {}
        for logical_name, temp_key in files.items():
            src = cls.get_path(temp_key)
            if not src.exists():
                raise FileNotFoundError(f"Missing temp file: {temp_key}")
            filename = src.name
            dest_key = cls.storage_key_permanent(waiver_id, filename)
            dest = cls.get_path(dest_key)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
            result[logical_name] = dest_key
        cls.delete_temp_directory(session_id)
        return result

    @classmethod
    def delete_temp_directory(cls, session_id: str) -> None:
        path = PRIVATE_ROOT / TEMP_PREFIX / session_id
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)

    @classmethod
    def new_filename(cls, prefix: str, ext: str) -> str:
        return f"{prefix}_{uuid4().hex}{ext}"
