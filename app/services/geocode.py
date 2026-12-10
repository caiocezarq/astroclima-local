from __future__ import annotations

import logging
import unicodedata
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger("astroclima.geocode")

OPEN_METEO_GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
IBGE_MUNICIPIOS_URL = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios"

UF_NAMES_TO_SIGLA = {
    "acre": "AC", "alagoas": "AL", "amapa": "AP", "amazonas": "AM", "bahia": "BA",
    "ceara": "CE", "distrito federal": "DF", "espirito santo": "ES", "goias": "GO",
    "maranhao": "MA", "mato grosso": "MT", "mato grosso do sul": "MS", "minas gerais": "MG",
    "para": "PA", "paraiba": "PB", "parana": "PR", "pernambuco": "PE", "piaui": "PI",
    "rio de janeiro": "RJ", "rio grande do norte": "RN", "rio grande do sul": "RS",
    "rondonia": "RO", "roraima": "RR", "santa catarina": "SC", "sao paulo": "SP",
    "sergipe": "SE", "tocantins": "TO",
}


def _norm(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower().strip()


class GeocodeService:
    def __init__(self) -> None:
        self._ibge_index: Optional[Dict[str, str]] = None

    async def _ensure_ibge_index(self) -> Dict[str, str]:
        if self._ibge_index is not None:
            return self._ibge_index
        index: Dict[str, str] = {}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(IBGE_MUNICIPIOS_URL)
                resp.raise_for_status()
                items = resp.json()
            for item in items:
                mid = str(item.get("id") or "")
                nome = _norm(item.get("nome") or "")
                uf = ""
                try:
                    uf = item["microrregiao"]["mesorregiao"]["UF"]["sigla"].lower()
                except Exception:
                    try:
                        uf = item["regiao-imediata"]["regiao-intermediaria"]["UF"]["sigla"].lower()
                    except Exception:
                        uf = ""
                if nome and mid:
                    if uf:
                        index[f"{nome}|{uf}"] = mid
                    if nome not in index:
                        index[nome] = mid
            self._ibge_index = index
        except Exception as exc:
            logger.warning("Não foi possível carregar índice IBGE: %s", exc)
            return {}
        return index

    async def search_city(self, query: str) -> List[Dict[str, Any]]:
        q = query.strip()
        if len(q) < 2:
            return []

        params = {"name": q, "count": 8, "language": "pt", "format": "json"}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(OPEN_METEO_GEO_URL, params=params)
                resp.raise_for_status()
                raw = resp.json()
        except Exception as exc:
            logger.warning("Erro no Open-Meteo Geocoding: %s", exc)
            return []

        results_raw = raw.get("results") or []
        ibge_index: Dict[str, str] = {}
        if any((r.get("country_code") or "").upper() == "BR" for r in results_raw):
            ibge_index = await self._ensure_ibge_index()

        out: List[Dict[str, Any]] = []
        for item in results_raw:
            name = item.get("name") or ""
            admin1 = item.get("admin1") or ""
            cc = (item.get("country_code") or "").upper()
            country = item.get("country") or ""
            uf = UF_NAMES_TO_SIGLA.get(_norm(admin1), "") if cc == "BR" else ""

            ibge_code = ""
            if cc == "BR" and ibge_index:
                norm_name = _norm(name)
                if uf and f"{norm_name}|{uf.lower()}" in ibge_index:
                    ibge_code = ibge_index[f"{norm_name}|{uf.lower()}"]
                elif norm_name in ibge_index:
                    ibge_code = ibge_index[norm_name]

            display_city = f"{name}, {uf}" if uf else (f"{name}, {admin1}" if admin1 else f"{name}, {country}")
            out.append({
                "city": display_city,
                "name": name,
                "state": uf or admin1,
                "country": country,
                "country_code": cc,
                "latitude": round(float(item.get("latitude", 0.0)), 4),
                "longitude": round(float(item.get("longitude", 0.0)), 4),
                "elevation_m": round(float(item.get("elevation") or 0.0), 1),
                "timezone": item.get("timezone") or "America/Sao_Paulo",
                "ibge_code": ibge_code,
            })

        return out
