from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config_manager import ConfigManager, get_data_dir
from app.models import AgendaItemCreate, AgendaNoteUpdate, AppConfig, BalconyConfig, LocationConfig, TelegramTestRequest
from app.services.agenda import AgendaService
from app.services.astronomy import AstronomyService
from app.services.geocode import GeocodeService
from app.services.inmet import InmetService
from app.services.iss_tracker import ISSTrackerService
from app.services.telegram_bot import TelegramNotifier
from app.services.weather import WeatherService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
# Evita exposição do Bot Token do Telegram nas URLs logadas pelo httpx e reduz escrita de logs
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("apscheduler.executors.default").setLevel(logging.WARNING)
logger = logging.getLogger("astroclima.main")

DATA_DIR = get_data_dir()
EPHEMERIS_DIR = DATA_DIR / "ephemeris"

config_manager = ConfigManager(DATA_DIR)
weather_service = WeatherService()
inmet_service = InmetService()
geocode_service = GeocodeService()
astronomy_service = AstronomyService(EPHEMERIS_DIR)
iss_service = ISSTrackerService(EPHEMERIS_DIR, astronomy_service)
agenda_service = AgendaService(DATA_DIR)
telegram_notifier = TelegramNotifier(DATA_DIR, config_manager)
scheduler = AsyncIOScheduler()


class ProfileCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    location: LocationConfig
    balcony: BalconyConfig


def _invalidate_all_caches() -> None:
    astronomy_service.invalidate_cache()
    iss_service.invalidate_cache()
    weather_service.invalidate_cache()
    inmet_service.invalidate_cache()


async def job_refresh_tle() -> None:
    await iss_service.refresh_tle(force=True)


async def job_daily_summary() -> None:
    cfg = config_manager.load()
    if not (cfg.notifications.telegram_enabled and cfg.notifications.daily_summary_enabled):
        return
    tz = ZoneInfo(cfg.location.timezone)
    today_key = f"daily_{datetime.now(tz).strftime('%Y-%m-%d')}"
    if telegram_notifier.was_sent(today_key):
        return

    forecast, aqi, inmet_data = await asyncio.gather(
        weather_service.get_forecast(cfg.location),
        weather_service.get_air_quality(cfg.location),
        inmet_service.get_alerts(cfg.location),
    )
    astronomy, iss_data = await asyncio.gather(
        astronomy_service.get_astronomy_data(cfg, forecast),
        iss_service.get_visible_passes(cfg, forecast),
    )
    analysis = WeatherService.compute_tonight_analysis(
        forecast, aqi, cfg.balcony.obs_start_hour, cfg.balcony.obs_end_hour, cfg.location.timezone
    )
    msg = telegram_notifier.format_daily_summary(cfg, analysis, astronomy, iss_data, inmet_data)
    ok, info = await telegram_notifier.send_message(msg, cfg=cfg)
    if ok:
        telegram_notifier.mark_sent(today_key)
        logger.info("Resumo diário enviado ao Telegram.")
    else:
        logger.warning("Falha ao enviar resumo diário: %s", info)


async def job_check_iss_alerts() -> None:
    cfg = config_manager.load()
    if not (cfg.notifications.telegram_enabled and cfg.notifications.iss_alert_enabled):
        return
    forecast = await weather_service.get_forecast(cfg.location)
    iss_data = await iss_service.get_visible_passes(cfg, forecast)
    lead = cfg.notifications.iss_lead_minutes
    max_cloud = cfg.notifications.iss_max_cloud_pct

    for p in iss_data.get("passes") or []:
        mins = p.get("starts_in_minutes")
        if mins is None or not (lead <= mins <= lead + 5.5):
            continue
        if cfg.notifications.iss_only_balcony and not p.get("in_balcony_window"):
            continue
        clouds = p.get("cloud_cover_pct")
        if clouds is not None and clouds > max_cloud:
            continue
        alert_key = f"iss_alert_{p['id']}"
        if telegram_notifier.was_sent(alert_key):
            continue

        msg = telegram_notifier.format_iss_alert(cfg, p)
        ok, info = await telegram_notifier.send_message(msg, cfg=cfg)
        if ok:
            telegram_notifier.mark_sent(alert_key)
            logger.info("Alerta de passagem enviado: %s", p["id"])
        else:
            logger.warning("Falha ao enviar alerta satélite: %s", info)


async def job_check_inmet_alerts() -> None:
    cfg = config_manager.load()
    if not (cfg.notifications.telegram_enabled and cfg.notifications.inmet_alert_enabled):
        return
    inmet_data = await inmet_service.get_alerts(cfg.location, force=True)
    if inmet_data.get("inmet_status") != "ok":
        return

    for alert in inmet_data.get("alerts") or []:
        alert_key = f"inmet_{alert['id']}"
        if telegram_notifier.was_sent(alert_key):
            continue
        msg = telegram_notifier.format_inmet_alert(cfg, alert)
        ok, info = await telegram_notifier.send_message(msg, cfg=cfg)
        if ok:
            telegram_notifier.mark_sent(alert_key)
            logger.info("Alerta INMET enviado: %s", alert["id"])
        else:
            logger.warning("Falha ao enviar alerta INMET: %s", info)


async def job_check_agenda_alerts() -> None:
    cfg = config_manager.load()
    if not (cfg.notifications.telegram_enabled and cfg.notifications.agenda_alert_enabled):
        return
    forecast = await weather_service.get_forecast(cfg.location)
    items = agenda_service.list_items(cfg.location.timezone, forecast)
    lead = cfg.notifications.agenda_lead_minutes

    for item in items:
        if item.get("completed") or item.get("is_past"):
            continue
        mins = item.get("starts_in_minutes")
        if mins is None or not (lead <= mins <= lead + 5.5):
            continue
        alert_key = f"agenda_{item['event_key']}"
        if telegram_notifier.was_sent(alert_key):
            continue

        msg = telegram_notifier.format_agenda_reminder(cfg, item)
        ok, info = await telegram_notifier.send_message(msg, cfg=cfg)
        if ok:
            telegram_notifier.mark_sent(alert_key)
            logger.info("Lembrete da Agenda enviado: %s", item["event_key"])
        else:
            logger.warning("Falha ao enviar lembrete da Agenda: %s", info)


def schedule_daily_summary(cfg: AppConfig) -> None:
    hh, mm = map(int, cfg.notifications.daily_summary_time.split(":"))
    tz = ZoneInfo(cfg.location.timezone)
    scheduler.add_job(
        job_daily_summary,
        trigger=CronTrigger(hour=hh, minute=mm, timezone=tz),
        id="daily_summary",
        replace_existing=True,
    )
    logger.info("Resumo diário agendado para %02d:%02d (%s).", hh, mm, cfg.location.timezone)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    cfg = config_manager.load()
    try:
        await astronomy_service.ensure_loaded()
    except Exception as exc:
        logger.error("Erro ao carregar efemérides de421.bsp na inicialização: %s", exc)

    await iss_service.refresh_tle(force=False)

    scheduler.add_job(job_refresh_tle, "interval", hours=12, id="refresh_tle", replace_existing=True)
    scheduler.add_job(job_check_iss_alerts, "interval", minutes=5, id="check_iss", replace_existing=True)
    scheduler.add_job(job_check_agenda_alerts, "interval", minutes=5, id="check_agenda", replace_existing=True)
    scheduler.add_job(job_check_inmet_alerts, "interval", minutes=15, id="check_inmet", replace_existing=True)
    schedule_daily_summary(cfg)
    scheduler.start()
    logger.info("AstroClima Local iniciado com APScheduler ativo.")

    try:
        yield
    finally:
        scheduler.shutdown(wait=False)
        logger.info("AstroClima Local encerrado.")


app = FastAPI(title="AstroClima Local", version="1.1.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.get("/api/health")
async def get_health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "ephemeris_loaded": astronomy_service.ephemeris_loaded,
        "scheduler_running": scheduler.running,
    }


@app.get("/api/overview")
async def get_overview() -> Dict[str, Any]:
    cfg = config_manager.load()
    forecast, aqi, inmet_data = await asyncio.gather(
        weather_service.get_forecast(cfg.location),
        weather_service.get_air_quality(cfg.location),
        inmet_service.get_alerts(cfg.location),
    )
    astronomy, iss_data = await asyncio.gather(
        astronomy_service.get_astronomy_data(cfg, forecast),
        iss_service.get_visible_passes(cfg, forecast),
    )
    analysis = WeatherService.compute_tonight_analysis(
        forecast,
        aqi,
        cfg.balcony.obs_start_hour,
        cfg.balcony.obs_end_hour,
        cfg.location.timezone,
    )
    agenda_items = agenda_service.list_items(cfg.location.timezone, forecast)

    return {
        "active_profile_id": cfg.active_profile_id,
        "profiles": [{"id": p.id, "name": p.name, "city": p.location.city, "site_type": p.balcony.site_type} for p in cfg.profiles],
        "location": cfg.location.model_dump(),
        "balcony": cfg.balcony.model_dump(),
        "tonight_score": analysis["tonight_score"],
        "seeing": analysis["seeing"],
        "transparency": analysis["transparency"],
        "dew_risk": analysis["dew_risk"],
        "hourly_strip": analysis["hourly_strip"],
        "best_hour": analysis["best_hour"],
        "twilights": astronomy.get("twilights"),
        "current_weather": forecast.get("current"),
        "today_daily": (forecast.get("daily") or [None])[0],
        "weather_status": forecast.get("status", "unknown"),
        "air_quality": aqi.get("current"),
        "aqi_status": aqi.get("status", "unknown"),
        "inmet_status": inmet_data.get("inmet_status", "unavailable"),
        "inmet_alerts": inmet_data.get("alerts") or [],
        "moon": astronomy.get("moon"),
        "tonight_balcony": astronomy.get("tonight_balcony") or [],
        "dso_tonight": (astronomy.get("dso_tonight") or [])[:6],
        "next_meteor_shower": (astronomy.get("meteor_showers") or [None])[0],
        "next_iss": iss_data.get("next_pass"),
        "iss_status": iss_data.get("iss_status", "unavailable"),
        "agenda_upcoming_count": len([a for a in agenda_items if not a.get("is_past") and not a.get("completed")]),
    }


@app.get("/api/astronomy")
async def get_astronomy() -> Dict[str, Any]:
    cfg = config_manager.load()
    forecast = await weather_service.get_forecast(cfg.location)
    astronomy, iss_data = await asyncio.gather(
        astronomy_service.get_astronomy_data(cfg, forecast),
        iss_service.get_visible_passes(cfg, forecast),
    )
    return {
        "location": cfg.location.model_dump(),
        "balcony": cfg.balcony.model_dump(),
        "astronomy": astronomy,
        "iss": iss_data,
    }


@app.get("/api/weather")
async def get_weather() -> Dict[str, Any]:
    cfg = config_manager.load()
    forecast, aqi, inmet_data = await asyncio.gather(
        weather_service.get_forecast(cfg.location),
        weather_service.get_air_quality(cfg.location),
        inmet_service.get_alerts(cfg.location),
    )
    analysis = WeatherService.compute_tonight_analysis(
        forecast, aqi, cfg.balcony.obs_start_hour, cfg.balcony.obs_end_hour, cfg.location.timezone
    )
    return {
        "location": cfg.location.model_dump(),
        "forecast": forecast,
        "air_quality": aqi,
        "inmet": inmet_data,
        "seeing": analysis["seeing"],
        "transparency": analysis["transparency"],
        "dew_risk": analysis["dew_risk"],
    }


@app.get("/api/geocode")
async def search_geocode(q: str = Query(..., min_length=2, max_length=100)) -> Dict[str, Any]:
    results = await geocode_service.search_city(q)
    return {"results": results}


@app.get("/api/config")
async def get_config() -> Dict[str, Any]:
    return config_manager.get_public_response().model_dump()


@app.put("/api/config")
async def put_config(new_cfg: AppConfig) -> Dict[str, Any]:
    try:
        ZoneInfo(new_cfg.location.timezone)
    except Exception:
        raise HTTPException(status_code=422, detail=f"Timezone inválido: {new_cfg.location.timezone}")

    saved = config_manager.save(new_cfg)
    _invalidate_all_caches()
    schedule_daily_summary(saved)

    return {
        "saved": True,
        "data": config_manager.get_public_response().model_dump(),
    }


@app.post("/api/profiles")
async def create_profile(req: ProfileCreateRequest) -> Dict[str, Any]:
    try:
        ZoneInfo(req.location.timezone)
    except Exception:
        raise HTTPException(status_code=422, detail=f"Timezone inválido: {req.location.timezone}")
    saved = config_manager.create_or_update_profile(req.name, req.location, req.balcony)
    _invalidate_all_caches()
    schedule_daily_summary(saved)
    return {"ok": True, "data": config_manager.get_public_response().model_dump()}


@app.post("/api/profiles/{profile_id}/activate")
async def activate_profile(profile_id: str) -> Dict[str, Any]:
    try:
        saved = config_manager.activate_profile(profile_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Perfil não encontrado")
    _invalidate_all_caches()
    schedule_daily_summary(saved)
    return {"ok": True, "data": config_manager.get_public_response().model_dump()}


@app.delete("/api/profiles/{profile_id}")
async def delete_profile(profile_id: str) -> Dict[str, Any]:
    try:
        saved = config_manager.delete_profile(profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _invalidate_all_caches()
    schedule_daily_summary(saved)
    return {"ok": True, "data": config_manager.get_public_response().model_dump()}


@app.get("/api/agenda")
async def get_agenda() -> Dict[str, Any]:
    cfg = config_manager.load()
    forecast = await weather_service.get_forecast(cfg.location)
    items = agenda_service.list_items(cfg.location.timezone, forecast)
    return {"items": items}


@app.post("/api/agenda")
async def add_agenda_item(payload: AgendaItemCreate) -> Dict[str, Any]:
    cfg = config_manager.load()
    item = agenda_service.upsert_item(payload, cfg.location.timezone)
    return {"ok": True, "item": item}


@app.patch("/api/agenda/{event_key}")
async def patch_agenda_item(event_key: str, patch: AgendaNoteUpdate) -> Dict[str, Any]:
    cfg = config_manager.load()
    updated = agenda_service.update_note(event_key, patch, cfg.location.timezone)
    if updated is None:
        raise HTTPException(status_code=404, detail="Evento não encontrado na agenda")
    return {"ok": True, "item": updated}


@app.delete("/api/agenda/{event_key}")
async def remove_agenda_item(event_key: str) -> Dict[str, Any]:
    removed = agenda_service.delete_item(event_key)
    if not removed:
        raise HTTPException(status_code=404, detail="Evento não encontrado na agenda")
    return {"ok": True}


@app.get("/api/agenda.ics")
async def download_agenda_ics() -> Response:
    cfg = config_manager.load()
    ics = agenda_service.export_ics(cfg.location.city, cfg.location.timezone)
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="astroclima-agenda.ics"'},
    )


@app.post("/api/notifications/test")
async def post_test_notification(req: TelegramTestRequest | None = None) -> Dict[str, Any]:
    cfg = config_manager.load()
    token_override = req.bot_token if req and req.bot_token and "••••" not in req.bot_token else None
    chat_override = req.chat_id if req and req.chat_id else None

    tok_ok, tok_msg, bot_username = await telegram_notifier.verify_bot_token(
        token_override=token_override, cfg=cfg
    )
    if not tok_ok:
        return {"ok": False, "bot_username": None, "message": f"❌ {tok_msg}"}

    tz = ZoneInfo(cfg.location.timezone)
    now_str = datetime.now(tz).strftime("%d/%m/%Y %H:%M:%S")
    text = (
        "🔭 <b>AstroClima Local — Teste de Integração</b>\n"
        f"🤖 Bot: {bot_username}\n"
        f"📍 Local: {cfg.location.city}\n"
        f"🕒 Horário: {now_str}\n"
        "✅ Token e Chat ID validados com sucesso!"
    )
    ok, msg = await telegram_notifier.send_message(
        text, token_override=token_override, chat_id_override=chat_override, cfg=cfg
    )
    if ok:
        return {"ok": True, "bot_username": bot_username, "message": f"✅ {tok_msg} Mensagem de teste enviada para o Telegram!"}
    return {
        "ok": False,
        "bot_username": bot_username,
        "message": f"⚠️ {tok_msg}, mas falhou ao enviar para o Chat ID ({msg}). Confirme o Chat ID e envie /start para {bot_username}.",
    }


STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
