from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import httpx
from skyfield.api import EarthSatellite, wgs84

from app.models import AppConfig
from app.services.astronomy import AstronomyService, azimuth_to_compass, is_in_azimuth_window
from app.services.weather import WeatherService

logger = logging.getLogger("astroclima.iss")

TLE_MAX_AGE_SECONDS = 12 * 3600  # 12 horas

# Estações Espaciais brilhantes visíveis a olho nu
SATELLITES: List[Tuple[str, str, str, str, str]] = [
    ("iss", "ISS (Estação Espacial)", "25544", "iss.tle", "🛰️"),
    ("tiangong", "Tiangong (CSS)", "48274", "tiangong.tle", "🛸"),
]


class ISSTrackerService:
    PASSES_CACHE_TTL = 60 * 60  # 1 hora

    def __init__(self, ephemeris_dir: Path, astronomy: AstronomyService) -> None:
        self.ephemeris_dir = ephemeris_dir
        self.tle_path = self.ephemeris_dir / "iss.tle"
        self.astronomy = astronomy
        self._passes_cache: Optional[List[Dict[str, Any]]] = None
        self._passes_ts: float = 0.0
        self._passes_sig: Optional[str] = None
        self._tle_status: str = "not_loaded"

    def invalidate_cache(self) -> None:
        self._passes_ts = 0.0
        self._passes_cache = None

    async def _refresh_single_tle(self, catnr: str, filename: str, force: bool = False) -> Tuple[bool, str]:
        path = self.ephemeris_dir / filename
        if not force and path.exists():
            age = time.time() - path.stat().st_mtime
            if age < TLE_MAX_AGE_SECONDS:
                return True, "cached"

        url = f"https://celestrak.org/NORAD/elements/gp.php?CATNR={catnr}&FORMAT=tle"
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                text = resp.text.strip()
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            if len(lines) >= 3 and lines[1].startswith("1 ") and lines[2].startswith("2 "):
                tmp = path.with_suffix(".tle.tmp")
                tmp.write_text("\n".join(lines[:3]) + "\n", encoding="utf-8")
                os.replace(tmp, path)
                logger.info("TLE CATNR %s (%s) atualizado via CelesTrak.", catnr, filename)
                return True, "ok"
        except Exception as exc:
            logger.warning("CelesTrak indisponível p/ CATNR %s (%s). Usando cache local se existir.", catnr, exc)

        if path.exists():
            return True, "stale_cache"
        return False, "unavailable"

    async def refresh_tle(self, force: bool = False) -> bool:
        results = await asyncio.gather(
            *[self._refresh_single_tle(catnr, fname, force=force) for _, _, catnr, fname, _ in SATELLITES]
        )
        statuses = [st for _, st in results]
        any_ok = any(ok for ok, _ in results)
        if any(st == "ok" for st in statuses):
            self._tle_status = "ok"
            self.invalidate_cache()
        elif any(st == "cached" for st in statuses):
            self._tle_status = "cached"
        elif any_ok:
            self._tle_status = "stale_cache"
        else:
            self._tle_status = "unavailable"
        return any_ok

    async def get_visible_passes(
        self,
        cfg: AppConfig,
        forecast: Optional[Dict[str, Any]] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        await self.astronomy.ensure_loaded()
        has_tle = await self.refresh_tle(force=False)
        if not has_tle:
            return {
                "iss_status": "unavailable",
                "tle_updated_at": None,
                "passes": [],
                "next_pass": None,
                "next_iss": None,
            }

        sig = (
            f"{cfg.location.latitude:.4f}:{cfg.location.longitude:.4f}:{cfg.location.elevation_m}:"
            f"{cfg.balcony.site_type}:{cfg.balcony.azimuth_min}:{cfg.balcony.azimuth_max}:"
            f"{cfg.balcony.altitude_min}:{cfg.balcony.altitude_max}"
        )
        now = time.monotonic()
        if not force and self._passes_cache is not None and self._passes_sig == sig and (now - self._passes_ts) < self.PASSES_CACHE_TTL:
            passes = self._passes_cache
        else:
            passes = await asyncio.to_thread(self._compute_passes_sync, cfg)
            self._passes_cache = passes
            self._passes_ts = now
            self._passes_sig = sig

        tz = ZoneInfo(cfg.location.timezone)
        now_local = datetime.now(tz)

        enriched: List[Dict[str, Any]] = []
        for p in passes:
            end_dt = datetime.fromisoformat(p["end_time"]).astimezone(tz)
            if end_dt < now_local:
                continue
            p_copy = dict(p)
            culm_dt = datetime.fromisoformat(p["culmination_time"]).astimezone(tz)
            start_dt = datetime.fromisoformat(p["start_time"]).astimezone(tz)
            p_copy["starts_in_minutes"] = round((start_dt - now_local).total_seconds() / 60.0, 1)
            if forecast:
                hw = WeatherService.find_nearest_hour(forecast, culm_dt)
                p_copy["cloud_cover_pct"] = hw.get("cloud_cover") if hw else None
            else:
                p_copy["cloud_cover_pct"] = None
            enriched.append(p_copy)

        tle_mtime = datetime.fromtimestamp(self.tle_path.stat().st_mtime, tz=tz).isoformat() if self.tle_path.exists() else None
        iss_only = [p for p in enriched if p.get("sat_id") == "iss"]
        return {
            "iss_status": self._tle_status,
            "tle_updated_at": tle_mtime,
            "passes": enriched,
            "next_pass": enriched[0] if enriched else None,
            "next_iss": iss_only[0] if iss_only else (enriched[0] if enriched else None),
        }

    def _compute_passes_sync(self, cfg: AppConfig) -> List[Dict[str, Any]]:
        ts = self.astronomy.ts
        eph = self.astronomy.eph
        loc = cfg.location
        balcony = cfg.balcony
        tz = ZoneInfo(loc.timezone)

        topos = wgs84.latlon(loc.latitude, loc.longitude, elevation_m=loc.elevation_m)
        observer = eph["earth"] + topos
        sun = eph["sun"]

        now_utc = datetime.now(timezone.utc)
        t0 = ts.from_datetime(now_utc)
        t1 = ts.from_datetime(now_utc + timedelta(days=7))

        visible_passes: List[Dict[str, Any]] = []

        for sat_id, sat_label, catnr, fname, sat_icon in SATELLITES:
            fpath = self.ephemeris_dir / fname
            if not fpath.exists():
                continue
            lines = [ln.strip() for ln in fpath.read_text(encoding="utf-8").splitlines() if ln.strip()]
            if len(lines) < 3:
                continue

            sat = EarthSatellite(lines[1], lines[2], lines[0], ts)
            times, events = sat.find_events(topos, t0, t1, altitude_degrees=10.0)

            grouped: List[Dict[int, Any]] = []
            current: Dict[int, Any] = {}
            for t, ev in zip(times, events):
                ev_int = int(ev)
                if ev_int == 0:
                    if current:
                        grouped.append(current)
                    current = {0: t}
                else:
                    current[ev_int] = t
                    if ev_int == 2:
                        grouped.append(current)
                        current = {}
            if current:
                grouped.append(current)

            for g in grouped:
                if 0 not in g or 1 not in g or 2 not in g:
                    continue
                t_rise, t_culm, t_set = g[0], g[1], g[2]

                sun_alt = float(observer.at(t_culm).observe(sun).apparent().altaz()[0].degrees)
                if sun_alt >= -6.0:
                    continue
                if not bool(sat.at(t_culm).is_sunlit(eph)):
                    continue

                diff = sat - topos
                _, rise_az, _ = diff.at(t_rise).altaz()
                culm_alt, culm_az, _ = diff.at(t_culm).altaz()
                _, set_az, _ = diff.at(t_set).altaz()

                rise_dt = t_rise.utc_datetime().replace(tzinfo=timezone.utc).astimezone(tz)
                culm_dt = t_culm.utc_datetime().replace(tzinfo=timezone.utc).astimezone(tz)
                set_dt = t_set.utc_datetime().replace(tzinfo=timezone.utc).astimezone(tz)
                duration_s = max(1, int((set_dt - rise_dt).total_seconds()))

                in_balcony = False
                for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
                    sample_dt = rise_dt + timedelta(seconds=duration_s * frac)
                    t_s = ts.from_datetime(sample_dt.astimezone(timezone.utc))
                    s_alt, s_az, _ = diff.at(t_s).altaz()
                    if (
                        balcony.altitude_min <= float(s_alt.degrees) <= balcony.altitude_max
                        and is_in_azimuth_window(float(s_az.degrees), balcony.azimuth_min, balcony.azimuth_max, balcony.site_type)
                    ):
                        in_balcony = True
                        break

                rise_comp = azimuth_to_compass(float(rise_az.degrees))
                set_comp = azimuth_to_compass(float(set_az.degrees))
                pass_id = f"{sat_id}_{rise_dt.strftime('%Y%m%d_%H%M')}"

                visible_passes.append({
                    "id": pass_id,
                    "event_key": f"sat_{pass_id}",
                    "sat_id": sat_id,
                    "satellite": sat_label,
                    "icon": sat_icon,
                    "catnr": catnr,
                    "date_label": rise_dt.strftime("%d/%m"),
                    "start_time": rise_dt.isoformat(),
                    "start_hhmm": rise_dt.strftime("%H:%M"),
                    "culmination_time": culm_dt.isoformat(),
                    "culmination_hhmm": culm_dt.strftime("%H:%M"),
                    "end_time": set_dt.isoformat(),
                    "end_hhmm": set_dt.strftime("%H:%M"),
                    "max_elevation_deg": round(float(culm_alt.degrees), 1),
                    "culmination_azimuth_deg": round(float(culm_az.degrees) % 360.0, 1),
                    "culmination_compass": azimuth_to_compass(float(culm_az.degrees)),
                    "rise_azimuth_deg": round(float(rise_az.degrees) % 360.0, 1),
                    "set_azimuth_deg": round(float(set_az.degrees) % 360.0, 1),
                    "direction": f"{rise_comp} → {set_comp}",
                    "duration_sec": duration_s,
                    "duration_label": f"{duration_s // 60}m {duration_s % 60:02d}s",
                    "in_balcony_window": in_balcony,
                    "finding_tip": f"Parece um 'avião' muito brilhante que NÃO pisca e cruza o céu rapidamente de {rise_comp} para {set_comp} em {duration_s // 60}m{duration_s % 60:02d}s. Acompanhe primeiro a olho nu!",
                })

        visible_passes.sort(key=lambda x: x["start_time"])
        return visible_passes
