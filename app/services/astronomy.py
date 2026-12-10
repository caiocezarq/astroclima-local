from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
from skyfield import almanac
from skyfield.api import Loader, Star, wgs84
from skyfield.magnitudelib import planetary_magnitude

from app.models import AppConfig, BalconyConfig, LocationConfig
from app.services.scoring import calculate_observation_score
from app.services.weather import WeatherService

logger = logging.getLogger("astroclima.astronomy")

# (id, nome_pt, chave_de421, icone, raio_km)
TARGETS: List[Tuple[str, str, str, str, float]] = [
    ("moon", "Lua", "moon", "🌙", 1737.4),
    ("mercury", "Mercúrio", "mercury", "☿️", 2439.7),
    ("venus", "Vênus", "venus", "♀️", 6051.8),
    ("mars", "Marte", "mars", "🔴", 3389.5),
    ("jupiter", "Júpiter", "jupiter barycenter", "🟠", 69911.0),
    ("saturn", "Saturno", "saturn barycenter", "🪐", 58232.0),
]

# 12 Alvos de Céu Profundo e Estrelas Clássicas para Iniciantes no Hemisfério Sul (Brasil)
# (id, nome, catalogo, tipo, ra_hours, dec_deg, mag, max_bortle, dica_ocular, como_achar)
DSO_CATALOG: List[Tuple[str, str, str, str, float, float, float, int, str, str]] = [
    ("m42", "Nebulosa de Órion", "M42", "Nebulosa", 5.5881, -5.3911, 4.0, 9,
     "Visível até em cidade! Na luneta aparecem as 4 estrelas do Trapézio e a nuvem brilhante.",
     "Ache as Três Marias (Cinturão de Órion): a nebulosa fica na 'estrela' borrada do meio da espada, logo abaixo/acima das Três Marias."),
    ("m45", "Plêiades (Sete Irmãs)", "M45", "Aglomerado Aberto", 3.7914, 24.1167, 1.6, 9,
     "Use o menor aumento (ocular 20–25mm) ou binóculo para ver dezenas de estrelas azuladas.",
     "A olho nu parece um mini carrinho / nuvenzinha de 6 a 7 estrelas juntinhas, seguindo a linha das Três Marias passando pela estrela alaranjada Aldebarã."),
    ("ngc5139", "Ômega Centauri", "NGC 5139", "Aglomerado Globular", 13.4464, -47.4795, 3.7, 8,
     "Maior aglomerado globular do céu! Parece uma bola de algodão brilhante cheia de estrelas.",
     "Fica acima do Cruzeiro do Sul (na direção de Centauro); a olho nu parece uma estrela 'fora de foco'."),
    ("ngc4755", "Caixa de Joias", "NGC 4755", "Aglomerado Aberto", 12.8939, -60.3667, 4.2, 8,
     "Ao lado do Cruzeiro do Sul: estrelas azuis brilhantes com uma gigante vermelha no centro.",
     "Localize o Cruzeiro do Sul e mire bem colado à estrela Mimosa (a estrela do braço esquerdo/leste da cruz)."),
    ("ngc3372", "Nebulosa de Carina", "NGC 3372", "Nebulosa", 10.7517, -59.8667, 1.0, 8,
     "Maior e mais brilhante que Órion; belíssima em binóculo e luneta de campo amplo.",
     "Partindo do Cruzeiro do Sul para a direita (Oeste) ao longo da faixa da Via Láctea — parece uma mancha luminosa evidente em binóculo."),
    ("m7", "Aglomerado de Ptolomeu", "M7", "Aglomerado Aberto", 17.8975, -34.7933, 3.3, 8,
     "Fácil na cauda do Escorpião; enche a ocular de estrelas brilhantes.",
     "Procure o 'anzol' da cauda do Escorpião (estrela Shaula): o M7 é uma mancha brilhante bem evidente logo acima do ferrão."),
    ("m6", "Aglomerado Borboleta", "M6", "Aglomerado Aberto", 17.6683, -32.2167, 4.2, 8,
     "Aglomerado compacto vizinho ao M7 lembrando as asas de uma borboleta.",
     "Logo ao lado (um pouco acima e à esquerda) do aglomerado M7, perto do ferrão do Escorpião."),
    ("ngc104", "47 Tucanae", "NGC 104", "Aglomerado Globular", 0.4014, -72.0811, 4.1, 8,
     "Segundo maior globular do céu, núcleo super denso e brilhante no Sul.",
     "Olhe bem para o Sul, coladinho à Pequena Nuvem de Magalhães; na luneta parece uma bola luminosa compacta."),
    ("m8", "Nebulosa da Lagoa", "M8", "Nebulosa", 18.0633, -24.3867, 6.0, 7,
     "Nuvem difusa com aglomerado interno; melhora muito em céu com menos poluição luminosa.",
     "Acima do 'bule' da constelação de Sagitário, na região mais densa da Via Láctea."),
    ("m31", "Galáxia de Andrômeda", "M31", "Galáxia", 0.7122, 41.2689, 3.4, 7,
     "No horizonte Norte; em cidades aparece como um núcleo oval esbranquiçado.",
     "Olhe bem baixo na direção Norte (precisa de horizonte Norte livre); use o menor aumento da luneta para varrer a área."),
    ("alpha_cen", "Alfa Centauri", "Rigil Kentaurus", "Estrela Dupla", 14.6601, -60.8340, -0.27, 9,
     "Estrela dupla deslumbrante e fácil de separar em duas estrelas douradas na luneta!",
     "É a estrela mais brilhante das duas 'guardiãs' que apontam diretamente para o Cruzeiro do Sul."),
    ("sirius", "Sírius", "Alpha CMa", "Estrela Brilhante", 6.7525, -16.7161, -1.46, 9,
     "Estrela mais brilhante do céu noturno — excelente para calibrar a luneta buscadora.",
     "Siga a linha das Três Marias para baixo/leste: é impossível errar, é a estrela branco-azulada mais brilhante de todo o céu!"),
]

# Principais Chuvas de Meteoros visíveis do Brasil (mês, dia_pico, nome, zhr, radiante, az_ref, alt_ref, hemisferio_nota)
METEOR_SHOWERS: List[Tuple[int, int, str, int, str, float, float, str]] = [
    (1, 4, "Quadrântidas", 80, "Boieiro (N)", 10.0, 25.0, "Melhor de madrugada olhando para o horizonte Norte"),
    (4, 22, "Líridas", 18, "Lira (NE)", 40.0, 35.0, "Meteoros rápidos com rastros brilhantes no quadrante Nordeste"),
    (5, 6, "Eta Aquáridas", 50, "Aquário (L)", 85.0, 45.0, "Excelente no Brasil (Hemisfério Sul) antes do amanhecer olhando para o Leste!"),
    (7, 30, "Delta Aquáridas Sul", 25, "Aquário (L/Zênite)", 95.0, 60.0, "Ótima visibilidade no Brasil durante toda a madrugada — olhe para o alto"),
    (8, 12, "Perseidas", 100, "Perseu (N/NE)", 25.0, 25.0, "Uma das maiores do ano; melhor no horizonte Norte/Nordeste após 02h"),
    (10, 21, "Oriônidas", 20, "Órion (L)", 75.0, 50.0, "Fragmentos do cometa Halley; olhe próximo à constelação de Órion"),
    (11, 17, "Leônidas", 15, "Leão (NE)", 55.0, 35.0, "Meteoros muito velozes após 02h da manhã olhando para o Nordeste"),
    (12, 14, "Gemínidas", 120, "Gêmeos (N/NE)", 30.0, 40.0, "A melhor e mais intensa chuva do ano — excelente no Brasil! Olhe para N/NE (não precisa de luneta, veja a olho nu!)."),
]

MAIN_PHASE_NAMES = {
    0: ("Lua Nova", "🌑"),
    1: ("Quarto Crescente", "🌓"),
    2: ("Lua Cheia", "🌕"),
    3: ("Quarto Minguante", "🌗"),
}

COMPASS_PT = ["N", "NNE", "NE", "ENE", "L", "ESE", "SE", "SSE", "S", "SSO", "SO", "OSO", "O", "ONO", "NO", "NNO"]


def azimuth_to_compass(az: float) -> str:
    idx = int(((az % 360.0) + 11.25) // 22.5) % 16
    return COMPASS_PT[idx]


def is_in_azimuth_window(az: float, az_min: float, az_max: float, site_type: str = "balcony") -> bool:
    if site_type == "open_sky":
        return True
    az = az % 360.0
    if az_min <= az_max:
        return az_min <= az <= az_max
    return az >= az_min or az <= az_max


def _time_in_obs_window(dt_local: datetime, obs_start: str, obs_end: str) -> bool:
    sh, sm = map(int, obs_start.split(":"))
    eh, em = map(int, obs_end.split(":"))
    start_m = sh * 60 + sm
    end_m = eh * 60 + em
    cur_m = dt_local.hour * 60 + dt_local.minute
    if start_m <= end_m:
        return start_m <= cur_m <= end_m
    return cur_m >= start_m or cur_m <= end_m


def _moon_phase_name_pt(phase_deg: float) -> Tuple[str, str]:
    d = phase_deg % 360.0
    if d < 11.25 or d >= 348.75:
        return ("Lua Nova", "🌑")
    if d < 78.75:
        return ("Lua Crescente", "🌒")
    if d < 101.25:
        return ("Quarto Crescente", "🌓")
    if d < 168.75:
        return ("Gibosa Crescente", "🌔")
    if d < 191.25:
        return ("Lua Cheia", "🌕")
    if d < 258.75:
        return ("Gibosa Minguante", "🌖")
    if d < 281.25:
        return ("Quarto Minguante", "🌗")
    return ("Lua Minguante", "🌘")


def _planet_finding_tip(tid: str) -> str:
    tips = {
        "moon": "Impossível perder a olho nu — comece com a ocular de maior milimetragem (menor aumento) para enquadrar toda a Lua.",
        "jupiter": "Procure o ponto branco-creme muito brilhante e de luz FIRME (planetas quase não piscam como estrelas).",
        "saturn": "Tem brilho amarelado firme e moderado (não pisca). Centralize primeiro com a ocular de menor aumento antes de ampliar os anéis.",
        "venus": "É o astro mais brilhante do céu depois do Sol e da Lua — brilha como um farol branco logo após o pôr do Sol ou antes do amanhecer.",
        "mars": "Reconhecível a olho nu pela coloração alaranjada/avermelhada firme na direção indicada.",
        "mercury": "Fica sempre bem baixo no horizonte, no crepúsculo — use binóculo ou varra suavemente perto do horizonte na direção indicada.",
    }
    return tips.get(tid, "Aponte primeiro com a ocular de menor aumento (ex: 20mm/25mm) para localizar mais fácil.")


def _planet_tip(tid: str, mag: Optional[float], arcsec: float) -> str:
    if tid == "moon":
        return "Crateras ficam mais dramáticas perto da linha de sombra (terminador)."
    if tid == "jupiter":
        return f"Brilho forte ({mag:+.1f}) • Diâmetro {arcsec:.1f}\" — na luneta já se veem as 4 luas galileanas e faixas!" if mag is not None else "Ótimo alvo na luneta."
    if tid == "saturn":
        return f"Diâmetro {arcsec:.1f}\" — os anéis de Saturno já aparecem em ampliações a partir de 40x."
    if tid == "venus":
        return f"Brilho intenso ({mag:+.1f}) • Diâmetro {arcsec:.1f}\" — mostra fases como uma mini-Lua!" if mag is not None else "Muito brilhante ao entardecer/amanhecer."
    if tid == "mars":
        quality = "ótima época (próximo da oposição!)" if arcsec >= 12.0 else "disco pequeno (melhor em aumentos altos)"
        return f"Diâmetro {arcsec:.1f}\" — {quality}."
    if tid == "mercury":
        return "Sempre baixo perto do horizonte após o pôr do Sol ou antes do amanhecer."
    return ""


class AstronomyService:
    CACHE_TTL = 3 * 3600  # 3 horas

    def __init__(self, ephemeris_dir: Path) -> None:
        self.ephemeris_dir = ephemeris_dir
        self.ephemeris_dir.mkdir(parents=True, exist_ok=True)
        self.loader = Loader(str(self.ephemeris_dir))
        self.ts = None
        self.eph = None
        self.ephemeris_loaded = False
        self._cache: Optional[Dict[str, Any]] = None
        self._cache_ts: float = 0.0
        self._cache_sig: Optional[str] = None

    def load_ephemeris_sync(self) -> None:
        if self.ephemeris_loaded:
            return
        logger.info("Carregando efemérides NASA/JPL de421.bsp em %s ...", self.ephemeris_dir)
        self.ts = self.loader.timescale()
        self.eph = self.loader("de421.bsp")
        self.ephemeris_loaded = True
        logger.info("Efemérides de421.bsp carregadas com sucesso.")

    async def ensure_loaded(self) -> None:
        if not self.ephemeris_loaded:
            await asyncio.to_thread(self.load_ephemeris_sync)

    def invalidate_cache(self) -> None:
        self._cache_ts = 0.0
        self._cache = None

    async def get_astronomy_data(
        self,
        cfg: AppConfig,
        forecast: Optional[Dict[str, Any]] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        await self.ensure_loaded()
        sig = (
            f"{cfg.location.latitude:.4f}:{cfg.location.longitude:.4f}:{cfg.location.elevation_m}:{cfg.location.bortle_class}:"
            f"{cfg.balcony.site_type}:{cfg.balcony.azimuth_min}:{cfg.balcony.azimuth_max}:"
            f"{cfg.balcony.altitude_min}:{cfg.balcony.altitude_max}:"
            f"{cfg.balcony.obs_start_hour}:{cfg.balcony.obs_end_hour}"
        )
        now = time.monotonic()
        if not force and self._cache is not None and self._cache_sig == sig and (now - self._cache_ts) < self.CACHE_TTL:
            data = self._cache
        else:
            data = await asyncio.to_thread(self._compute_all_sync, cfg.location, cfg.balcony)
            self._cache = data
            self._cache_ts = now
            self._cache_sig = sig

        if forecast:
            tz = ZoneInfo(cfg.location.timezone)
            enriched_windows = []
            for w in data["balcony_windows"]:
                w_copy = dict(w)
                peak_dt = datetime.fromisoformat(w["peak_time"]).astimezone(tz)
                hour_wx = WeatherService.find_nearest_hour(forecast, peak_dt)
                if hour_wx:
                    sc = calculate_observation_score(
                        cloud_cover=hour_wx.get("cloud_cover"),
                        cloud_low=hour_wx.get("cloud_cover_low"),
                        cloud_mid=hour_wx.get("cloud_cover_mid"),
                        cloud_high=hour_wx.get("cloud_cover_high"),
                        precipitation_probability=hour_wx.get("precipitation_probability"),
                        wind_gusts_10m=hour_wx.get("wind_gusts_10m"),
                    )
                    w_copy["cloud_cover_pct"] = hour_wx.get("cloud_cover")
                    w_copy["score"] = sc["score"]
                    w_copy["score_label"] = sc["label"]
                else:
                    w_copy["cloud_cover_pct"] = None
                    w_copy["score"] = None
                    w_copy["score_label"] = "Sem previsão"
                enriched_windows.append(w_copy)

            result = dict(data)
            result["balcony_windows"] = enriched_windows
            result["tonight_balcony"] = [w for w in enriched_windows if w["is_tonight"]]
            return result

        return data

    def _compute_twilights_sync(self, topos, tz: ZoneInfo, now_utc: datetime) -> Dict[str, Any]:
        # Calcula transições de crepúsculo nas próximas 28 horas
        # Códigos Skyfield dark_twilight_day: 0=Noite Astronômica (<-18°), 1=Astronômico (-18..-12),
        # 2=Náutico (-12..-6), 3=Civil (-6..0), 4=Dia (>0)
        start_dt = (now_utc.astimezone(tz).replace(hour=12, minute=0, second=0, microsecond=0)).astimezone(timezone.utc)
        if now_utc.astimezone(tz).hour < 8:
            start_dt -= timedelta(days=1)
        t0 = self.ts.from_datetime(start_dt)
        t1 = self.ts.from_datetime(start_dt + timedelta(hours=24))
        f = almanac.dark_twilight_day(self.eph, topos)
        times, events = almanac.find_discrete(t0, t1, f)

        tw: Dict[str, Optional[str]] = {
            "sunset": None,
            "civil_end": None,
            "nautical_end": None,
            "astronomical_dark_start": None,
            "astronomical_dark_end": None,
            "nautical_start": None,
            "civil_start": None,
            "sunrise": None,
        }
        prev = int(f(t0))
        for t, ev in zip(times, events):
            ev_int = int(ev)
            hhmm = t.utc_datetime().replace(tzinfo=timezone.utc).astimezone(tz).strftime("%H:%M")
            if prev == 4 and ev_int == 3:
                tw["sunset"] = hhmm
            elif prev == 3 and ev_int == 2:
                tw["civil_end"] = hhmm
            elif prev == 2 and ev_int == 1:
                tw["nautical_end"] = hhmm
            elif prev == 1 and ev_int == 0:
                tw["astronomical_dark_start"] = hhmm
            elif prev == 0 and ev_int == 1:
                tw["astronomical_dark_end"] = hhmm
            elif prev == 1 and ev_int == 2:
                tw["nautical_start"] = hhmm
            elif prev == 2 and ev_int == 3:
                tw["civil_start"] = hhmm
            elif prev == 3 and ev_int == 4:
                tw["sunrise"] = hhmm
            prev = ev_int
        return tw

    def _compute_meteor_showers_sync(self, tz: ZoneInfo, now_local: datetime) -> List[Dict[str, Any]]:
        upcoming: List[Dict[str, Any]] = []
        today = now_local.date()
        for month, day, name, zhr, radiant, az_ref, alt_ref, note in METEOR_SHOWERS:
            peak_date = datetime(today.year, month, day, 2, 0, tzinfo=tz)
            if (peak_date.date() - today).days < -2:
                peak_date = datetime(today.year + 1, month, day, 2, 0, tzinfo=tz)
            days_until = (peak_date.date() - today).days
            t_peak = self.ts.from_datetime(peak_date.astimezone(timezone.utc))
            moon_illum = round(float(almanac.fraction_illuminated(self.eph, "moon", t_peak)) * 100.0, 0)
            if moon_illum <= 30:
                moon_cond = "Lua favorável (céu escuro)"
            elif moon_illum <= 65:
                moon_cond = "Lua moderada"
            else:
                moon_cond = "Lua forte (ofusca meteoros fracos)"

            upcoming.append({
                "id": f"meteor_{peak_date.year}_{month:02d}_{day:02d}",
                "name": name,
                "peak_date": peak_date.strftime("%d/%m/%Y"),
                "peak_iso": peak_date.isoformat(),
                "days_until": days_until,
                "is_active_now": -2 <= days_until <= 4,
                "zhr": zhr,
                "radiant": radiant,
                "peak_azimuth_deg": az_ref,
                "peak_altitude_deg": alt_ref,
                "peak_compass": azimuth_to_compass(az_ref),
                "moon_illumination_pct": int(moon_illum),
                "moon_condition": moon_cond,
                "note": note,
                "finding_tip": f"Chuvas de meteoros se observam a OLHO NU (não use luneta!). Olhe para o céu aberto na direção {radiant} por pelo menos 20 minutos para os olhos se acostumarem ao escuro.",
            })

        upcoming.sort(key=lambda x: x["days_until"])
        return upcoming[:5]

    def _compute_all_sync(self, loc: LocationConfig, balcony: BalconyConfig) -> Dict[str, Any]:
        tz = ZoneInfo(loc.timezone)
        now_utc = datetime.now(timezone.utc)
        now_local = now_utc.astimezone(tz)

        earth = self.eph["earth"]
        sun = self.eph["sun"]
        topos = wgs84.latlon(
            latitude_degrees=loc.latitude,
            longitude_degrees=loc.longitude,
            elevation_m=loc.elevation_m,
        )
        observer = earth + topos

        # 1. Posição atual + Magnitude + Diâmetro Aparente (Lua e Planetas)
        t_now = self.ts.from_datetime(now_utc)
        sun_alt_now = float(observer.at(t_now).observe(sun).apparent().altaz()[0].degrees)
        current_positions: List[Dict[str, Any]] = []
        planet_details: Dict[str, Dict[str, Any]] = {}

        for tid, name_pt, eph_key, icon, radius_km in TARGETS:
            app_obs = observer.at(t_now).observe(self.eph[eph_key]).apparent()
            alt, az, dist = app_obs.altaz()
            alt_deg = round(float(alt.degrees), 1)
            az_deg = round(float(az.degrees) % 360.0, 1)
            dist_km = float(dist.km)
            dist_au = float(dist.au)
            angular_arcsec = round((2.0 * math.degrees(math.atan2(radius_km, dist_km))) * 3600.0, 1)

            mag_val: Optional[float] = None
            try:
                m = float(planetary_magnitude(app_obs))
                if not math.isnan(m):
                    mag_val = round(m, 1)
            except Exception:
                mag_val = None

            in_balc = (
                balcony.altitude_min <= alt_deg <= balcony.altitude_max
                and is_in_azimuth_window(az_deg, balcony.azimuth_min, balcony.azimuth_max, balcony.site_type)
            )
            tip = _planet_tip(tid, mag_val, angular_arcsec)

            info = {
                "id": tid,
                "name": name_pt,
                "icon": icon,
                "altitude_deg": alt_deg,
                "azimuth_deg": az_deg,
                "compass": azimuth_to_compass(az_deg),
                "above_horizon": alt_deg > 0,
                "in_balcony_now": in_balc,
                "magnitude": mag_val,
                "angular_diameter_arcsec": angular_arcsec,
                "distance_label": f"{int(round(dist_km)):,} km".replace(",", ".") if tid == "moon" else f"{dist_au:.2f} UA",
                "tip": tip,
            }
            current_positions.append(info)
            planet_details[tid] = info

        # 2. Crepúsculos exatos
        twilights = self._compute_twilights_sync(topos, tz, now_utc)

        # 3. Lua: fase atual, iluminação % e próximas 4 fases principais
        moon_phase_deg = float(almanac.moon_phase(self.eph, t_now).degrees)
        moon_illum = round(float(almanac.fraction_illuminated(self.eph, "moon", t_now)) * 100.0, 1)
        phase_name, phase_icon = _moon_phase_name_pt(moon_phase_deg)

        t_phase_end = self.ts.from_datetime(now_utc + timedelta(days=32))
        phase_times, phase_codes = almanac.find_discrete(t_now, t_phase_end, almanac.moon_phases(self.eph))
        upcoming_phases = []
        for pt, pc in zip(phase_times, phase_codes):
            pname, picon = MAIN_PHASE_NAMES[int(pc)]
            dt_p = pt.utc_datetime().replace(tzinfo=timezone.utc).astimezone(tz)
            upcoming_phases.append({
                "name": pname,
                "icon": picon,
                "date": dt_p.strftime("%d/%m %H:%M"),
                "iso": dt_p.isoformat(),
            })

        moon_info = {
            "phase_name": phase_name,
            "phase_icon": phase_icon,
            "illumination_pct": moon_illum,
            "phase_angle_deg": round(moon_phase_deg, 1),
            "distance_label": planet_details["moon"]["distance_label"],
            "upcoming_phases": upcoming_phases[:4],
        }

        # 4. Amostragem vetorizada a cada 10 min por 7 dias (1008 pontos)
        start_utc = now_utc.replace(second=0, microsecond=0)
        start_utc -= timedelta(minutes=start_utc.minute % 10)
        steps = 7 * 24 * 6
        dt_utc_list = [start_utc + timedelta(minutes=10 * i) for i in range(steps)]
        dt_local_list = [d.astimezone(tz) for d in dt_utc_list]
        t_arr = self.ts.from_datetimes(dt_utc_list)

        obs_at = observer.at(t_arr)
        sun_alt_arr = obs_at.observe(sun).apparent().altaz()[0].degrees
        is_night_mask = sun_alt_arr < -6.0
        tonight_cutoff = now_local + timedelta(hours=22)

        az_min = balcony.azimuth_min
        az_max = balcony.azimuth_max
        is_open = balcony.site_type == "open_sky"

        balcony_windows: List[Dict[str, Any]] = []
        for tid, name_pt, eph_key, icon, _ in TARGETS:
            alt_arr, az_arr, _ = obs_at.observe(self.eph[eph_key]).apparent().altaz()
            alt_d = alt_arr.degrees
            az_d = az_arr.degrees % 360.0

            if is_open:
                az_mask = np.ones_like(az_d, dtype=bool)
            elif az_min <= az_max:
                az_mask = (az_d >= az_min) & (az_d <= az_max)
            else:
                az_mask = (az_d >= az_min) | (az_d <= az_max)

            alt_mask = (alt_d >= balcony.altitude_min) & (alt_d <= balcony.altitude_max)
            valid_mask = is_night_mask & az_mask & alt_mask

            idx = 0
            while idx < steps:
                if not valid_mask[idx]:
                    idx += 1
                    continue
                seg_start = idx
                while idx < steps and valid_mask[idx]:
                    idx += 1
                seg_end = idx - 1

                seg_alts = alt_d[seg_start : seg_end + 1]
                peak_idx = seg_start + int(np.argmax(seg_alts))

                enter_dt = dt_local_list[seg_start]
                peak_dt = dt_local_list[peak_idx]
                exit_dt = dt_local_list[seg_end] + timedelta(minutes=10)
                duration_min = (seg_end - seg_start + 1) * 10
                coincides_obs = any(
                    _time_in_obs_window(dt_local_list[k], balcony.obs_start_hour, balcony.obs_end_hour)
                    for k in range(seg_start, seg_end + 1)
                )

                pdet = planet_details[tid]
                balcony_windows.append({
                    "event_key": f"planet_{tid}_{enter_dt.strftime('%Y%m%d_%H%M')}",
                    "target_id": tid,
                    "target_name": name_pt,
                    "icon": icon,
                    "date_label": enter_dt.strftime("%d/%m"),
                    "weekday": _weekday_pt(enter_dt.weekday()),
                    "enter_time": enter_dt.isoformat(),
                    "enter_hhmm": enter_dt.strftime("%H:%M"),
                    "peak_time": peak_dt.isoformat(),
                    "peak_hhmm": peak_dt.strftime("%H:%M"),
                    "exit_time": exit_dt.isoformat(),
                    "exit_hhmm": exit_dt.strftime("%H:%M"),
                    "duration_min": duration_min,
                    "peak_altitude_deg": round(float(alt_d[peak_idx]), 1),
                    "peak_azimuth_deg": round(float(az_d[peak_idx]), 1),
                    "peak_compass": azimuth_to_compass(float(az_d[peak_idx])),
                    "enter_azimuth_deg": round(float(az_d[seg_start]), 1),
                    "exit_azimuth_deg": round(float(az_d[seg_end]), 1),
                    "enter_altitude_deg": round(float(alt_d[seg_start]), 1),
                    "exit_altitude_deg": round(float(alt_d[seg_end]), 1),
                    "enter_compass": azimuth_to_compass(float(az_d[seg_start])),
                    "exit_compass": azimuth_to_compass(float(az_d[seg_end])),
                    "magnitude": pdet["magnitude"],
                    "angular_diameter_arcsec": pdet["angular_diameter_arcsec"],
                    "distance_label": pdet["distance_label"],
                    "tip": pdet["tip"],
                    "finding_tip": _planet_finding_tip(tid),
                    "in_obs_hours": coincides_obs,
                    "is_tonight": enter_dt <= tonight_cutoff,
                })

        balcony_windows.sort(key=lambda x: x["enter_time"])
        tonight_balcony = [w for w in balcony_windows if w["is_tonight"]]

        # 5. Alvos de Céu Profundo (DSO) para hoje à noite (próximas 22h = 132 passos de 10 min)
        steps_tonight = min(steps, 132)
        t_tonight = self.ts.from_datetimes(dt_utc_list[:steps_tonight])
        obs_tonight = observer.at(t_tonight)
        night_tonight_mask = is_night_mask[:steps_tonight]

        dso_tonight: List[Dict[str, Any]] = []
        for did, dname, catalog, dtype, ra_h, dec_d, mag, max_bortle, tip, finding_tip in DSO_CATALOG:
            star = Star(ra_hours=ra_h, dec_degrees=dec_d)
            alt_a, az_a, _ = obs_tonight.observe(star).apparent().altaz()
            alt_d = alt_a.degrees
            az_d = az_a.degrees % 360.0

            if is_open:
                az_m = np.ones_like(az_d, dtype=bool)
            elif az_min <= az_max:
                az_m = (az_d >= az_min) & (az_d <= az_max)
            else:
                az_m = (az_d >= az_min) | (az_d <= az_max)

            alt_m = (alt_d >= balcony.altitude_min) & (alt_d <= balcony.altitude_max)
            valid = night_tonight_mask & az_m & alt_m
            indices = np.where(valid)[0]
            if len(indices) == 0:
                continue

            peak_idx = int(indices[int(np.argmax(alt_d[indices]))])
            start_i = int(indices[0])
            end_i = int(indices[-1])

            enter_dt = dt_local_list[start_i]
            peak_dt = dt_local_list[peak_idx]
            exit_dt = dt_local_list[end_i] + timedelta(minutes=10)
            bortle_ok = loc.bortle_class <= max_bortle

            dso_tonight.append({
                "event_key": f"dso_{did}_{enter_dt.strftime('%Y%m%d')}",
                "id": did,
                "name": dname,
                "catalog": catalog,
                "type": dtype,
                "magnitude": mag,
                "enter_time": enter_dt.isoformat(),
                "enter_hhmm": enter_dt.strftime("%H:%M"),
                "peak_time": peak_dt.isoformat(),
                "peak_hhmm": peak_dt.strftime("%H:%M"),
                "exit_time": exit_dt.isoformat(),
                "exit_hhmm": exit_dt.strftime("%H:%M"),
                "peak_altitude_deg": round(float(alt_d[peak_idx]), 1),
                "peak_azimuth_deg": round(float(az_d[peak_idx]), 1),
                "peak_compass": azimuth_to_compass(float(az_d[peak_idx])),
                "enter_azimuth_deg": round(float(az_d[start_i]), 1),
                "exit_azimuth_deg": round(float(az_d[end_i]), 1),
                "bortle_friendly": bortle_ok,
                "max_bortle": max_bortle,
                "tip": tip,
                "finding_tip": finding_tip,
            })

        dso_tonight.sort(key=lambda x: (-x["peak_altitude_deg"], x["magnitude"]))

        # 6. Próximas Chuvas de Meteoros
        meteor_showers = self._compute_meteor_showers_sync(tz, now_local)

        return {
            "updated_at": now_local.isoformat(),
            "sun_altitude_now_deg": round(sun_alt_now, 1),
            "is_night_now": sun_alt_now < -6.0,
            "twilights": twilights,
            "moon": moon_info,
            "current_positions": current_positions,
            "balcony_windows": balcony_windows,
            "tonight_balcony": tonight_balcony,
            "dso_tonight": dso_tonight,
            "meteor_showers": meteor_showers,
        }


def _weekday_pt(wd: int) -> str:
    return ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"][wd % 7]
