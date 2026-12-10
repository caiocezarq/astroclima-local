from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from zoneinfo import ZoneInfo

import httpx

from app.config_manager import ConfigManager
from app.models import AppConfig

logger = logging.getLogger("astroclima.telegram")


class TelegramNotifier:
    RETENTION_SECONDS = 14 * 24 * 3600

    def __init__(self, data_dir: Path, config_manager: ConfigManager) -> None:
        self.data_dir = data_dir
        self.config_manager = config_manager
        self.sent_path = self.data_dir / "sent_alerts.json"
        self._lock = threading.Lock()
        self._ensure_sent_file()

    def _ensure_sent_file(self) -> None:
        with self._lock:
            if not self.sent_path.exists():
                self._atomic_write_sent({})

    def _load_sent(self) -> Dict[str, float]:
        with self._lock:
            if not self.sent_path.exists():
                return {}
            try:
                raw = json.loads(self.sent_path.read_text(encoding="utf-8"))
                return raw if isinstance(raw, dict) else {}
            except Exception:
                return {}

    def _atomic_write_sent(self, data: Dict[str, float]) -> None:
        tmp = self.sent_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.sent_path)

    def was_sent(self, key: str) -> bool:
        return key in self._load_sent()

    def mark_sent(self, key: str) -> None:
        with self._lock:
            data = {}
            if self.sent_path.exists():
                try:
                    raw = json.loads(self.sent_path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        data = raw
                except Exception:
                    data = {}
            now = time.time()
            cleaned = {k: v for k, v in data.items() if isinstance(v, (int, float)) and (now - v) < self.RETENTION_SECONDS}
            cleaned[key] = now
            self._atomic_write_sent(cleaned)

    async def verify_bot_token(
        self,
        token_override: Optional[str] = None,
        cfg: Optional[AppConfig] = None,
    ) -> Tuple[bool, str, Optional[str]]:
        cfg = cfg or self.config_manager.load()
        eff_token, _, _, _ = self.config_manager.get_effective_telegram_credentials(cfg)
        token = (token_override or "").strip() or eff_token
        if not token:
            return False, "Bot Token não informado.", None
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"https://api.telegram.org/bot{token}/getMe")
                data = resp.json()
                if resp.status_code == 200 and data.get("ok"):
                    bot = data.get("result") or {}
                    uname = bot.get("username") or bot.get("first_name") or "bot"
                    return True, f"Bot @{uname} autenticado!", f"@{uname}"
                desc = data.get("description") or f"HTTP {resp.status_code}"
                return False, f"Token inválido ({desc})", None
        except Exception as exc:
            return False, f"Falha ao conectar na API do Telegram: {exc}", None

    async def send_message(
        self,
        text_html: str,
        token_override: Optional[str] = None,
        chat_id_override: Optional[str] = None,
        cfg: Optional[AppConfig] = None,
    ) -> Tuple[bool, str]:
        cfg = cfg or self.config_manager.load()
        eff_token, eff_chat, _, _ = self.config_manager.get_effective_telegram_credentials(cfg)
        token = (token_override or "").strip() or eff_token
        chat_id = (chat_id_override or "").strip() or eff_chat

        if not token or not chat_id:
            return False, "Token do bot ou Chat ID do Telegram não configurado."

        url = f"https://api.telegram.org/bot{token}/sendMessage"
        payload = {
            "chat_id": chat_id,
            "text": text_html,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.post(url, json=payload)
                data = resp.json()
                if resp.status_code == 200 and data.get("ok"):
                    return True, "Mensagem enviada com sucesso!"
                desc = data.get("description") or f"HTTP {resp.status_code}"
                logger.warning("Erro Telegram API: %s", desc)
                return False, f"Erro Telegram: {desc}"
        except Exception as exc:
            logger.warning("Falha de rede ao enviar mensagem no Telegram: %s", exc)
            return False, f"Falha de conexão com Telegram: {exc}"

    def format_daily_summary(
        self,
        cfg: AppConfig,
        analysis: Dict[str, Any],
        astronomy: Dict[str, Any],
        iss_data: Dict[str, Any],
        inmet_data: Dict[str, Any],
    ) -> str:
        tz = ZoneInfo(cfg.location.timezone)
        today_str = datetime.now(tz).strftime("%d/%m/%Y")
        tonight_score = analysis["tonight_score"]
        seeing = analysis["seeing"]
        transp = analysis["transparency"]
        moon = astronomy.get("moon", {})
        tw = astronomy.get("twilights", {})
        bd = tonight_score.get("breakdown", {})

        lines = [
            f"🔭 <b>AstroClima — Resumo de Hoje ({today_str})</b>",
            f"📍 {cfg.location.city}",
            "",
            f"🎯 <b>Vale montar a luneta?</b> {tonight_score.get('score', 0)}/100 ({tonight_score.get('label', '-')})",
            f"☁️ Nuvens: {bd.get('cloud_cover_pct', '-')}% | 🌧️ Chuva: {bd.get('precipitation_probability_pct', '-')}% | 💨 Rajadas: {bd.get('wind_gusts_kmh', '-')} km/h",
            f"✨ Seeing: {seeing['label']} ({seeing['rating']}/5) | 🌌 Transparência: {transp['label']} ({transp['rating']}/5)",
            f"{moon.get('phase_icon', '🌙')} <b>Lua:</b> {moon.get('phase_name', '-')} ({moon.get('illumination_pct', '-')}%)",
        ]
        if tw.get("astronomical_dark_start") and tw.get("astronomical_dark_end"):
            lines.append(f"🌑 Escuridão Astronômica: {tw['astronomical_dark_start']} → {tw['astronomical_dark_end']}")

        alerts = inmet_data.get("alerts") or []
        if alerts:
            lines.append("")
            lines.append(f"⚠️ <b>Alertas INMET ativos ({len(alerts)}):</b>")
            for a in alerts[:3]:
                lines.append(f"• {a['event']} ({a['severity']})")

        tonight_targets = astronomy.get("tonight_balcony") or []
        lines.append("")
        if tonight_targets:
            lines.append("🪐 <b>Visíveis hoje no seu campo:</b>")
            for w in tonight_targets[:6]:
                obs_tag = " ⭐" if w.get("in_obs_hours") else ""
                lines.append(
                    f"• {w['icon']} <b>{w['target_name']}</b>: {w['enter_hhmm']}–{w['exit_hhmm']} "
                    f"(pico {w['peak_altitude_deg']}° {w['peak_compass']}){obs_tag}"
                )
        else:
            lines.append("🪐 Nenhum planeta/Lua na janela configurada hoje à noite.")

        passes = iss_data.get("passes") or []
        next_24h = [p for p in passes if 0 <= (p.get("starts_in_minutes") or 9999) <= 24 * 60]
        if next_24h:
            p = next_24h[0]
            balc = " (na sacada!)" if p.get("in_balcony_window") else ""
            lines.append("")
            lines.append(
                f"{p.get('icon', '🛰️')} <b>Próxima passagem (24h):</b> {p.get('satellite', 'ISS')} — {p['date_label']} às {p['start_hhmm']} "
                f"({p['max_elevation_deg']}° {p['direction']}, {p['duration_label']}){balc}"
            )

        return "\n".join(lines)

    def format_iss_alert(self, cfg: AppConfig, iss_pass: Dict[str, Any]) -> str:
        sat_name = iss_pass.get("satellite") or "ISS"
        balc = "✅ Passa dentro da janela da sua sacada!" if iss_pass.get("in_balcony_window") else "ℹ️ Fora do ângulo da sacada (visível em céu aberto)."
        clouds = iss_pass.get("cloud_cover_pct")
        clouds_txt = f"{clouds}%" if clouds is not None else "N/D"
        return "\n".join([
            f"{iss_pass.get('icon', '🛰️')} <b>Alerta de Passagem Visível — {sat_name}!</b>",
            f"📍 {cfg.location.city}",
            f"⏰ <b>Início:</b> {iss_pass['start_hhmm']} | <b>Pico:</b> {iss_pass['culmination_hhmm']} | <b>Fim:</b> {iss_pass['end_hhmm']}",
            f"📐 <b>Elevação máxima:</b> {iss_pass['max_elevation_deg']}° | <b>Direção:</b> {iss_pass['direction']}",
            f"⏱️ <b>Duração:</b> {iss_pass['duration_label']} | ☁️ <b>Nuvens:</b> {clouds_txt}",
            balc,
        ])

    def format_inmet_alert(self, cfg: AppConfig, alert: Dict[str, Any]) -> str:
        lines = [
            f"🚨 <b>Alerta INMET — {alert['severity']}</b>",
            f"📍 {cfg.location.city}",
            f"🌩️ <b>Evento:</b> {alert['event']}",
        ]
        if alert.get("start") or alert.get("end"):
            lines.append(f"🕒 <b>Vigência:</b> {alert.get('start', '?')} até {alert.get('end', '?')}")
        risks = alert.get("risks") or []
        if risks:
            lines.append(f"⚠️ <b>Riscos:</b> {'; '.join(risks[:2])}")
        return "\n".join(lines)

    def format_agenda_reminder(self, cfg: AppConfig, item: Dict[str, Any]) -> str:
        clouds = item.get("cloud_cover_pct")
        score = item.get("score")
        wx_line = f"☁️ Nuvens previstas: {clouds}% | Score: {score}/100" if score is not None else "☁️ Confira as nuvens ao vivo no painel."
        lines = [
            f"📅 <b>Lembrete da sua Agenda AstroClima!</b>",
            f"{item.get('icon', '⭐')} <b>{item['title']}</b>",
            f"📍 {cfg.location.city} • ⏰ Início às <b>{item.get('start_hhmm', '-')}</b>",
        ]
        if item.get("subtitle"):
            lines.append(f"ℹ️ {item['subtitle']}")
        lines.append(wx_line)
        if item.get("notes"):
            lines.append(f"📝 <b>Suas notas:</b> {item['notes']}")
        return "\n".join(lines)
