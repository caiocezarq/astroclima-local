from __future__ import annotations

import re
from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class LocationConfig(BaseModel):
    city: str = Field(default="Uberlândia, MG", min_length=1, max_length=120)
    ibge_code: str = Field(default="3170206", min_length=1, max_length=20)
    latitude: float = Field(default=-18.9186, ge=-90.0, le=90.0)
    longitude: float = Field(default=-48.2772, ge=-180.0, le=180.0)
    elevation_m: float = Field(default=863.0, ge=-500.0, le=9000.0)
    timezone: str = Field(default="America/Sao_Paulo", min_length=1, max_length=64)
    bortle_class: int = Field(default=7, ge=1, le=9)


class BalconyConfig(BaseModel):
    site_type: Literal["balcony", "open_sky"] = Field(default="balcony")
    azimuth_min: float = Field(default=45.0, ge=0.0, le=360.0)
    azimuth_max: float = Field(default=180.0, ge=0.0, le=360.0)
    altitude_min: float = Field(default=15.0, ge=0.0, le=89.0)
    altitude_max: float = Field(default=60.0, ge=1.0, le=90.0)
    obs_start_hour: str = Field(default="18:30")
    obs_end_hour: str = Field(default="00:30")

    @field_validator("obs_start_hour", "obs_end_hour")
    @classmethod
    def validate_hhmm(cls, v: str) -> str:
        if not HHMM_RE.match(v.strip()):
            raise ValueError("Horário deve estar no formato HH:MM (ex: 18:30)")
        return v.strip()

    @field_validator("altitude_max")
    @classmethod
    def validate_alt_range(cls, v: float, info) -> float:
        alt_min = info.data.get("altitude_min", 0.0)
        if v <= alt_min:
            raise ValueError("altitude_max deve ser maior que altitude_min")
        return v


class LocationProfile(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    location: LocationConfig = Field(default_factory=LocationConfig)
    balcony: BalconyConfig = Field(default_factory=BalconyConfig)


class NotificationsConfig(BaseModel):
    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    daily_summary_enabled: bool = True
    daily_summary_time: str = "17:30"
    iss_alert_enabled: bool = True
    iss_lead_minutes: int = Field(default=20, ge=5, le=120)
    iss_only_balcony: bool = False
    iss_max_cloud_pct: int = Field(default=50, ge=0, le=100)
    inmet_alert_enabled: bool = True
    agenda_alert_enabled: bool = True
    agenda_lead_minutes: int = Field(default=30, ge=5, le=180)

    @field_validator("daily_summary_time")
    @classmethod
    def validate_daily_time(cls, v: str) -> str:
        if not HHMM_RE.match(v.strip()):
            raise ValueError("daily_summary_time deve estar no formato HH:MM")
        return v.strip()


class AppConfig(BaseModel):
    location: LocationConfig = Field(default_factory=LocationConfig)
    balcony: BalconyConfig = Field(default_factory=BalconyConfig)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)
    active_profile_id: str = Field(default="casa")
    profiles: List[LocationProfile] = Field(
        default_factory=lambda: [
            LocationProfile(
                id="casa",
                name="Casa (Sacada)",
                location=LocationConfig(),
                balcony=BalconyConfig(),
            )
        ]
    )


class PublicConfigResponse(BaseModel):
    config: AppConfig
    telegram_token_from_env: bool = False
    telegram_chat_id_from_env: bool = False


class TelegramTestRequest(BaseModel):
    bot_token: Optional[str] = None
    chat_id: Optional[str] = None


class AgendaItemCreate(BaseModel):
    event_key: str = Field(min_length=1, max_length=140)
    category: Literal["planet", "dso", "satellite", "meteor", "moon", "custom"] = "custom"
    title: str = Field(min_length=1, max_length=160)
    icon: str = Field(default="⭐", max_length=12)
    start_time: str = Field(min_length=8, max_length=40)
    end_time: Optional[str] = None
    subtitle: str = Field(default="", max_length=240)
    notes: str = Field(default="", max_length=500)
    in_balcony: Optional[bool] = None
    peak_azimuth_deg: Optional[float] = None
    peak_altitude_deg: Optional[float] = None
    peak_compass: Optional[str] = None
    enter_azimuth_deg: Optional[float] = None
    exit_azimuth_deg: Optional[float] = None
    finding_tip: str = Field(default="", max_length=400)


class AgendaNoteUpdate(BaseModel):
    notes: str = Field(default="", max_length=500)
    completed: Optional[bool] = None
