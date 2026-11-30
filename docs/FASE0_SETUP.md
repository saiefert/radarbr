# Fase 0 — Guia de Ativação (Supabase + Cloudflare Worker)

Este guia conecta o **RadarBR** (código open-source) à sua **base privada no Supabase** e ao **Cloudflare Worker com Edge Cache**, mantendo custo **R$ 0**.

## 1. Criar o Projeto Privado no Supabase
1. Crie seu segundo projeto gratuito no [Supabase](https://supabase.com/dashboard) (região recomendada: `South America (São Paulo)`).
2. Abra **SQL Editor** e execute integralmente o arquivo [`supabase/schema.sql`](../supabase/schema.sql).
   - Isso habilita `postgis`, cria as 7 tabelas (`cities`, `neighborhoods`, `sources`, `occurrences`, `occurrence_sources`, `geocode_cache`, `ingestion_runs`), ativa **RLS sem políticas públicas** (base 100% privada) e cria as RPCs `get_public_feed` e `get_monthly_google_geo_calls`.
3. Em **Project Settings → API**, copie:
   - `Project URL` (`SUPABASE_URL`)
   - `service_role` / Secret key (`SUPABASE_SERVICE_ROLE_KEY`) — **nunca exponha no frontend nem faça commit**.

## 2. Migrar as 5 Cidades Atuais para o Supabase
Primeiro valide localmente (sem enviar nada):
```powershell
python scripts/migrate_json_to_supabase.py --dry-run
```

Depois envie para o seu novo projeto Supabase:
```powershell
$env:SUPABASE_URL="https://SEU-PROJETO.supabase.co"
$env:SUPABASE_SERVICE_ROLE_KEY="sua-service-role-key"
python scripts/migrate_json_to_supabase.py
```

## 3. Subir o Cloudflare Worker (`worker/worker.js`)
1. Copie `.dev.vars.example` para `.dev.vars` **na raiz do projeto** (já ignorado pelo `.gitignore`) e preencha `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` e `INGEST_SECRET`. Os scripts Python leem o mesmo arquivo.
2. Teste localmente com Wrangler:
   ```powershell
   # na raiz do projeto (usa wrangler.jsonc: API + site no mesmo endereço)
   npx wrangler dev
   ```
   Verifique `http://127.0.0.1:8787/api/health` e `http://127.0.0.1:8787/api/cities`.
3. Para publicar em produção (Cloudflare Workers Free):
   ```powershell
   npx wrangler secret put SUPABASE_URL
   npx wrangler secret put SUPABASE_SERVICE_ROLE_KEY
   npx wrangler secret put INGEST_SECRET
   npx wrangler deploy
   ```

## 4. Conectar o Frontend ao Worker
Você tem duas formas de apontar o frontend para o Worker:
- **Teste imediato sem editar código:** abra `http://localhost:8000/?api=https://radarbr-api.SEU-SUBDOMINIO.workers.dev`
- **Produção (GitHub Pages / Cloudflare Pages):** preencha a tag `<meta name="radarbr-api-base" content="https://radarbr-api.SEU-SUBDOMINIO.workers.dev">` em [`index.html`](../index.html).

> Se a URL do Worker ficar vazia ou indisponível, o app faz **fallback automático** para os arquivos locais em `./data/`, mantendo o repositório open-source executável por qualquer pessoa sem credenciais.
