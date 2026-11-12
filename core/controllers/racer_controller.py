# core/controllers/racer_controller.py
from pathlib import Path

from fastapi import UploadFile

from core.models.racer import Racer
from utils import utcnow
from utils.pdf_service import PDFService


class RacerController:
    PROFILE_IMAGE_DIR = Path("assets/racers/profile")
    BANNER_IMAGE_DIR = Path("assets/racers/banner")

    def __init__(self, model: Racer):
        self.model = model

    @classmethod
    async def create_racer(self, payload: 'RacerCreate') -> Racer:
        racer = Racer.objects(email=payload.email.strip()).first()

        data = payload.model_dump(exclude_unset=True)
        data = {k: v.strip() if isinstance(v, str) else v for k, v in data.items()}

        if racer:
            for field, value in data.items():
                setattr(racer, field, value)
        else:
            racer = Racer(**data)

        racer.save()
        return racer

    async def update_racer(self, payload: 'RacerUpdate') -> Racer:
        data = payload.model_dump(exclude_unset=True)
        data = self._normalize_strings(data)

        for field, value in data.items():
            setattr(self.model, field, value)

        self.model.save()
        return self.model

    async def update_profile_image(self, file: UploadFile) -> Racer:
        racer_dir = Path(f"assets/racers/{self.model.id}")
        racer_dir.mkdir(parents=True, exist_ok=True)

        ext = Path(file.filename).suffix.lower() or ".jpg"
        file_path = racer_dir / f"profile{ext}"

        contents = await file.read()
        file_path.write_bytes(contents)

        self.model.profile_image_path = f"assets/racers/{self.model.id}/profile{ext}"
        self.model.profile_image_updated_at = utcnow()
        self.model.save()

        return self.model

    async def update_banner_image(self, file: UploadFile) -> Racer:
        racer_dir = Path(f"assets/racers/{self.model.id}")
        racer_dir.mkdir(parents=True, exist_ok=True)

        ext = Path(file.filename).suffix.lower() or ".jpg"
        file_path = racer_dir / f"banner{ext}"

        contents = await file.read()
        file_path.write_bytes(contents)

        self.model.banner_image_path = f"assets/racers/{self.model.id}/banner{ext}"
        self.model.banner_image_updated_at = utcnow()
        self.model.save()

        return self.model


    async def upload_waiver(self, file: UploadFile) -> Racer:
        signed_at = utcnow()
        timestamp = signed_at.strftime("%Y%m%d_%H%M%S")

        pdf_path = await PDFService.save_pdf(
            owner_type="racers",
            owner_id=str(self.model.id),
            name=f"waiver_{timestamp}",
            file=file,
        )

        # Initialize list if missing
        if not self.model.waiver_paths:
            self.model.waiver_paths = []

        self.model.waiver_paths.append(pdf_path)
        self.model.waiver_signed_at = signed_at

        self.model.save()
        return self.model

    async def add_pwc(self, pwc_id: str) -> Racer:
        pwc_id = pwc_id.strip()

        if not pwc_id:
            raise ValueError("PWC ID cannot be empty")

        # The same race number may be used on more than one ski.
        if not self.model.pwc_id:
            self.model.pwc_id = []

        self.model.pwc_id.append(pwc_id)
        self.model.save()

        return self.model


    def _normalize_strings(self, data: dict) -> dict:
        def clean(value):
            if isinstance(value, str):
                return " ".join(value.strip().split())
            return value

        return {k: clean(v) for k, v in data.items()}



    def _pwc_slot(self, pwc_id: str, index: int | None) -> int:
        """Return the list slot for this number.

        When index is set, that slot must still hold pwc_id so a stale index
        cannot overwrite a different ski. Without an index, the first match is
        used so older clients keep working.
        """
        entries = self.model.pwc_id or []
        if index is not None:
            if index < 0 or index >= len(entries) or entries[index] != pwc_id:
                raise ValueError(f"PWC ID '{pwc_id}' not found")
            return index

        if pwc_id not in entries:
            raise ValueError(f"PWC ID '{pwc_id}' not found")
        return entries.index(pwc_id)

    async def update_pwc(self, pwc_id: str, new_name: str, index: int | None = None) -> Racer:
        pwc_id = pwc_id.strip()
        new_name = " ".join(new_name.strip().split())

        if not pwc_id:
            raise ValueError("Original PWC ID cannot be empty")

        if not new_name:
            raise ValueError("New PWC name cannot be empty")

        slot = self._pwc_slot(pwc_id, index)
        self.model.pwc_id[slot] = new_name

        self.model.save()
        return self.model

    async def delete_pwc(self, pwc_id: str, index: int | None = None) -> Racer:
        pwc_id = " ".join(pwc_id.strip().split())

        if not pwc_id:
            raise ValueError("PWC ID cannot be empty")

        slot = self._pwc_slot(pwc_id, index)
        del self.model.pwc_id[slot]

        self.model.save()
        return self.model