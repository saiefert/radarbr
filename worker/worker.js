/**
 * RadarBR — Cloudflare Worker API & Edge Cache
 *
 * Responsabilidades:
 *  - Proteger a base privada no Supabase (RLS fechado p/ anon; Worker usa service_role).
 *  - Servir /api/cities, /api/city-geo, /api/feed (janela pública máx. 30 dias + eventos ativos)
 *    e /api/pf com Edge Cache (caches.default), mantendo o egress do Supabase próximo de zero.
 *  - Expor POST /api/ingest autenticado por INGEST_SECRET para robôs locais e GitHub Actions.
 *  - Opcional: Cron Trigger (`scheduled`) para disparar GitHub Actions pontualmente via webhook.
 */

const MAX_PUBLIC_DAYS = 90;
const DEFAULT_PUBLIC_DAYS = 30;
const DEFAULT_FEED_CACHE_TTL = 300; // 5 min na edge
const DEFAULT_META_CACHE_TTL = 1800; // 30 min para cidades/bairros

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
        `/rest/v1/neighborhoods?select=nome_normalizado,nome_exibicao,lat,lng,polygon_json&city_slug=eq.${encodeURIComponent(slug)}&limit=2000`
      ).catch(() =>
        sbFetch(
          env,
          `/rest/v1/neighborhoods?select=nome_normalizado,nome_exibicao,lat,lng&city_slug=eq.${encodeURIComponent(slug)}&limit=2000`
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

async function handleFeed(request, env, ctx, url) {
  const slug = (url.searchParams.get("cidade") || "").trim().toLowerCase();
  const escopoRaw = (url.searchParams.get("escopo") || "crime").trim().toLowerCase();
  const escopo = ["crime", "evento", "transito", "servicos", "clima"].includes(escopoRaw) ? escopoRaw : "crime";
  const daysReq = Number(url.searchParams.get("days") || DEFAULT_PUBLIC_DAYS);
  const days = Number.isFinite(daysReq) ? Math.max(1, Math.min(Math.trunc(daysReq), MAX_PUBLIC_DAYS)) : DEFAULT_PUBLIC_DAYS;
  const limitReq = Number(url.searchParams.get("limit") || 500);
  const limit = Number.isFinite(limitReq) ? Math.max(1, Math.min(Math.trunc(limitReq), 1000)) : 500;

  if (!slug || !/^[a-z0-9-]+$/.test(slug)) {
    return jsonResponse({ error: "Parâmetro 'cidade' inválido." }, { status: 400, request, env });
  }

  const ttl = Number(env.FEED_CACHE_TTL || DEFAULT_FEED_CACHE_TTL);
  return withEdgeCache(request, ctx, ttl, async () => {
    const rows = await sbFetch(env, "/rest/v1/rpc/get_public_feed", {
      method: "POST",
      body: {
        p_city_slug: slug,
        p_escopo: escopo,
        p_days: days,
        p_limit: limit,
      },
    });

    const list = (rows || []).map(mapRowToFrontendOccurrence);
    const latestIso =
      (rows || [])
        .map((r) => r.data_hora_utc)
        .filter(Boolean)
        .sort()
        .reverse()[0] || new Date().toISOString();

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
  const escopoRaw = (url.searchParams.get("escopo") || "all").trim().toLowerCase();
  const escopo = ["all", "crime", "transito", "evento", "servicos", "clima"].includes(escopoRaw) ? escopoRaw : "all";
  const uf = (url.searchParams.get("uf") || "").trim().toUpperCase().replace(/[^A-Z]/g, "").slice(0, 2);

  return withEdgeCache(request, ctx, 600, async () => {
    const rows = await sbFetch(env, "/rest/v1/rpc/get_national_overview", {
      method: "POST",
      body: {
        p_days: days,
        p_escopo: escopo,
        p_uf: uf || null,
      },
    });

    return jsonResponse(
      {
        ok: true,
        atualizado_em: new Date().toISOString(),
        janela_dias: days,
        escopo,
        uf: uf || null,
        cidades: Array.isArray(rows) ? rows : [],
      },
      {
        request,
        env,
        cacheControl: "public, max-age=180, s-maxage=600",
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
  const escopo = ["all", "crime", "transito", "evento", "servicos", "clima"].includes(escopoRaw) ? escopoRaw : "all";

  return withEdgeCache(request, ctx, 600, async () => {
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
        cacheControl: "public, max-age=180, s-maxage=600",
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
    const rows = await sbFetch(
      env,
      `/rest/v1/occurrences?select=*&esfera=eq.federal&escopo=eq.crime&data_hora_utc=gte.${encodeURIComponent(sinceIso)}&order=data_hora_utc.desc&limit=200`
    );

    const list = (rows || []).map(mapRowToFrontendOccurrence);
    return jsonResponse(
      {
        atualizado_em: list[0]?.data_hora || new Date().toISOString(),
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

  const escopo = ["crime", "evento", "transito", "servicos", "clima"].includes(raw.escopo) ? raw.escopo : "crime";
  const esfera = ["municipal", "estadual", "federal"].includes(raw.esfera) ? raw.esfera : "municipal";
  const precisao = ["rua", "bairro", "cidade"].includes(raw.precisao) ? raw.precisao : "bairro";
  const geoFonte = ["cache", "ibge", "osm", "google", "ssp_oficial", "manual"].includes(raw.geo_fonte)
    ? raw.geo_fonte
    : "manual";
  const origem = ["midia", "nota_policial", "microdado_ssp", "agenda_oficial", "alerta_inmet", "concessionaria"].includes(raw.origem)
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
    const [runs, cities, sources, googleCalls] = await Promise.all([
      sbFetch(
        env,
        "/rest/v1/ingestion_runs?select=run_id,worker_name,regiao,escopo,status,started_at,finished_at,itens_lidos,itens_llm,novos,duplicados,tokens_groq,tokens_gemini,google_geo_calls&order=started_at.desc&limit=15"
      ),
      sbFetch(env, "/rest/v1/cities?select=slug&ativa=eq.true&limit=6000"),
      sbFetch(env, "/rest/v1/sources?select=id,ativa,falhas_consecutivas&limit=1000"),
      sbFetch(env, "/rest/v1/rpc/get_monthly_google_geo_calls", { method: "POST", body: {} }).catch(() => 0),
    ]);

    const activeSources = (sources || []).filter((s) => s.ativa).length;
    const degradedSources = (sources || []).filter((s) => s.ativa && Number(s.falhas_consecutivas || 0) >= 3).length;

    return jsonResponse(
      {
        ok: true,
        atualizado_em: new Date().toISOString(),
        cidades_ativas: (cities || []).length,
        fontes_ativas: activeSources,
        fontes_com_falha: degradedSources,
        google_geo_mes: Number(googleCalls || 0),
        google_geo_limite: 8500,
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
  },
};
