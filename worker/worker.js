/**
 * RadarBR — Cloudflare Worker API & Edge Cache
 *
 * Responsabilidades:
 *  - Proteger a base privada no Supabase (RLS fechado p/ anon; Worker usa service_role).
 *  - Servir /api/cities, /api/city-geo, /api/feed (janela pública máx. 30 dias + eventos ativos)
 *    e /api/pf com Edge Cache (caches.default), mantendo o egress do Supabase próximo de zero.
 *  - /api/weather: tempo atual ao vivo (Open-Meteo, cache 30 min) + previsão gravada a cada 6h.
 *  - Expor POST /api/ingest autenticado por INGEST_SECRET para robôs locais e GitHub Actions.
 *  - Opcional: Cron Trigger (`scheduled`) para disparar GitHub Actions pontualmente via webhook.
 */

const MAX_PUBLIC_DAYS = 90;
const DEFAULT_PUBLIC_DAYS = 30;
const DEFAULT_FEED_CACHE_TTL = 1800; // 30 min na edge (coletas rodam 1x/h)
const DEFAULT_META_CACHE_TTL = 86400; // 24h para cidades e polígonos de bairros (quase estáticos)
const LAST_RUN_MEM_TTL_MS = 300_000; // 5 min em memória do Worker (evita 2ª query no Supabase por cache miss)
const _lastRunMemCache = new Map();

async function getCachedLastRunIso(env, cacheKey, path) {
  const now = Date.now();
  const hit = _lastRunMemCache.get(cacheKey);
  if (hit && now - hit.ts < LAST_RUN_MEM_TTL_MS) {
    return hit.iso;
  }
  const runs = await sbFetch(env, path).catch(() => []);
  const iso = runs?.[0]?.finished_at || runs?.[0]?.started_at || "";
  _lastRunMemCache.set(cacheKey, { iso, ts: now });
  return iso;
}

function corsHeaders(request, env) {
  const allowed = (env.ALLOWED_ORIGINS || "*").trim();
  const origin = request.headers.get("Origin") || "";
  let allowOrigin = "*";

  if (allowed !== "*") {
    const list = allowed.split(",").map((s) => s.trim()).filter(Boolean);
    allowOrigin = list.includes(origin) ? origin : list[0] || "";
  }

  return {
    "Access-Control-Allow-Origin": allowOrigin,
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization",
    "Access-Control-Max-Age": "86400",
    Vary: "Origin",
  };
}

function jsonResponse(data, { status = 200, cacheControl = "no-store", request, env } = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": cacheControl,
      ...corsHeaders(request, env),
    },
  });
}

function timingSafeEqual(a, b) {
  const sa = String(a || "");
  const sb = String(b || "");
  if (sa.length !== sb.length || sa.length === 0) return false;
  let diff = 0;
  for (let i = 0; i < sa.length; i++) {
    diff |= sa.charCodeAt(i) ^ sb.charCodeAt(i);
  }
  return diff === 0;
}

function requireSupabase(env) {
  const url = String(env.SUPABASE_URL || "").replace(/\/+$/, "");
  const key = String(env.SUPABASE_SERVICE_ROLE_KEY || "").trim();
  if (!url || !key) {
    throw new Error("SUPABASE_URL ou SUPABASE_SERVICE_ROLE_KEY não configurados no Worker.");
  }
  return { url, key };
}

function isJwtKey(key) {
  return typeof key === "string" && key.split(".").length === 3 && !key.startsWith("sb_secret_");
}

async function sbFetch(env, path, { method = "GET", body = null, prefer = null } = {}) {
  const { url, key } = requireSupabase(env);
  const headers = {
    apikey: key,
    "Content-Type": "application/json",
  };
  if (isJwtKey(key)) {
    headers.Authorization = `Bearer ${key}`;
  }
  if (prefer) headers.Prefer = prefer;

  const res = await fetch(`${url}${path}`, {
    method,
    headers,
    body: body !== null ? JSON.stringify(body) : undefined,
  });

  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`Supabase HTTP ${res.status}: ${detail.slice(0, 300)}`);
  }

  const text = await res.text();
  return text ? JSON.parse(text) : null;
}

// Contagem feita no banco (Content-Range), sem baixar linhas: o PostgREST corta listas em 1000 linhas
async function sbCount(env, path) {
  const { url, key } = requireSupabase(env);
  const headers = { apikey: key, Prefer: "count=exact", Range: "0-0" };
  if (isJwtKey(key)) headers.Authorization = `Bearer ${key}`;
  const res = await fetch(`${url}${path}`, { method: "HEAD", headers });
  if (!res.ok && res.status !== 206) throw new Error(`Supabase HTTP ${res.status} (count)`);
  const total = Number(String(res.headers.get("content-range") || "").split("/")[1]);
  return Number.isFinite(total) ? total : 0;
}

async function withEdgeCache(request, ctx, ttlSeconds, producer) {
  const url = new URL(request.url);
  const bypass = url.searchParams.get("nocache") === "1";

  if (!bypass && typeof caches !== "undefined" && caches.default) {
    const cacheKey = new Request(url.toString(), { method: "GET" });
    const cached = await caches.default.match(cacheKey);
    if (cached) {
      const cloned = new Response(cached.body, cached);
      cloned.headers.set("X-RadarBR-Cache", "HIT");
      return cloned;
    }

    const fresh = await producer();
    if (fresh.ok) {
      const toCache = fresh.clone();
      toCache.headers.set("X-RadarBR-Cache", "MISS");
      ctx.waitUntil(caches.default.put(cacheKey, toCache));
    }
    return fresh;
  }

  return producer();
}

function mapRowToFrontendOccurrence(row) {
  const item = {
    id: row.id,
    data: row.data_local,
    hora: row.hora_local || "",
    data_hora: row.data_hora_utc,
    tipo: row.tipo,
    titulo: row.titulo,
    cidade: row.cidade_nome,
    uf: row.uf || "",
    bairro: row.bairro || "",
    endereco: row.endereco || "",
    lat: row.lat,
    lng: row.lng,
    precisao: row.precisao || "bairro",
    geo_fonte: row.geo_fonte || "manual",
    origem: row.origem || "midia",
    esfera: row.esfera || "municipal",
    fonte: row.fonte_principal || "",
    link: row.link_principal || "",
    descricao: row.resumo || "",
  };

  if (row.local_nome) item.local_nome = row.local_nome;
  if (row.data_fim_local) item.data_fim = row.data_fim_local;
  if (row.hora_fim_local) item.hora_fim = row.hora_fim_local;
  if (typeof row.gratuito === "boolean") item.gratuito = row.gratuito;
  if (row.gravidade) item.gravidade = row.gravidade;
  if (Number(row.fontes_extras) > 0) item.fontes_extras = Number(row.fontes_extras);
  // Matérias agrupadas no mesmo caso (cada uma com seu link "Ver matéria")
  if (Array.isArray(row.fontes_json) && row.fontes_json.length) {
    item.fontes = row.fontes_json
      .filter((f) => f && typeof f.link === "string" && /^https?:\/\//i.test(f.link))
      .slice(0, 30)
      .map((f) => ({ fonte: String(f.fonte || "").slice(0, 140), link: f.link.slice(0, 600), titulo: String(f.titulo || "").slice(0, 280) }));
    item.fontes_extras = item.fontes.length;
  }
  // Corte/interdição que atinge vários bairros (colunas novas: ausentes até o schema.sql ser aplicado)
  if (Array.isArray(row.bairros_afetados) && row.bairros_afetados.length) {
    item.bairros_afetados = row.bairros_afetados
      .filter((b) => typeof b === "string" && b.trim())
      .slice(0, 120)
      .map((b) => b.trim().slice(0, 120));
  }
  if (row.area_json && typeof row.area_json === "object" && /Polygon$/.test(String(row.area_json.type || ""))) {
    item.area = row.area_json;
  }
  if (row.extra_json && typeof row.extra_json === "object" && !Array.isArray(row.extra_json) && Object.keys(row.extra_json).length) {
    item.extra = row.extra_json;
  }

  return item;
}

async function handleHealth(request, env) {
  let dbOk = false;
  let dbError = null;
  let lastRun = null;

  if (env.SUPABASE_URL && env.SUPABASE_SERVICE_ROLE_KEY) {
    try {
      const runs = await sbFetch(
        env,
        "/rest/v1/ingestion_runs?select=run_id,worker_name,escopo,status,started_at,finished_at,novos&order=started_at.desc&limit=1"
      );
      dbOk = true;
      lastRun = Array.isArray(runs) && runs.length ? runs[0] : null;
    } catch (err) {
      dbOk = false;
      dbError = String(err?.message || "Erro ao consultar Supabase").slice(0, 180);
    }
  }

  return jsonResponse(
    {
      ok: true,
      worker: true,
      dbConnected: dbOk,
      ...(dbError ? { dbError } : {}),
      hasSupabase: Boolean(env.SUPABASE_URL && env.SUPABASE_SERVICE_ROLE_KEY),
      hasGroq: Boolean(env.GROQ_API_KEY),
      hasGemini: Boolean(env.GEMINI_API_KEY),
      hasGoogleMaps: Boolean(env.GOOGLE_MAPS_API_KEY),
      hasIngestSecret: Boolean(env.INGEST_SECRET),
      hasGithubDispatch: Boolean(env.GITHUB_REPO && env.GITHUB_DISPATCH_TOKEN),
      publicWindowDays: MAX_PUBLIC_DAYS,
      cacheTtlSeconds: Number(env.FEED_CACHE_TTL || DEFAULT_FEED_CACHE_TTL),
      lastRun,
    },
    { request, env, cacheControl: "no-store" }
  );
}

async function handleCities(request, env, ctx, url) {
  const qRaw = (url?.searchParams?.get("q") || "").trim();
  const qClean = qRaw.replace(/[*(),]/g, "").slice(0, 60);
  const limitReq = Number(url?.searchParams?.get("limit") || (qClean ? 40 : 120));
  const limit = Number.isFinite(limitReq) ? Math.max(1, Math.min(Math.trunc(limitReq), 1000)) : 120;

  const ttl = qClean ? 300 : Number(env.META_CACHE_TTL || DEFAULT_META_CACHE_TTL);
  return withEdgeCache(request, ctx, ttl, async () => {
    const searchFilter = qClean
      ? `&or=(nome.ilike.*${encodeURIComponent(qClean)}*,uf.ilike.*${encodeURIComponent(qClean)}*,slug.ilike.*${encodeURIComponent(qClean)}*)`
      : "";

    const rows = await sbFetch(
      env,
      `/rest/v1/cities?select=slug,codigo_ibge,nome,uf,regiao,rotulo,capital,populacao,prioridade_coleta,lat,lng,zoom,timezone,ativa,updated_at&ativa=eq.true${searchFilter}&order=capital.desc,populacao.desc,nome.asc&limit=${limit}`
    ).catch(() =>
      sbFetch(
        env,
        `/rest/v1/cities?select=slug,nome,uf,regiao,rotulo,capital,lat,lng,zoom,timezone,ativa,updated_at&ativa=eq.true${searchFilter}&order=capital.desc,nome.asc&limit=${limit}`
      )
    );

    const cidades = (rows || []).map((c) => ({
      slug: c.slug,
      codigo_ibge: c.codigo_ibge || null,
      nome: c.nome,
      uf: c.uf,
      regiao: c.regiao,
      rotulo: c.rotulo || `${c.nome} — ${c.uf}`,
      capital: Boolean(c.capital),
      populacao: Number(c.populacao) || 0,
      prioridade_coleta: Number(c.prioridade_coleta) || (c.capital ? 1 : 3),
      centro: { lat: c.lat, lng: c.lng },
      zoom: c.zoom || 12,
      timezone: c.timezone || "America/Sao_Paulo",
      ativa: Boolean(c.ativa),
    }));

    const newest = (rows || [])
      .map((r) => r.updated_at)
      .filter(Boolean)
      .sort()
      .reverse()[0] || new Date().toISOString();

    return jsonResponse(
      {
        atualizado_em: newest,
        cidade_padrao: env.DEFAULT_CITY_SLUG || cidades[0]?.slug || "campo-grande-ms",
        busca: qClean || null,
        cidades,
      },
      {
        request,
        env,
        cacheControl: `public, max-age=180, s-maxage=${ttl}`,
      }
    );
  });
}

async function handleCityGeo(request, env, ctx, slug) {
  if (!slug || !/^[a-z0-9-]+$/.test(slug)) {
    return jsonResponse({ error: "Parâmetro 'cidade' inválido." }, { status: 400, request, env });
  }

  const ttl = Number(env.META_CACHE_TTL || DEFAULT_META_CACHE_TTL);
  return withEdgeCache(request, ctx, ttl, async () => {
    const [cityRows, bairroRows] = await Promise.all([
      sbFetch(env, `/rest/v1/cities?select=slug,nome,uf,rotulo,lat,lng,zoom&slug=eq.${encodeURIComponent(slug)}&limit=1`),
      sbFetch(
        env,
        `/rest/v1/neighborhoods?select=nome_normalizado,nome_exibicao,lat,lng,polygon_json,fonte&city_slug=eq.${encodeURIComponent(slug)}&limit=2000`
      ).catch(() =>
        sbFetch(
          env,
          `/rest/v1/neighborhoods?select=nome_normalizado,nome_exibicao,lat,lng,polygon_json&city_slug=eq.${encodeURIComponent(slug)}&limit=2000`
        ).catch(() =>
          sbFetch(
            env,
            `/rest/v1/neighborhoods?select=nome_normalizado,nome_exibicao,lat,lng&city_slug=eq.${encodeURIComponent(slug)}&limit=2000`
          )
        )
      ),
    ]);

    const city = cityRows?.[0];
    if (!city) {
      return jsonResponse({ error: "Cidade não encontrada." }, { status: 404, request, env });
    }

    const bairros = {};
    for (const b of bairroRows || []) {
      const entry = {
        lat: b.lat,
        lng: b.lng,
        ...(b.nome_exibicao ? { nome: b.nome_exibicao } : {}),
        ...(b.polygon_json ? { polygon: b.polygon_json } : {}),
        ...(b.fonte ? { fonte: b.fonte } : {}),
      };
      bairros[b.nome_normalizado] = entry;
    }

    return jsonResponse(
      {
        slug: city.slug,
        nome: city.nome,
        uf: city.uf,
        cidade: `${city.nome} - ${city.uf}`,
        centro: { lat: city.lat, lng: city.lng },
        zoom: city.zoom || 12,
        bairros,
      },
      {
        request,
        env,
        cacheControl: `public, max-age=600, s-maxage=${ttl}`,
      }
    );
  });
}

// ==================== TEMPO (Open-Meteo, CC BY 4.0) — formato híbrido ====================
// Tempo ATUAL: ao vivo, cache de 30 min na edge (não é gravado).
// PREVISÃO: snapshot gravado a cada 6h em public.weather_forecasts (scripts/ingest_weather_forecast.py);
// cidades fora da lista monitorada (ou snapshot velho) recebem a previsão diária ao vivo.
const WEATHER_CACHE_TTL = 1800;
const WEATHER_STALE_MS = 18 * 3600 * 1000;
const OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast";
const WEATHER_ATTRIBUTION = {
  texto: "Dados meteorológicos: Open-Meteo.com",
  url: "https://open-meteo.com/",
  licenca: "CC BY 4.0",
};

function roundOrNull(v, nd = 0) {
  const n = Number(v);
  if (v === null || v === undefined || !Number.isFinite(n)) return null;
  const f = 10 ** nd;
  return Math.round(n * f) / f;
}

function mapOpenMeteoDaily(daily) {
  const times = daily?.time || [];
  const col = (k, i) => (daily?.[k] || [])[i];
  return times.map((d, i) => ({
    data: d,
    temp_min: roundOrNull(col("temperature_2m_min", i)),
    temp_max: roundOrNull(col("temperature_2m_max", i)),
    chance_chuva: roundOrNull(col("precipitation_probability_max", i)),
    precipitacao_mm: roundOrNull(col("precipitation_sum", i), 1),
    umidade_min: roundOrNull(col("relative_humidity_2m_min", i)),
    umidade_max: roundOrNull(col("relative_humidity_2m_max", i)),
    vento_max_kmh: roundOrNull(col("wind_speed_10m_max", i)),
    weather_code: roundOrNull(col("weather_code", i)),
  }));
}

async function handleWeather(request, env, ctx, url) {
  const slug = (url.searchParams.get("cidade") || "").trim().toLowerCase();
  if (!slug || !/^[a-z0-9-]+$/.test(slug)) {
    return jsonResponse({ error: "Parâmetro 'cidade' inválido." }, { status: 400, request, env });
  }

  return withEdgeCache(request, ctx, WEATHER_CACHE_TTL, async () => {
    const [cityRows, fcRows] = await Promise.all([
      sbFetch(env, `/rest/v1/cities?select=slug,nome,uf,lat,lng,timezone&slug=eq.${encodeURIComponent(slug)}&limit=1`),
      sbFetch(
        env,
        `/rest/v1/weather_forecasts?select=gerado_em,timezone,periodos_json,diario_json&city_slug=eq.${encodeURIComponent(slug)}&order=gerado_em.desc&limit=1`
      ).catch(() => []),
    ]);
    const city = cityRows?.[0];
    if (!city || city.lat == null || city.lng == null) {
      return jsonResponse({ error: "Cidade não encontrada." }, { status: 404, request, env });
    }

    const stored = fcRows?.[0] || null;
    const storedFresh = stored && Date.now() - Date.parse(stored.gerado_em) < WEATHER_STALE_MS;

    const params = new URLSearchParams({
      latitude: Number(city.lat).toFixed(4),
      longitude: Number(city.lng).toFixed(4),
      current: "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,pressure_msl,precipitation,is_day",
      timezone: "auto",
      wind_speed_unit: "kmh",
    });
    if (!storedFresh) {
      params.set(
        "daily",
        "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,relative_humidity_2m_max,relative_humidity_2m_min,wind_speed_10m_max"
      );
      params.set("forecast_days", "7");
    }

    let om = null;
    try {
      const resp = await fetch(`${OPEN_METEO_URL}?${params.toString()}`, {
        headers: { "User-Agent": "RadarBR-Worker/1.0" },
        cf: { cacheTtl: WEATHER_CACHE_TTL, cacheEverything: true },
      });
      if (resp.ok) om = await resp.json();
    } catch {
      om = null; // a previsão armazenada ainda é útil sem o tempo atual
    }

    const cur = om?.current || null;
    const atual = cur
      ? {
          horario: cur.time,
          temperatura: roundOrNull(cur.temperature_2m),
          sensacao: roundOrNull(cur.apparent_temperature),
          umidade: roundOrNull(cur.relative_humidity_2m),
          vento_kmh: roundOrNull(cur.wind_speed_10m),
          pressao_hpa: roundOrNull(cur.pressure_msl),
          precipitacao_mm: roundOrNull(cur.precipitation, 1),
          weather_code: roundOrNull(cur.weather_code),
          dia: cur.is_day === 1,
        }
      : null;

    const previsao = storedFresh
      ? {
          origem: "armazenada",
          gerado_em: stored.gerado_em,
          periodos: stored.periodos_json || [],
          diario: stored.diario_json || [],
        }
      : { origem: "ao_vivo", gerado_em: null, periodos: [], diario: mapOpenMeteoDaily(om?.daily) };

    if (!atual && !previsao.diario.length) {
      return jsonResponse({ error: "Tempo indisponível no momento." }, { status: 502, request, env });
    }

    return jsonResponse(
      {
        cidade: { slug: city.slug, nome: city.nome, uf: city.uf, timezone: om?.timezone || stored?.timezone || city.timezone },
        atual,
        previsao,
        atribuicao: WEATHER_ATTRIBUTION,
      },
      { request, env, cacheControl: `public, max-age=600, s-maxage=${WEATHER_CACHE_TTL}` }
    );
  });
}

async function handleFeed(request, env, ctx, url) {
  const slug = (url.searchParams.get("cidade") || "").trim().toLowerCase();
  const escopoRaw = (url.searchParams.get("escopo") || "crime").trim().toLowerCase();
  const escopo = ["crime", "evento", "transito", "servicos", "clima", "emprego"].includes(escopoRaw) ? escopoRaw : "crime";
  const daysReq = Number(url.searchParams.get("days") || DEFAULT_PUBLIC_DAYS);
  const days = Number.isFinite(daysReq) ? Math.max(1, Math.min(Math.trunc(daysReq), MAX_PUBLIC_DAYS)) : DEFAULT_PUBLIC_DAYS;
  const limitReq = Number(url.searchParams.get("limit") || 500);
  const limit = Number.isFinite(limitReq) ? Math.max(1, Math.min(Math.trunc(limitReq), 1000)) : 500;

  if (!slug || !/^[a-z0-9-]+$/.test(slug)) {
    return jsonResponse({ error: "Parâmetro 'cidade' inválido." }, { status: 400, request, env });
  }

  const ttl = Number(env.FEED_CACHE_TTL || DEFAULT_FEED_CACHE_TTL);
  return withEdgeCache(request, ctx, ttl, async () => {
    const [rows, lastRunIso] = await Promise.all([
      sbFetch(env, "/rest/v1/rpc/get_public_feed", {
        method: "POST",
        body: {
          p_city_slug: slug,
          p_escopo: escopo,
          p_days: days,
          p_limit: limit,
        },
      }),
      getCachedLastRunIso(
        env,
        `feed:${escopo}`,
        `/rest/v1/ingestion_runs?select=finished_at,started_at&escopo=in.(${encodeURIComponent(escopo)},mixed)&status=in.(ok,partial)&order=finished_at.desc.nullslast,started_at.desc&limit=1`
      ),
    ]);

    const list = (rows || []).map(mapRowToFrontendOccurrence);
    const nowMs = Date.now();
    // Preferimos a hora real da última coleta (ingestion_runs); data_hora_utc de avisos do INMET,
    // eventos futuros ou cortes programados fica no futuro e não representa quando o feed foi atualizado.
    const latestPastItemIso =
      (rows || [])
        .map((r) => r.data_hora_utc)
        .filter((iso) => {
          const t = Date.parse(iso);
          return Number.isFinite(t) && t <= nowMs + 60000;
        })
        .sort((a, b) => Date.parse(b) - Date.parse(a))[0] || "";
    const latestIso = lastRunIso || latestPastItemIso || new Date(nowMs).toISOString();

    return jsonResponse(
      {
        atualizado_em: latestIso,
        fonte: "RadarBR API (Supabase)",
        cidade: slug,
        escopo,
        janela_dias: days,
        ocorrencias: list,
      },
      {
        request,
        env,
        cacheControl: `public, max-age=120, s-maxage=${ttl}`,
      }
    );
  });
}

async function handleOverview(request, env, ctx, url) {
  const daysReq = Number(url.searchParams.get("days") || DEFAULT_PUBLIC_DAYS);
  const days = Number.isFinite(daysReq) ? Math.max(1, Math.min(Math.trunc(daysReq), MAX_PUBLIC_DAYS)) : DEFAULT_PUBLIC_DAYS;
  const hoursRaw = url.searchParams.get("hours");
  const hoursReq = hoursRaw !== null && hoursRaw !== "" ? Number(hoursRaw) : 0;
  const hours = Number.isFinite(hoursReq) && hoursReq > 0 ? Math.max(1, Math.min(Math.trunc(hoursReq), MAX_PUBLIC_DAYS * 24)) : null;
  const escopoRaw = (url.searchParams.get("escopo") || "all").trim().toLowerCase();
  const escopo = ["all", "crime", "transito", "evento", "servicos", "clima", "emprego"].includes(escopoRaw) ? escopoRaw : "all";
  const uf = (url.searchParams.get("uf") || "").trim().toUpperCase().replace(/[^A-Z]/g, "").slice(0, 2);

  const ttl = Number(env.FEED_CACHE_TTL || DEFAULT_FEED_CACHE_TTL);
  return withEdgeCache(request, ctx, ttl, async () => {
    const rpcBody = {
      p_days: days,
      p_escopo: escopo,
      p_uf: uf || null,
      ...(hours ? { p_hours: hours } : {}),
    };
    const [rows, cachedRunIso] = await Promise.all([
      sbFetch(env, "/rest/v1/rpc/get_national_overview", {
        method: "POST",
        body: rpcBody,
      }).catch(() =>
        // Fallback se o banco ainda estiver com a assinatura antiga de 3 argumentos
        sbFetch(env, "/rest/v1/rpc/get_national_overview", {
          method: "POST",
          body: { p_days: days, p_escopo: escopo, p_uf: uf || null },
        })
      ),
      getCachedLastRunIso(
        env,
        "overview:all",
        "/rest/v1/ingestion_runs?select=finished_at,started_at&status=in.(ok,partial)&order=finished_at.desc.nullslast,started_at.desc&limit=1"
      ),
    ]);

    const lastRunIso = cachedRunIso || new Date().toISOString();
    return jsonResponse(
      {
        ok: true,
        atualizado_em: lastRunIso,
        janela_dias: days,
        ...(hours ? { janela_horas: hours } : {}),
        escopo,
        uf: uf || null,
        cidades: Array.isArray(rows) ? rows : [],
      },
      {
        request,
        env,
        cacheControl: `public, max-age=300, s-maxage=${ttl}`,
      }
    );
  });
}

async function handleNeighborhoodStats(request, env, ctx, url) {
  const slug = (url.searchParams.get("cidade") || "").trim().toLowerCase();
  if (!slug || !/^[a-z0-9-]+$/.test(slug)) {
    return jsonResponse({ error: "Parâmetro 'cidade' inválido." }, { status: 400, request, env });
  }
  const daysReq = Number(url.searchParams.get("days") || MAX_PUBLIC_DAYS);
  const days = Number.isFinite(daysReq) ? Math.max(1, Math.min(Math.trunc(daysReq), MAX_PUBLIC_DAYS)) : MAX_PUBLIC_DAYS;
  const escopoRaw = (url.searchParams.get("escopo") || "all").trim().toLowerCase();
  const escopo = ["all", "crime", "transito", "evento", "servicos", "clima", "emprego"].includes(escopoRaw) ? escopoRaw : "all";

  const ttl = Number(env.FEED_CACHE_TTL || DEFAULT_FEED_CACHE_TTL);
  return withEdgeCache(request, ctx, ttl, async () => {
    const rows = await sbFetch(env, "/rest/v1/rpc/get_neighborhood_stats", {
      method: "POST",
      body: {
        p_city_slug: slug,
        p_days: days,
        p_escopo: escopo,
      },
    });

    return jsonResponse(
      {
        ok: true,
        cidade: slug,
        janela_dias: days,
        escopo,
        bairros: Array.isArray(rows) ? rows : [],
      },
      {
        request,
        env,
        cacheControl: `public, max-age=300, s-maxage=${ttl}`,
      }
    );
  });
}

async function handleFederalPf(request, env, ctx, url) {
  const daysReq = Number(url.searchParams.get("days") || DEFAULT_PUBLIC_DAYS);
  const days = Number.isFinite(daysReq) ? Math.max(1, Math.min(Math.trunc(daysReq), MAX_PUBLIC_DAYS)) : DEFAULT_PUBLIC_DAYS;
  const sinceIso = new Date(Date.now() - days * 86400000).toISOString();
  const ttl = Number(env.FEED_CACHE_TTL || DEFAULT_FEED_CACHE_TTL);

  return withEdgeCache(request, ctx, ttl, async () => {
    const [rows, lastRunIso] = await Promise.all([
      sbFetch(
        env,
        `/rest/v1/occurrences?select=*&esfera=eq.federal&escopo=eq.crime&data_hora_utc=gte.${encodeURIComponent(sinceIso)}&order=data_hora_utc.desc&limit=200`
      ),
      getCachedLastRunIso(
        env,
        "pf",
        "/rest/v1/ingestion_runs?select=finished_at,started_at&escopo=in.(pf,crime,mixed)&status=in.(ok,partial)&order=finished_at.desc.nullslast,started_at.desc&limit=1"
      ),
    ]);

    const list = (rows || []).map(mapRowToFrontendOccurrence);
    const latestPastIso =
      list
        .map((r) => r.data_hora)
        .find((iso) => {
          const t = Date.parse(iso);
          return Number.isFinite(t) && t <= Date.now() + 60000;
        }) || "";
    return jsonResponse(
      {
        atualizado_em: lastRunIso || latestPastIso || new Date().toISOString(),
        fonte: "Polícia Federal / Nacional",
        escopo: "crime",
        esfera: "federal",
        janela_dias: days,
        ocorrencias: list,
      },
      {
        request,
        env,
        cacheControl: `public, max-age=120, s-maxage=${ttl}`,
      }
    );
  });
}

function sanitizeOccurrenceForDb(raw) {
  if (!raw || typeof raw !== "object") return null;
  const id = String(raw.id || "").trim();
  const titulo = String(raw.titulo || "").trim();
  const dataLocal = String(raw.data_local || raw.data || "").trim();
  if (!id || !titulo || !/^\d{4}-\d{2}-\d{2}$/.test(dataLocal)) return null;

  const escopo = ["crime", "evento", "transito", "servicos", "clima", "emprego"].includes(raw.escopo) ? raw.escopo : "crime";
  const esfera = ["municipal", "estadual", "federal"].includes(raw.esfera) ? raw.esfera : "municipal";
  const precisao = ["rua", "bairro", "cidade"].includes(raw.precisao) ? raw.precisao : "bairro";
  const geoFonte = ["cache", "ibge", "osm", "google", "ssp_oficial", "manual"].includes(raw.geo_fonte)
    ? raw.geo_fonte
    : "manual";
  const origem = ["midia", "nota_policial", "microdado_ssp", "agenda_oficial", "alerta_inmet", "concessionaria", "portal_empregos"].includes(raw.origem)
    ? raw.origem
    : "midia";

  const horaLocal = String(raw.hora_local || raw.hora || "").trim();
  const dataHoraUtc =
    raw.data_hora_utc ||
    raw.data_hora ||
    `${dataLocal}T${/^\d{2}:\d{2}/.test(horaLocal) ? horaLocal.slice(0, 5) : "12:00"}:00-03:00`;

  const lat = raw.lat !== null && raw.lat !== undefined && Number.isFinite(Number(raw.lat)) ? Number(raw.lat) : null;
  const lng = raw.lng !== null && raw.lng !== undefined && Number.isFinite(Number(raw.lng)) ? Number(raw.lng) : null;

  const row = {
    id,
    city_slug: raw.city_slug ? String(raw.city_slug).trim().toLowerCase() : null,
    escopo,
    esfera,
    tipo: String(raw.tipo || "outro").trim().toLowerCase(),
    titulo: titulo.slice(0, 280),
    resumo: raw.resumo || raw.descricao ? String(raw.resumo || raw.descricao).trim().slice(0, 1000) : null,
    data_hora_utc: dataHoraUtc,
    data_local: dataLocal,
    hora_local: /^\d{2}:\d{2}/.test(horaLocal) ? horaLocal.slice(0, 5) : null,
    data_fim_local: raw.data_fim_local || raw.data_fim || null,
    hora_fim_local: raw.hora_fim_local || raw.hora_fim || null,
    cidade_nome: String(raw.cidade_nome || raw.cidade || "").trim() || "Brasil",
    uf: raw.uf ? String(raw.uf).trim().toUpperCase().slice(0, 2) : null,
    local_nome: raw.local_nome ? String(raw.local_nome).trim().slice(0, 180) : null,
    bairro: String(raw.bairro || "").trim().slice(0, 140),
    endereco: String(raw.endereco || "").trim().slice(0, 260),
    lat,
    lng,
    precisao,
    geo_fonte: geoFonte,
    origem,
    gratuito: typeof raw.gratuito === "boolean" ? raw.gratuito : null,
    gravidade: ["fatal", "grave", "leve", "sem_vitimas"].includes(raw.gravidade) ? raw.gravidade : null,
    fonte_principal: String(raw.fonte_principal || raw.fonte || "").trim().slice(0, 140),
    link_principal: String(raw.link_principal || raw.link || "").trim().slice(0, 600),
    dedup_fingerprint: raw.dedup_fingerprint ? String(raw.dedup_fingerprint).trim().slice(0, 128) : null,
    ...(raw.extra_json && typeof raw.extra_json === "object" && !Array.isArray(raw.extra_json)
      ? { extra_json: raw.extra_json }
      : {}),
  };

  return row;
}

async function handleIngest(request, env) {
  const secret = String(env.INGEST_SECRET || "").trim();
  if (!secret) {
    return jsonResponse({ error: "INGEST_SECRET não configurado no Worker." }, { status: 503, request, env });
  }

  const auth = request.headers.get("Authorization") || "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
  if (!timingSafeEqual(token, secret)) {
    return jsonResponse({ error: "Não autorizado." }, { status: 401, request, env });
  }

  let payload;
  try {
    payload = await request.json();
  } catch {
    return jsonResponse({ error: "JSON inválido." }, { status: 400, request, env });
  }

  const rawList = Array.isArray(payload)
    ? payload
    : Array.isArray(payload?.occurrences)
    ? payload.occurrences
    : Array.isArray(payload?.ocorrencias)
    ? payload.ocorrencias
    : [];

  if (!rawList.length) {
    return jsonResponse({ error: "Envie um array 'occurrences' ou 'ocorrencias' não vazio." }, { status: 400, request, env });
  }
  if (rawList.length > 500) {
    return jsonResponse({ error: "Máximo de 500 registros por lote." }, { status: 413, request, env });
  }

  const validRows = [];
  let rejected = 0;
  for (const item of rawList) {
    const clean = sanitizeOccurrenceForDb(item);
    if (clean) validRows.push(clean);
    else rejected++;
  }

  if (!validRows.length) {
    return jsonResponse({ ok: false, upserted: 0, rejected }, { status: 422, request, env });
  }

  await sbFetch(env, "/rest/v1/occurrences?on_conflict=id", {
    method: "POST",
    body: validRows,
    prefer: "resolution=merge-duplicates,return=minimal",
  });

  if (Array.isArray(payload?.occurrence_sources) && payload.occurrence_sources.length) {
    await sbFetch(env, "/rest/v1/occurrence_sources?on_conflict=occurrence_id,link", {
      method: "POST",
      body: payload.occurrence_sources.slice(0, 500),
      prefer: "resolution=ignore-duplicates,return=minimal",
    });
  }

  if (payload?.run && typeof payload.run === "object") {
    await sbFetch(env, "/rest/v1/ingestion_runs", {
      method: "POST",
      body: payload.run,
      prefer: "return=minimal",
    });
  }

  return jsonResponse({ ok: true, upserted: validRows.length, rejected }, { request, env });
}

async function handleStatus(request, env, ctx) {
  return withEdgeCache(request, ctx, 60, async () => {
    const [runs, activeCities, activeSources, degradedSources, googleCalls] = await Promise.all([
      sbFetch(
        env,
        "/rest/v1/ingestion_runs?select=run_id,worker_name,regiao,escopo,status,started_at,finished_at,itens_lidos,itens_llm,novos,duplicados,tokens_groq,tokens_gemini,google_geo_calls&order=started_at.desc&limit=15"
      ),
      sbCount(env, "/rest/v1/cities?select=slug&ativa=eq.true"),
      sbCount(env, "/rest/v1/sources?select=id&ativa=eq.true"),
      sbCount(env, "/rest/v1/sources?select=id&ativa=eq.true&falhas_consecutivas=gte.3"),
      sbFetch(env, "/rest/v1/rpc/get_monthly_google_geo_calls", { method: "POST", body: {} }).catch(() => 0),
    ]);

    return jsonResponse(
      {
        ok: true,
        atualizado_em: new Date().toISOString(),
        cidades_ativas: activeCities,
        fontes_ativas: activeSources,
        fontes_com_falha: degradedSources,
        google_geo_mes: Number(googleCalls || 0),
        google_geo_limite: Number(env.GOOGLE_GEO_MONTHLY_LIMIT || 3500),
        cron_github_ativo: Boolean(env.GITHUB_REPO && env.GITHUB_DISPATCH_TOKEN),
        ultimas_execucoes: Array.isArray(runs) ? runs : [],
      },
      {
        request,
        env,
        cacheControl: "public, max-age=30, s-maxage=60",
      }
    );
  });
}

const TOMTOM_INCIDENTS_URL = "https://api.tomtom.com/traffic/services/5/incidentDetails";
const TOMTOM_FLOW_TILE_URL = "https://api.tomtom.com/traffic/map/4/tile/flow/relative0";
const TRAFFIC_LIVE_CACHE_TTL = 300; // 5 min na borda: 1 req por cidade a cada 5 min

const TOMTOM_ICON_MAP = {
  1: { categoria: "acidente", label: "Acidente" },
  2: { categoria: "alerta", label: "Neblina" },
  3: { categoria: "alerta", label: "Condições perigosas" },
  4: { categoria: "alerta", label: "Chuva na pista" },
  5: { categoria: "alerta", label: "Pista escorregadia" },
  6: { categoria: "congestionamento", label: "Congestionamento" },
  7: { categoria: "interdicao", label: "Faixa interditada" },
  8: { categoria: "interdicao", label: "Via interditada" },
  9: { categoria: "obra", label: "Obras na via" },
  10: { categoria: "alerta", label: "Vento forte" },
  11: { categoria: "alerta", label: "Alagamento na via" },
  14: { categoria: "alerta", label: "Veículo quebrado" },
};

function incidentAnchor(geom) {
  if (!geom || !Array.isArray(geom.coordinates)) return null;
  if (geom.type === "Point" && geom.coordinates.length >= 2) {
    return { lng: Number(geom.coordinates[0]), lat: Number(geom.coordinates[1]) };
  }
  if (geom.type === "LineString" && geom.coordinates.length) {
    const mid = geom.coordinates[Math.floor(geom.coordinates.length / 2)];
    if (Array.isArray(mid) && mid.length >= 2) return { lng: Number(mid[0]), lat: Number(mid[1]) };
  }
  return null;
}

async function handleTrafficLive(request, env, ctx, url) {
  const slug = (url.searchParams.get("cidade") || "").trim().toLowerCase();
  if (!slug || !/^[a-z0-9-]+$/.test(slug)) {
    return jsonResponse({ error: "Parâmetro 'cidade' inválido." }, { status: 400, request, env });
  }
  const key = String(env.TOMTOM_API_KEY || "").trim();
  if (!key) {
    return jsonResponse(
      { ok: true, ativo: false, fonte: "TomTom Traffic", cidade: slug, incidentes: [] },
      { request, env, cacheControl: "public, max-age=300, s-maxage=300" }
    );
  }

  return withEdgeCache(request, ctx, TRAFFIC_LIVE_CACHE_TTL, async () => {
    const cityRows = await sbFetch(
      env,
      `/rest/v1/cities?select=slug,nome,uf,lat,lng,bbox_json&slug=eq.${encodeURIComponent(slug)}&limit=1`
    );
    const city = cityRows?.[0];
    if (!city || city.lat == null || city.lng == null) {
      return jsonResponse({ error: "Cidade não encontrada." }, { status: 404, request, env });
    }
    const lat = Number(city.lat);
    const lng = Number(city.lng);
    const bb = city.bbox_json || {};
    // Caixa urbana compacta (~30 km de raio) para ficar bem dentro do limite da API e manter precisão local
    const pad = 0.24;
    const minLat = Math.max(lat - pad, Number.isFinite(Number(bb.min_lat)) ? Number(bb.min_lat) : lat - pad);
    const maxLat = Math.min(lat + pad, Number.isFinite(Number(bb.max_lat)) ? Number(bb.max_lat) : lat + pad);
    const minLng = Math.max(lng - pad, Number.isFinite(Number(bb.min_lng)) ? Number(bb.min_lng) : lng - pad);
    const maxLng = Math.min(lng + pad, Number.isFinite(Number(bb.max_lng)) ? Number(bb.max_lng) : lng + pad);
    const bbox = `${minLng.toFixed(4)},${minLat.toFixed(4)},${maxLng.toFixed(4)},${maxLat.toFixed(4)}`;

    const fields =
      "{incidents{type,geometry{type,coordinates},properties{id,iconCategory,magnitudeOfDelay,events{description,code},startTime,endTime,from,to,length,delay,roadNumbers}}}";
    const params = new URLSearchParams({
      key,
      bbox,
      fields,
      language: "pt-BR",
      timeValidityFilter: "present",
    });

    let raw = null;
    try {
      const resp = await fetch(`${TOMTOM_INCIDENTS_URL}?${params.toString()}`, {
        headers: { "User-Agent": "RadarBR-Worker/1.0" },
        cf: { cacheTtl: TRAFFIC_LIVE_CACHE_TTL, cacheEverything: true },
      });
      if (resp.ok) raw = await resp.json();
    } catch {
      raw = null;
    }

    const list = (raw?.incidents || [])
      .map((inc) => {
        const p = inc?.properties || {};
        const anchor = incidentAnchor(inc?.geometry);
        if (!anchor || !Number.isFinite(anchor.lat) || !Number.isFinite(anchor.lng)) return null;
        const cat = TOMTOM_ICON_MAP[Number(p.iconCategory)] || { categoria: "alerta", label: "Ocorrência viária" };
        const desc = (p.events || []).map((e) => e?.description).filter(Boolean).join(" · ") || cat.label;
        const delaySec = Number(p.delay) || 0;
        return {
          id: String(p.id || `${anchor.lat.toFixed(4)}-${anchor.lng.toFixed(4)}`),
          categoria: cat.categoria,
          categoria_label: cat.label,
          severidade: Number(p.magnitudeOfDelay) || 0,
          descricao: desc,
          de: p.from || "",
          para: p.to || "",
          rodovias: Array.isArray(p.roadNumbers) ? p.roadNumbers.filter(Boolean).slice(0, 3) : [],
          atraso_min: delaySec >= 60 ? Math.round(delaySec / 60) : 0,
          extensao_m: Math.round(Number(p.length) || 0),
          lat: anchor.lat,
          lng: anchor.lng,
          geometry: inc.geometry,
          inicio: p.startTime || null,
          fim: p.endTime || null,
        };
      })
      .filter(Boolean)
      .sort((a, b) => b.severidade - a.severidade || b.atraso_min - a.atraso_min)
      .slice(0, 80);

    return jsonResponse(
      {
        ok: true,
        ativo: true,
        atualizado_em: new Date().toISOString(),
        fonte: "TomTom Traffic",
        atribuicao: { texto: "Dados de trânsito ao vivo: TomTom", url: "https://www.tomtom.com/" },
        cidade: slug,
        incidentes: list,
      },
      { request, env, cacheControl: `public, max-age=180, s-maxage=${TRAFFIC_LIVE_CACHE_TTL}` }
    );
  });
}

async function handleTrafficTile(request, env, ctx, match) {
  const key = String(env.TOMTOM_API_KEY || "").trim();
  if (!key) return new Response(null, { status: 204, headers: corsHeaders(request, env) });

  const z = Number(match[1]);
  const x = Number(match[2]);
  const y = Number(match[3]);
  const maxCoord = 1 << z;
  if (!Number.isInteger(z) || z < 10 || z > 17 || x < 0 || x >= maxCoord || y < 0 || y >= maxCoord) {
    return new Response(null, { status: 400, headers: corsHeaders(request, env) });
  }

  return withEdgeCache(request, ctx, TRAFFIC_LIVE_CACHE_TTL, async () => {
    const upstream = `${TOMTOM_FLOW_TILE_URL}/${z}/${x}/${y}.png?key=${encodeURIComponent(key)}&thickness=4`;
    const resp = await fetch(upstream, {
      headers: { "User-Agent": "RadarBR-Worker/1.0" },
      cf: { cacheTtl: TRAFFIC_LIVE_CACHE_TTL, cacheEverything: true },
    });
    if (!resp.ok) return new Response(null, { status: 204, headers: corsHeaders(request, env) });
    return new Response(resp.body, {
      status: 200,
      headers: {
        ...corsHeaders(request, env),
        "Content-Type": "image/png",
        "Cache-Control": `public, max-age=180, s-maxage=${TRAFFIC_LIVE_CACHE_TTL}`,
      },
    });
  });
}

async function triggerGithubWorkflow(env, workflowFile) {
  if (!env.GITHUB_REPO || !env.GITHUB_DISPATCH_TOKEN || !workflowFile) return;
  await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${workflowFile}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_DISPATCH_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "RadarBR-Cloudflare-Worker/1.0",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref: env.GITHUB_BRANCH || "master" }),
  });
}

export default {
  async fetch(request, env, ctx) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders(request, env) });
    }

    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";

    try {
      if (request.method === "GET" && (path === "/api/health" || (path === "/" && !env.ASSETS))) {
        return await handleHealth(request, env);
      }
      if (request.method === "GET" && path === "/api/status") {
        return await handleStatus(request, env, ctx);
      }
      if (request.method === "GET" && path === "/api/cities") {
        return await handleCities(request, env, ctx, url);
      }
      if (request.method === "GET" && path === "/api/overview") {
        return await handleOverview(request, env, ctx, url);
      }
      if (request.method === "GET" && path === "/api/stats") {
        return await handleNeighborhoodStats(request, env, ctx, url);
      }
      if (request.method === "GET" && path === "/api/city-geo") {
        return await handleCityGeo(request, env, ctx, (url.searchParams.get("cidade") || "").trim().toLowerCase());
      }
      if (request.method === "GET" && path === "/api/feed") {
        return await handleFeed(request, env, ctx, url);
      }
      if (request.method === "GET" && path === "/api/pf") {
        return await handleFederalPf(request, env, ctx, url);
      }
      if (request.method === "GET" && path === "/api/weather") {
        return await handleWeather(request, env, ctx, url);
      }
      if (request.method === "GET" && path === "/api/traffic-live") {
        return await handleTrafficLive(request, env, ctx, url);
      }
      const tileMatch = request.method === "GET" && path.match(/^\/api\/traffic-tile\/(\d+)\/(\d+)\/(\d+)\.png$/);
      if (tileMatch) {
        return await handleTrafficTile(request, env, ctx, tileMatch);
      }
      if (request.method === "POST" && path === "/api/ingest") {
        return await handleIngest(request, env);
      }

      if (!path.startsWith("/api/") && env.ASSETS) {
        return env.ASSETS.fetch(request);
      }

      return jsonResponse({ error: "Rota não encontrada." }, { status: 404, request, env });
    } catch (err) {
      return jsonResponse(
        { error: "Erro interno no RadarBR Worker.", detail: err?.message || String(err) },
        { status: 500, request, env }
      );
    }
  },

  async scheduled(controller, env, ctx) {
    // Disparo pontual de workflows no GitHub Actions (no-op seguro se token não configurado)
    if (!env.GITHUB_REPO || !env.GITHUB_DISPATCH_TOKEN) return;
    const crimesWf = env.GITHUB_WORKFLOW_CRIMES || "ingest-crimes-hourly.yml";
    ctx.waitUntil(triggerGithubWorkflow(env, crimesWf));

    const utcHour = new Date(controller.scheduledTime || Date.now()).getUTCHours();
    if (utcHour === 10 || utcHour === 21) {
      const eventsWf = env.GITHUB_WORKFLOW_EVENTS || "ingest-events-daily.yml";
      ctx.waitUntil(triggerGithubWorkflow(env, eventsWf));
    }
    if (utcHour === 11 || utcHour === 22) {
      const jobsWf = env.GITHUB_WORKFLOW_JOBS || "ingest-jobs-daily.yml";
      ctx.waitUntil(triggerGithubWorkflow(env, jobsWf));
    }
    // Previsão do tempo a cada 6h, ~1h após as rodadas dos modelos (00/06/12/18 UTC)
    if (utcHour % 6 === 1) {
      const weatherWf = env.GITHUB_WORKFLOW_WEATHER || "weather-forecast-6h.yml";
      ctx.waitUntil(triggerGithubWorkflow(env, weatherWf));
    }
  },
};
