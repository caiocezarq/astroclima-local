from __future__ import annotations

from typing import Any, Dict, Optional


def calculate_observation_score(
    cloud_cover: Optional[float],
    cloud_low: Optional[float] = None,
    cloud_mid: Optional[float] = None,
    cloud_high: Optional[float] = None,
    precipitation_probability: Optional[float] = None,
    wind_gusts_10m: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Calcula o Score 'Vale montar a luneta?' (0 a 100):
    - Base: 100
    - Nuvens: subtrai cloud_cover * 0.85 (com peso maior para nuvens baixas e médias)
    - Chuva: precipitation_probability > 40% -> -30
    - Vento (trepidação no tripé): wind_gusts_10m > 35 km/h -> -25; > 20 km/h -> -10
    """
    cc = float(cloud_cover if cloud_cover is not None else 50.0)
    cl = float(cloud_low if cloud_low is not None else cc)
    cm = float(cloud_mid if cloud_mid is not None else cc)
    ch = float(cloud_high if cloud_high is not None else cc)
    rain_prob = float(precipitation_probability if precipitation_probability is not None else 0.0)
    gusts = float(wind_gusts_10m if wind_gusts_10m is not None else 0.0)

    # Peso maior para nuvens baixas/médias, ancorado em cloud_cover
    weighted_cloud = (cc * 0.50) + (cl * 0.28) + (cm * 0.16) + (ch * 0.06)
    effective_cloud = max(0.0, min(100.0, weighted_cloud))

    cloud_penalty = effective_cloud * 0.85
    rain_penalty = 30.0 if rain_prob > 40.0 else 0.0
    if gusts > 35.0:
        wind_penalty = 25.0
    elif gusts > 20.0:
        wind_penalty = 10.0
    else:
        wind_penalty = 0.0

    raw_score = 100.0 - cloud_penalty - rain_penalty - wind_penalty
    score = int(round(max(0.0, min(100.0, raw_score))))

    if score >= 80:
        label = "Excelente"
        color = "emerald"
        verdict = "Céu limpo e estável — vale muito montar a luneta!"
    elif score >= 55:
        label = "Bom"
        color = "sky"
        verdict = "Boas condições de observação, atenção apenas a nuvens esparsas ou brisa."
    elif score >= 30:
        label = "Regular"
        color = "amber"
        verdict = "Céu parcialmente comprometido — bom para alvos brilhantes (Lua/Júpiter) em brechas."
    else:
        label = "Ruim/Nublado"
        color = "rose"
        verdict = "Condições desfavoráveis — melhor deixar a luneta guardada hoje."

    reasons = []
    if effective_cloud >= 60:
        reasons.append(f"Cobertura alta de nuvens ({int(round(cc))}%)")
    elif effective_cloud >= 30:
        reasons.append(f"Nuvens parciais ({int(round(cc))}%)")
    else:
        reasons.append(f"Céu bem limpo ({int(round(cc))}% nuvens)")

    if rain_prob > 40:
        reasons.append(f"Risco de chuva ({int(round(rain_prob))}%)")
    if gusts > 35:
        reasons.append(f"Rajadas fortes ({gusts:.0f} km/h — trepidação alta no tripé)")
    elif gusts > 20:
        reasons.append(f"Rajadas moderadas ({gusts:.0f} km/h)")
    else:
        reasons.append(f"Vento calmo ({gusts:.0f} km/h)")

    return {
        "score": score,
        "label": label,
        "color": color,
        "verdict": verdict,
        "reasons": reasons,
        "breakdown": {
            "cloud_cover_pct": round(cc, 1),
            "cloud_low_pct": round(cl, 1),
            "cloud_mid_pct": round(cm, 1),
            "cloud_high_pct": round(ch, 1),
            "precipitation_probability_pct": round(rain_prob, 1),
            "wind_gusts_kmh": round(gusts, 1),
            "cloud_penalty": round(cloud_penalty, 1),
            "rain_penalty": round(rain_penalty, 1),
            "wind_penalty": round(wind_penalty, 1),
        },
    }
