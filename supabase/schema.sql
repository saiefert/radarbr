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
-- 1. CIDADES (27 capitais + cidades extras como Maringá)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.cities (
  slug          TEXT PRIMARY KEY,
  nome          TEXT NOT NULL,
  uf            CHAR(2) NOT NULL,
  regiao        TEXT NOT NULL CHECK (regiao IN ('norte', 'nordeste', 'centro-oeste', 'sudeste', 'sul')),
  rotulo        TEXT NOT NULL,
  capital       BOOLEAN NOT NULL DEFAULT TRUE,
  lat           DOUBLE PRECISION NOT NULL,
  lng           DOUBLE PRECISION NOT NULL,
  zoom          SMALLINT NOT NULL DEFAULT 12,
  timezone      TEXT NOT NULL DEFAULT 'America/Sao_Paulo',
  bbox_json     JSONB, -- {"min_lat": ..., "max_lat": ..., "min_lng": ..., "max_lng": ...}
  ativa         BOOLEAN NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_cities_ativa_uf ON public.cities (ativa, uf);
CREATE INDEX IF NOT EXISTS idx_cities_regiao ON public.cities (regiao) WHERE ativa = TRUE;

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
  escopo                TEXT NOT NULL CHECK (escopo IN ('local', 'pc', 'pm', 'ssp', 'pf', 'prf', 'cultura', 'esporte', 'prefeitura')),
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
  escopo            TEXT NOT NULL DEFAULT 'crime' CHECK (escopo IN ('crime', 'evento', 'transito')),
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
  origem            TEXT NOT NULL DEFAULT 'midia' CHECK (origem IN ('midia', 'nota_policial', 'microdado_ssp', 'agenda_oficial')),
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

CREATE INDEX IF NOT EXISTS idx_occ_eventos_ativos
  ON public.occurrences (city_slug, data_fim_local, data_local)
  WHERE escopo = 'evento';

CREATE INDEX IF NOT EXISTS idx_occ_federal_dt
  ON public.occurrences (data_hora_utc DESC)
  WHERE esfera = 'federal';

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
  location_type     TEXT, -- Ex.: ROOFTOP, RANGE_INTERPOLATED, GEOMETRIC_CENTER, APPROXIMATE
  hits              INTEGER NOT NULL DEFAULT 1,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_geocode_cache_city ON public.geocode_cache (city_slug);
CREATE INDEX IF NOT EXISTS idx_geocode_cache_provider_month ON public.geocode_cache (provider, created_at DESC);

-- ----------------------------------------------------------------------------
-- 7. TELEMETRIA DAS EXECUÇÕES DOS WORKERS (Observabilidade & Controle de Cotas)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.ingestion_runs (
  run_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  worker_name       TEXT NOT NULL, -- Ex.: "gha-crimes-sudeste", "gha-eventos-all", "local-bot-pc"
  regiao            TEXT,
  escopo            TEXT NOT NULL DEFAULT 'crime' CHECK (escopo IN ('crime', 'evento', 'transito', 'pf', 'ssp', 'mixed')),
  status            TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'partial', 'error')),
  started_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  finished_at       TIMESTAMPTZ,
  itens_lidos       INTEGER NOT NULL DEFAULT 0,
  itens_llm         INTEGER NOT NULL DEFAULT 0,
  novos             INTEGER NOT NULL DEFAULT 0,
  duplicados        INTEGER NOT NULL DEFAULT 0,
  tokens_groq       INTEGER NOT NULL DEFAULT 0,
  tokens_gemini     INTEGER NOT NULL DEFAULT 0,
  google_geo_calls  INTEGER NOT NULL DEFAULT 0,
  erros_json        JSONB NOT NULL DEFAULT '[]'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_ingestion_runs_started ON public.ingestion_runs (started_at DESC);

-- ----------------------------------------------------------------------------
-- 8. FUNÇÕES AUXILIARES (Cota Google mensal + Feed público 30d / eventos ativos)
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
  fontes_extras     INTEGER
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
    (SELECT COUNT(*)::INTEGER FROM public.occurrence_sources s WHERE s.occurrence_id = o.id) AS fontes_extras
  FROM public.occurrences o
  WHERE o.city_slug = p_city_slug
    AND o.escopo = p_escopo
    AND (
      (p_escopo <> 'evento' AND o.data_hora_utc >= NOW() - make_interval(days => GREATEST(1, LEAST(p_days, 30))))
      OR
      (p_escopo = 'evento' AND (
        COALESCE(o.data_fim_local, o.data_local) >= CURRENT_DATE
        OR o.data_hora_utc >= NOW() - make_interval(days => GREATEST(1, LEAST(p_days, 30)))
      ))
    )
  ORDER BY
    CASE WHEN p_escopo = 'evento' THEN 0 ELSE 1 END,
    CASE WHEN p_escopo = 'evento' THEN o.data_local END ASC,
    o.data_hora_utc DESC
  LIMIT GREATEST(1, LEAST(p_limit, 1000));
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

-- Garante privilégios completos apenas para service_role (necessário em projetos Supabase recentes)
GRANT USAGE ON SCHEMA public TO service_role;
GRANT ALL PRIVILEGES ON TABLE
  public.cities,
  public.neighborhoods,
  public.sources,
  public.occurrences,
  public.occurrence_sources,
  public.geocode_cache,
  public.ingestion_runs
TO service_role;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO service_role;

-- Restringe execução das RPCs ao service_role (bloqueando chamada direta via anon key)
REVOKE ALL ON FUNCTION public.get_public_feed(TEXT, TEXT, INTEGER, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_public_feed(TEXT, TEXT, INTEGER, INTEGER) TO service_role;

REVOKE ALL ON FUNCTION public.get_monthly_google_geo_calls() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_monthly_google_geo_calls() TO service_role;
