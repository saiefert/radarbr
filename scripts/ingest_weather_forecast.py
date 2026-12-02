#!/usr/bin/env python3
"""
RadarBR — Previsão do Tempo a cada 6 horas (Open-Meteo, CC BY 4.0).

Formato híbrido:
  - ESTE job grava a PREVISÃO (períodos das próximas 48h + próximos 7 dias) em `public.weather_forecasts`
    para as cidades monitoradas, mantendo histórico (permite comparar previsão x realizado).
  - O TEMPO ATUAL é buscado ao vivo pelo Worker (/api/weather) com cache de 30 min e não é gravado.

Por que 6 horas: os modelos numéricos rodam 4x ao dia (00/06/12/18 UTC); coletar de hora em hora
repetiria a mesma previsão.

Open-Meteo: gratuito para uso não comercial, sem chave, aceita várias coordenadas por requisição.
Atribuição obrigatória: "Dados meteorológicos: Open-Meteo.com" (exibida no widget).

Uso:
  python scripts/ingest_weather_forecast.py --dry-run --cidade maringa-pr
  python scripts/ingest_weather_forecast.py --min-pop 100000
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from radarbr_lib import (
    DEFAULT_USER_AGENT,
    SupabaseClient,
    get_env,
    load_local_dev_vars,
    load_monitored_cities,
)

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARS = [
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation_probability",
    "precipitation",
    "weather_code",
    "wind_speed_10m",
]
DAILY_VARS = [
    "weather_code",
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_probability_max",
    "precipitation_sum",
    "relative_humidity_2m_max",
    "relative_humidity_2m_min",
    "wind_speed_10m_max",
]
PERIODS = (("madrugada", 0, 6), ("manha", 6, 12), ("tarde", 12, 18), ("noite", 18, 24))
MAX_PERIODS = 8  # 48h à frente
BATCH_SIZE = 50  # coordenadas por requisição


def forecast_slot(now_utc: datetime) -> datetime:
    """Slot de 6h (00/06/12/18 UTC) — chave do snapshot; reexecuções no mesmo slot apenas atualizam."""
    return now_utc.replace(hour=(now_utc.hour // 6) * 6, minute=0, second=0, microsecond=0)


def fetch_open_meteo(cities: list[dict[str, Any]], forecast_days: int = 7, timeout: int = 45) -> list[dict[str, Any]]:
    params = {
        "latitude": ",".join(f"{float(c['lat']):.4f}" for c in cities),
        "longitude": ",".join(f"{float(c['lng']):.4f}" for c in cities),
        "hourly": ",".join(HOURLY_VARS),
        "daily": ",".join(DAILY_VARS),
        "timezone": "auto",
        "forecast_days": str(forecast_days),
        "wind_speed_unit": "kmh",
    }
    url = f"{OPEN_METEO_URL}?{urllib.parse.urlencode(params, safe=',')}"
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    # Uma coordenada -> objeto; várias -> lista na mesma ordem
    return data if isinstance(data, list) else [data]


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f


def _round(v: float | None, nd: int = 0) -> float | int | None:
    if v is None:
        return None
    r = round(v, nd)
    return int(r) if nd == 0 else r


def build_periods(payload: dict[str, Any], now_utc: datetime) -> list[dict[str, Any]]:
    """Agrega a série horária em madrugada/manhã/tarde/noite (horário local da cidade), a partir de agora."""
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    offset = timedelta(seconds=int(payload.get("utc_offset_seconds") or 0))
    now_local = (now_utc + offset).replace(tzinfo=None)

    buckets: dict[tuple[str, str], dict[str, list[float]]] = {}
    order: list[tuple[str, str]] = []
    for i, t in enumerate(times):
        try:
            dt = datetime.strptime(t, "%Y-%m-%dT%H:%M")
        except ValueError:
            continue
        name, start, end = next(p for p in PERIODS if p[1] <= dt.hour < p[2])
        period_end = dt.replace(hour=0) + timedelta(hours=end)
        if period_end <= now_local:
            continue  # período já terminou
        key = (dt.strftime("%Y-%m-%d"), name)
        if key not in buckets:
            buckets[key] = {v: [] for v in HOURLY_VARS}
            order.append(key)
        for v in HOURLY_VARS:
            val = _num((hourly.get(v) or [None] * len(times))[i])
            if val is not None:
                buckets[key][v].append(val)

    out: list[dict[str, Any]] = []
    for data, name in order[:MAX_PERIODS]:
        b = buckets[(data, name)]
        temps = b["temperature_2m"]
        hum = b["relative_humidity_2m"]
        out.append(
            {
                "data": data,
                "periodo": name,
                "temp_min": _round(min(temps)) if temps else None,
                "temp_max": _round(max(temps)) if temps else None,
                "chance_chuva": _round(max(b["precipitation_probability"])) if b["precipitation_probability"] else None,
                "precipitacao_mm": _round(sum(b["precipitation"]), 1) if b["precipitation"] else 0.0,
                "umidade": _round(sum(hum) / len(hum)) if hum else None,
                "vento_max_kmh": _round(max(b["wind_speed_10m"])) if b["wind_speed_10m"] else None,
                # Código WMO mais significativo do período (códigos maiores = condição mais severa)
                "weather_code": _round(max(b["weather_code"])) if b["weather_code"] else None,
            }
        )
    return out


def build_daily(payload: dict[str, Any]) -> list[dict[str, Any]]:
    daily = payload.get("daily") or {}
    times = daily.get("time") or []

    def col(name: str, i: int) -> float | None:
        arr = daily.get(name) or []
        return _num(arr[i]) if i < len(arr) else None

    out: list[dict[str, Any]] = []
    for i, d in enumerate(times):
        out.append(
            {
                "data": d,
                "temp_min": _round(col("temperature_2m_min", i)),
                "temp_max": _round(col("temperature_2m_max", i)),
                "chance_chuva": _round(col("precipitation_probability_max", i)),
                "precipitacao_mm": _round(col("precipitation_sum", i), 1),
                "umidade_min": _round(col("relative_humidity_2m_min", i)),
                "umidade_max": _round(col("relative_humidity_2m_max", i)),
                "vento_max_kmh": _round(col("wind_speed_10m_max", i)),
                "weather_code": _round(col("weather_code", i)),
            }
        )
    return out


def build_forecast_row(city: dict[str, Any], payload: dict[str, Any], now_utc: datetime) -> dict[str, Any]:
    return {
        "city_slug": city["slug"],
        "gerado_em": forecast_slot(now_utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "fonte": "open-meteo",
        "timezone": payload.get("timezone") or city.get("timezone"),
        "periodos_json": build_periods(payload, now_utc),
        "diario_json": build_daily(payload),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="RadarBR — Previsão do tempo (Open-Meteo) a cada 6 horas.")
    parser.add_argument(
        "--min-pop", type=int, default=100_000, help="População mínima (além de capitais e cidades com fontes)."
    )
    parser.add_argument("--cidade", default="", help="Slug de uma cidade específica.")
    parser.add_argument("--keep-days", type=int, default=30, help="Mantém histórico de previsões por N dias.")
    parser.add_argument("--dry-run", action="store_true", help="Não grava no Supabase.")
    parser.add_argument("--worker-name", default="local-previsao", help="Nome do worker em ingestion_runs.")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb_url = get_env("SUPABASE_URL", dev_vars)
    sb_key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    if not sb_url or not sb_key:
        print("Erro: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY.", file=sys.stderr)
        return 1
    sb = SupabaseClient(sb_url, sb_key)

    cities = load_monitored_cities(sb, args.min_pop)
    if args.cidade:
        cities = [c for c in cities if c["slug"] == args.cidade.strip().lower()]
    cities = [c for c in cities if c.get("lat") is not None and c.get("lng") is not None]
    if not cities:
        print("Nenhuma cidade monitorada com coordenadas encontrada.")
        return 0

    now_utc = datetime.now(timezone.utc)
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    for i in range(0, len(cities), BATCH_SIZE):
        batch = cities[i : i + BATCH_SIZE]
        try:
            payloads = fetch_open_meteo(batch)
            # strict: se a Open-Meteo devolver menos previsões que cidades, o lote falha (vai para os erros)
            # em vez de casar previsões com as cidades erradas
            for city, payload in zip(batch, payloads, strict=True):
                rows.append(build_forecast_row(city, payload, now_utc))
        except Exception as exc:
            errors.append(f"lote {i // BATCH_SIZE + 1}: {str(exc)[:200]}")
        time.sleep(1.0)  # cortesia com a API pública

    print(f"Cidades: {len(cities)} | previsões geradas: {len(rows)} | erros: {len(errors)}")
    if args.dry_run:
        for r in rows[:3]:
            p0 = r["periodos_json"][0] if r["periodos_json"] else {}
            d0 = r["diario_json"][0] if r["diario_json"] else {}
            print(
                f"  {r['city_slug']} | {p0.get('data')} {p0.get('periodo')} {p0.get('temp_min')}–{p0.get('temp_max')}°C "
                f"chuva {p0.get('chance_chuva')}% | hoje {d0.get('temp_min')}/{d0.get('temp_max')}°C"
            )
        return 0

    run_id = None
    try:
        created = sb.post(
            "/rest/v1/ingestion_runs",
            {"worker_name": args.worker_name, "regiao": "brasil", "escopo": "clima", "status": "running"},
        )
        if isinstance(created, list) and created:
            run_id = created[0].get("run_id")
    except Exception:
        pass

    status = "partial" if errors else "ok"
    try:
        if rows:
            sb.upsert("weather_forecasts", "city_slug,gerado_em", rows, batch_size=60)
        cutoff = (now_utc - timedelta(days=max(1, args.keep_days))).strftime("%Y-%m-%dT%H:%M:%SZ")
        sb.request(f"/rest/v1/weather_forecasts?gerado_em=lt.{cutoff}", method="DELETE")
    except Exception as exc:
        status = "error"
        errors.append(f"Supabase: {str(exc)[:200]}")
        raise
    finally:
        if run_id:
            try:
                sb.patch(
                    f"/rest/v1/ingestion_runs?run_id=eq.{run_id}",
                    {
                        "status": status,
                        "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "itens_lidos": len(cities),
                        "novos": len(rows),
                        "erros_json": errors[:20],
                    },
                )
            except Exception:
                pass
    print(f"Concluído [{status}] | previsões gravadas: {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
