# core/models/base_document.py
from mongoengine import Document, DateTimeField, StringField, ListField, EmbeddedDocumentField, \
    EmbeddedDocumentListField

from utils import utcnow


class BaseDocument(Document):
    created_at = DateTimeField(default=utcnow)
    updated_at = DateTimeField(default=utcnow)

    meta = {
        "abstract": True
    }

    def to_dict(self) -> dict:
        """
        Converts MongoEngine document to a clean dict
        suitable for Pydantic serialization.
        """
        data = self.to_mongo().to_dict()

        # Convert ObjectId → str
        data["id"] = str(data.pop("_id"))

        return data

    def _normalize_string(self, field_name: str, value: str) -> str:
        normalized = " ".join(value.strip().split())
        if field_name == "email":
            normalized = normalized.lower()
        return normalized

    def clean(self):
        """
        Normalize:
        - StringField (trim + collapse spaces; lowercase email)
        - ListField(StringField)
        - EmbeddedDocumentField (recursive)
        - EmbeddedDocumentListField (recursive)
        """
        for field_name, field in self._fields.items():
            value = getattr(self, field_name, None)

            if value is None:
                continue

            # Direct StringField
            if isinstance(field, StringField) and isinstance(value, str):
                setattr(self, field_name, self._normalize_string(field_name, value))

            # ListField(StringField)
            elif isinstance(field, ListField) and isinstance(field.field, StringField) and isinstance(value, list):
                cleaned = [
                    self._normalize_string(field_name, v) if isinstance(v, str) else v
                    for v in value
                ]
                setattr(self, field_name, cleaned)

            # EmbeddedDocumentField
            elif isinstance(field, EmbeddedDocumentField) and value:
                if hasattr(value, "clean"):
                    value.clean()

            # EmbeddedDocumentListField
            elif isinstance(field, EmbeddedDocumentListField) and isinstance(value, list):
                for item in value:
                    if hasattr(item, "clean"):
                        item.clean()

    def save(self, *args, **kwargs):
        self.updated_at = utcnow()

        # 🔥 Ensure normalization runs every save
        self.clean()

        return super().save(*args, **kwargs)
