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

        if self.model.pwc_id and pwc_id in self.model.pwc_id:
            raise ValueError(f"PWC ID '{pwc_id}' already added")

        # initialize list if missing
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



    async def update_pwc(self, pwc_id: str, new_name: str) -> Racer:
        pwc_id = pwc_id.strip()
        new_name = " ".join(new_name.strip().split())

        if not pwc_id:
            raise ValueError("Original PWC ID cannot be empty")

        if not new_name:
            raise ValueError("New PWC name cannot be empty")

        if not self.model.pwc_id or pwc_id not in self.model.pwc_id:
            raise ValueError(f"PWC ID '{pwc_id}' not found")

        # Prevent duplicates
        if new_name in self.model.pwc_id:
            raise ValueError(f"PWC name '{new_name}' already exists")

        index = self.model.pwc_id.index(pwc_id)
        self.model.pwc_id[index] = new_name

        self.model.save()
        return self.model

    async def delete_pwc(self, pwc_id: str) -> Racer:
        pwc_id = " ".join(pwc_id.strip().split())

        if not pwc_id:
            raise ValueError("PWC ID cannot be empty")

        if not self.model.pwc_id or pwc_id not in self.model.pwc_id:
            raise ValueError(f"PWC ID '{pwc_id}' not found")

        self.model.pwc_id.remove(pwc_id)

        self.model.save()
        return self.model