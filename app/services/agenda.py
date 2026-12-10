from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from app.models import AgendaItemCreate, AgendaNoteUpdate
from app.services.scoring import calculate_observation_score
from app.services.weather import WeatherService


class AgendaService:
    def __init__(self, data_dir: Path) -> None:
        self.agenda_path = data_dir / "agenda.json"
        self._lock = threading.Lock()
        self._ensure_file()

    def _ensure_file(self) -> None:
        with self._lock:
            if not self.agenda_path.exists():
                self._atomic_write([])

    def _atomic_write(self, items: List[Dict[str, Any]]) -> None:
        tmp = self.agenda_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.agenda_path)

    def _load_raw(self) -> List[Dict[str, Any]]:
        if not self.agenda_path.exists():
            return []
        try:
            raw = json.loads(self.agenda_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, list) else []
        except Exception:
            return []

    def list_items(
        self,
        tz_name: str,
        forecast: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            items = self._load_raw()

        tz = ZoneInfo(tz_name)
        now_local = datetime.now(tz)
        enriched: List[Dict[str, Any]] = []

        for item in items:
            row = dict(item)
            try:
                start_dt = datetime.fromisoformat(row["start_time"])
                if start_dt.tzinfo is None:
                    start_dt = start_dt.replace(tzinfo=tz)
                else:
                    start_dt = start_dt.astimezone(tz)
                end_dt = None
                if row.get("end_time"):
                    end_dt = datetime.fromisoformat(row["end_time"])
                    end_dt = end_dt.replace(tzinfo=tz) if end_dt.tzinfo is None else end_dt.astimezone(tz)

                row["date_label"] = start_dt.strftime("%d/%m/%Y")
                row["start_hhmm"] = start_dt.strftime("%H:%M")
                row["end_hhmm"] = end_dt.strftime("%H:%M") if end_dt else None
                row["starts_in_minutes"] = round((start_dt - now_local).total_seconds() / 60.0, 1)
                row["is_past"] = (end_dt or (start_dt + timedelta(hours=1))) < now_local

                if forecast and not row["is_past"]:
                    hw = WeatherService.find_nearest_hour(forecast, start_dt)
                    if hw:
                        sc = calculate_observation_score(
                            hw.get("cloud_cover"),
                            hw.get("cloud_cover_low"),
                            hw.get("cloud_cover_mid"),
                            hw.get("cloud_cover_high"),
                            hw.get("precipitation_probability"),
                            hw.get("wind_gusts_10m"),
                        )
                        row["cloud_cover_pct"] = hw.get("cloud_cover")
                        row["score"] = sc["score"]
                        row["score_label"] = sc["label"]
                    else:
                        row["cloud_cover_pct"] = None
                        row["score"] = None
                        row["score_label"] = "Sem previsão ainda"
                else:
                    row["cloud_cover_pct"] = None
                    row["score"] = None
                    row["score_label"] = "Passado" if row["is_past"] else "N/D"
            except Exception:
                row["starts_in_minutes"] = None
                row["is_past"] = False

            enriched.append(row)

        enriched.sort(key=lambda x: (bool(x.get("is_past")), x.get("start_time", "")))
        return enriched

    def upsert_item(self, payload: AgendaItemCreate, tz_name: str) -> Dict[str, Any]:
        tz = ZoneInfo(tz_name)
        now_iso = datetime.now(tz).isoformat()
        with self._lock:
            items = self._load_raw()
            for existing in items:
                if existing.get("event_key") == payload.event_key:
                    existing.update(payload.model_dump())
                    existing["updated_at"] = now_iso
                    self._atomic_write(items)
                    return existing

            new_item = payload.model_dump()
            new_item["completed"] = False
            new_item["created_at"] = now_iso
            new_item["updated_at"] = now_iso
            items.append(new_item)
            self._atomic_write(items)
            return new_item

    def update_note(self, event_key: str, patch: AgendaNoteUpdate, tz_name: str) -> Optional[Dict[str, Any]]:
        tz = ZoneInfo(tz_name)
        with self._lock:
            items = self._load_raw()
            for item in items:
                if item.get("event_key") == event_key:
                    item["notes"] = patch.notes
                    if patch.completed is not None:
                        item["completed"] = patch.completed
                    item["updated_at"] = datetime.now(tz).isoformat()
                    self._atomic_write(items)
                    return item
        return None

    def delete_item(self, event_key: str) -> bool:
        with self._lock:
            items = self._load_raw()
            new_items = [i for i in items if i.get("event_key") != event_key]
            if len(new_items) == len(items):
                return False
            self._atomic_write(new_items)
            return True

    def export_ics(self, city: str, tz_name: str) -> str:
        with self._lock:
            items = self._load_raw()

        tz = ZoneInfo(tz_name)
        now_utc_stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//AstroClima Local//Agenda de Observacao//PT",
            "CALSCALE:GREGORIAN",
            "X-WR-CALNAME:AstroClima - Minha Agenda",
        ]

        for item in items:
            try:
                start_dt = datetime.fromisoformat(item["start_time"])
                if start_dt.tzinfo is None:
                    start_dt = start_dt.replace(tzinfo=tz)
                start_utc = start_dt.astimezone(timezone.utc)
                if item.get("end_time"):
                    end_dt = datetime.fromisoformat(item["end_time"])
                    if end_dt.tzinfo is None:
                        end_dt = end_dt.replace(tzinfo=tz)
                    end_utc = end_dt.astimezone(timezone.utc)
                else:
                    end_utc = start_utc + timedelta(minutes=45)

                uid = f"{item['event_key']}@astroclima.local"
                summary = f"{item.get('icon', '🔭')} {item.get('title', 'Observação')}".replace("\n", " ")
                desc_parts = [item.get("subtitle") or ""]
                if item.get("notes"):
                    desc_parts.append(f"Notas: {item['notes']}")
                desc = " | ".join([p for p in desc_parts if p]).replace("\n", "\\n")

                lines.extend([
                    "BEGIN:VEVENT",
                    f"UID:{uid}",
                    f"DTSTAMP:{now_utc_stamp}",
                    f"DTSTART:{start_utc.strftime('%Y%m%dT%H%M%SZ')}",
                    f"DTEND:{end_utc.strftime('%Y%m%dT%H%M%SZ')}",
                    f"SUMMARY:{summary}",
                    f"DESCRIPTION:{desc}",
                    f"LOCATION:{city}",
                    "END:VEVENT",
                ])
            except Exception:
                continue

        lines.append("END:VCALENDAR")
        return "\r\n".join(lines) + "\r\n"
