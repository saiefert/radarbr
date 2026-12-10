-- ============================================================================
-- RadarBR — Schema Privado (Supabase / PostgreSQL + PostGIS)
-- ============================================================================
-- Arquitetura:
--   - Repositório GitHub: público (portfólio open-source)
--   - Banco Supabase: 100% PRIVADO (RLS ativado sem políticas para `anon`)
--   - Entrega pública: via Cloudflare Worker (`worker/worker.js`) com Edge Cache
--     expondo últimos 30 dias (crimes/trânsito) + eventos ativos/futuros.
--   - Coleta: GitHub Actions (Python) + Robôs locais autenticados por service_role
--     ou POST /api/ingest.
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ----------------------------------------------------------------------------
-- 1. CIDADES (Escala nacional: todos os 5.570 municípios do IBGE)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.cities (
  slug              TEXT PRIMARY KEY,
  codigo_ibge       CHAR(7),
  nome              TEXT NOT NULL,
  uf                CHAR(2) NOT NULL,
  regiao            TEXT NOT NULL CHECK (regiao IN ('norte', 'nordeste', 'centro-oeste', 'sudeste', 'sul')),
  rotulo            TEXT NOT NULL,
  capital           BOOLEAN NOT NULL DEFAULT FALSE,
  populacao         INTEGER NOT NULL DEFAULT 0,
  prioridade_coleta SMALLINT NOT NULL DEFAULT 3, -- 1=Capital, 2=Polo/Populosa, 3=Demais municípios
  lat               DOUBLE PRECISION NOT NULL,
  lng               DOUBLE PRECISION NOT NULL,
  zoom              SMALLINT NOT NULL DEFAULT 12,
  timezone          TEXT NOT NULL DEFAULT 'America/Sao_Paulo',
  bbox_json         JSONB, -- {"min_lat": ..., "max_lat": ..., "min_lng": ..., "max_lng": ...}
  ativa             BOOLEAN NOT NULL DEFAULT TRUE,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.cities ADD COLUMN IF NOT EXISTS codigo_ibge CHAR(7);
ALTER TABLE public.cities ADD COLUMN IF NOT EXISTS populacao INTEGER NOT NULL DEFAULT 0;
ALTER TABLE public.cities ADD COLUMN IF NOT EXISTS prioridade_coleta SMALLINT NOT NULL DEFAULT 3;

CREATE UNIQUE INDEX IF NOT EXISTS idx_cities_codigo_ibge ON public.cities (codigo_ibge) WHERE codigo_ibge IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_cities_ativa_uf ON public.cities (ativa, uf);
CREATE INDEX IF NOT EXISTS idx_cities_regiao ON public.cities (regiao) WHERE ativa = TRUE;
CREATE INDEX IF NOT EXISTS idx_cities_priority_pop ON public.cities (ativa, capital DESC, populacao DESC);

-- ----------------------------------------------------------------------------
-- 2. BAIRROS (Dicionário IBGE/OSM para geocodificação gratuita Camada 2)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.neighborhoods (
  id                BIGSERIAL PRIMARY KEY,
  city_slug         TEXT NOT NULL REFERENCES public.cities(slug) ON DELETE CASCADE,
  nome_normalizado  TEXT NOT NULL,
  nome_exibicao     TEXT NOT NULL,
  lat               DOUBLE PRECISION NOT NULL,
  lng               DOUBLE PRECISION NOT NULL,
  aliases           TEXT[] NOT NULL DEFAULT '{}',
  polygon_json      JSONB, -- GeoJSON simplificado (Polygon/MultiPolygon) do IBGE Censo 2022
  fonte             TEXT NOT NULL DEFAULT 'cidade_json',
  created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (city_slug, nome_normalizado)
);

ALTER TABLE public.neighborhoods ADD COLUMN IF NOT EXISTS polygon_json JSONB;

CREATE INDEX IF NOT EXISTS idx_neighborhoods_city ON public.neighborhoods (city_slug);

-- ----------------------------------------------------------------------------
-- 3. FONTES DE COLETA (Portais locais, PC, PM, SSP, PF, PRF, Cultura, Esporte)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.sources (
  id                    BIGSERIAL PRIMARY KEY,
  city_slug             TEXT REFERENCES public.cities(slug) ON DELETE CASCADE, -- NULL para fontes nacionais (PF/PRF)
  nome                  TEXT NOT NULL,
  escopo                TEXT NOT NULL CHECK (escopo IN ('local', 'pc', 'pm', 'ssp', 'pf', 'prf', 'cultura', 'esporte', 'prefeitura', 'energia', 'agua', 'defesa_civil', 'obras', 'emprego')),
  tipo_coleta           TEXT NOT NULL CHECK (tipo_coleta IN ('rss', 'gnews_rss', 'html', 'ckan', 'xlsx', 'csv', 'json_api', 'playwright')),
  url                   TEXT NOT NULL,
  config_json           JSONB NOT NULL DEFAULT '{}'::jsonb,
  ativa                 BOOLEAN NOT NULL DEFAULT TRUE,
  etag                  TEXT,
  last_modified         TEXT,
  ultimo_sucesso_em     TIMESTAMPTZ,
  ultimo_erro           TEXT,
  falhas_consecutivas   INTEGER NOT NULL DEFAULT 0,
  created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (url)
);

CREATE INDEX IF NOT EXISTS idx_sources_city_ativa ON public.sources (city_slug, ativa);
CREATE INDEX IF NOT EXISTS idx_sources_escopo ON public.sources (escopo) WHERE ativa = TRUE;

-- ----------------------------------------------------------------------------
-- 4. OCORRÊNCIAS UNIFICADAS (Crimes + Operações PC/PM/PF + Eventos + Trânsito)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.occurrences (
  id                TEXT PRIMARY KEY, -- Slug estável ou UUID
  city_slug         TEXT REFERENCES public.cities(slug) ON DELETE SET NULL, -- Pode ser NULL se operação PF abranger o Brasil inteiro
  escopo            TEXT NOT NULL DEFAULT 'crime' CHECK (escopo IN ('crime', 'evento', 'transito', 'servicos', 'clima', 'emprego')),
  esfera            TEXT NOT NULL DEFAULT 'municipal' CHECK (esfera IN ('municipal', 'estadual', 'federal')),
  tipo              TEXT NOT NULL, -- Categorias de crime, evento (show_musica, teatro_standup, esporte_corrida, festival_feira, ...) ou trânsito
  titulo            TEXT NOT NULL,
  resumo            TEXT,

  -- Temporalidade (crimes são pontuais; eventos podem ter período data_local..data_fim_local)
  data_hora_utc     TIMESTAMPTZ NOT NULL,
  data_local        DATE NOT NULL,
  hora_local        TEXT, -- HH:MM
  data_fim_local    DATE, -- Opcional: fim de festivais/exposições (ex.: Maringá Encantada)
  hora_fim_local    TEXT, -- HH:MM

  -- Localização e precisão
  cidade_nome       TEXT NOT NULL,
  uf                CHAR(2),
  local_nome        TEXT, -- Ex.: "Parque do Ingá", "Sesc Morada dos Baís", "Av. Afonso Pena"
  bairro            TEXT NOT NULL DEFAULT '',
  endereco          TEXT NOT NULL DEFAULT '',
  lat               DOUBLE PRECISION,
  lng               DOUBLE PRECISION,
  geom              GEOGRAPHY(Point, 4326),
  precisao          TEXT NOT NULL DEFAULT 'bairro' CHECK (precisao IN ('rua', 'bairro', 'cidade')),
  geo_fonte         TEXT NOT NULL DEFAULT 'manual' CHECK (geo_fonte IN ('cache', 'ibge', 'osm', 'google', 'ssp_oficial', 'manual')),

  -- Metadados e procedência
  origem            TEXT NOT NULL DEFAULT 'midia' CHECK (origem IN ('midia', 'nota_policial', 'microdado_ssp', 'agenda_oficial', 'alerta_inmet', 'concessionaria', 'portal_empregos')),
  gratuito          BOOLEAN, -- Relevante para escopo='evento'
  gravidade         TEXT CHECK (gravidade IS NULL OR gravidade IN ('fatal', 'grave', 'leve', 'sem_vitimas')), -- Relevante para escopo='transito'
  fonte_principal   TEXT NOT NULL DEFAULT '',
  link_principal    TEXT NOT NULL DEFAULT '',
  dedup_fingerprint TEXT, -- Hash espaço-temporal/textual para evitar duplicatas
  extra_json        JSONB NOT NULL DEFAULT '{}'::jsonb,

  created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Índices para consultas rápidas do Worker (janela 30 dias + eventos em cartaz + PF)
CREATE INDEX IF NOT EXISTS idx_occ_city_escopo_dt
  ON public.occurrences (city_slug, escopo, data_hora_utc DESC);

-- Consultas nacionais por janela de tempo (get_national_overview, cluster_incidents --full):
-- sem este índice, Postgres fazia sequential scan na tabela inteira até estourar statement_timeout (57014).
CREATE INDEX IF NOT EXISTS idx_occ_dt_escopo
  ON public.occurrences (data_hora_utc DESC, escopo)
  WHERE city_slug IS NOT NULL;

-- Descoberta rápida de cidades/escopos com novidades nas últimas N horas (cluster_incidents incremental)
CREATE INDEX IF NOT EXISTS idx_occ_created_at_recent
  ON public.occurrences (created_at DESC)
  WHERE city_slug IS NOT NULL;

-- Ocorrência que atinge vários bairros (corte de água/luz, interdição): a lista de bairros afetados e, quando a
-- fonte oficial traz, o desenho da área (GeoJSON simplificado). O filtro de bairro do site considera todos.
ALTER TABLE public.occurrences ADD COLUMN IF NOT EXISTS bairros_afetados TEXT[] NOT NULL DEFAULT '{}';
ALTER TABLE public.occurrences ADD COLUMN IF NOT EXISTS area_json JSONB;

CREATE INDEX IF NOT EXISTS idx_occ_eventos_ativos
  ON public.occurrences (city_slug, data_fim_local, data_local)
  WHERE escopo = 'evento';

CREATE INDEX IF NOT EXISTS idx_occ_empregos_ativos
  ON public.occurrences (city_slug, data_fim_local, data_hora_utc DESC)
  WHERE escopo = 'emprego';

CREATE INDEX IF NOT EXISTS idx_occ_federal_dt
  ON public.occurrences (data_hora_utc DESC)
  WHERE esfera = 'federal';

-- Operações/ocorrências federais de crime (ingest-federal-pf e Worker /api/pf):
-- alertas do INMET também gravam esfera='federal' (escopo='clima', ~88% do volume), então
-- filtrar escopo='crime' no índice parcial evita ler milhares de alertas climáticos e estourar timeout (57014).
CREATE INDEX IF NOT EXISTS idx_occ_federal_crime_dt
  ON public.occurrences (data_hora_utc DESC, id)
  WHERE esfera = 'federal' AND escopo = 'crime';

CREATE INDEX IF NOT EXISTS idx_occ_dedup_fp
  ON public.occurrences (city_slug, escopo, dedup_fingerprint)
  WHERE dedup_fingerprint IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_occ_geom_gist
  ON public.occurrences USING GIST (geom);

-- Trigger automático: mantém geom (PostGIS) e updated_at sincronizados
CREATE OR REPLACE FUNCTION public.radarbr_sync_occurrence_fields()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
  NEW.updated_at := NOW();
  IF NEW.lat IS NOT NULL AND NEW.lng IS NOT NULL AND NEW.lat <> 0 AND NEW.lng <> 0 THEN
    NEW.geom := ST_SetSRID(ST_MakePoint(NEW.lng, NEW.lat), 4326)::geography;
  ELSE
    NEW.geom := NULL;
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_radarbr_sync_occurrence_fields ON public.occurrences;
CREATE TRIGGER trg_radarbr_sync_occurrence_fields
  BEFORE INSERT OR UPDATE ON public.occurrences
  FOR EACH ROW
  EXECUTE FUNCTION public.radarbr_sync_occurrence_fields();

-- ----------------------------------------------------------------------------
-- 5. FONTES ADICIONAIS POR OCORRÊNCIA (Agrupamento Multi-Fonte)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.occurrence_sources (
  id              BIGSERIAL PRIMARY KEY,
  occurrence_id   TEXT NOT NULL REFERENCES public.occurrences(id) ON DELETE CASCADE,
  fonte           TEXT NOT NULL,
  link            TEXT NOT NULL,
  origem          TEXT NOT NULL DEFAULT 'midia',
  publicado_em    TIMESTAMPTZ,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (occurrence_id, link)
);

CREATE INDEX IF NOT EXISTS idx_occ_sources_occ ON public.occurrence_sources (occurrence_id);
CREATE INDEX IF NOT EXISTS idx_occ_sources_created_at ON public.occurrence_sources (created_at DESC);

-- Título de cada matéria agrupada (popup lista "Fonte — título — Ver matéria")
ALTER TABLE public.occurrence_sources ADD COLUMN IF NOT EXISTS titulo TEXT;

-- ----------------------------------------------------------------------------
-- 5b. AGRUPAMENTO DE CASOS (resolução de entidades: várias matérias -> um caso)
-- ----------------------------------------------------------------------------
-- Auditoria e REVERSÃO: cada fusão guarda a linha removida inteira (snapshot_json) e as fontes dela.
CREATE TABLE IF NOT EXISTS public.occurrence_merges (
  id              BIGSERIAL PRIMARY KEY,
  canonical_id    TEXT NOT NULL,
  merged_id       TEXT NOT NULL,
  metodo          TEXT NOT NULL CHECK (metodo IN ('llm', 'heuristica', 'manual')),
  confianca       REAL,
  motivo          TEXT,
  snapshot_json   JSONB NOT NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_occ_merges_canonical ON public.occurrence_merges (canonical_id);

-- ----------------------------------------------------------------------------
-- 5c. PLACAR DAS FONTES (aproveitamento de cada feed segundo a LLM)
-- ----------------------------------------------------------------------------
-- Por fonte e por dia: quantas matérias a LLM avaliou e quantas julgou relevantes. Feed com aproveitamento
-- baixo (veículo nacional, portal que replica política e notícias de outras cidades) é pausado sozinho pela
-- coleta, com o motivo em sources.config_json.pausa_auto.
CREATE TABLE IF NOT EXISTS public.source_daily_stats (
  source_id   BIGINT  NOT NULL REFERENCES public.sources(id) ON DELETE CASCADE,
  dia         DATE    NOT NULL DEFAULT CURRENT_DATE,
  avaliados   INTEGER NOT NULL DEFAULT 0 CHECK (avaliados >= 0),
  relevantes  INTEGER NOT NULL DEFAULT 0 CHECK (relevantes >= 0),
  PRIMARY KEY (source_id, dia)
);

-- Soma os contadores de uma execução e devolve o total dos últimos p_days dias das mesmas fontes.
-- Uma chamada por execução; a soma é atômica (fatias em paralelo não perdem contagem).
CREATE OR REPLACE FUNCTION public.bump_source_stats(p_rows JSONB, p_days INTEGER DEFAULT 7)
RETURNS TABLE (source_id BIGINT, avaliados INTEGER, relevantes INTEGER)
LANGUAGE plpgsql
AS $$
#variable_conflict use_column
BEGIN
  INSERT INTO public.source_daily_stats AS s (source_id, dia, avaliados, relevantes)
  SELECT (r->>'source_id')::BIGINT, CURRENT_DATE,
         GREATEST(0, COALESCE((r->>'avaliados')::INTEGER, 0)),
         GREATEST(0, COALESCE((r->>'relevantes')::INTEGER, 0))
  FROM jsonb_array_elements(p_rows) AS r
  ON CONFLICT (source_id, dia) DO UPDATE
    SET avaliados = s.avaliados + EXCLUDED.avaliados,
        relevantes = s.relevantes + EXCLUDED.relevantes;

  DELETE FROM public.source_daily_stats WHERE dia < CURRENT_DATE - 90;

  RETURN QUERY
  SELECT d.source_id, SUM(d.avaliados)::INTEGER, SUM(d.relevantes)::INTEGER
  FROM public.source_daily_stats AS d
  WHERE d.source_id IN (SELECT (r->>'source_id')::BIGINT FROM jsonb_array_elements(p_rows) AS r)
    AND d.dia > CURRENT_DATE - GREATEST(1, LEAST(p_days, 60))
  GROUP BY d.source_id;
END;
$$;

-- ----------------------------------------------------------------------------
-- 6. CACHE DE GEOCODIFICAÇÃO (Camada 1 — economiza 60–85% da cota Google)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.geocode_cache (
  query_hash        TEXT PRIMARY KEY, -- SHA-256 de "city_slug|bairro_norm|endereco_norm"
  city_slug         TEXT NOT NULL REFERENCES public.cities(slug) ON DELETE CASCADE,
  query_normalizada TEXT NOT NULL,
  lat               DOUBLE PRECISION NOT NULL,
  lng               DOUBLE PRECISION NOT NULL,
  precisao          TEXT NOT NULL CHECK (precisao IN ('rua', 'bairro', 'cidade')),
  provider          TEXT NOT NULL CHECK (provider IN ('ibge', 'osm', 'google', 'manual')),
  location_type     TEXT, -- Ex.: ROOFTOP, RANGE_INTERPOLATED, GEOMETRIC_CENTER, APPROXIMATE, PLACES_PRO, NOT_FOUND
  endereco_formatado TEXT, -- Endereço retornado pelo Places/Geocoding para reuso sem nova chamada
  hits              INTEGER NOT NULL DEFAULT 1,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.geocode_cache ADD COLUMN IF NOT EXISTS endereco_formatado TEXT;

CREATE INDEX IF NOT EXISTS idx_geocode_cache_city ON public.geocode_cache (city_slug);
CREATE INDEX IF NOT EXISTS idx_geocode_cache_provider_month ON public.geocode_cache (provider, created_at DESC);

-- ----------------------------------------------------------------------------
-- 7. TELEMETRIA DAS EXECUÇÕES DOS WORKERS (Observabilidade & Controle de Cotas)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.ingestion_runs (
  run_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  worker_name       TEXT NOT NULL, -- Ex.: "gha-crimes-sudeste", "gha-eventos-all", "local-bot-pc"
  regiao            TEXT,
  escopo            TEXT NOT NULL DEFAULT 'crime' CHECK (escopo IN ('crime', 'evento', 'transito', 'servicos', 'clima', 'emprego', 'pf', 'ssp', 'mixed')),
  status            TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'partial', 'error')),
  started_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  finished_at       TIMESTAMPTZ,
  itens_lidos       INTEGER NOT NULL DEFAULT 0,
  itens_llm         INTEGER NOT NULL DEFAULT 0,
  novos             INTEGER NOT NULL DEFAULT 0,
  duplicados        INTEGER NOT NULL DEFAULT 0,
  tokens_groq       INTEGER NOT NULL DEFAULT 0,
  tokens_gemini     INTEGER NOT NULL DEFAULT 0,
  tokens_workers_ai INTEGER NOT NULL DEFAULT 0,
  google_geo_calls  INTEGER NOT NULL DEFAULT 0,
  erros_json        JSONB NOT NULL DEFAULT '[]'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_ingestion_runs_started ON public.ingestion_runs (started_at DESC);
CREATE INDEX IF NOT EXISTS idx_ingestion_runs_escopo_finished
  ON public.ingestion_runs (escopo, finished_at DESC NULLS LAST, started_at DESC)
  WHERE status IN ('ok', 'partial');

-- Workers AI (Cloudflare) como provedor: entra no orçamento diário de tokens (projetos já existentes)
ALTER TABLE public.ingestion_runs ADD COLUMN IF NOT EXISTS tokens_workers_ai INTEGER NOT NULL DEFAULT 0;

-- ----------------------------------------------------------------------------
-- 7b. PREVISÃO DO TEMPO (Open-Meteo, CC BY 4.0) — snapshots a cada 6 horas
-- ----------------------------------------------------------------------------
-- Formato híbrido: a PREVISÃO (períodos + próximos dias) é gravada aqui a cada 6h para as cidades
-- monitoradas, mantendo histórico (previsão x realizado). O TEMPO ATUAL é buscado ao vivo pelo Worker
-- com cache de 30 min na edge e não é gravado.
CREATE TABLE IF NOT EXISTS public.weather_forecasts (
  city_slug       TEXT NOT NULL REFERENCES public.cities(slug) ON DELETE CASCADE,
  gerado_em       TIMESTAMPTZ NOT NULL,              -- slot de 6h (00/06/12/18 UTC) da coleta
  fonte           TEXT NOT NULL DEFAULT 'open-meteo',
  timezone        TEXT,
  periodos_json   JSONB NOT NULL DEFAULT '[]'::jsonb, -- madrugada/manhã/tarde/noite das próximas 48h
  diario_json     JSONB NOT NULL DEFAULT '[]'::jsonb, -- próximos 7 dias
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (city_slug, gerado_em)
);

CREATE INDEX IF NOT EXISTS idx_weather_city_latest ON public.weather_forecasts (city_slug, gerado_em DESC);

-- Migração idempotente de CHECK constraints para projetos Supabase existentes (Entrega C + Empregos)
DO $$
BEGIN
  ALTER TABLE public.sources DROP CONSTRAINT IF EXISTS sources_escopo_check;
  ALTER TABLE public.sources ADD CONSTRAINT sources_escopo_check
    CHECK (escopo IN ('local', 'pc', 'pm', 'ssp', 'pf', 'prf', 'cultura', 'esporte', 'prefeitura', 'energia', 'agua', 'defesa_civil', 'obras', 'emprego'));

  ALTER TABLE public.occurrences DROP CONSTRAINT IF EXISTS occurrences_escopo_check;
  ALTER TABLE public.occurrences ADD CONSTRAINT occurrences_escopo_check
    CHECK (escopo IN ('crime', 'evento', 'transito', 'servicos', 'clima', 'emprego'));

  ALTER TABLE public.occurrences DROP CONSTRAINT IF EXISTS occurrences_origem_check;
  ALTER TABLE public.occurrences ADD CONSTRAINT occurrences_origem_check
    CHECK (origem IN ('midia', 'nota_policial', 'microdado_ssp', 'agenda_oficial', 'alerta_inmet', 'concessionaria', 'portal_empregos'));

  ALTER TABLE public.ingestion_runs DROP CONSTRAINT IF EXISTS ingestion_runs_escopo_check;
  ALTER TABLE public.ingestion_runs ADD CONSTRAINT ingestion_runs_escopo_check
    CHECK (escopo IN ('crime', 'evento', 'transito', 'servicos', 'clima', 'emprego', 'pf', 'ssp', 'mixed'));
END $$;

-- ----------------------------------------------------------------------------
-- 8. FUNÇÕES AUXILIARES (Cota Google + Feed 90d + Overview Nacional + Stats)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.get_monthly_google_geo_calls()
RETURNS INTEGER
LANGUAGE sql
STABLE
SECURITY DEFINER
AS $$
  SELECT COALESCE(SUM(google_geo_calls), 0)::INTEGER
  FROM public.ingestion_runs
  WHERE started_at >= date_trunc('month', NOW() AT TIME ZONE 'UTC');
$$;

-- Soma de tokens das últimas 24h no banco (1 linha em vez de baixar centenas de linhas 17x/hora)
CREATE OR REPLACE FUNCTION public.get_tokens_used_last_24h()
RETURNS TABLE (
  tokens_groq       BIGINT,
  tokens_gemini     BIGINT,
  tokens_workers_ai BIGINT
)
LANGUAGE sql
STABLE
SECURITY DEFINER
AS $$
  SELECT
    COALESCE(SUM(r.tokens_groq), 0)::BIGINT       AS tokens_groq,
    COALESCE(SUM(r.tokens_gemini), 0)::BIGINT     AS tokens_gemini,
    COALESCE(SUM(r.tokens_workers_ai), 0)::BIGINT AS tokens_workers_ai
  FROM public.ingestion_runs r
  WHERE r.started_at >= NOW() - INTERVAL '24 hours';
$$;

-- Atualiza dezenas/centenas de fontes em UMA única chamada RPC (substitui centenas de PATCHs individuais/hora
-- que inflavam Log Ingestion e WAL no Supabase).
CREATE OR REPLACE FUNCTION public.batch_update_sources(p_rows JSONB)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
  updated_count INTEGER := 0;
BEGIN
  UPDATE public.sources s
  SET
    etag                = CASE WHEN (r ? 'etag') THEN NULLIF(r->>'etag', '') ELSE s.etag END,
    last_modified       = CASE WHEN (r ? 'last_modified') THEN NULLIF(r->>'last_modified', '') ELSE s.last_modified END,
    ultimo_sucesso_em   = CASE WHEN (r ? 'ultimo_sucesso_em') THEN NULLIF(r->>'ultimo_sucesso_em', '')::TIMESTAMPTZ ELSE s.ultimo_sucesso_em END,
    ultimo_erro         = CASE WHEN (r ? 'ultimo_erro') THEN NULLIF(r->>'ultimo_erro', '') ELSE s.ultimo_erro END,
    falhas_consecutivas = CASE WHEN (r ? 'falhas_consecutivas') THEN COALESCE((r->>'falhas_consecutivas')::INTEGER, 0) ELSE s.falhas_consecutivas END,
    updated_at          = COALESCE(NULLIF(r->>'updated_at', '')::TIMESTAMPTZ, NOW())
  FROM jsonb_array_elements(p_rows) AS r
  WHERE s.id = (r->>'id')::BIGINT;

  GET DIAGNOSTICS updated_count = ROW_COUNT;
  RETURN updated_count;
END;
$$;

-- Retorno ganhou fontes_json (Entrega C) e bairros_afetados/area_json: Postgres exige DROP antes de mudar o retorno
DROP FUNCTION IF EXISTS public.get_public_feed(TEXT, TEXT, INTEGER, INTEGER);

CREATE OR REPLACE FUNCTION public.get_public_feed(
  p_city_slug TEXT,
  p_escopo TEXT DEFAULT 'crime',
  p_days INTEGER DEFAULT 30,
  p_limit INTEGER DEFAULT 500
)
RETURNS TABLE (
  id                TEXT,
  city_slug         TEXT,
  escopo            TEXT,
  esfera            TEXT,
  tipo              TEXT,
  titulo            TEXT,
  resumo            TEXT,
  data_hora_utc     TIMESTAMPTZ,
  data_local        DATE,
  hora_local        TEXT,
  data_fim_local    DATE,
  hora_fim_local    TEXT,
  cidade_nome       TEXT,
  uf                CHAR(2),
  local_nome        TEXT,
  bairro            TEXT,
  endereco          TEXT,
  lat               DOUBLE PRECISION,
  lng               DOUBLE PRECISION,
  precisao          TEXT,
  geo_fonte         TEXT,
  origem            TEXT,
  gratuito          BOOLEAN,
  gravidade         TEXT,
  fonte_principal   TEXT,
  link_principal    TEXT,
  fontes_extras     INTEGER,
  fontes_json       JSONB,
  bairros_afetados  TEXT[],
  area_json         JSONB,
  extra_json        JSONB
)
LANGUAGE sql
STABLE
SECURITY DEFINER
AS $$
  SELECT
    o.id,
    o.city_slug,
    o.escopo,
    o.esfera,
    o.tipo,
    o.titulo,
    o.resumo,
    o.data_hora_utc,
    o.data_local,
    o.hora_local,
    o.data_fim_local,
    o.hora_fim_local,
    o.cidade_nome,
    o.uf,
    o.local_nome,
    o.bairro,
    o.endereco,
    o.lat,
    o.lng,
    o.precisao,
    o.geo_fonte,
    o.origem,
    o.gratuito,
    o.gravidade,
    o.fonte_principal,
    o.link_principal,
    (SELECT COUNT(*)::INTEGER FROM public.occurrence_sources s WHERE s.occurrence_id = o.id AND s.link <> o.link_principal) AS fontes_extras,
    COALESCE((
      SELECT jsonb_agg(jsonb_build_object('fonte', s.fonte, 'link', s.link, 'titulo', s.titulo) ORDER BY s.publicado_em NULLS LAST, s.id)
      FROM public.occurrence_sources s
      WHERE s.occurrence_id = o.id AND s.link <> o.link_principal
    ), '[]'::jsonb) AS fontes_json,
    o.bairros_afetados,
    o.area_json,
    o.extra_json
  FROM public.occurrences o
  WHERE o.city_slug = p_city_slug
    AND o.escopo = p_escopo
    AND (
      (p_escopo NOT IN ('evento', 'clima', 'servicos', 'emprego') AND o.data_hora_utc >= NOW() - make_interval(days => GREATEST(1, LEAST(p_days, 90))))
      OR
      (p_escopo IN ('evento', 'clima', 'servicos') AND (
        COALESCE(o.data_fim_local, o.data_local) >= CURRENT_DATE
        OR o.data_hora_utc >= NOW() - make_interval(days => GREATEST(1, LEAST(p_days, 90)))
      ))
      OR
      (p_escopo = 'emprego'
        AND COALESCE(o.data_fim_local, (o.data_local + INTERVAL '14 days')::date) >= CURRENT_DATE
        AND o.data_hora_utc >= NOW() - make_interval(days => GREATEST(1, LEAST(p_days, 90))))
    )
  ORDER BY
    CASE WHEN p_escopo = 'evento' THEN 0 ELSE 1 END,
    CASE WHEN p_escopo = 'evento' THEN o.data_local END ASC,
    o.data_hora_utc DESC
  LIMIT GREATEST(1, LEAST(p_limit, 1000));
$$;

-- O tipo de retorno mudou (Entrega C: servicos/clima; anéis por categoria: tipos). Postgres não permite
-- CREATE OR REPLACE quando o retorno muda, então removemos a versão anterior antes (idempotente).
-- `tipos` = {"crime:homicidio": 3, "transito:colisao": 5, ...}: o mapa desenha o anel dividido por categoria.
DROP FUNCTION IF EXISTS public.get_national_overview(INTEGER, TEXT, TEXT);
DROP FUNCTION IF EXISTS public.get_national_overview(INTEGER, TEXT, TEXT, INTEGER);

CREATE OR REPLACE FUNCTION public.get_national_overview(
  p_days INTEGER DEFAULT 30,
  p_escopo TEXT DEFAULT 'all',
  p_uf TEXT DEFAULT NULL,
  p_hours INTEGER DEFAULT NULL
)
RETURNS TABLE (
  city_slug   TEXT,
  nome        TEXT,
  uf          CHAR(2),
  regiao      TEXT,
  capital     BOOLEAN,
  populacao   INTEGER,
  lat         DOUBLE PRECISION,
  lng         DOUBLE PRECISION,
  total       INTEGER,
  crimes      INTEGER,
  transito    INTEGER,
  eventos     INTEGER,
  servicos    INTEGER,
  clima       INTEGER,
  empregos    INTEGER,
  tipos       JSONB
)
LANGUAGE sql
STABLE
SECURITY DEFINER
AS $$
  WITH por_tipo AS (
    SELECT o.city_slug, o.escopo, o.tipo, COUNT(*)::INTEGER AS n
    FROM public.occurrences o
    JOIN public.cities c ON c.slug = o.city_slug
    WHERE o.data_hora_utc >= NOW() - (
        CASE
          WHEN p_hours IS NOT NULL AND p_hours > 0 THEN make_interval(hours => GREATEST(1, LEAST(p_hours, 2160)))
          ELSE make_interval(days => GREATEST(1, LEAST(p_days, 90)))
        END
      )
      AND (o.escopo <> 'emprego' OR COALESCE(o.data_fim_local, (o.data_local + INTERVAL '14 days')::date) >= CURRENT_DATE)
      AND (p_escopo = 'all' OR o.escopo = p_escopo)
      AND (p_uf IS NULL OR p_uf = '' OR UPPER(c.uf) = UPPER(p_uf))
    GROUP BY o.city_slug, o.escopo, o.tipo
  )
  SELECT
    c.slug AS city_slug,
    c.nome,
    c.uf,
    c.regiao,
    c.capital,
    c.populacao,
    c.lat,
    c.lng,
    SUM(t.n)::INTEGER AS total,
    COALESCE(SUM(t.n) FILTER (WHERE t.escopo = 'crime'), 0)::INTEGER AS crimes,
    COALESCE(SUM(t.n) FILTER (WHERE t.escopo = 'transito'), 0)::INTEGER AS transito,
    COALESCE(SUM(t.n) FILTER (WHERE t.escopo = 'evento'), 0)::INTEGER AS eventos,
    COALESCE(SUM(t.n) FILTER (WHERE t.escopo = 'servicos'), 0)::INTEGER AS servicos,
    COALESCE(SUM(t.n) FILTER (WHERE t.escopo = 'clima'), 0)::INTEGER AS clima,
    COALESCE(SUM(t.n) FILTER (WHERE t.escopo = 'emprego'), 0)::INTEGER AS empregos,
    jsonb_object_agg(t.escopo || ':' || t.tipo, t.n) AS tipos
  FROM por_tipo t
  JOIN public.cities c ON c.slug = t.city_slug
  GROUP BY c.slug, c.nome, c.uf, c.regiao, c.capital, c.populacao, c.lat, c.lng
  ORDER BY c.capital DESC, c.populacao DESC, SUM(t.n) DESC
  LIMIT 1500;
$$;

DROP FUNCTION IF EXISTS public.get_neighborhood_stats(TEXT, INTEGER, TEXT);

CREATE OR REPLACE FUNCTION public.get_neighborhood_stats(
  p_city_slug TEXT,
  p_days INTEGER DEFAULT 90,
  p_escopo TEXT DEFAULT 'all'
)
RETURNS TABLE (
  bairro        TEXT,
  total         INTEGER,
  crimes        INTEGER,
  transito      INTEGER,
  eventos       INTEGER,
  servicos      INTEGER,
  clima         INTEGER,
  empregos      INTEGER,
  street_exact  INTEGER
)
LANGUAGE sql
STABLE
SECURITY DEFINER
AS $$
  SELECT
    o.bairro,
    COUNT(*)::INTEGER AS total,
    COUNT(*) FILTER (WHERE o.escopo = 'crime')::INTEGER AS crimes,
    COUNT(*) FILTER (WHERE o.escopo = 'transito')::INTEGER AS transito,
    COUNT(*) FILTER (WHERE o.escopo = 'evento')::INTEGER AS eventos,
    COUNT(*) FILTER (WHERE o.escopo = 'servicos')::INTEGER AS servicos,
    COUNT(*) FILTER (WHERE o.escopo = 'clima')::INTEGER AS clima,
    COUNT(*) FILTER (WHERE o.escopo = 'emprego')::INTEGER AS empregos,
    COUNT(*) FILTER (WHERE o.precisao = 'rua')::INTEGER AS street_exact
  FROM public.occurrences o
  WHERE o.city_slug = p_city_slug
    AND o.bairro <> ''
    AND o.data_hora_utc >= NOW() - make_interval(days => GREATEST(1, LEAST(p_days, 90)))
    AND (o.escopo <> 'emprego' OR COALESCE(o.data_fim_local, (o.data_local + INTERVAL '14 days')::date) >= CURRENT_DATE)
    AND (p_escopo = 'all' OR o.escopo = p_escopo)
  GROUP BY o.bairro
  ORDER BY COUNT(*) DESC, o.bairro ASC
  LIMIT 500;
$$;

CREATE OR REPLACE FUNCTION public.purge_old_occurrences(p_keep_days INTEGER DEFAULT 90)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
  deleted_count INTEGER;
BEGIN
  DELETE FROM public.occurrences
  WHERE (
    escopo = 'emprego'
    AND COALESCE(data_fim_local, (data_local + INTERVAL '14 days')::date) < CURRENT_DATE - INTERVAL '3 days'
  ) OR (
    escopo <> 'emprego'
    AND data_hora_utc < NOW() - make_interval(days => GREATEST(30, p_keep_days))
    AND (escopo NOT IN ('evento', 'servicos', 'clima') OR COALESCE(data_fim_local, data_local) < CURRENT_DATE - INTERVAL '7 days')
  );
  GET DIAGNOSTICS deleted_count = ROW_COUNT;

  -- Mantém tabelas de auditoria/telemetria enxutas (evita crescimento infinito e scans lentos)
  DELETE FROM public.ingestion_runs WHERE started_at < NOW() - INTERVAL '45 days';
  DELETE FROM public.occurrence_merges WHERE created_at < NOW() - INTERVAL '30 days';

  RETURN deleted_count;
END;
$$;

-- ----------------------------------------------------------------------------
-- 9. ROW LEVEL SECURITY (RLS) — BASE 100% PRIVADA
-- ----------------------------------------------------------------------------
-- Habilitamos RLS em TODAS as tabelas e NÃO criamos políticas para `anon` ou
-- `authenticated`. Somente `service_role` (Worker Cloudflare e Workers Python)
-- acessa o banco diretamente, mantendo a base privada mesmo com o código aberto.

ALTER TABLE public.cities             ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.neighborhoods      ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.sources            ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.occurrences        ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.occurrence_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.geocode_cache      ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ingestion_runs     ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.weather_forecasts  ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.occurrence_merges  ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.source_daily_stats ENABLE ROW LEVEL SECURITY;

-- Garante privilégios completos apenas para service_role (necessário em projetos Supabase recentes)
GRANT USAGE ON SCHEMA public TO service_role;
GRANT ALL PRIVILEGES ON TABLE
  public.cities,
  public.neighborhoods,
  public.sources,
  public.occurrences,
  public.occurrence_sources,
  public.geocode_cache,
  public.ingestion_runs,
  public.weather_forecasts,
  public.occurrence_merges,
  public.source_daily_stats
TO service_role;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO service_role;

-- Restringe execução das RPCs ao service_role (bloqueando chamada direta via anon key)
REVOKE ALL ON FUNCTION public.get_public_feed(TEXT, TEXT, INTEGER, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_public_feed(TEXT, TEXT, INTEGER, INTEGER) TO service_role;

REVOKE ALL ON FUNCTION public.get_monthly_google_geo_calls() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_monthly_google_geo_calls() TO service_role;

REVOKE ALL ON FUNCTION public.get_tokens_used_last_24h() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_tokens_used_last_24h() TO service_role;

REVOKE ALL ON FUNCTION public.batch_update_sources(JSONB) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.batch_update_sources(JSONB) TO service_role;

REVOKE ALL ON FUNCTION public.get_national_overview(INTEGER, TEXT, TEXT, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_national_overview(INTEGER, TEXT, TEXT, INTEGER) TO service_role;

REVOKE ALL ON FUNCTION public.get_neighborhood_stats(TEXT, INTEGER, TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_neighborhood_stats(TEXT, INTEGER, TEXT) TO service_role;

REVOKE ALL ON FUNCTION public.purge_old_occurrences(INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.purge_old_occurrences(INTEGER) TO service_role;

REVOKE ALL ON FUNCTION public.bump_source_stats(JSONB, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.bump_source_stats(JSONB, INTEGER) TO service_role;
