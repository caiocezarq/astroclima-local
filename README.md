# 🔭 AstroClima Local

Painel web self-hosted de **Astronomia de Sacada, Céu Profundo (Hemisfério Sul), Passagens ISS/Tiangong, Clima Detalhado, Qualidade do Ar & Alertas Severos (INMET)** em container Docker único, otimizado para rodar 24/7 em **ARM64 (TV Box com Armbian + CasaOS / Raspberry Pi)** ou `x86_64`, com alertas unidirecionais no **Telegram**.

> **Leve de verdade:** roda em ~65–85 MB de RAM (~1,5% CPU em Cortex-A53 ARM64), sem Node.js, sem banco de dados externo e **sem nenhuma API Key paga**.

---

## ✨ O que o AstroClima faz (5 Abas)

| Aba | O que entrega |
|---|---|
| **🏠 Visão Geral** | Banner de **alertas INMET** ativos, veredito **"Vale montar a luneta?" (Score 0–100)**, **Seeing (1–5)**, **Transparência (1–5)**, **Risco de Orvalho nas Lentes**, **Relógio de Crepúsculos** (`-6°`, `-12°`, `-18°`), **Semáforo Hora a Hora (18h)** estilo *Clear Outside*, Clima Agora, US AQI, Fase da Lua, contagem regressiva ISS/Tiangong, próxima Chuva de Meteoros e lista **"Na sua sacada hoje"**. |
| **🪐 Astronomia & Céu Profundo** | **Bússola 2D SVG** com anel real de altitude (`altitude_min..altitude_max`) e astros ao vivo; tabela de **7 dias para Lua e Planetas** (com magnitude, diâmetro aparente em `"` e dica de ocular); **12 alvos de Céu Profundo do Hemisfério Sul** (M42 Órion, Plêiades, Ômega Centauri, Caixa de Joias, Carina, M7, M6, 47 Tucanae, M8, M31, Alfa Centauri, Sírius) com selo de compatibilidade Bortle; passagens visíveis da **ISS e Tiangong (7 dias)**; calendário de **Chuvas de Meteoros** com iluminação lunar no pico. |
| **📅 Minha Agenda** | Favoritos (`☆ / ★`) de qualquer planeta, alvo de céu profundo, satélite ou chuva de meteoros, com previsão de nuvens/Score ao vivo, **anotações pessoais**, status "Observado", **exportação `.ics`** (Google/Samsung Calendar) e lembrete automático no Telegram. |
| **🌦️ Clima & Radar** | Cards de **7 dias** (condição escrita, máx/mín, chuva % + mm, rajadas e pôr do sol), **gráfico 48h Chart.js** (nuvens baixas/médias/altas, chuva e rajadas), painel de Qualidade do Ar (US AQI, PM2.5, PM10, poeira) + Seeing/Transparência e **radar Windy** interativo (*Chuva/Radar*, *Vento*, *Nuvens*, *Raios*). |
| **⚙️ Configurações** | **Perfis de Localização** (ex.: *Casa* vs. *Chácara* com troca em 1 clique no cabeçalho), **busca automática de cidade + código IBGE**, seletor visual de **Apartamento/Sacada vs. Céu Aberto 360°** (atalhos N/NE/L/SE/S/SO/O/NO + sliders + bússola ao vivo), classe **Bortle (1–9)** e configuração + **teste inline de Token/Chat ID do Telegram**. |

### Recursos extras de uso prático
- **🎯 Guia Visual de Apontamento (`Como Mirar`):** disponível em todos os alvos e na Agenda. Mostra bússola com trajetória (*Início → Pico → Saída*), posição relativa à sua sacada (*esquerda / centro / direita*), inclinômetro visual (`0° → 90°`), **regra prática da mão esticada** (1 punho ≈ 10° / 1 palmo ≈ 20°) e referência de como localizar a olho nu.
- **👁️ Modo Visão Noturna:** alterna todo o painel (incluindo gráficos e radar) para preto absoluto + vermelho profundo, preservando a adaptação dos olhos no escuro ao lado da luneta.
- **📱 Responsivo Mobile:** menu compacto de 5 colunas e listas em cards no celular, sem rolagem lateral.

---

## 📊 Métricas e Cálculos

| Métrica | Como é calculada |
|---|---|
| **Score (0–100)** | Base `100` − nuvens ponderadas (`× 0,85`, peso maior para nuvens baixas/médias) − `30` se chance de chuva `> 40%` − `10` se rajadas `> 20 km/h` (ou `−25` se `> 35 km/h`). Faixas: `80–100` Excelente, `55–79` Bom, `30–54` Regular, `0–29` Ruim/Nublado. |
| **Seeing (1–5)** | Estabilidade atmosférica para planetas e Lua usando vento em altitude (**Jet Stream `250 hPa`**) + rajadas no solo. |
| **Transparência (1–5)** | Contraste para nebulosas e aglomerados cruzando visibilidade, cirros altos (`cloud_cover_high`), umidade, `PM2.5` e poeira. |
| **Risco de Orvalho** | Diferença `Temperatura − Ponto de Orvalho`: `≤ 2 °C` alto risco de embaçar lentes/espelhos, `≤ 4 °C` atenção. |
| **Efemérides Offline** | **Skyfield + NASA/JPL `de421.bsp`** vetorizado em NumPy (amostragem de 10 em 10 min por 7 dias, Sol `< -6°`). |

---

## ⚙️ Configurações Disponíveis

Todas editáveis pela aba **⚙️ Configurações** e persistidas de forma atômica em `/app/data/config.json`:

- **Localização:** Cidade, Código IBGE (para INMET), Latitude, Longitude, Elevação (m), Fuso Horário e **Classe Bortle (1–9)** — preenchíveis automaticamente pelo campo **Buscar Cidade**.
- **Perfis de Local:** crie múltiplos locais (ex.: *Casa (Sacada)* e *Chácara*) e alterne direto no cabeçalho.
- **Geometria do Campo de Visão:**
  - `site_type`: `balcony` (ângulo limitado) ou `open_sky` (360°).
  - `azimuth_min` / `azimuth_max` (0–360°, com suporte a cruzamento pelo Norte, ex.: `330° → 150°`).
  - `altitude_min` (prédios/horizonte) e `altitude_max` (teto/laje).
  - `obs_start_hour` / `obs_end_hour` (janela preferida de observação noturna).
- **Notificações Telegram (4 regras independentes, unidirecional — apenas `sendMessage`):**
  1. **Resumo Diário:** envio automático no horário escolhido (ex.: `17:30`) com Score, clima, Seeing/Transparência, Lua, INMET, astros na sacada e próxima ISS/Tiangong — funciona mesmo com a Agenda vazia.
  2. **Alerta ISS / Tiangong:** checado a cada 5 min; dispara `X` min antes de passagens visíveis respeitando limite de nuvens (`iss_max_cloud_pct`) e opção de filtrar só pela sacada.
  3. **Alertas INMET:** checado a cada 15 min; dispara imediatamente para novos avisos oficiais no código IBGE configurado.
  4. **Lembrete da Minha Agenda:** checado a cada 5 min; avisa `X` min antes de cada evento favoritado com previsão de nuvens atualizada e suas notas.
  - Botão **🔌 Testar Token e Enviar Mensagem** valida o bot via `getMe` e envia uma mensagem real na hora.
  - Deduplicação persistente em `/app/data/sent_alerts.json`.

---

## 🌐 Fontes de Dados (100% Gratuitas, sem API Key)

| Fonte | Uso | Cache / Atualização |
|---|---|---|
| **NASA/JPL `de421.bsp` (Skyfield)** | Lua, Planetas, Crepúsculos, Céu Profundo, Meteoros | Local offline em `/app/data/ephemeris/` |
| **CelesTrak (NORAD TLE)** | ISS (`25544`) e Tiangong (`48274`) | A cada 12h (com fallback local) |
| **Open-Meteo Forecast** | Clima 48h/7d, camadas de nuvens, orvalho, Jet Stream `250 hPa` | 30 min |
| **Open-Meteo Air Quality** | US AQI, PM2.5, PM10 e poeira | 60 min |
| **Open-Meteo Geocoding + IBGE** | Busca de cidade, coordenadas, elevação e código IBGE | Sob demanda |
| **INMET (`apiprevmet3`)** | Alertas severos oficiais por IBGE | 10 min (fallback resiliente se offline) |
| **Windy Embed** | Radar visual interativo no frontend | Tempo real |

---

## 🚀 Como Rodar

### Docker / CasaOS (ARM64 ou x86_64)
```bash
git clone https://github.com/caiocezarq/astroclima-local.git
cd astroclima-local
cp .env.example .env   # opcional: TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID
docker compose up -d --build
```
- **Painel Web:** `http://<IP-DO-SERVIDOR>:8086`
- **Healthcheck (Docker / Uptime Kuma):** `http://<IP-DO-SERVIDOR>:8086/api/health`

> No primeiro boot, `de421.bsp` (~17 MB), `iss.tle` e `tiangong.tle` são baixados automaticamente para o volume persistente `/app/data/ephemeris/`.

### Desenvolvimento Local (Python 3.11+)
```bash
python -m venv .venv
.venv\Scripts\Activate.ps1        # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
$env:ASTROCLIMA_DATA_DIR="data"   # Linux/macOS: export ASTROCLIMA_DATA_DIR=data
uvicorn app.main:app --host 0.0.0.0 --port 8086 --reload
```

---

## 🔌 Endpoints da API (FastAPI)

| Método & Rota | Descrição |
|---|---|
| `GET /api/overview` | Dados consolidados da Visão Geral (Score, Seeing, Transparência, Semáforo, Crepúsculos, Lua, INMET, ISS) |
| `GET /api/astronomy` | Previsão 7 dias (Lua, Planetas, Céu Profundo, ISS/Tiangong e Chuvas de Meteoros) |
| `GET /api/weather` | Previsão 48h/7d, AQI, Seeing, Transparência, Orvalho e INMET |
| `GET /api/geocode?q=...` | Busca de cidade com retorno automático de coordenadas e código IBGE |
| `GET` / `PUT /api/config` | Leitura (com máscara de segredos `.env`) e gravação de configurações |
| `POST /api/profiles`, `POST /api/profiles/{id}/activate`, `DELETE /api/profiles/{id}` | Gestão e alternância rápida de perfis de localização |
| `GET` / `POST /api/agenda`, `PATCH` / `DELETE /api/agenda/{key}`, `GET /api/agenda.ics` | CRUD da Minha Agenda + exportação iCalendar `.ics` |
| `POST /api/notifications/test` | Valida Bot Token (`getMe`) e envia mensagem real de teste no Telegram |
| `GET /api/health` | Status da aplicação, efemérides carregadas e scheduler |

---

## 🔒 Segurança & Persistência

- Variáveis `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` definidas no `.env` têm prioridade sobre o `config.json` e são mascaradas na interface.
- Logs de `httpx`/`httpcore` são restritos a `WARNING` para nunca expor tokens de URL em `docker logs`.
- Todos os arquivos pessoais (`data/config.json`, `data/agenda.json`, `data/sent_alerts.json`, `.env`, `*.bsp`, `*.tle`) são ignorados pelo `.gitignore` e `.dockerignore`.
