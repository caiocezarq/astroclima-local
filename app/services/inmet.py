from __future__ import annotations

import logging
import time
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import httpx

from app.models import LocationConfig

logger = logging.getLogger("astroclima.inmet")

INMET_URL = "https://apiprevmet3.inmet.gov.br/avisos/ativos"


def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower().strip()


class InmetService:
    CACHE_TTL = 10 * 60  # 10 minutos

    def __init__(self) -> None:
        self._last_alerts: List[Dict[str, Any]] = []
        self._last_updated: Optional[str] = None
        self._last_fetch_ts: float = 0.0
        self._last_key: Optional[str] = None

    def invalidate_cache(self) -> None:
        self._last_fetch_ts = 0.0

    async def get_alerts(self, loc: LocationConfig, force: bool = False) -> Dict[str, Any]:
        key = f"{loc.ibge_code}:{loc.city}"
        now = time.monotonic()
        if not force and self._last_key == key and (now - self._last_fetch_ts) < self.CACHE_TTL and self._last_updated:
            return {
                "inmet_status": "ok",
                "updated_at": self._last_updated,
                "alerts": self._last_alerts,
            }

        tz = ZoneInfo(loc.timezone)
        try:
            headers = {"User-Agent": "AstroClima/1.0", "Accept": "application/json"}
            async with httpx.AsyncClient(timeout=10.0, headers=headers) as client:
                resp = await client.get(INMET_URL)
                resp.raise_for_status()
                raw = resp.json()

            matched = self._filter_alerts(raw, loc)
            self._last_alerts = matched
            self._last_updated = datetime.now(tz).isoformat()
            self._last_fetch_ts = now
            self._last_key = key
            return {
                "inmet_status": "ok",
                "updated_at": self._last_updated,
                "alerts": matched,
            }
        except Exception as exc:
            logger.warning("INMET indisponível (%r). Mantendo cache anterior.", exc)
            return {
                "inmet_status": "unavailable",
                "updated_at": self._last_updated,
                "alerts": self._last_alerts,
            }

    def _filter_alerts(self, raw: Any, loc: LocationConfig) -> List[Dict[str, Any]]:
        ibge = str(loc.ibge_code or "").strip()
        city_base = _normalize(loc.city.split(",")[0])

        candidates: List[Dict[str, Any]] = []
        if isinstance(raw, dict):
            for bucket in ("hoje", "futuro"):
                items = raw.get(bucket) or []
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            item_copy = dict(item)
                            item_copy["_bucket"] = bucket
                            candidates.append(item_copy)
        elif isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict):
                    candidates.append(item)

        seen_ids = set()
        results: List[Dict[str, Any]] = []

        for item in candidates:
            geocodes_raw = str(item.get("geocodes") or "")
            municipios_raw = _normalize(str(item.get("municipios") or ""))

            ibge_hit = bool(ibge) and (ibge in geocodes_raw)
            city_hit = bool(city_base) and (city_base in municipios_raw)
            if not (ibge_hit or city_hit):
                continue

            alert_id = str(
                item.get("id")
                or item.get("id_aviso")
                or f"{item.get('descricao', '')}_{item.get('inicio', '')}"
            )
            if alert_id in seen_ids:
                continue
            seen_ids.add(alert_id)

            severity = str(item.get("severidade") or "Aviso")
            sev_norm = _normalize(severity)
            if "grande perigo" in sev_norm:
                level = "critical"
                color = "rose"
            elif "perigo potencial" in sev_norm:
                level = "warning"
                color = "amber"
            elif "perigo" in sev_norm:
                level = "high"
                color = "orange"
            else:
                level = "info"
                color = "amber"

            riscos = item.get("riscos") or []
            if isinstance(riscos, str):
                riscos = [riscos]
            instrucoes = item.get("instrucoes") or []
            if isinstance(instrucoes, str):
                instrucoes = [instrucoes]

            results.append({
                "id": alert_id,
                "bucket": item.get("_bucket", "hoje"),
                "event": item.get("descricao") or item.get("evento") or "Alerta Meteorológico",
                "severity": severity,
                "level": level,
                "color": color,
                "start": item.get("inicio") or item.get("data_inicio"),
                "end": item.get("fim") or item.get("data_fim"),
                "risks": riscos,
                "instructions": instrucoes,
                "aviso_cor": item.get("aviso_cor") or "",
            })

        return results
