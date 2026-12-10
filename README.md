# AstroClima Local

Painel self-hosted de **Astronomia de Sacada, Céu Profundo (Hemisfério Sul), Passagens ISS/Tiangong, Clima Detalhado, Qualidade do Ar & Alertas Severos (INMET)** em container Docker único, projetado para rodar 24/7 em hardware ARM64 (TV Box com Armbian + CasaOS) na rede local, com notificações unidirecionais via Telegram.

## Principais Recursos

- **Motor Astronômico Offline (Skyfield + NASA/JPL `de421.bsp`):** calcula janelas de observação de 7 dias para Lua e Planetas (com magnitude, diâmetro aparente e distância), 12 alvos clássicos de Céu Profundo do Hemisfério Sul (M42, Plêiades, Ômega Centauri, Caixa de Joias, Carina, M7, Alfa Centauri, etc.), relógio de crepúsculos reais (`-6°`, `-12°`, `-18°`) e calendário de chuvas de meteoros.
- **Guia Visual de Apontamento (`🎯 Como Mirar`):** disponível em todos os alvos e na Agenda, com bússola horizontal + trajetória (`Início → Pico → Saída`), medidor visual de inclinação (`0° → 90°`), posição relativa à sua sacada, regra prática dos punhos fechados e dica de localização a olho nu.
- **Rastreador de Estações Espaciais:** passagens visíveis da **ISS** (`CATNR 25544`) e da **Tiangong / CSS** (`CATNR 48274`) com TLE atualizado via CelesTrak a cada 12h.
- **Veredito da Noite, Seeing, Transparência & Semáforo 18h:** score `0–100` ("Vale montar a luneta?"), estimativa de *Seeing* (Jet Stream `250 hPa` + rajadas), *Transparência* (visibilidade + cirros + PM2.5/poeira), risco de orvalho nas lentes (*Dew Point Spread*) e grade horária estilo *Clear Outside*.
- **Clima Detalhado, AQI, Radar Windy & INMET:** previsão 48h horária + 7 dias diária via Open-Meteo (sem API Key), alertas severos oficiais do INMET filtrados por código IBGE e mapa Windy interativo.
- **Seletor Visual de Local, Busca IBGE & Perfis:** escolha entre *Apartamento / Sacada* (botões N/NE/L/SE/S/SO/O/NO + sliders + bússola ao vivo com anel de altitude) ou *Céu Aberto 360°*, busca automática de cidade + IBGE e troca rápida entre múltiplos perfis (*Casa*, *Chácara*, *Viagem*).
- **📅 Minha Agenda (Favoritos + `.ics` + Telegram):** favorite qualquer evento, adicione anotações pessoais de observação, exporte para o calendário do celular (`.ics`) e receba lembretes unidirecionais no Telegram.
- **Responsivo Mobile & Modo Visão Noturna:** layout otimizado para celular e desktop com alternância para tema preto + vermelho profundo preservando a adaptação visual noturna.

## Estrutura do Projeto

```text
astroclima/
├── .gitignore
├── .env.example
├── README.md
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── app/
│   ├── main.py
│   ├── config_manager.py
│   ├── models.py
│   ├── services/
│   │   ├── agenda.py
│   │   ├── astronomy.py
│   │   ├── geocode.py
│   │   ├── inmet.py
│   │   ├── iss_tracker.py
│   │   ├── scoring.py
│   │   ├── telegram_bot.py
│   │   └── weather.py
│   └── static/
│       ├── index.html
│       ├── app.js
│       └── styles.css
└── data/
    └── .gitkeep
```

## Segurança & Variáveis de Ambiente

Copie `.env.example` para `.env` caso prefira informar `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` por variável de ambiente (tem prioridade sobre `/app/data/config.json`):

```bash
cp .env.example .env
```

> Nunca versione `.env`, `data/config.json`, `data/agenda.json`, `data/sent_alerts.json`, `*.bsp` ou `*.tle`. Todos já estão protegidos no `.gitignore`.

## Como Rodar com Docker / CasaOS (ARM64 ou x86_64)

```bash
docker compose up -d --build
```

- **Painel Web:** `http://<IP-DA-TV-BOX>:8086`
- **Healthcheck (Docker / Uptime Kuma):** `http://<IP-DA-TV-BOX>:8086/api/health`
