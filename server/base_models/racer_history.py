from datetime import datetime

from pydantic import BaseModel


class RacerHistoryItem(BaseModel):
    event_id: str
    event_name: str
    event_date: datetime | None = None
    class_key: str
    class_name: str
    pwc_number: str | None = None
    placement: int
    wins: int
    losses: int


class RacerCareerStats(BaseModel):
    events_attended: int = 0
    total_races: int = 0
    wins: int = 0
    losses: int = 0
    win_percentage: float = 0.0
    podium_finishes: int = 0
    best_finish: int | None = None
    average_finish: float | None = None
