function astroClimaApp() {
  return {
    tab: 'overview',
    nightVision: localStorage.getItem('astroclima_nv') === '1',
    loading: false,
    errorMsg: '',
    toastMsg: '',
    _toastTimer: null,
    overview: null,
    astroData: null,
    weatherData: null,
    agendaItems: [],
    configForm: null,
    configMeta: { telegram_token_from_env: false, telegram_chat_id_from_env: false },
    saving: false,
    testingTelegram: false,
    telegramTestMsg: '',
    telegramTestOk: true,
    configMsg: '',
    configMsgOk: true,
    citySearchQuery: '',
    cityResults: [],
    searchingCity: false,
    newProfileName: '',
    windyLayer: 'radar',
    issCountdown: '--:--:--',
    aimGuide: null,
    _countdownTimer: null,
    _chartInstance: null,

    get locationLabel() {
      const loc = this.overview?.location || this.configForm?.location;
      if (!loc) return 'Carregando localização...';
      return `${loc.city} (${loc.latitude.toFixed(3)}, ${loc.longitude.toFixed(3)}) • Bortle ${loc.bortle_class ?? 7}`;
    },

    async init() {
      await Promise.all([this.loadOverview(), this.loadAgenda(), this.loadConfig()]);
      this._countdownTimer = setInterval(() => this.updateIssCountdown(), 1000);
      this.updateIssCountdown();
    },

    showToast(msg) {
      this.toastMsg = msg;
      clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => { this.toastMsg = ''; }, 3000);
    },

    toggleNightVision() {
      this.nightVision = !this.nightVision;
      localStorage.setItem('astroclima_nv', this.nightVision ? '1' : '0');
    },

    async setTab(name) {
      this.tab = name;
      if (name === 'astronomy' && !this.astroData) {
        await this.loadAstronomy();
      } else if (name === 'agenda') {
        await this.loadAgenda();
      } else if (name === 'weather') {
        if (!this.weatherData) await this.loadWeather();
        this.$nextTick(() => this.renderWeatherChart());
      } else if (name === 'config' && !this.configForm) {
        await this.loadConfig();
      }
    },

    async refreshAll() {
      this.errorMsg = '';
      this.loading = true;
      try {
        await Promise.all([this.loadOverview(), this.loadAgenda()]);
        if (this.tab === 'astronomy' || this.astroData) await this.loadAstronomy();
        if (this.tab === 'weather' || this.weatherData) {
          await this.loadWeather();
          if (this.tab === 'weather') this.$nextTick(() => this.renderWeatherChart());
        }
      } finally {
        this.loading = false;
      }
    },

    async fetchJson(url) {
      const res = await fetch(url);
      if (!res.ok) throw new Error(`HTTP ${res.status} em ${url}`);
      return await res.json();
    },

    async loadOverview() {
      try {
        this.overview = await this.fetchJson('/api/overview');
        this.updateIssCountdown();
      } catch (e) {
        this.errorMsg = `Erro ao carregar visão geral: ${e.message}`;
      }
    },

    async loadAstronomy() {
      try {
        this.astroData = await this.fetchJson('/api/astronomy');
      } catch (e) {
        this.errorMsg = `Erro ao carregar astronomia: ${e.message}`;
      }
    },

    async loadWeather() {
      try {
        this.weatherData = await this.fetchJson('/api/weather');
      } catch (e) {
        this.errorMsg = `Erro ao carregar clima: ${e.message}`;
      }
    },

    async loadAgenda() {
      try {
        const res = await this.fetchJson('/api/agenda');
        this.agendaItems = res.items || [];
        if (this.overview) {
          this.overview.agenda_upcoming_count = this.agendaItems.filter(a => !a.is_past && !a.completed).length;
        }
      } catch (e) {
        this.errorMsg = `Erro ao carregar agenda: ${e.message}`;
      }
    },

    async loadConfig() {
      try {
        const res = await this.fetchJson('/api/config');
        this.configForm = res.config;
        this.configMeta = {
          telegram_token_from_env: res.telegram_token_from_env,
          telegram_chat_id_from_env: res.telegram_chat_id_from_env,
        };
      } catch (e) {
        this.errorMsg = `Erro ao carregar configurações: ${e.message}`;
      }
    },

    // ================= PERFIS & GEOCODING =================
    async searchCity() {
      if ((this.citySearchQuery || '').trim().length < 2) return;
      this.searchingCity = true;
      this.cityResults = [];
      try {
        const res = await this.fetchJson(`/api/geocode?q=${encodeURIComponent(this.citySearchQuery.trim())}`);
        this.cityResults = res.results || [];
        if (!this.cityResults.length) this.showToast('Nenhuma cidade encontrada.');
      } catch (e) {
        this.showToast(`Erro na busca: ${e.message}`);
      } finally {
        this.searchingCity = false;
      }
    },

    applyCityResult(r) {
      this.configForm.location.city = r.city;
      this.configForm.location.latitude = r.latitude;
      this.configForm.location.longitude = r.longitude;
      this.configForm.location.elevation_m = r.elevation_m;
      this.configForm.location.timezone = r.timezone;
      if (r.ibge_code) this.configForm.location.ibge_code = r.ibge_code;
      this.cityResults = [];
      this.showToast(`Localização preenchida: ${r.city}`);
    },

    async switchProfile(profileId) {
      try {
        const res = await fetch(`/api/profiles/${encodeURIComponent(profileId)}/activate`, { method: 'POST' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        this.configForm = data.data.config;
        this.astroData = null;
        this.weatherData = null;
        await this.refreshAll();
        this.showToast(`Perfil ativado: ${this.configForm.location.city}`);
      } catch (e) {
        this.errorMsg = `Erro ao trocar perfil: ${e.message}`;
      }
    },

    async saveAsNewProfile() {
      const name = (this.newProfileName || '').trim();
      if (!name) {
        this.showToast('Digite um nome para o novo perfil.');
        return;
      }
      try {
        const res = await fetch('/api/profiles', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name,
            location: this.configForm.location,
            balcony: this.configForm.balcony,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        this.configForm = data.data.config;
        this.newProfileName = '';
        this.astroData = null;
        this.weatherData = null;
        await this.refreshAll();
        this.showToast(`Perfil "${name}" criado e ativado!`);
      } catch (e) {
        this.showToast(`Erro ao criar perfil: ${e.message}`);
      }
    },

    async deleteProfile(profileId) {
      try {
        const res = await fetch(`/api/profiles/${encodeURIComponent(profileId)}`, { method: 'DELETE' });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        this.configForm = data.data.config;
        this.astroData = null;
        this.weatherData = null;
        await this.refreshAll();
        this.showToast('Perfil removido.');
      } catch (e) {
        this.showToast(`Erro ao excluir perfil: ${e.message}`);
      }
    },

    // ================= SELETOR VISUAL DE SACADA =================
    setSiteType(type) {
      this.configForm.balcony.site_type = type;
      if (type === 'open_sky') {
        this.configForm.balcony.azimuth_min = 0;
        this.configForm.balcony.azimuth_max = 360;
        this.configForm.balcony.altitude_min = 10;
        this.configForm.balcony.altitude_max = 90;
      } else if (this.configForm.balcony.altitude_max >= 90) {
        this.configForm.balcony.altitude_max = 65;
      }
    },

    applyDirectionPreset(centerDeg) {
      this.configForm.balcony.site_type = 'balcony';
      this.configForm.balcony.azimuth_min = (centerDeg - 70 + 360) % 360;
      this.configForm.balcony.azimuth_max = (centerDeg + 70) % 360;
    },

    fieldSummary(balc) {
      if (!balc) return '';
      if (balc.site_type === 'open_sky') {
        return `Céu Aberto 360° • Altitude ${balc.altitude_min}°–${balc.altitude_max}°`;
      }
      return `Sacada: Azimute ${balc.azimuth_min}° → ${balc.azimuth_max}° • Altitude ${balc.altitude_min}°–${balc.altitude_max}°`;
    },

    // ================= CONFIG SAVE & TELEGRAM =================
    async saveConfig() {
      this.saving = true;
      this.configMsg = '';
      try {
        const res = await fetch('/api/config', {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(this.configForm),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail ? JSON.stringify(data.detail) : `HTTP ${res.status}`);
        this.configForm = data.data.config;
        this.configMsgOk = true;
        this.configMsg = 'Configurações salvas e dados recalculados!';
        this.astroData = null;
        this.weatherData = null;
        await this.loadOverview();
      } catch (e) {
        this.configMsgOk = false;
        this.configMsg = `Erro ao salvar: ${e.message}`;
      } finally {
        this.saving = false;
      }
    },

    async sendTestTelegram() {
      this.testingTelegram = true;
      this.telegramTestMsg = '';
      try {
        const res = await fetch('/api/notifications/test', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            bot_token: this.configForm?.notifications?.telegram_bot_token || null,
            chat_id: this.configForm?.notifications?.telegram_chat_id || null,
          }),
        });
        const data = await res.json();
        this.telegramTestOk = Boolean(data.ok);
        this.telegramTestMsg = data.message || (data.ok ? 'Enviado!' : 'Falhou');
      } catch (e) {
        this.telegramTestOk = false;
        this.telegramTestMsg = `Erro no teste: ${e.message}`;
      } finally {
        this.testingTelegram = false;
      }
    },

    // ================= FAVORITOS / AGENDA =================
    isFav(eventKey) {
      return this.agendaItems.some(i => i.event_key === eventKey);
    },

    async _toggleAgendaPayload(payload) {
      if (this.isFav(payload.event_key)) {
        await this.removeAgendaItem(payload.event_key);
        return;
      }
      try {
        const res = await fetch('/api/agenda', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        await this.loadAgenda();
        this.showToast(`⭐ Adicionado à Minha Agenda: ${payload.title}`);
      } catch (e) {
        this.showToast(`Erro ao agendar: ${e.message}`);
      }
    },

    async toggleFavoritePlanet(w) {
      await this._toggleAgendaPayload({
        event_key: w.event_key,
        category: w.target_id === 'moon' ? 'moon' : 'planet',
        title: `${w.target_name} na janela de observação`,
        icon: w.icon,
        start_time: w.enter_time,
        end_time: w.exit_time,
        subtitle: `Pico ${w.peak_hhmm} (${w.peak_altitude_deg}° ${w.peak_compass}) • ${w.tip || ''}`,
        in_balcony: true,
        peak_azimuth_deg: w.peak_azimuth_deg,
        peak_altitude_deg: w.peak_altitude_deg,
        peak_compass: w.peak_compass,
        enter_azimuth_deg: w.enter_azimuth_deg,
        exit_azimuth_deg: w.exit_azimuth_deg,
        finding_tip: w.finding_tip || w.tip || '',
      });
    },

    async toggleFavoriteDso(dso) {
      await this._toggleAgendaPayload({
        event_key: dso.event_key,
        category: 'dso',
        title: `${dso.name} (${dso.catalog})`,
        icon: '✨',
        start_time: dso.enter_time,
        end_time: dso.exit_time,
        subtitle: `${dso.type} • Pico ${dso.peak_hhmm} (${dso.peak_altitude_deg}° ${dso.peak_compass}) • ${dso.tip}`,
        in_balcony: true,
        peak_azimuth_deg: dso.peak_azimuth_deg,
        peak_altitude_deg: dso.peak_altitude_deg,
        peak_compass: dso.peak_compass,
        enter_azimuth_deg: dso.enter_azimuth_deg,
        exit_azimuth_deg: dso.exit_azimuth_deg,
        finding_tip: dso.finding_tip || dso.tip || '',
      });
    },

    async toggleFavoriteSat(p) {
      await this._toggleAgendaPayload({
        event_key: p.event_key,
        category: 'satellite',
        title: `Passagem ${p.satellite} (${p.max_elevation_deg}°)`,
        icon: p.icon || '🛰️',
        start_time: p.start_time,
        end_time: p.end_time,
        subtitle: `Direção ${p.direction} • Pico ${p.culmination_hhmm} • Duração ${p.duration_label}`,
        in_balcony: Boolean(p.in_balcony_window),
        peak_azimuth_deg: p.culmination_azimuth_deg,
        peak_altitude_deg: p.max_elevation_deg,
        peak_compass: p.culmination_compass || '',
        enter_azimuth_deg: p.rise_azimuth_deg,
        exit_azimuth_deg: p.set_azimuth_deg,
        finding_tip: p.finding_tip || '',
      });
    },

    async toggleFavoriteMeteor(m) {
      await this._toggleAgendaPayload({
        event_key: m.id,
        category: 'meteor',
        title: `Chuva de Meteoros ${m.name}`,
        icon: '☄️',
        start_time: m.peak_iso,
        end_time: null,
        subtitle: `ZHR ~${m.zhr}/h • Radiante ${m.radiant} • Lua ${m.moon_illumination_pct}% (${m.moon_condition})`,
        in_balcony: null,
        peak_azimuth_deg: m.peak_azimuth_deg,
        peak_altitude_deg: m.peak_altitude_deg,
        peak_compass: m.peak_compass,
        finding_tip: m.finding_tip || m.note || '',
      });
    },

    // ================= GUIA VISUAL DE APONTAMENTO (COMO MIRAR) =================
    openAimGuide(data) {
      this.aimGuide = data;
    },

    openAimPlanet(w) {
      this.openAimGuide({
        title: w.target_name,
        icon: w.icon,
        when: `${w.date_label} • Janela ${w.enter_hhmm} → ${w.exit_hhmm} (Pico às ${w.peak_hhmm})`,
        azimuth: w.peak_azimuth_deg,
        altitude: w.peak_altitude_deg,
        compass: w.peak_compass,
        enterAz: w.enter_azimuth_deg,
        exitAz: w.exit_azimuth_deg,
        tip: w.finding_tip || w.tip || '',
        ocularTip: w.tip || '',
      });
    },

    openAimDso(dso) {
      this.openAimGuide({
        title: `${dso.name} (${dso.catalog})`,
        icon: '✨',
        when: `Hoje • Janela ${dso.enter_hhmm} → ${dso.exit_hhmm} (Pico às ${dso.peak_hhmm})`,
        azimuth: dso.peak_azimuth_deg,
        altitude: dso.peak_altitude_deg,
        compass: dso.peak_compass,
        enterAz: dso.enter_azimuth_deg,
        exitAz: dso.exit_azimuth_deg,
        tip: dso.finding_tip || '',
        ocularTip: dso.tip || '',
      });
    },

    openAimSat(p) {
      this.openAimGuide({
        title: p.satellite,
        icon: p.icon || '🛰️',
        when: `${p.date_label} • ${p.start_hhmm} → ${p.end_hhmm} (Pico às ${p.culmination_hhmm}, ${p.direction})`,
        azimuth: p.culmination_azimuth_deg,
        altitude: p.max_elevation_deg,
        compass: p.culmination_compass || '',
        enterAz: p.rise_azimuth_deg,
        exitAz: p.set_azimuth_deg,
        tip: p.finding_tip || '',
        ocularTip: `Cruza de ${p.direction} em ${p.duration_label}.`,
      });
    },

    openAimMeteor(m) {
      this.openAimGuide({
        title: `Chuva ${m.name}`,
        icon: '☄️',
        when: `Pico em ${m.peak_date} • Radiante ${m.radiant}`,
        azimuth: m.peak_azimuth_deg,
        altitude: m.peak_altitude_deg,
        compass: m.peak_compass,
        enterAz: null,
        exitAz: null,
        tip: m.finding_tip || m.note || '',
        ocularTip: `ZHR ~${m.zhr}/h • Lua ${m.moon_illumination_pct}% (${m.moon_condition})`,
      });
    },

    openAimAgenda(item) {
      this.openAimGuide({
        title: item.title,
        icon: item.icon || '⭐',
        when: `${item.date_label} às ${item.start_hhmm}` + (item.end_hhmm ? ` → ${item.end_hhmm}` : ''),
        azimuth: item.peak_azimuth_deg,
        altitude: item.peak_altitude_deg,
        compass: item.peak_compass || '',
        enterAz: item.enter_azimuth_deg,
        exitAz: item.exit_azimuth_deg,
        tip: item.finding_tip || item.subtitle || '',
        ocularTip: item.notes ? `Sua nota: ${item.notes}` : (item.subtitle || ''),
      });
    },

    compassFullName(code) {
      const map = {
        N: 'Norte', NNE: 'Norte-Nordeste', NE: 'Nordeste', ENE: 'Leste-Nordeste',
        L: 'Leste', ESE: 'Leste-Sudeste', SE: 'Sudeste', SSE: 'Sul-Sudeste',
        S: 'Sul', SSO: 'Sul-Sudoeste', SO: 'Sudoeste', OSO: 'Oeste-Sudoeste',
        O: 'Oeste', ONO: 'Oeste-Noroeste', NO: 'Noroeste', NNO: 'Norte-Noroeste',
      };
      return map[code] || code || '-';
    },

    balconyRelativeHint(az) {
      const b = this.overview?.balcony || this.configForm?.balcony;
      if (az == null || !b) return '';
      if (b.site_type === 'open_sky') {
        return `Céu aberto 360° — vire-se para ${this.compassFullName(this.aimGuide?.compass)} (${Math.round(az)}° na bússola).`;
      }
      const span = ((b.azimuth_max - b.azimuth_min + 360) % 360) || 360;
      const offset = (az - b.azimuth_min + 360) % 360;
      if (offset > span) {
        return `Este alvo está fora do arco da sua sacada (${b.azimuth_min}°–${b.azimuth_max}°); precisa de céu aberto nessa direção.`;
      }
      const pct = Math.round((offset / span) * 100);
      let side = 'bem no centro';
      if (pct < 28) side = 'mais para o canto ESQUERDO';
      else if (pct < 44) side = 'um pouco à ESQUERDA do centro';
      else if (pct > 72) side = 'mais para o canto DIREITO';
      else if (pct > 56) side = 'um pouco à DIREITA do centro';
      return `De frente para a sua sacada, aponte ${side} (~${pct}% da esquerda para a direita).`;
    },

    fistRuleHint(alt) {
      if (alt == null) return '';
      const fists = (alt / 10).toFixed(1).replace('.0', '');
      const palms = (alt / 20).toFixed(1).replace('.0', '');
      let desc = 'altura média no céu';
      if (alt < 20) desc = 'baixo, próximo ao horizonte/prédios';
      else if (alt < 35) desc = 'altura baixa-média';
      else if (alt >= 65) desc = 'bem alto, quase acima da cabeça';
      else if (alt >= 50) desc = 'alto no céu';
      return `Com o braço esticado a partir do horizonte: cerca de ${fists} punho(s) fechado(s) (ou ${palms} palmo(s) aberto(s)) — ${desc}.`;
    },

    elevX(altDeg, radius = 140) {
      const rad = (Math.max(0, Math.min(90, altDeg || 0)) * Math.PI) / 180;
      return 35 + radius * Math.cos(rad);
    },

    elevY(altDeg, radius = 140) {
      const rad = (Math.max(0, Math.min(90, altDeg || 0)) * Math.PI) / 180;
      return 175 - radius * Math.sin(rad);
    },

    elevWedgePath(minAlt, maxAlt, radius = 140) {
      const a1 = Math.max(0, Math.min(90, minAlt || 0));
      const a2 = Math.max(a1 + 1, Math.min(90, maxAlt || 90));
      const x1 = this.elevX(a1, radius);
      const y1 = this.elevY(a1, radius);
      const x2 = this.elevX(a2, radius);
      const y2 = this.elevY(a2, radius);
      return `M 35 175 L ${x1.toFixed(1)} ${y1.toFixed(1)} A ${radius} ${radius} 0 0 0 ${x2.toFixed(1)} ${y2.toFixed(1)} Z`;
    },

    async saveAgendaNote(item) {
      try {
        const res = await fetch(`/api/agenda/${encodeURIComponent(item.event_key)}`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ notes: item.notes || '', completed: Boolean(item.completed) }),
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        this.showToast('Nota salva na agenda!');
      } catch (e) {
        this.showToast(`Erro ao salvar nota: ${e.message}`);
      }
    },

    async toggleAgendaDone(item) {
      item.completed = !item.completed;
      await this.saveAgendaNote(item);
      await this.loadAgenda();
    },

    async removeAgendaItem(eventKey) {
      try {
        const res = await fetch(`/api/agenda/${encodeURIComponent(eventKey)}`, { method: 'DELETE' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        await this.loadAgenda();
        this.showToast('Removido da Minha Agenda.');
      } catch (e) {
        this.showToast(`Erro ao remover: ${e.message}`);
      }
    },

    // ================= HELPERS VISUAIS =================
    updateIssCountdown() {
      const nextIss = this.overview?.next_iss;
      if (!nextIss || !nextIss.start_time) {
        this.issCountdown = '--:--:--';
        return;
      }
      const diffSec = Math.floor((new Date(nextIss.start_time).getTime() - Date.now()) / 1000);
      if (diffSec <= 0) {
        this.issCountdown = 'AGORA!';
        return;
      }
      const d = Math.floor(diffSec / 86400);
      const h = Math.floor((diffSec % 86400) / 3600);
      const m = Math.floor((diffSec % 3600) / 60);
      const s = diffSec % 60;
      const hhmmss = [h, m, s].map(v => String(v).padStart(2, '0')).join(':');
      this.issCountdown = d > 0 ? `${d}d ${hhmmss}` : hhmmss;
    },

    fmtNum(val, suffix = '') {
      if (val === null || val === undefined || Number.isNaN(val)) return '--';
      return `${Math.round(val * 10) / 10}${suffix}`;
    },

    formatDateBr(isoDate) {
      if (!isoDate) return '-';
      const [y, m, d] = isoDate.split('-').map(Number);
      const dt = new Date(y, m - 1, d);
      const wds = ['Dom', 'Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb'];
      return `${wds[dt.getDay()]}, ${String(d).padStart(2, '0')}/${String(m).padStart(2, '0')}`;
    },

    formatTimeShort(isoDateTime) {
      if (!isoDateTime || !isoDateTime.includes('T')) return '--';
      return isoDateTime.split('T')[1].slice(0, 5);
    },

    scoreTextClass(score) {
      if (score == null) return 'text-slate-400';
      if (score >= 80) return 'text-emerald-400';
      if (score >= 55) return 'text-sky-400';
      if (score >= 30) return 'text-amber-400';
      return 'text-rose-400';
    },

    scoreBoxClass(score) {
      if (score == null) return 'border-slate-700 text-slate-400';
      if (score >= 80) return 'border-emerald-500/60 bg-emerald-950/40 text-emerald-300';
      if (score >= 55) return 'border-sky-500/60 bg-sky-950/40 text-sky-300';
      if (score >= 30) return 'border-amber-500/60 bg-amber-950/40 text-amber-300';
      return 'border-rose-500/60 bg-rose-950/40 text-rose-300';
    },

    scoreBadgeClass(score) {
      if (score == null) return 'bg-slate-800 text-slate-400';
      if (score >= 80) return 'bg-emerald-950 text-emerald-300';
      if (score >= 55) return 'bg-sky-950 text-sky-300';
      if (score >= 30) return 'bg-amber-950 text-amber-300';
      return 'bg-rose-950 text-rose-300';
    },

    trafficBgClass(score) {
      if (score == null) return 'border-slate-800 bg-slate-900/60';
      if (score >= 80) return 'border-emerald-700/60 bg-emerald-950/35';
      if (score >= 55) return 'border-sky-700/60 bg-sky-950/35';
      if (score >= 30) return 'border-amber-700/60 bg-amber-950/35';
      return 'border-rose-800/60 bg-rose-950/35';
    },

    dewTextClass(level) {
      if (level === 'high') return 'text-rose-400';
      if (level === 'medium') return 'text-amber-400';
      if (level === 'low') return 'text-emerald-400';
      return 'text-slate-300';
    },

    // ================= BÚSSOLA SVG COM ANEL DE ALTITUDE =================
    polarX(azDeg, altDeg) {
      const r = 100 * (1 - Math.max(0, Math.min(90, altDeg)) / 90);
      const rad = ((azDeg - 90) * Math.PI) / 180;
      return 130 + r * Math.cos(rad);
    },

    polarY(azDeg, altDeg) {
      const r = 100 * (1 - Math.max(0, Math.min(90, altDeg)) / 90);
      const rad = ((azDeg - 90) * Math.PI) / 180;
      return 130 + r * Math.sin(rad);
    },

    balconyRingPath(b) {
      if (!b) return '';
      const rOuter = Math.max(2, 100 * (1 - Math.max(0, Math.min(89, b.altitude_min)) / 90));
      const rInner = Math.max(0, 100 * (1 - Math.max(1, Math.min(90, b.altitude_max)) / 90));

      // Céu aberto 360° -> anel circular completo (even-odd)
      if (b.site_type === 'open_sky') {
        const outerCircle = `M 130 ${130 - rOuter} A ${rOuter} ${rOuter} 0 1 0 130 ${130 + rOuter} A ${rOuter} ${rOuter} 0 1 0 130 ${130 - rOuter} Z`;
        if (rInner < 1) return outerCircle;
        const innerCircle = `M 130 ${130 - rInner} A ${rInner} ${rInner} 0 1 1 130 ${130 + rInner} A ${rInner} ${rInner} 0 1 1 130 ${130 - rInner} Z`;
        return `${outerCircle} ${innerCircle}`;
      }

      const startDeg = b.azimuth_min;
      const endDeg = b.azimuth_max;
      let sweep = (endDeg - startDeg + 360) % 360;
      if (sweep === 0) sweep = 359.9;
      const largeArc = sweep > 180 ? 1 : 0;

      const sRad = ((startDeg - 90) * Math.PI) / 180;
      const eRad = ((endDeg - 90) * Math.PI) / 180;

      const ox1 = 130 + rOuter * Math.cos(sRad);
      const oy1 = 130 + rOuter * Math.sin(sRad);
      const ox2 = 130 + rOuter * Math.cos(eRad);
      const oy2 = 130 + rOuter * Math.sin(eRad);

      if (rInner < 1) {
        return `M 130 130 L ${ox1.toFixed(1)} ${oy1.toFixed(1)} A ${rOuter.toFixed(1)} ${rOuter.toFixed(1)} 0 ${largeArc} 1 ${ox2.toFixed(1)} ${oy2.toFixed(1)} Z`;
      }

      const ix2 = 130 + rInner * Math.cos(eRad);
      const iy2 = 130 + rInner * Math.sin(eRad);
      const ix1 = 130 + rInner * Math.cos(sRad);
      const iy1 = 130 + rInner * Math.sin(sRad);

      return [
        `M ${ox1.toFixed(1)} ${oy1.toFixed(1)}`,
        `A ${rOuter.toFixed(1)} ${rOuter.toFixed(1)} 0 ${largeArc} 1 ${ox2.toFixed(1)} ${oy2.toFixed(1)}`,
        `L ${ix2.toFixed(1)} ${iy2.toFixed(1)}`,
        `A ${rInner.toFixed(1)} ${rInner.toFixed(1)} 0 ${largeArc} 0 ${ix1.toFixed(1)} ${iy1.toFixed(1)}`,
        'Z',
      ].join(' ');
    },

    windyUrl() {
      const loc = this.weatherData?.location || this.overview?.location || { latitude: -18.9186, longitude: -48.2772 };
      const params = new URLSearchParams({
        lat: loc.latitude,
        lon: loc.longitude,
        detailLat: loc.latitude,
        detailLon: loc.longitude,
        width: '650',
        height: '450',
        zoom: '8',
        level: 'surface',
        overlay: this.windyLayer,
        product: 'ecmwf',
        menu: '',
        message: 'true',
        marker: 'true',
        calendar: 'now',
        pressure: '',
        type: 'map',
        location: 'coordinates',
        detail: '',
        metricWind: 'km/h',
        metricTemp: '°C',
        radarRange: '-1',
      });
      return `https://embed.windy.com/embed2.html?${params.toString()}`;
    },

    renderWeatherChart() {
      const canvas = document.getElementById('weatherChart');
      const hourly = this.weatherData?.forecast?.hourly_48h || [];
      if (!canvas || !hourly.length) return;

      if (this._chartInstance) this._chartInstance.destroy();

      const labels = hourly.map(h => {
        const dt = new Date(h.time);
        return `${String(dt.getDate()).padStart(2, '0')}/${String(dt.getMonth() + 1).padStart(2, '0')} ${String(dt.getHours()).padStart(2, '0')}h`;
      });

      this._chartInstance = new Chart(canvas, {
        type: 'line',
        data: {
          labels,
          datasets: [
            { label: 'Nuvens Baixas (%)', data: hourly.map(h => h.cloud_cover_low), borderColor: '#f43f5e', backgroundColor: 'rgba(244,63,94,0.12)', fill: true, tension: 0.3, pointRadius: 0 },
            { label: 'Nuvens Médias (%)', data: hourly.map(h => h.cloud_cover_mid), borderColor: '#f59e0b', tension: 0.3, pointRadius: 0 },
            { label: 'Nuvens Altas (%)', data: hourly.map(h => h.cloud_cover_high), borderColor: '#94a3b8', borderDash: [4, 4], tension: 0.3, pointRadius: 0 },
            { label: 'Prob. Chuva (%)', data: hourly.map(h => h.precipitation_probability), borderColor: '#38bdf8', tension: 0.3, pointRadius: 0 },
            { label: 'Rajadas (km/h)', data: hourly.map(h => h.wind_gusts_10m), borderColor: '#34d399', yAxisID: 'y1', tension: 0.3, pointRadius: 0 },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          interaction: { mode: 'index', intersect: false },
          plugins: { legend: { labels: { color: '#cbd5e1', boxWidth: 12 } } },
          scales: {
            x: { ticks: { color: '#94a3b8', maxTicksLimit: 12 }, grid: { color: 'rgba(51,65,85,0.35)' } },
            y: { min: 0, max: 100, ticks: { color: '#94a3b8' }, grid: { color: 'rgba(51,65,85,0.35)' }, title: { display: true, text: '%', color: '#94a3b8' } },
            y1: { position: 'right', min: 0, grid: { drawOnChartArea: false }, ticks: { color: '#34d399' }, title: { display: true, text: 'km/h', color: '#34d399' } },
          },
        },
      });
    },
  };
}
