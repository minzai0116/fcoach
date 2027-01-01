"""Portable squad choices; prices and player attributes are never trusted on restore."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


Grade = Annotated[int, Field(strict=True, ge=8, le=11)]
PlayerId = Annotated[int, Field(strict=True, ge=1, le=999_999)]
CardId = Annotated[int, Field(strict=True, ge=100_000_000, le=999_999_999)]
Slot = Annotated[str, Field(pattern=r'^[A-Z]{2,3}$')]
Style = Literal['balanced', 'runs', 'cross', 'possession', 'press']


class StoredModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class StoredPlayer(StoredModel):
    name: str = Field(min_length=1, max_length=80)
    player: PlayerId


class StoredPin(StoredPlayer):
    sp_id: CardId | None = None
    grade: Grade | None = None
    slot: Slot | None = None
    classes: list[Annotated[int, Field(strict=True, ge=1, le=999)]] = Field(default_factory=list, max_length=50)
    flexible_card: bool = False


class StoredTraitRule(StoredModel):
    codes: list[Annotated[int, Field(strict=True, ge=1, le=999)]] = Field(min_length=1, max_length=2)
    match: Literal['any', 'all']


class StoredSquadSettings(StoredModel):
    formation: str = Field(min_length=3, max_length=16)
    team: str = Field(min_length=1, max_length=80)
    color_id: Annotated[int, Field(strict=True, ge=1)] | None = None
    budget: Annotated[int, Field(strict=True, ge=1, le=10**20)]
    salary: Annotated[int, Field(strict=True, ge=11, le=1000)]
    style: Style = 'balanced'
    styles: list[Style] = Field(default_factory=list, max_length=5)
    min_grade: Grade = 8
    max_grade: Grade = 11
    pins: list[StoredPin] = Field(default_factory=list, max_length=11)
    excluded_players: list[StoredPlayer] = Field(default_factory=list, max_length=50)
    trait_codes: list[Annotated[int, Field(strict=True, ge=1, le=999)]] = Field(default_factory=list, max_length=2)
    slot_traits: dict[Slot, StoredTraitRule] = Field(default_factory=dict, max_length=11)
    two_foot_strikers: bool = False
    mode: Literal['manager'] | None = None
    historical_season: Literal['2016-17'] | None = None


class StoredSquadSlot(StoredModel):
    position: Slot
    sp_id: CardId | None = None
    grade: Grade | None = None
    locked: bool = False


class ScoutSquadRestoreRequest(StoredModel):
    version: Literal[1] = 1
    settings: StoredSquadSettings
    slots: list[StoredSquadSlot] = Field(min_length=11, max_length=11)
