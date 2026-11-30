# Fase 1 — Coleta Automática Horária (27 Capitais + Maringá + PF)

Esta fase liga a coleta contínua **custo R$ 0** usando **GitHub Actions** (minutos gratuitos em repositório público), **Python (stdlib pura)**, **Groq Free + fallback Gemini Free** e **geocodificação em 4 camadas** gravando direto no seu **Supabase privado**.

## 1. Popular as 27 Capitais + Maringá + Fontes (`public.cities` e `public.sources`)
Rode uma vez localmente (usa automaticamente o `.dev.vars` da raiz se estiver preenchido):
```powershell
python scripts/seed_cities_and_sources.py --dry-run
python scripts/seed_cities_and_sources.py
```
> Isso cadastra as **27 capitais + Maringá** (28 cidades) e **~145 fontes** (Google News Crimes, PC/PM, Trânsito, Agenda Cultural/Esportes, G1 estaduais e Polícia Federal/PRF nacional).

## 2. Cadastrar Secrets no GitHub Actions
No repositório GitHub → **Settings → Secrets and variables → Actions → New repository secret**:

| Secret | Obrigatório? | Função |
|---|---|---|
| `SUPABASE_URL` | Sim | URL do seu projeto Supabase privado |
| `SUPABASE_SERVICE_ROLE_KEY` | Sim | Chave `sb_secret_...` (ou `service_role`) |
| `GROQ_API_KEY` | Recomendado | Classificação principal (Groq Free) |
| `GEMINI_API_KEY` | Opcional | Fallback automático se o Groq atingir cota |
| `GOOGLE_MAPS_API_KEY` | Opcional | Camada 4 de geocodificação (trava automática de 8.500/mês) |

> **Observação:** mesmo sem `GROQ_API_KEY` / `GEMINI_API_KEY`, o worker roda com classificador heurístico local e geocodificação gratuita (Cache → Bairros → OpenStreetMap Nominatim).

## 3. Workflows Ativos
- [`.github/workflows/ingest-crimes-hourly.yml`](../.github/workflows/ingest-crimes-hourly.yml): roda de hora em hora em paralelo nas 5 regiões (`norte`, `nordeste`, `centro-oeste`, `sudeste`, `sul`) + job nacional da **Polícia Federal / PRF**.
- [`.github/workflows/ingest-events-daily.yml`](../.github/workflows/ingest-events-daily.yml): roda 2x por dia buscando shows, corridas de rua, teatro, stand-up, festivais e exposições.
- Ambos aceitam **Run workflow** manual na aba **Actions** (inclusive filtrando uma única cidade).

## 4. Testes Locais Rápidos
```powershell
# Simulação sem gravar nada (sem gastar LLM nem OSM):
python scripts/ingest_worker.py --cidade campo-grande-ms --escopo crime --dry-run --no-llm --no-osm

# Rodada real gravando no Supabase + telemetria em ingestion_runs:
python scripts/ingest_worker.py --cidade campo-grande-ms --escopo all --worker-name local-test
python scripts/ingest_worker.py --escopo pf --worker-name local-pf
```
Depois confira `https://<seu-worker>.workers.dev/api/health` — o campo `lastRun` passará a exibir a última execução gravada em `ingestion_runs`.
