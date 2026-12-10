from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import httpx

from app.models import LocationConfig
from app.services.scoring import calculate_observation_score

logger = logging.getLogger("astroclima.weather")

WMO_CODES: Dict[int, Tuple[str, str]] = {
    0: ("Céu limpo", "☀️"),
    1: ("Predominantemente limpo", "🌤️"),
    2: ("Parcialmente nublado", "⛅"),
    3: ("Encoberto", "☁️"),
    45: ("Névoa / Nevoeiro", "🌫️"),
    48: ("Nevoeiro com geada", "🌫️"),
    51: ("Garoa fraca", "🌦️"),
    53: ("Garoa moderada", "🌦️"),
    55: ("Garoa intensa", "🌧️"),
    56: ("Garoa congelante fraca", "🌧️"),
    57: ("Garoa congelante intensa", "🌧️"),
    61: ("Chuva fraca", "🌧️"),
    63: ("Chuva moderada", "🌧️"),
    65: ("Chuva forte", "⛈️"),
    66: ("Chuva congelante fraca", "🌧️"),
    67: ("Chuva congelante forte", "⛈️"),
    71: ("Neve fraca", "🌨️"),
    73: ("Neve moderada", "🌨️"),
    75: ("Neve forte", "❄️"),
    77: ("Grãos de neve", "❄️"),
    80: ("Pancadas leves", "🌦️"),
    81: ("Pancadas moderadas", "🌧️"),
    82: ("Pancadas fortes", "⛈️"),
    85: ("Pancadas de neve leves", "🌨️"),
    86: ("Pancadas de neve fortes", "❄️"),
    95: ("Tempestade com raios", "⛈️"),
    96: ("Tempestade com granizo leve", "⛈️"),
    99: ("Tempestade com granizo forte", "⛈️"),
}


def decode_wmo(code: Optional[int]) -> Dict[str, Any]:
    if code is None:
        return {"code": -1, "label": "Indisponível", "icon": "❓"}
    label, icon = WMO_CODES.get(int(code), (f"Condição ({code})", "☁️"))
    return {"code": int(code), "label": label, "icon": icon}


def classify_us_aqi(aqi: Optional[float]) -> Dict[str, Any]:
    if aqi is None:
        return {"value": None, "label": "Indisponível", "color": "slate"}
    v = int(round(aqi))
    if v <= 50:
        return {"value": v, "label": "Boa", "color": "emerald"}
    if v <= 100:
        return {"value": v, "label": "Moderada", "color": "amber"}
    if v <= 150:
        return {"value": v, "label": "Insalubre (sensíveis)", "color": "orange"}
    if v <= 200:
        return {"value": v, "label": "Insalubre", "color": "rose"}
    return {"value": v, "label": "Muito insalubre", "color": "purple"}


def estimate_seeing(jet_stream_kmh: Optional[float], wind_gusts_kmh: Optional[float]) -> Dict[str, Any]:
    """
    Estimativa de Seeing (estabilidade atmosférica p/ planetas e Lua) em escala 1 a 5:
    Jet Stream (250 hPa, ~10 km altitude): < 65 km/h excelente, > 140 km/h turbulento.
    Rajadas no solo (> 25 km/h) degradam nitidez na ocular.
    """
    jet = float(jet_stream_kmh if jet_stream_kmh is not None else 90.0)
    gust = float(wind_gusts_kmh if wind_gusts_kmh is not None else 10.0)

    if jet < 65:
        pts = 5.0
    elif jet < 95:
        pts = 4.0
    elif jet < 125:
        pts = 3.0
    elif jet < 160:
        pts = 2.0
    else:
        pts = 1.0

    if gust > 35:
        pts -= 1.5
    elif gust > 22:
        pts -= 0.7

    rating = max(1, min(5, int(round(pts))))
    labels = {
        5: ("Excelente", "emerald", "Ar muito estável — ótimo p/ alta ampliação em planetas e Lua"),
        4: ("Bom", "sky", "Boa nitidez planetária com pouca cintilação"),
        3: ("Médio", "amber", "Turbulência moderada — bom em aumentos baixos/médios"),
        2: ("Fraco", "orange", "Jet stream forte — planetas podem parecer 'fervendo'"),
        1: ("Ruim", "rose", "Alta turbulência atmosférica"),
    }
    label, color, tip = labels[rating]
    return {
        "rating": rating,
        "max_rating": 5,
        "label": label,
        "color": color,
        "tip": tip,
        "jet_stream_kmh": round(jet, 1),
    }


def estimate_transparency(
    visibility_m: Optional[float],
    cloud_high: Optional[float],
    humidity: Optional[float],
    pm2_5: Optional[float] = None,
    dust: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Estimativa de Transparência (clareza do ar p/ aglomerados/nebulosas) em escala 1 a 5.
    """
    vis_km = (float(visibility_m) / 1000.0) if visibility_m is not None else 20.0
    ch = float(cloud_high if cloud_high is not None else 20.0)
    hum = float(humidity if humidity is not None else 60.0)
    pm = float(pm2_5 if pm2_5 is not None else 10.0)
    dst = float(dust if dust is not None else 5.0)

    pts = 5.0
    if vis_km < 6:
        pts -= 2.5
    elif vis_km < 12:
        pts -= 1.5
    elif vis_km < 18:
        pts -= 0.5

    if ch > 60:
        pts -= 1.5
    elif ch > 30:
        pts -= 0.8

    if hum > 88:
        pts -= 0.8
    elif hum > 78:
        pts -= 0.4

    if pm > 35 or dst > 40:
        pts -= 1.0
    elif pm > 18 or dst > 20:
        pts -= 0.4

    rating = max(1, min(5, int(round(pts))))
    labels = {
        5: ("Excelente", "emerald", "Céu cristalino — ótimo contraste p/ nebulosas e aglomerados"),
        4: ("Boa", "sky", "Boa transparência atmosférica"),
        3: ("Média", "amber", "Leve névoa/umidade — reduz contraste de objetos tênues"),
        2: ("Fraca", "orange", "Ar carregado ou cirros altos — priorize Lua e planetas"),
        1: ("Ruim", "rose", "Céu leitoso / baixa visibilidade"),
    }
    label, color, tip = labels[rating]
    return {
        "rating": rating,
        "max_rating": 5,
        "label": label,
        "color": color,
        "tip": tip,
        "visibility_km": round(vis_km, 1),
    }


def evaluate_dew_risk(temp_c: Optional[float], dew_c: Optional[float]) -> Dict[str, Any]:
    if temp_c is None or dew_c is None:
        return {"spread_c": None, "dew_point_c": None, "level": "unknown", "label": "N/D", "color": "slate"}
    spread = round(float(temp_c) - float(dew_c), 1)
    if spread <= 2.0:
        return {"spread_c": spread, "dew_point_c": round(float(dew_c), 1), "level": "high", "label": "Alto risco de embaçar lentes", "color": "rose"}
    if spread <= 4.0:
        return {"spread_c": spread, "dew_point_c": round(float(dew_c), 1), "level": "medium", "label": "Atenção ao orvalho", "color": "amber"}
    return {"spread_c": spread, "dew_point_c": round(float(dew_c), 1), "level": "low", "label": "Baixo risco de orvalho", "color": "emerald"}


class WeatherService:
    FORECAST_TTL = 30 * 60   # 30 minutos
    AQI_TTL = 60 * 60        # 60 minutos

    def __init__(self) -> None:
        self._forecast_cache: Optional[Dict[str, Any]] = None
        self._forecast_ts: float = 0.0
        self._forecast_key: Optional[Tuple[float, float, str]] = None

        self._aqi_cache: Optional[Dict[str, Any]] = None
        self._aqi_ts: float = 0.0
        self._aqi_key: Optional[Tuple[float, float, str]] = None

    def invalidate_cache(self) -> None:
        self._forecast_ts = 0.0
        self._aqi_ts = 0.0

    async def get_forecast(self, loc: LocationConfig, force: bool = False) -> Dict[str, Any]:
        key = (round(loc.latitude, 4), round(loc.longitude, 4), loc.timezone)
        now = time.monotonic()
        if (
            not force
            and self._forecast_cache is not None
            and self._forecast_key == key
            and (now - self._forecast_ts) < self.FORECAST_TTL
        ):
            return self._forecast_cache

        params = {
            "latitude": loc.latitude,
            "longitude": loc.longitude,
            "timezone": loc.timezone,
            "forecast_days": 7,
            "hourly": ",".join([
                "temperature_2m",
                "apparent_temperature",
                "dew_point_2m",
                "relative_humidity_2m",
                "precipitation_probability",
                "precipitation",
                "weather_code",
                "cloud_cover",
                "cloud_cover_low",
                "cloud_cover_mid",
                "cloud_cover_high",
                "visibility",
                "wind_speed_10m",
                "wind_gusts_10m",
                "wind_speed_250hPa",
                "uv_index",
            ]),
            "daily": ",".join([
                "weather_code",
                "temperature_2m_max",
                "temperature_2m_min",
                "precipitation_sum",
                "precipitation_probability_max",
                "wind_gusts_10m_max",
                "sunrise",
                "sunset",
            ]),
        }

        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get("https://api.open-meteo.com/v1/forecast", params=params)
                resp.raise_for_status()
                raw = resp.json()
            parsed = self._parse_forecast(raw, loc.timezone)
            self._forecast_cache = parsed
            self._forecast_ts = now
            self._forecast_key = key
            return parsed
        except Exception as exc:
            logger.warning("Erro ao consultar Open-Meteo Forecast: %s", exc)
            if self._forecast_cache is not None:
                fallback = dict(self._forecast_cache)
                fallback["status"] = "stale_cache"
                return fallback
            return {
                "status": "unavailable",
                "updated_at": None,
                "current": None,
                "hourly": [],
                "hourly_48h": [],
                "daily": [],
            }

    async def get_air_quality(self, loc: LocationConfig, force: bool = False) -> Dict[str, Any]:
        key = (round(loc.latitude, 4), round(loc.longitude, 4), loc.timezone)
        now = time.monotonic()
        if (
            not force
            and self._aqi_cache is not None
            and self._aqi_key == key
            and (now - self._aqi_ts) < self.AQI_TTL
        ):
            return self._aqi_cache

        params = {
            "latitude": loc.latitude,
            "longitude": loc.longitude,
            "timezone": loc.timezone,
            "forecast_days": 3,
            "hourly": "us_aqi,pm2_5,pm10,dust",
        }
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get("https://air-quality-api.open-meteo.com/v1/air-quality", params=params)
                resp.raise_for_status()
                raw = resp.json()
            parsed = self._parse_aqi(raw, loc.timezone)
            self._aqi_cache = parsed
            self._aqi_ts = now
            self._aqi_key = key
            return parsed
        except Exception as exc:
            logger.warning("Erro ao consultar Open-Meteo Air Quality: %s", exc)
            if self._aqi_cache is not None:
                fallback = dict(self._aqi_cache)
                fallback["status"] = "stale_cache"
                return fallback
            return {
                "status": "unavailable",
                "updated_at": None,
                "current": {
                    "us_aqi": None,
                    "category": classify_us_aqi(None),
                    "pm2_5": None,
                    "pm10": None,
                    "dust": None,
                },
                "hourly_48h": [],
            }

    def _parse_forecast(self, raw: Dict[str, Any], tz_name: str) -> Dict[str, Any]:
        tz = ZoneInfo(tz_name)
        now_local = datetime.now(tz)
        h = raw.get("hourly", {})
        times = h.get("time", [])

        hourly: List[Dict[str, Any]] = []
        current_idx = 0
        min_diff = float("inf")

        for i, t_str in enumerate(times):
            dt = datetime.fromisoformat(t_str).replace(tzinfo=tz)
            diff = abs((dt - now_local).total_seconds())
            if diff < min_diff:
                min_diff = diff
                current_idx = i

            wmo = decode_wmo(self._val(h, "weather_code", i))
            temp = self._val(h, "temperature_2m", i)
            dew = self._val(h, "dew_point_2m", i)
            hum = self._val(h, "relative_humidity_2m", i)
            cc = self._val(h, "cloud_cover", i)
            cl = self._val(h, "cloud_cover_low", i)
            cm = self._val(h, "cloud_cover_mid", i)
            ch = self._val(h, "cloud_cover_high", i)
            vis = self._val(h, "visibility", i)
            rain_p = self._val(h, "precipitation_probability", i)
            gusts = self._val(h, "wind_gusts_10m", i)
            jet = self._val(h, "wind_speed_250hPa", i)

            sc = calculate_observation_score(cc, cl, cm, ch, rain_p, gusts)
            seeing = estimate_seeing(jet, gusts)
            transp = estimate_transparency(vis, ch, hum)
            dew_risk = evaluate_dew_risk(temp, dew)

            hourly.append({
                "time": t_str,
                "hhmm": dt.strftime("%H:%M"),
                "hour": dt.hour,
                "date_label": dt.strftime("%d/%m"),
                "timestamp": int(dt.timestamp()),
                "temperature_2m": temp,
                "apparent_temperature": self._val(h, "apparent_temperature", i),
                "dew_point_2m": dew,
                "relative_humidity_2m": hum,
                "precipitation_probability": rain_p,
                "precipitation": self._val(h, "precipitation", i),
                "weather_code": wmo["code"],
                "weather_label": wmo["label"],
                "weather_icon": wmo["icon"],
                "cloud_cover": cc,
                "cloud_cover_low": cl,
                "cloud_cover_mid": cm,
                "cloud_cover_high": ch,
                "visibility_km": round(vis / 1000.0, 1) if vis is not None else None,
                "wind_speed_10m": self._val(h, "wind_speed_10m", i),
                "wind_gusts_10m": gusts,
                "wind_speed_250hPa": jet,
                "uv_index": self._val(h, "uv_index", i),
                "score": sc["score"],
                "score_label": sc["label"],
                "score_color": sc["color"],
                "seeing_rating": seeing["rating"],
                "transparency_rating": transp["rating"],
                "dew_spread_c": dew_risk["spread_c"],
            })

        hourly_48h = hourly[current_idx : current_idx + 48] if hourly else []
        current = hourly[current_idx] if hourly else None

        d = raw.get("daily", {})
        d_times = d.get("time", [])
        daily: List[Dict[str, Any]] = []
        for i, d_str in enumerate(d_times):
            wmo = decode_wmo(self._val(d, "weather_code", i))
            daily.append({
                "date": d_str,
                "weather_code": wmo["code"],
                "weather_label": wmo["label"],
                "weather_icon": wmo["icon"],
                "temperature_2m_max": self._val(d, "temperature_2m_max", i),
                "temperature_2m_min": self._val(d, "temperature_2m_min", i),
                "precipitation_sum": self._val(d, "precipitation_sum", i),
                "precipitation_probability_max": self._val(d, "precipitation_probability_max", i),
                "wind_gusts_10m_max": self._val(d, "wind_gusts_10m_max", i),
                "sunrise": self._val(d, "sunrise", i),
                "sunset": self._val(d, "sunset", i),
            })

        return {
            "status": "ok",
            "updated_at": now_local.isoformat(),
            "current": current,
            "hourly": hourly,
            "hourly_48h": hourly_48h,
            "daily": daily,
        }

    def _parse_aqi(self, raw: Dict[str, Any], tz_name: str) -> Dict[str, Any]:
        tz = ZoneInfo(tz_name)
        now_local = datetime.now(tz)
        h = raw.get("hourly", {})
        times = h.get("time", [])

        hourly: List[Dict[str, Any]] = []
        current_idx = 0
        min_diff = float("inf")

        for i, t_str in enumerate(times):
            dt = datetime.fromisoformat(t_str).replace(tzinfo=tz)
            diff = abs((dt - now_local).total_seconds())
            if diff < min_diff:
                min_diff = diff
                current_idx = i

            us_aqi = self._val(h, "us_aqi", i)
            hourly.append({
                "time": t_str,
                "us_aqi": us_aqi,
                "pm2_5": self._val(h, "pm2_5", i),
                "pm10": self._val(h, "pm10", i),
                "dust": self._val(h, "dust", i),
            })

        cur = hourly[current_idx] if hourly else {"us_aqi": None, "pm2_5": None, "pm10": None, "dust": None}
        return {
            "status": "ok",
            "updated_at": now_local.isoformat(),
            "current": {
                "us_aqi": cur["us_aqi"],
                "category": classify_us_aqi(cur["us_aqi"]),
                "pm2_5": cur["pm2_5"],
                "pm10": cur["pm10"],
                "dust": cur["dust"],
            },
            "hourly_48h": hourly[current_idx : current_idx + 48],
        }

    @staticmethod
    def _val(container: Dict[str, Any], key: str, idx: int) -> Any:
        arr = container.get(key)
        if not arr or idx >= len(arr):
            return None
        return arr[idx]

    @staticmethod
    def find_nearest_hour(forecast: Dict[str, Any], target_dt: datetime) -> Optional[Dict[str, Any]]:
        hourly = forecast.get("hourly") or []
        if not hourly:
            return None
        target_ts = int(target_dt.timestamp())
        best = min(hourly, key=lambda item: abs(item["timestamp"] - target_ts))
        if abs(best["timestamp"] - target_ts) > 6 * 3600:
            return None
        return best

    @staticmethod
    def compute_tonight_analysis(
        forecast: Dict[str, Any],
        aqi: Optional[Dict[str, Any]],
        obs_start: str,
        obs_end: str,
        tz_name: str,
    ) -> Dict[str, Any]:
        hourly = forecast.get("hourly") or []
        if not hourly:
            return {
                "tonight_score": calculate_observation_score(None),
                "seeing": estimate_seeing(None, None),
                "transparency": estimate_transparency(None, None, None),
                "dew_risk": evaluate_dew_risk(None, None),
                "hourly_strip": [],
                "best_hour": None,
            }

        tz = ZoneInfo(tz_name)
        now_local = datetime.now(tz)
        sh, sm = map(int, obs_start.split(":"))
        eh, em = map(int, obs_end.split(":"))
        start_min = sh * 60 + sm
        end_min = eh * 60 + em

        # Seleciona horas da janela de observação nas próximas 24h
        selected: List[Dict[str, Any]] = []
        # E também monta a faixa semáforo das próximas 18 horas (destacando noite/observação)
        strip_items: List[Dict[str, Any]] = []
        for item in hourly:
            dt = datetime.fromtimestamp(item["timestamp"], tz=tz)
            delta_h = (dt - now_local).total_seconds() / 3600.0
            if delta_h < -0.5 or delta_h > 24.0:
                continue
            mins = dt.hour * 60 + dt.minute
            in_obs = (
                (start_min <= mins <= end_min)
                if start_min <= end_min
                else (mins >= start_min or mins <= end_min)
            )
            is_night_hour = dt.hour >= 18 or dt.hour <= 5
            if in_obs:
                selected.append(item)
            if len(strip_items) < 18:
                strip_items.append({
                    "time": item["time"],
                    "hhmm": item["hhmm"],
                    "date_label": item["date_label"],
                    "score": item["score"],
                    "score_color": item["score_color"],
                    "score_label": item["score_label"],
                    "cloud_cover": item["cloud_cover"],
                    "precipitation_probability": item["precipitation_probability"],
                    "wind_gusts_10m": item["wind_gusts_10m"],
                    "seeing_rating": item["seeing_rating"],
                    "transparency_rating": item["transparency_rating"],
                    "in_obs_window": in_obs,
                    "is_night_hour": is_night_hour,
                })

        if not selected:
            selected = hourly[:6]

        def avg(field: str, default: float = 0.0) -> float:
            vals = [x[field] for x in selected if x.get(field) is not None]
            return sum(vals) / len(vals) if vals else default

        def peak(field: str, default: float = 0.0) -> float:
            vals = [x[field] for x in selected if x.get(field) is not None]
            return max(vals) if vals else default

        def low(field: str, default: float = 0.0) -> float:
            vals = [x[field] for x in selected if x.get(field) is not None]
            return min(vals) if vals else default

        score_res = calculate_observation_score(
            cloud_cover=avg("cloud_cover", 50.0),
            cloud_low=avg("cloud_cover_low", 50.0),
            cloud_mid=avg("cloud_cover_mid", 50.0),
            cloud_high=avg("cloud_cover_high", 50.0),
            precipitation_probability=peak("precipitation_probability", 0.0),
            wind_gusts_10m=peak("wind_gusts_10m", 0.0),
        )
        score_res["window"] = f"{obs_start} – {obs_end}"
        score_res["hours_sampled"] = len(selected)

        aqi_cur = (aqi or {}).get("current") or {}
        seeing = estimate_seeing(avg("wind_speed_250hPa", 90.0), peak("wind_gusts_10m", 10.0))
        transparency = estimate_transparency(
            visibility_m=avg("visibility_km", 20.0) * 1000.0,
            cloud_high=avg("cloud_cover_high", 20.0),
            humidity=avg("relative_humidity_2m", 60.0),
            pm2_5=aqi_cur.get("pm2_5"),
            dust=aqi_cur.get("dust"),
        )
        # Pior spread de orvalho durante a janela noturna
        best_dew_item = min(
            selected,
            key=lambda x: x["dew_spread_c"] if x.get("dew_spread_c") is not None else 99.0,
        )
        dew_risk = evaluate_dew_risk(best_dew_item.get("temperature_2m"), best_dew_item.get("dew_point_2m"))

        best_hour_raw = max(selected, key=lambda x: x.get("score") or 0)
        best_hour = {
            "hhmm": best_hour_raw["hhmm"],
            "date_label": best_hour_raw["date_label"],
            "score": best_hour_raw["score"],
            "score_label": best_hour_raw["score_label"],
            "cloud_cover": best_hour_raw["cloud_cover"],
        }

        return {
            "tonight_score": score_res,
            "seeing": seeing,
            "transparency": transparency,
            "dew_risk": dew_risk,
            "hourly_strip": strip_items,
            "best_hour": best_hour,
        }
