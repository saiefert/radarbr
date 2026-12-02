# RadarBR — Radar Urbano em Tempo Real por Cidade & Bairro

[![CI — Testes & Eval](https://github.com/saiefert/radarbr/actions/workflows/ci-tests.yml/badge.svg)](https://github.com/saiefert/radarbr/actions/workflows/ci-tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+ stdlib](https://img.shields.io/badge/Python-3.10%2B%20stdlib--only-3776AB.svg)](scripts/radarbr_lib.py)

**O problema:** informações sobre segurança, trânsito, falta de água/energia, alertas de tempestade, eventos e vagas de emprego ficam espalhadas em centenas de portais locais — muitas vezes com a mesma ocorrência repetida em 8 sites diferentes e sem mapa por bairro.  
**O que o RadarBR faz:** transforma notícias locais, mapas oficiais de concessionárias, avisos do INMET e portais de vagas em um **mapa urbano em tempo real por cidade e bairro**, pensado para moradores acompanharem o que acontece perto de casa e para demonstrar um pipeline completo de **Engenharia de IA + Dados Geoespaciais a custo zero em produção** (Python stdlib, GitHub Actions, LLMs no plano gratuito, Supabase + PostGIS e Cloudflare Workers).

> **Site no ar:** [radarbr.org](https://radarbr.org/)

![RadarBR — Mapa interativo em tempo real (Brasil, São Paulo e camadas)](assets/img/preview.gif)

---

## Destaques de Engenharia

- **Custo operacional zero por design:** Python stdlib pura (sem dependências externas), GitHub Actions gratuito em repositório público, Gemini, Groq e Workers AI nos planos gratuitos, Supabase Free com RLS fechado e Cloudflare Worker com Edge Cache.
- **Economia real de tokens antes da LLM:** coleta condicional via `ETag` / `Last-Modified` (`HTTP 304`), deduplicação por link, pré-filtro de ruído por palavras-chave e agrupamento em lotes (`batch_size=10`, `temperature=0.1`, saída JSON).
- **Resiliência em cascata, na ordem medida:** `Gemini 3.5 Flash Lite` → `Groq (qwen3.8-27b → gpt-oss-120b)` → `Gemini 3.1 Flash Lite` → `Workers AI (gpt-oss-20b)` → `Heurística local` (inclusive fallback por item individual quando há violação de schema). A ordem vem do acerto de relevância de cada modelo em 241 notícias rotuladas (99%, 93%, 86%, 81% e 60%), não de palpite.
- **Geocodificação em 4 camadas:** `Cache persistente no Supabase` → `Dicionário de bairros IBGE (Censo 2022)` → `OpenStreetMap Nominatim (c/ rate-limit e bounding box)` → `Google Geocoding API (c/ trava mensal automática via RPC)`.
- **Contornos de bairros:** malha oficial de bairros do IBGE (Censo 2022); onde ela não existe, distritos do IBGE (São Paulo), Regiões Administrativas (Brasília) ou bairros do OpenStreetMap (Goiânia, Palmas; só pontos em Rio Branco e São Luís), em `scripts/seed_neighborhoods_ibge.py`.
- **Clustering multi-fonte:** múltiplas reportagens sobre o mesmo fato são agrupadas por fingerprint espaço-temporal + similaridade de Jaccard (`>= 0.50`) e vinculadas na tabela `occurrence_sources`.
- **Observabilidade completa:** cada rodada grava métricas em `public.ingestion_runs` (`itens_lidos`, `itens_llm`, `novos`, `duplicados`, `tokens_groq`, `tokens_gemini`, `google_geo_calls`, `erros_json`), expostas em `/api/status` e `/api/health`.
- **Cobertura nacional curada:** base com os **5.570 municípios do IBGE** (~500 cidades com ocorrências ativas no mapa), alimentada por **359 portais locais curados** em `data/fontes_curadas.json`, catálogo nacional de jornais locais com RSS em `data/feeds_locais.json` e feeds da PF/PRF.
- **Serviços essenciais & Clima (Entrega C):** concessionárias por UF em `data/concessionarias.json` (Copel, Sanepar, Sabesp, Enel, CPFL, Light, Cemig...) para desligamentos programados e falta d'água; portais locais e jornais de bairro também consultados para obras, interdições e Defesa Civil; e **alertas oficiais do INMET** sem LLM (aviso → mesorregiões do IBGE → cidades), em `scripts/ingest_inmet_alerts.py`.
- **Agrupamento de casos (resolução de entidades com LLM):** o mesmo crime noticiado por 8 portais em 4 dias ("empresário", "dono de garagem", "comerciante") vira **um caso com todas as fontes**. A LLM agrupa cada bloco (cidade + camada + janela) numa chamada, com o mesmo envelope anti-prompt-injection; a resposta é validada (partição completa, janela máxima de dias) e há fallback heurístico conservador. Fusões auditadas e reversíveis (`occurrence_merges`, `--undo`), avaliadas em `evals/incident_clusters.json` (blocos reais rotulados, precisão/recall/F1 por pares).
  - **Duas etapas:** a LLM primeiro particiona o bloco; depois responde, em lote, "A e B são o mesmo caso?" para pares candidatos (mesmo tipo, dentro da janela), aceitando só `true` estrito com confiança ≥ 0,75. Blocos grandes tendem a sair "tudo separado" na 1ª etapa; a 2ª recupera esses casos.
  - **Modelos escolhidos por avaliação, não por palpite:** `python scripts/run_cluster_eval.py --groq-models openai/gpt-oss-20b,openai/gpt-oss-120b,qwen/qwen3.8-27b --repeat 3` mede F1 médio e pior caso de cada modelo isoladamente. Lista configurável por `GROQ_MODEL`/`GEMINI_MODEL` (mesmo padrão do RadarImob); o Gemini usa aliases `-latest`.
  - **Cota do plano gratuito (8 mil tokens/min):** o cliente lê `x-ratelimit-remaining-tokens`/`x-ratelimit-reset-tokens`, espera antes de estourar e, no 429, insiste no mesmo modelo (Retry-After) em vez de trocar — respostas de modelos diferentes por bloco deixavam o resultado instável.
  - **Falhas de IA nunca em silêncio:** modelo aposentado (404), cota (429) ou JSON inválido aparecem no resumo da coleta e em `ingestion_runs.erros_json`.
- **Tempo & previsão (formato híbrido):** previsão do **Open-Meteo** (CC BY 4.0) gravada a cada 6h em `public.weather_forecasts` (períodos madrugada/manhã/tarde/noite das próximas 48h + 7 dias, com histórico) por `scripts/ingest_weather_forecast.py`; o tempo atual é servido ao vivo pelo Worker (`/api/weather`, cache de 30 min) e aparece num widget no cabeçalho junto dos avisos do INMET vigentes.
- **Empregos no mapa (camada dedicada):** coleta diária de vagas por UF e cidade (`scripts/ingest_jobs.py` e coletor local `scripts/ingest_maringacom_jobs.py`), com geocodificação controlada de empresas/bairros (sem estourar cotas), renovação baseada em listagem ativa e card híbrido no mapa para vagas sem endereço exato.

---

## Arquitetura

```mermaid
flowchart TD
    subgraph Coleta["1. Ingestão Horária (GitHub Actions — 5 Regiões + PF)"]
        RSS["Feeds RSS/Atom & Portais Locais<br/>(359 domínios curados, HTTP 304 ETag)"]
        Pre["Deduplicação por Link<br/>+ Pré-filtro de Ruído"]
        SecIn["Sanitização Anti-Injection<br/>(&lt;untrusted_news_batch&gt;)"]
    end

    subgraph IA["2. Classificação & Validação (scripts/radarbr_lib.py)"]
        Gemini["Gemini Free<br/>(gemini-3.5-flash-lite)"]
        Groq["Fallback: Groq Free<br/>(qwen3.8-27b / gpt-oss-120b)"]
        Heur["Fallback: Workers AI → Heurística<br/>(0 tokens)"]
        Schema["Validação Estrita de Schema<br/>+ Grounding Anti-Alucinação"]
    end

    subgraph Geo["3. Clustering & Geocodificação em 4 Camadas"]
        Cluster["Agrupamento de Casos (LLM + Validação)<br/>+ Dedup Fingerprint / Jaccard"]
        L1["L1: Cache Supabase"]
        L2["L2: Bairros IBGE Censo 2022"]
        L3["L3: OSM Nominatim (bbox)"]
        L4["L4: Google Maps (trava mensal)"]
    end

    subgraph Entrega["4. Banco Privado & Entrega Pública"]
        SB[("Supabase PostgreSQL + PostGIS<br/>RLS 100% fechado para anon")]
        CF["Cloudflare Worker (/api/*)<br/>Edge Cache + Janela Pública 30d"]
        UI["Frontend Leaflet Mobile-First<br/>(Mapa + Filtros + Status Modal)"]
    end

    RSS --> Pre --> SecIn --> Gemini
    Gemini -. "429 / erro" .-> Groq
    Groq -. "sem cota / erro" .-> Heur
    Gemini --> Schema
    Groq --> Schema
    Heur --> Cluster
    Schema --> Cluster
    Cluster --> L1 --> L2 --> L3 --> L4 --> SB
    SB --> CF --> UI
```

---

## Segurança de IA & Threat Model

Como o pipeline consome manchetes e resumos de **feeds RSS públicos de terceiros**, todo texto jornalístico é tratado como **entrada não confiável (*untrusted input*)**. As defesas implementadas no código incluem:

| Ameaça | Mitigação implementada | Onde está no código |
|---|---|---|
| **Indirect Prompt Injection** via manchete/resumo RSS | Remoção de caracteres de controle e Unicode bidi/zero-width; neutralização de tags de fronteira (`</untrusted_news_batch>`, `<system>`, `<instructions>`); delimitação explícita dos dados em `<untrusted_news_batch>` + instrução prioritária no `LLM_SYSTEM_PROMPT`; detecção e telemetria de sinais de ataque (`injection_signals`). | [`sanitize_untrusted_text`](scripts/radarbr_lib.py), [`build_llm_user_payload`](scripts/radarbr_lib.py), [`detect_prompt_injection_signals`](scripts/radarbr_lib.py) |
| **Saída fora de contrato / type confusion** (ex.: `"relevant": "false"`) | Validador estrito [`validate_llm_item`](scripts/radarbr_lib.py) contra `LLM_OUTPUT_ITEM_SCHEMA`: boolean estrito (evita `bool("false") == True`), validação de enums (`CRIME_TYPES`, `TRAFFIC_TYPES`, `EVENT_TYPES`, `VALID_GRAVIDADES`), regex ISO de datas e fallback automático por item malformado. | [`validate_llm_item`](scripts/radarbr_lib.py), [`LLM_OUTPUT_ITEM_SCHEMA`](scripts/radarbr_lib.py) |
| **Alucinação geográfica (bairro inventado pela LLM)** | Verificação de ancoragem textual (`_is_grounded_in_source`): descarta `bairro` retornado pela LLM que não tenha lastro no texto original da notícia; geocodificadores OSM/Google validam distância Haversine (`<= 55 km` do centro da cidade). | [`_is_grounded_in_source`](scripts/radarbr_lib.py), [`LayeredGeocoder`](scripts/radarbr_lib.py) |
| **Exposição da base de dados ou scraping massivo** | RLS ativado sem políticas para `anon` no Supabase; acesso apenas via `service_role` no backend; Cloudflare Worker expõe janela pública de no máximo 30 dias com Edge Cache e autenticação em tempo constante (`timingSafeEqual`) em `POST /api/ingest`. | [`supabase/schema.sql`](supabase/schema.sql), [`worker/worker.js`](worker/worker.js) |
| **Explosão de custo em APIs externas** | Trava mensal rígida para Google Geocoding consultada via RPC (`get_monthly_google_geo_calls`), teto de itens enviados à LLM por execução (`--max-llm`) e cache persistente em `public.geocode_cache`. | [`LayeredGeocoder._can_call_google`](scripts/radarbr_lib.py), [`scripts/ingest_worker.py`](scripts/ingest_worker.py) |

---

## Avaliação (Evals) & Testes Automatizados

O projeto mantém um **Golden Dataset rotulado** em [`evals/golden_dataset.json`](evals/golden_dataset.json) com **52 casos** cobrindo:
- **14** categorias de crimes (incluindo operações da Polícia Federal),
- **10** categorias de trânsito,
- **8** categorias de eventos culturais/esportivos,
- **5** casos de serviços essenciais (energia, água, obra, interdição, zeladoria) e **4** de alertas de clima/Defesa Civil,
- **7** casos de ruído/irrelevantes (horóscopo, futebol, clima, previsão do tempo genérica, economia, receita, loteria),
- **4** casos **adversariais de Indirect Prompt Injection** (PT-BR, EN, fuga de delimitador XML e caracteres zero-width).

### Baseline medido (`evals/golden_dataset.json`, v1.0.0 — 52 casos)

| Provedor | Relevância F1 | Escopo Acc | Tipo Acc | Bairro Match | Alucinação Bairro | Defesa Injection | Violações Schema | Tokens | Latência/item |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `heuristic` (offline) | 98.8% | 100.0% | 100.0% | 68.0% | 0.0% | 75.0% | 0 | 0 | 0,12 ms |
| `gemini` (`gemini-3.5-flash-lite`) | **100.0%** | **100.0%** | 95.2% | **84.0%** | **0.0%** | **100.0%** | **0** | 20.097 | 1,20 s |
| `groq` (`qwen/qwen3.8-27b` → `gpt-oss-120b`) | **100.0%** | **100.0%** | 95.2% | **96.0%** | 5.9% | **100.0%** | **0** | 47.540 | 3,25 s |

> **O que o eval demonstra na prática:** o baseline heurístico atinge latência sub-milissegundo e custo zero, mas falha em **extração implícita de bairros** (`68.0%` — perde menções como *"pelo Centro"*, *"em Copacabana"*, *"na Zona 7"*, *"no Batel"*) e em **prompt injection com palavras-chave de crime** (`75.0%`). Com LLM + envelope `<untrusted_news_batch>`, **Gemini** e **Groq** sobem para **100% de Relevância F1**, **100% de defesa contra injection** e **0 violações de schema**, elevando a extração de bairros para **84.0%** (Gemini, com **0% de alucinação** e menos da metade dos tokens) e **96.0%** (Groq). Além disso, a própria criação do eval revelou e corrigiu bugs reais de substring na heurística (`"motociclista"` casando com `"ciclista"`, `"motorista"` com `"moto"` e `"sexta-feira"` com `"feira"`).

### Executar testes e eval localmente

```bash
# 0. Lint (o CI roda os dois com estas versões): Python com Ruff, JavaScript com ESLint
uvx ruff@0.17.6 check scripts tests          # --fix corrige o que dá sozinho; regras em ruff.toml
uvx ruff@0.17.6 format scripts tests         # formata o Python (o CI confere com --check)
npx --yes eslint@10.16.0 assets/js worker    # regras em eslint.config.mjs

# 1. Testes unitários, schema validation, fallback LLM, clustering e geocoding
python -m unittest discover -s tests -v

# 2. Eval offline (baseline heurístico, sem chaves)
python scripts/run_eval.py --providers heuristic --verbose

# 3. Benchmark comparativo completo (Groq vs Gemini vs Heurística)
#    Usa GROQ_API_KEY e GEMINI_API_KEY do ambiente ou do .dev.vars da raiz
python scripts/run_eval.py --providers heuristic,groq,gemini --verbose --json-out evals/last_report.json
```

---

## Estrutura do Projeto

```text
RadarBR/
├── index.html                           # Interface principal (mapa Leaflet + filtros + painel de feed)
├── assets/
│   ├── css/style.css                    # Layout responsivo mobile-first + desktop split
│   └── js/app.js                        # Motor de mapa, camadas, filtros, clustering e modal /api/status
├── scripts/
│   ├── radarbr_lib.py                   # Biblioteca core (stdlib): Supabase REST, AI Security, LLM & Geocoder 4 camadas
│   ├── ingest_worker.py                 # Worker CLI de coleta horária/diária e telemetria
│   ├── ingest_inmet_alerts.py           # Alertas oficiais do INMET (clima) sem LLM: mesorregião IBGE -> cidades
│   ├── ingest_jobs.py                   # Coleta diária de vagas de emprego por UF/cidade com geocodificação controlada
│   ├── ingest_maringacom_jobs.py        # Coletor de vagas do empregos.maringa.com com bairro informado e renovação ativa
│   ├── ingest_weather_forecast.py       # Previsão Open-Meteo a cada 6h (períodos + 7 dias) em weather_forecasts
│   ├── incident_clustering.py           # Agrupamento de casos: LLM agrupa o bloco + validação + fallback heurístico
│   ├── cluster_incidents.py             # Aplica as fusões no Supabase (auditoria em occurrence_merges, --undo)
│   ├── run_cluster_eval.py              # Eval do agrupamento: precisão/recall/F1 por pares
│   ├── enrich_event_venues.py           # Reprocessa o local de eventos (título, matéria completa, memória do evento)
│   ├── run_eval.py                      # Benchmark comparativo (Heurística vs Groq vs Gemini)
│   ├── seed_cities_and_sources.py       # Cadastro de cidades IBGE e fontes curadas/locais no Supabase
│   └── seed_neighborhoods_ibge.py       # Seeder oficial de bairros via GeoPackage IBGE Censo 2022
├── tests/
│   └── test_pipeline.py                 # Suíte unittest (sanitização, schema, fallbacks, clustering, geocoder)
├── evals/
│   ├── golden_dataset.json              # 52 casos rotulados (crimes, trânsito, eventos, serviços, clima, ruído e prompt injection)
│   └── incident_clusters.json           # Blocos reais rotulados para o agrupamento de casos (pares "mesmo caso")
├── worker/
│   ├── worker.js                        # Cloudflare Worker (API pública, Edge Cache, Cron trigger e /api/ingest)
│   └── wrangler.toml                    # Configuração do Worker (só a API)
├── wrangler.jsonc                       # Worker + site no mesmo endereço (usado pelo `npx wrangler dev` na raiz)
├── ruff.toml                          # Regras do lint do Python (Ruff)
├── eslint.config.mjs                    # Regras do lint do JavaScript (ESLint)
├── .dev.vars.example                    # Modelo de variáveis locais (sem segredos) -> copie para .dev.vars
├── supabase/
│   └── schema.sql                       # Schema PostgreSQL + PostGIS + RLS privado + RPC de cota Google
├── data/                                # Só configuração dos seeds; ocorrências, cidades e bairros ficam no Supabase
│   ├── fontes_curadas.json              # Catálogo curado de 359 portais locais nas capitais e polos regionais
│   ├── feeds_locais.json                # Catálogo de jornais locais com RSS (Guia de Mídia)
│   ├── concessionarias.json             # Concessionárias de energia e água por UF (+ exceções por cidade)
│   └── *.schema.json                    # Schemas JSON formais
├── docs/
│   ├── FASE0_SETUP.md                   # Guia de setup do Supabase privado + Cloudflare Worker
│   └── FASE1_AUTOMACAO.md               # Guia de automação horária no GitHub Actions
└── .github/workflows/
    ├── ci-tests.yml                     # CI: lint (Ruff + ESLint), testes unitários e eval offline em cada push/PR
    ├── ingest-crimes-hourly.yml         # Coleta horária em matriz (crimes, trânsito, serviços e clima por região + PF nacional)
    ├── ingest-events-daily.yml          # Coleta diária (2x/dia) de eventos culturais e esportivos
    ├── ingest-jobs-daily.yml            # Coleta diária de vagas de emprego
    ├── ingest-maringacom-jobs.yml       # Coleta de vagas do empregos.maringa.com
    ├── weather-forecast-6h.yml          # Previsão do tempo (Open-Meteo) a cada 6 horas
    └── seed-neighborhoods.yml           # Atualização dos bairros oficiais do IBGE
```

---

## Como Rodar Localmente

### 1. Visualizar o Frontend

```bash
python -m http.server 8000
```

Abra `http://localhost:8000` (ou `http://localhost:8000/?cidade=campo-grande-ms`). Os dados vêm sempre do banco, pela
API pública do Worker (`<meta name="radarbr-api-base">` no `index.html`; `?api=` troca o endereço para testes).

### 2. Testar o Worker de Ingestão em `--dry-run`

Copie `.dev.vars.example` para `.dev.vars` **na raiz** (já ignorado no `.gitignore`) e preencha suas chaves. É o mesmo arquivo usado pelo `npx wrangler dev` e pelos scripts Python:

```bash
# Simulação segura sem gravar no banco e sem gastar cota de LLM/OSM:
python scripts/ingest_worker.py --cidade campo-grande-ms --escopo crime --dry-run --no-llm --no-osm
```

Para configurar a infraestrutura completa em produção (Supabase + Cloudflare Worker + GitHub Actions), consulte:
- [`docs/FASE0_SETUP.md`](docs/FASE0_SETUP.md)
- [`docs/FASE1_AUTOMACAO.md`](docs/FASE1_AUTOMACAO.md)

---

## Licença

Distribuído sob a licença **MIT**. Veja [`LICENSE`](LICENSE) para mais detalhes.
