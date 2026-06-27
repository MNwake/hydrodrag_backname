from pydantic import BaseModel
from typing import Optional, List

from core.services.racer_display import racer_name_parts
from server.base_models import MongoReadModel


class MatchupBase(BaseModel):
    matchup_id: str
    racer_a: str
    racer_b: Optional[str] = None
    winner: Optional[str] = None
    bracket: str
    seed_a: int
    seed_b: Optional[int] = None
    is_bye: bool = False
    opponent_pending: bool = False

    @classmethod
    def from_mongo(cls, m) -> "MatchupBase":
        is_bye = bool(getattr(m, "is_bye", False))
        return cls(
            matchup_id=m.matchup_id,
            racer_a=str(m.racer_a.id),
            racer_b=str(m.racer_b.id) if m.racer_b else None,
            winner=str(m.winner.id) if m.winner else None,
            bracket=m.bracket,
            seed_a=m.seed_a,
            seed_b=m.seed_b,
            is_bye=is_bye,
            opponent_pending=(
                m.racer_b is None
                and m.racer_a is not None
                and not is_bye
            ),
        )



class RoundBase(MongoReadModel):
    id: str
    event_id: str
    class_key: str
    round_number: int
    matchups: List[MatchupBase]
    created_at: str
    updated_at: str
    is_complete: bool

    @classmethod
    def from_mongo(cls, document: "Round") -> "RoundBase":
        return cls(
            id=str(document.id),
            event_id=str(document.event.id),
            class_key=document.class_key,
            round_number=document.round_number,
            matchups=[MatchupBase.from_mongo(m) for m in document.matchups],
            created_at=document.created_at.isoformat(),
            updated_at=document.updated_at.isoformat(),
            is_complete=document.is_complete,
        )



class RoundCreate(BaseModel):
    class_key: str

class RegistrationRefBase(BaseModel):
    id: str
    racer_id: str
    racer_first_name: str | None = None
    racer_last_name: str | None = None
    pwc_identifier: str
    class_key: str
    losses: int
    is_paid: bool

    @classmethod
    def from_mongo(cls, reg):
        racer = reg.racer
        first, last = racer_name_parts(racer)
        return cls(
            id=str(reg.id),
            racer_id=str(racer.id) if racer else "",
            racer_first_name=first,
            racer_last_name=last,
            pwc_identifier=reg.pwc_identifier or "",
            class_key=reg.class_key,
            losses=reg.losses,
            is_paid=reg.is_paid,
        )

    @classmethod
    def synthetic_label(cls, label: str, *, class_key: str = "") -> "RegistrationRefBase":
        """Placeholder slot for API display (bye / awaiting opponent)."""
        return cls(
            id="",
            racer_id="",
            racer_first_name=label,
            racer_last_name=None,
            pwc_identifier="",
            class_key=class_key,
            losses=0,
            is_paid=False,
        )

class BracketsMatchupBase(BaseModel):
    matchup_id: str
    racer_a: RegistrationRefBase
    racer_b: Optional[RegistrationRefBase] = None
    winner: Optional[RegistrationRefBase] = None
    bracket: str
    seed_a: int
    seed_b: Optional[int] = None
    is_bye: bool = False
    opponent_pending: bool = False

    @classmethod
    def _racer_b_ref(cls, m) -> Optional[RegistrationRefBase]:
        if m.racer_b:
            return RegistrationRefBase.from_mongo(m.racer_b)
        is_bye = bool(getattr(m, "is_bye", False))
        class_key = getattr(m.racer_a, "class_key", "") or ""
        if is_bye:
            return RegistrationRefBase.synthetic_label("BYE", class_key=class_key)
        if m.racer_a is not None:
            return RegistrationRefBase.synthetic_label("TBD", class_key=class_key)
        return None

    @classmethod
    def from_mongo(cls, m):
        is_bye = bool(getattr(m, "is_bye", False))
        opponent_pending = (
            m.racer_b is None and m.racer_a is not None and not is_bye
        )
        return cls(
            matchup_id=m.matchup_id,
            racer_a=RegistrationRefBase.from_mongo(m.racer_a),
            racer_b=cls._racer_b_ref(m),
            winner=RegistrationRefBase.from_mongo(m.winner) if m.winner else None,
            bracket=m.bracket,
            seed_a=m.seed_a,
            seed_b=m.seed_b,
            is_bye=is_bye,
            opponent_pending=opponent_pending,
        )


class BracketsBase(BaseModel):
    id: str
    event_id: str
    class_key: str
    round_number: int
    matchups: List[BracketsMatchupBase]
    created_at: str
    updated_at: str
    is_complete: bool

    @classmethod
    def from_mongo(cls, document):
        return cls(
            id=str(document.id),
            event_id=str(document.event.id),
            class_key=document.class_key,
            round_number=document.round_number,
            matchups=[BracketsMatchupBase.from_mongo(m) for m in document.matchups],
            created_at=document.created_at.isoformat(),
            updated_at=document.updated_at.isoformat(),
            is_complete=document.is_complete,
        )
