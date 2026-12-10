from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Tuple

from dotenv import load_dotenv

from app.models import AppConfig, LocationProfile, PublicConfigResponse

load_dotenv()

MASKED_TOKEN = "•••••••• (definido via .env)"


def get_data_dir() -> Path:
    env_dir = os.getenv("ASTROCLIMA_DATA_DIR")
    if env_dir:
        base = Path(env_dir)
    elif Path("/app/data").exists():
        base = Path("/app/data")
    else:
        base = Path(__file__).resolve().parent.parent / "data"
    base.mkdir(parents=True, exist_ok=True)
    (base / "ephemeris").mkdir(parents=True, exist_ok=True)
    return base


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:40] or "local"


class ConfigManager:
    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = data_dir or get_data_dir()
        self.config_path = self.data_dir / "config.json"
        self._lock = threading.Lock()
        self._ensure_exists()

    def _ensure_exists(self) -> None:
        with self._lock:
            if not self.config_path.exists():
                default_cfg = AppConfig()
                self._atomic_write(default_cfg)

    def _atomic_write(self, cfg: AppConfig) -> None:
        tmp_path = self.config_path.with_suffix(".json.tmp")
        payload = json.dumps(cfg.model_dump(), indent=2, ensure_ascii=False)
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, self.config_path)

    def _normalize_profiles(self, cfg: AppConfig) -> AppConfig:
        if not cfg.profiles:
            cfg.profiles = [
                LocationProfile(
                    id="casa",
                    name=f"{cfg.location.city.split(',')[0]}",
                    location=cfg.location.model_copy(deep=True),
                    balcony=cfg.balcony.model_copy(deep=True),
                )
            ]
            cfg.active_profile_id = "casa"
        else:
            ids = [p.id for p in cfg.profiles]
            if cfg.active_profile_id not in ids:
                cfg.active_profile_id = cfg.profiles[0].id
        return cfg

    def load(self) -> AppConfig:
        with self._lock:
            if not self.config_path.exists():
                cfg = self._normalize_profiles(AppConfig())
                self._atomic_write(cfg)
                return cfg
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            cfg = self._normalize_profiles(AppConfig.model_validate(raw))
            return cfg

    def get_effective_telegram_credentials(self, cfg: AppConfig | None = None) -> Tuple[str, str, bool, bool]:
        cfg = cfg or self.load()
        env_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        env_chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        token = env_token if env_token else cfg.notifications.telegram_bot_token.strip()
        chat_id = env_chat if env_chat else cfg.notifications.telegram_chat_id.strip()
        return token, chat_id, bool(env_token), bool(env_chat)

    def get_public_response(self) -> PublicConfigResponse:
        cfg = self.load()
        _, _, token_from_env, chat_from_env = self.get_effective_telegram_credentials(cfg)
        public_cfg = cfg.model_copy(deep=True)
        if token_from_env:
            public_cfg.notifications.telegram_bot_token = MASKED_TOKEN
        if chat_from_env:
            public_cfg.notifications.telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        return PublicConfigResponse(
            config=public_cfg,
            telegram_token_from_env=token_from_env,
            telegram_chat_id_from_env=chat_from_env,
        )

    def save(self, new_cfg: AppConfig) -> AppConfig:
        with self._lock:
            existing = AppConfig()
            if self.config_path.exists():
                try:
                    existing = AppConfig.model_validate(
                        json.loads(self.config_path.read_text(encoding="utf-8"))
                    )
                except Exception:
                    existing = AppConfig()

            merged = self._normalize_profiles(new_cfg.model_copy(deep=True))
            if merged.notifications.telegram_bot_token.strip() == MASKED_TOKEN:
                merged.notifications.telegram_bot_token = existing.notifications.telegram_bot_token

            # Sincroniza o perfil ativo com os valores atuais de location/balcony
            for p in merged.profiles:
                if p.id == merged.active_profile_id:
                    p.location = merged.location.model_copy(deep=True)
                    p.balcony = merged.balcony.model_copy(deep=True)
                    break

            self._atomic_write(merged)
            return merged

    def activate_profile(self, profile_id: str) -> AppConfig:
        with self._lock:
            cfg = self._normalize_profiles(
                AppConfig.model_validate(json.loads(self.config_path.read_text(encoding="utf-8")))
            )
            target = next((p for p in cfg.profiles if p.id == profile_id), None)
            if target is None:
                raise KeyError(f"Perfil não encontrado: {profile_id}")
            cfg.active_profile_id = target.id
            cfg.location = target.location.model_copy(deep=True)
            cfg.balcony = target.balcony.model_copy(deep=True)
            self._atomic_write(cfg)
            return cfg

    def create_or_update_profile(self, name: str, location, balcony, profile_id: str | None = None) -> AppConfig:
        with self._lock:
            cfg = self._normalize_profiles(
                AppConfig.model_validate(json.loads(self.config_path.read_text(encoding="utf-8")))
            )
            pid = profile_id or _slugify(name)
            existing_ids = {p.id for p in cfg.profiles}
            if profile_id is None and pid in existing_ids:
                idx = 2
                while f"{pid}-{idx}" in existing_ids:
                    idx += 1
                pid = f"{pid}-{idx}"

            updated = False
            for p in cfg.profiles:
                if p.id == pid:
                    p.name = name.strip()
                    p.location = location.model_copy(deep=True)
                    p.balcony = balcony.model_copy(deep=True)
                    updated = True
                    break
            if not updated:
                cfg.profiles.append(
                    LocationProfile(
                        id=pid,
                        name=name.strip(),
                        location=location.model_copy(deep=True),
                        balcony=balcony.model_copy(deep=True),
                    )
                )

            cfg.active_profile_id = pid
            cfg.location = location.model_copy(deep=True)
            cfg.balcony = balcony.model_copy(deep=True)
            self._atomic_write(cfg)
            return cfg

    def delete_profile(self, profile_id: str) -> AppConfig:
        with self._lock:
            cfg = self._normalize_profiles(
                AppConfig.model_validate(json.loads(self.config_path.read_text(encoding="utf-8")))
            )
            if len(cfg.profiles) <= 1:
                raise ValueError("Mantenha pelo menos 1 perfil de localização.")
            cfg.profiles = [p for p in cfg.profiles if p.id != profile_id]
            if cfg.active_profile_id == profile_id:
                first = cfg.profiles[0]
                cfg.active_profile_id = first.id
                cfg.location = first.location.model_copy(deep=True)
                cfg.balcony = first.balcony.model_copy(deep=True)
            self._atomic_write(cfg)
            return cfg
