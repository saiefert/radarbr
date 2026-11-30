# RadarBR — Crimes & Trânsito por Cidade

App web estático mobile-first + desktop split pensado para **GitHub Pages** (sem build), focado exclusivamente em **monitoramento horário de crimes e acidentes de trânsito por cidade**:

- **Mapa Interativo de Ocorrências**:
  - **Crimes** (15 categorias estilo *CrimeReports* com ícones dedicados)
  - **Trânsito** (10 categorias de acidentes com placas viárias)
- **Painel de Relatórios com 3 Subabas**: `Todos`, `Crimes` e `Trânsito`, com filtros horários (`1h`, `6h`, `12h`, `24h`, `3d`, `7d`, `15d`, `30d`, `Período`), busca por bairro/rua/fonte, filtro por precisão (`Rua` / `Bairro`) e ordenação.

## Cidades ativas

- **Campo Grande — MS** (`data/campo-grande-ms/`)
- **Maringá — PR** (`data/maringa-pr/`)
- *(Outras cidades — São Paulo, Rio de Janeiro e Salvador — permanecem preservadas no repositório com `"ativa": false` em `data/cidades.json`.)*

## Estrutura do projeto

- `index.html` — interface principal de Crimes & Trânsito (mapa + relatórios).
- `assets/css/style.css` — layout responsivo (mobile-first + split desktop).
- `assets/js/app.js` — controlador multi-cidade, mapa Leaflet e motor de Crimes & Trânsito.
- `data/cidades.json` — cadastro das cidades (`ativa: true/false`).
- `data/<slug>/cidade.json`, `crimes.json`, `transito.json` — dados por cidade.
- `data/crimes.schema.json`, `transito.schema.json` — schemas JSON formais.
- `GROKBOT.md` — guia completo de atualização horária para o Grokbot.

## Como testar localmente

```bash
python -m http.server 8000
```

Abra `http://localhost:8000` ou `http://localhost:8000/?cidade=campo-grande-ms`.
