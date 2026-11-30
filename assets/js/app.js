/* RadarBR — Editorial Urban Radar (Left Controls + Neighborhood Stats + Collapsible Right Feed) */
(() => {
  "use strict";

  const URL_PARAMS = new URLSearchParams(window.location.search);
  const RECENT_HOURS_THRESHOLD = 3;
  const AUTO_REFRESH_MS = 15 * 60 * 1000;

  function resolveApiBase() {
    const fromQuery = (URL_PARAMS.get("api") || "").trim();
    const fromGlobal = typeof window.RADARBR_CONFIG?.apiBase === "string" ? window.RADARBR_CONFIG.apiBase.trim() : "";
    const metaEl = document.querySelector('meta[name="radarbr-api-base"]');
    const fromMeta = metaEl ? String(metaEl.getAttribute("content") || "").trim() : "";
    const chosen = fromQuery || fromGlobal || fromMeta;
    return chosen ? chosen.replace(/\/+$/, "") : "";
  }

  const API_BASE = resolveApiBase();

  const BASEMAP_STEPS = [
    { id: "clean", label: "Clean" },
    { id: "streets", label: "Ruas" },
    { id: "satellite", label: "Satélite" },
  ];

  // Censo 2022 population order: most populous capitals first, then most populous cities
  const CITY_POPULATION_FALLBACK = {
    "sao-paulo-sp": 11451999,
    "rio-de-janeiro-rj": 6211223,
    "brasilia-df": 2817381,
    "fortaleza-ce": 2428708,
    "salvador-ba": 2417678,
    "belo-horizonte-mg": 2315560,
    "manaus-am": 2063689,
    "curitiba-pr": 1773718,
    "recife-pe": 1488920,
    "goiania-go": 1437366,
    "porto-alegre-rs": 1332845,
    "belem-pa": 1303403,
    "sao-luis-ma": 1037775,
    "maceio-al": 957916,
    "campo-grande-ms": 898100,
    "teresina-pi": 866300,
    "joao-pessoa-pb": 833932,
    "natal-rn": 751300,
    "cuiaba-mt": 650877,
    "aracaju-se": 602757,
    "florianopolis-sc": 537211,
    "porto-velho-ro": 460434,
    "macapa-ap": 442933,
    "maringa-pr": 409657,
    "boa-vista-rr": 413486,
    "rio-branco-ac": 364756,
    "vitoria-es": 322869,
    "palmas-to": 302692,
  };

  const NATIONAL_PF_CITY = {
    slug: "brasil-pf",
    nome: "Brasil",
    uf: "BR",
    regiao: "nacional",
    rotulo: "Brasil — Polícia Federal / PRF",
    capital: false,
    national: true,
    populacao: 203080756,
    centro: { lat: -14.235, lng: -51.9253 },
    zoom: 4,
    ativa: true,
  };

  const UI_ICONS = {
    shield: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l7 2.8v5.2c0 4.5-3 8.2-7 9.2-4-1-7-4.7-7-9.2V6.3l7-2.8z"/></svg>`,
    traffic: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5L20.5 12 12 20.5 3.5 12 12 3.5z"/><path d="M12 8.5v4"/><circle cx="12" cy="15.5" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    calendar: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="5.5" width="16" height="14.5" rx="2"/><path d="M8 3.5v3.5M16 3.5v3.5M4 10h16"/></svg>`,
    news: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 6.5h14M5 12h14M5 17.5h9"/></svg>`,
    pin: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20.5s6.5-5.3 6.5-10.5a6.5 6.5 0 1 0-13 0c0 5.2 6.5 10.5 6.5 10.5z"/><circle cx="12" cy="10" r="2.2"/></svg>`,
  };

  // Sober, editorial civic palette + crisp 1.8px stroke icons (15 crime categories)
  const CRIME_TYPES = {
    homicidio: {
      id: "homicidio", label: "Homicídio / Letal", short: "Homicídio, latrocínio, feminicídio", color: "#7f1d1d",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8"/><path d="M9 9l6 6M15 9l-6 6"/></svg>`,
    },
    roubo: {
      id: "roubo", label: "Roubo / Assalto", short: "Assalto, mão armada, arrastão", color: "#991b1b",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 10.5c0-3 3.2-5 7.5-5s7.5 2 7.5 5v2c0 2.8-3.2 5-7.5 5s-7.5-2.2-7.5-5v-2z"/><path d="M5.5 11.2h13"/><circle cx="9.2" cy="12.5" r="0.9" fill="currentColor" stroke="none"/><circle cx="14.8" cy="12.5" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    },
    furto: {
      id: "furto", label: "Furto", short: "Celular, comércio, bicicleta, fios", color: "#b45309",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.5 9.5h11l-1 10H7.5l-1-10z"/><path d="M9 9.5V7.5a3 3 0 0 1 6 0v2"/><path d="M12 13v3"/></svg>`,
    },
    invasao: {
      id: "invasao", label: "Invasão / Arromb.", short: "Arrombamento residencial ou comercial", color: "#9a3412",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 10.5L12 4.5l8 6"/><path d="M6 10v9.5h12V10"/><path d="M10 19.5v-5.5h4v5.5"/></svg>`,
    },
    veiculo: {
      id: "veiculo", label: "Veículo", short: "Furto ou roubo de carro e moto", color: "#854d0e",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 13.5l1.6-4.2A1.8 1.8 0 0 1 7.8 8h8.4a1.8 1.8 0 0 1 1.7 1.3l1.6 4.2"/><rect x="4" y="13.5" width="16" height="4.2" rx="1.2"/><circle cx="7.5" cy="15.6" r="0.9" fill="currentColor" stroke="none"/><circle cx="16.5" cy="15.6" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    },
    trafico: {
      id: "trafico", label: "Tráfico / Drogas", short: "Entorpecentes e apreensões", color: "#5b21b6",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.5 6.5l7 7a4 4 0 1 1-5.7 5.7l-7-7a4 4 0 1 1 5.7-5.7z"/><path d="M8.5 15.5l7-7"/></svg>`,
    },
    agressao: {
      id: "agressao", label: "Agressão / Lesão", short: "Lesão corporal, briga, ameaça", color: "#c2410c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 3.5L5.5 13h6l-1 7.5L18.5 11h-6l.5-7.5z"/></svg>`,
    },
    violencia_domestica: {
      id: "violencia_domestica", label: "Violência Doméstica", short: "Lei Maria da Penha, medida protetiva", color: "#881337",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 10.5L12 4.5l8 6"/><path d="M6.5 10.5v9h11v-9"/><path d="M12 10.5v3.5"/><circle cx="12" cy="16.5" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    },
    violencia_sexual: {
      id: "violencia_sexual", label: "Crime Sexual", short: "Estupro, importunação, assédio", color: "#701a75",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l7 2.8v5.2c0 4.5-3 8.2-7 9.2-4-1-7-4.7-7-9.2V6.3l7-2.8z"/><path d="M9.5 9.5l5 5M14.5 9.5l-5 5"/></svg>`,
    },
    arma: {
      id: "arma", label: "Arma / Disparo", short: "Tiroteio, disparo, porte ilegal", color: "#9f1239",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="6.5"/><circle cx="12" cy="12" r="2.2"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/></svg>`,
    },
    incendio: {
      id: "incendio", label: "Incêndio Criminoso", short: "Fogo criminoso, explosivo", color: "#9a3412",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12.5 4c.6 2.8-1.6 4.4-1.6 6.4 0 1 .8 1.8 1.8 1.8 1.3 0 2.1-1.1 2.3-2.6 1.8 1.6 2.9 3.6 2.9 5.8a6 6 0 1 1-12 0c0-2.9 1.8-5.1 3.8-7.1 1-1 2.1-2.3 2.8-4.3z"/></svg>`,
    },
    vandalismo: {
      id: "vandalismo", label: "Vandalismo / Dano", short: "Depredação, pichação, dano", color: "#475569",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="7.5" y="9" width="9" height="10.5" rx="1.6"/><path d="M9.5 9V7a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v2"/><path d="M15.5 5l2-1M16.5 7.5h2"/></svg>`,
    },
    estelionato: {
      id: "estelionato", label: "Estelionato / Golpe", short: "Golpe, fraude, extorsão", color: "#1e40af",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="6.5" width="16" height="11" rx="2"/><path d="M4 10.5h16"/><path d="M14.5 13.5l2.2 2.2M16.7 13.5l-2.2 2.2"/></svg>`,
    },
    operacao_policial: {
      id: "operacao_policial", label: "Operação / Prisão", short: "Mandado, flagrante, PF/PC/PM", color: "#1e3a5f",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l7 2.8v5.2c0 4.5-3 8.2-7 9.2-4-1-7-4.7-7-9.2V6.3l7-2.8z"/><path d="M9.5 12l1.8 1.8 3.6-3.8"/></svg>`,
    },
    outro: {
      id: "outro", label: "Outra Ocorrência", short: "Outros registros policiais", color: "#334155",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4.5L4 18.5h16L12 4.5z"/><path d="M12 10v3.8"/><circle cx="12" cy="16.2" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    },
  };

  // Sober traffic catalog (10 categories)
  const TRAFFIC_TYPES = {
    fatal: {
      id: "fatal", label: "Acidente Fatal", short: "Acidente com óbito", color: "#7f1d1d",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 5v14M7.5 9.5h9"/></svg>`,
    },
    atropelamento: {
      id: "atropelamento", label: "Atropelamento", short: "Pedestre atingido na via", color: "#9a3412",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="5.8" r="1.8"/><path d="M12 8.5l-1 5-2.8 4.5M11 13.5l4.2 1.5 1.8 3M8.8 11l3.2-1.2 3.2 1.2"/></svg>`,
    },
    moto: {
      id: "moto", label: "Acidente de Moto", short: "Queda ou colisão de moto", color: "#b45309",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="6.5" cy="16" r="2.6"/><circle cx="17.5" cy="16" r="2.6"/><path d="M9.2 16h3.8l2.2-5h-3.8l-1.4 2.8H8M14 7.8h2.8l1.2 3.4"/></svg>`,
    },
    colisao: {
      id: "colisao", label: "Colisão / Batida", short: "Batida entre veículos, cruzamento", color: "#a16207",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 15.5l1.4-3.5A1.5 1.5 0 0 1 6.8 11h3.5l1 2.2H4v2.3z"/><path d="M20 15.5l-1.4-3.5A1.5 1.5 0 0 0 17.2 11h-3.5l-1 2.2H20v2.3z"/><path d="M12 5v2.8M9.8 6.5l1.3 1.5M14.2 6.5l-1.3 1.5"/></svg>`,
    },
    capotamento: {
      id: "capotamento", label: "Capotamento", short: "Capotamento ou saída de pista", color: "#92400e",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8a7 7 0 0 0-12 0"/><path d="M15.8 5.5L18.2 8l-2.8.8"/><rect x="6.5" y="13" width="11" height="4" rx="1.2"/></svg>`,
    },
    ciclista: {
      id: "ciclista", label: "Ciclista / Bike", short: "Bicicleta ou ciclovia", color: "#0f766e",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="6.5" cy="16" r="2.8"/><circle cx="17.5" cy="16" r="2.8"/><path d="M6.5 16l3.8-6h3.8l3.4 6M10.3 10l1.5 6H6.5"/></svg>`,
    },
    onibus_caminhao: {
      id: "onibus_caminhao", label: "Ônibus / Caminhão", short: "Veículo pesado, carreta", color: "#1e40af",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3.5" y="7.5" width="11" height="8.5" rx="1.4"/><path d="M14.5 10.2h3.5l2 2.6V16h-5.5v-5.8z"/><circle cx="7.2" cy="17.2" r="1.5"/><circle cx="17.2" cy="17.2" r="1.5"/></svg>`,
    },
    embriaguez: {
      id: "embriaguez", label: "Embriaguez / Perigo", short: "Bafômetro, racha, fuga", color: "#5b21b6",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="7"/><path d="M6.5 6.5l11 11"/></svg>`,
    },
    rodovia: {
      id: "rodovia", label: "Rodovia / Trevo", short: "BR, rodovia, anel viário", color: "#475569",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7.5 19.5L10 4.5M16.5 19.5L14 4.5M12 7v2.3M12 12v2.3M12 17v2.5"/></svg>`,
    },
    outro: {
      id: "outro", label: "Outro Acidente", short: "Pane, carga ou via obstruída", color: "#64748b",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4.5L4 18.5h16L12 4.5z"/><path d="M12 10v3.8"/><circle cx="12" cy="16.2" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    },
  };

  // Sober civic/cultural events catalog (8 categories)
  const EVENT_TYPES = {
    show_musica: {
      id: "show_musica", label: "Shows & Música", short: "Shows, concertos, música ao vivo", color: "#166534",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 17.5V6l10-2v11.5"/><circle cx="6.5" cy="17.5" r="2.5"/><circle cx="16.5" cy="15.5" r="2.5"/></svg>`,
    },
    teatro_standup: {
      id: "teatro_standup", label: "Teatro & Stand-up", short: "Teatro, comédia, espetáculos", color: "#4338ca",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 6.5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v4.5a7 7 0 0 1-14 0V6.5z"/><circle cx="9.5" cy="9.5" r="0.9" fill="currentColor" stroke="none"/><circle cx="14.5" cy="9.5" r="0.9" fill="currentColor" stroke="none"/><path d="M9.5 13c1 1 4 1 5 0"/></svg>`,
    },
    esporte_corrida: {
      id: "esporte_corrida", label: "Corrida & Esportes", short: "Corrida de rua, pedal, torneios", color: "#0369a1",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="14.5" cy="5.5" r="1.8"/><path d="M9 11l3-1.8 2.8 1.8 2.7-.8M12 9.2l-1.8 5.5 3.6 1.8.8 3.5M10.2 14.7L6.5 17.5"/></svg>`,
    },
    festival_feira: {
      id: "festival_feira", label: "Festivais & Feiras", short: "Festas, gastronomia, feiras", color: "#15803d",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 10l8-5.5L20 10"/><path d="M6 10v8.5h12V10"/><path d="M10 18.5v-4.5h4v4.5"/></svg>`,
    },
    exposicao_arte: {
      id: "exposicao_arte", label: "Exposições & Arte", short: "Museus, galerias, cinema", color: "#6d28d9",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="5" width="16" height="14" rx="2"/><circle cx="9" cy="10" r="1.4"/><path d="M5 17l4.5-4.5 3.5 3.5 2.5-2.5L19 17"/></svg>`,
    },
    familia_infantil: {
      id: "familia_infantil", label: "Família & Parques", short: "Atrações infantis, parques, lazer", color: "#0f766e",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4l2 4.8 5.2.6-3.9 3.4 1.2 5.2-4.5-2.8-4.5 2.8 1.2-5.2L4.8 9.4 10 8.8 12 4z"/></svg>`,
    },
    comunidade_acao: {
      id: "comunidade_acao", label: "Ações Comunitárias", short: "Mutirões, serviços, vacinação, pets", color: "#1d4ed8",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="8.5" r="2.3"/><circle cx="15.8" cy="9.2" r="1.8"/><path d="M4.5 18.5a4.5 4.5 0 0 1 9 0"/><path d="M14 18.5a3.5 3.5 0 0 1 5.5 0"/></svg>`,
    },
    outro_evento: {
      id: "outro_evento", label: "Outras Atrações", short: "Agenda cultural local", color: "#047857",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4.5" y="5.5" width="15" height="14" rx="2"/><path d="M8.5 3.5v3.5M15.5 3.5v3.5M4.5 10h15"/></svg>`,
    },
  };

  const GRAVIDADE_LABELS = { fatal: "Fatal", grave: "Grave", leve: "Leve", sem_vitimas: "Sem vítimas" };

  const TIME_WINDOWS = [
    { id: "0", label: "Todos", hourly: false },
    { id: "1h", label: "1h", hours: 1, hourly: true },
    { id: "6h", label: "6h", hours: 6, hourly: true },
    { id: "24h", label: "24h", hours: 24, hourly: true },
    { id: "3d", label: "3d", days: 3, hourly: false },
    { id: "7d", label: "7d", days: 7, hourly: false },
    { id: "30d", label: "30d", days: 30, hourly: false },
    { id: "custom", label: "Período", hourly: false },
  ];

  const state = {
    mobileTab: "mapa", // "mapa" | "bairros" | "relatorios"
    leftTab: "filtros", // "filtros" | "bairros"
    cities: [],
    currentCitySlug: "campo-grande-ms",
    cityMeta: null,
    cityGeo: null,
    basemap: "clean",
    usingApi: Boolean(API_BASE),

    cityComboOpen: false,
    citySearchQuery: "",
    cityHighlightedIndex: 0,

    showCrimes: true,
    showTraffic: true,
    showEvents: true,

    // Click-to-focus set: empty = show all enabled layers; non-empty = show ONLY focused "kind:tipo" items!
    focusedTypes: new Set(),
    selectedBairro: "", // normalized bairro key
    selectedBairroLabel: "",
    bairroSearchQuery: "",

    crimesFeed: null,
    crimes: [],
    eventsFeed: null,
    events: [],
    trafficFeed: null,
    traffic: [],

    expandedLayers: new Set(["crimes"]),
    leftPanelCollapsed: false,
    mobileLeftOpen: false,
    rightFeedCollapsed: false,

    timeWindow: "0",
    dateFrom: "",
    dateTo: "",
    query: "",
    precisao: "todas",
    sort: "recente",
  };

  let map = null;
  let baseLayers = {};
  let currentBaseLayer = null;
  let crimeLayer = null;
  let eventLayer = null;
  let trafficLayer = null;
  const crimeMarkers = new Map();
  const eventMarkers = new Map();
  const trafficMarkers = new Map();

  const el = {
    cityCombo: document.getElementById("cityCombo"),
    cityComboTrigger: document.getElementById("cityComboTrigger"),
    cityComboValue: document.getElementById("cityComboValue"),
    cityComboPopover: document.getElementById("cityComboPopover"),
    citySearchInput: document.getElementById("citySearchInput"),
    cityComboList: document.getElementById("cityComboList"),

    refreshFeedBtn: document.getElementById("refreshFeedBtn"),
    feedStatus: document.getElementById("feedStatus"),
    feedStatusText: document.getElementById("feedStatusText"),
    toggleFeedPanelBtn: document.getElementById("toggleFeedPanelBtn"),
    headerFeedCount: document.getElementById("headerFeedCount"),
    mobileStatusStrip: document.getElementById("mobileStatusStrip"),
    mobileStatusText: document.getElementById("mobileStatusText"),

    statusModal: document.getElementById("statusModal"),
    statusModalBackdrop: document.getElementById("statusModalBackdrop"),
    statusModalClose: document.getElementById("statusModalClose"),
    statusModalRefresh: document.getElementById("statusModalRefresh"),
    statusModalBody: document.getElementById("statusModalBody"),

    cycleBasemapBtn: document.getElementById("cycleBasemapBtn"),
    cycleBasemapLabel: document.getElementById("cycleBasemapLabel"),
    fitBoundsBtn: document.getElementById("fitBoundsBtn"),
    fitBoundsMobileBtn: document.getElementById("fitBoundsMobileBtn"),

    leftPanel: document.getElementById("leftPanel"),
    leftPanelBackdrop: document.getElementById("leftPanelBackdrop"),
    leftPanelTotal: document.getElementById("leftPanelTotal"),
    leftBairrosTotal: document.getElementById("leftBairrosTotal"),
    leftActiveBar: document.getElementById("leftActiveBar"),
    leftFiltersBody: document.getElementById("leftFiltersBody"),
    leftBairrosBody: document.getElementById("leftBairrosBody"),
    collapseLeftPanelBtn: document.getElementById("collapseLeftPanelBtn"),
    openLeftPanelBtn: document.getElementById("openLeftPanelBtn"),
    openLeftCount: document.getElementById("openLeftCount"),
    openLeftBadge: document.getElementById("openLeftBadge"),

    feedDrawer: document.getElementById("feedDrawer"),
    openRightFeedBtn: document.getElementById("openRightFeedBtn"),
    openRightCount: document.getElementById("openRightCount"),

    reportView: document.getElementById("reportView"),
    navReportsCount: document.getElementById("navReportsCount"),
    toast: document.getElementById("toast"),
  };

  function isDesktop() {
    return window.innerWidth >= 840;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function normalizeText(str) {
    return String(str ?? "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function hashString(str) {
    let h = 2166136261;
    for (let i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return Math.abs(h);
  }

  let toastTimer = null;
  function showToast(msg) {
    if (!el.toast) return;
    el.toast.textContent = msg;
    el.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.toast.hidden = true;
    }, 2400);
  }

  function sortCitiesByPopulation(list) {
    return [...list].sort((a, b) => {
      if (Boolean(a.national) !== Boolean(b.national)) return a.national ? -1 : 1;
      const capA = Boolean(a.capital);
      const capB = Boolean(b.capital);
      if (capA !== capB) return capA ? -1 : 1;
      const popA = Number(a.populacao) || CITY_POPULATION_FALLBACK[a.slug] || 0;
      const popB = Number(b.populacao) || CITY_POPULATION_FALLBACK[b.slug] || 0;
      if (popB !== popA) return popB - popA;
      return String(a.nome || "").localeCompare(String(b.nome || ""), "pt-BR");
    });
  }

  // ==================== TIMESTAMP HELPERS ====================
  function parseEventTimestamp(raw) {
    if (raw.data_hora) {
      const t = Date.parse(String(raw.data_hora).trim());
      if (Number.isFinite(t)) {
        const d = new Date(t);
        const yyyy = d.getFullYear();
        const mm = String(d.getMonth() + 1).padStart(2, "0");
        const dd = String(d.getDate()).padStart(2, "0");
        const hh = String(d.getHours()).padStart(2, "0");
        const mi = String(d.getMinutes()).padStart(2, "0");
        return { ms: t, data: `${yyyy}-${mm}-${dd}`, hora: `${hh}:${mi}`, hasHora: true };
      }
    }
    const dataStr = String(raw.data || "").trim();
    const horaRaw = String(raw.hora || "").trim();
    const horaMatch = horaRaw.match(/^(\d{1,2}):(\d{2})(?::(\d{2}))?/);
    const hora = horaMatch ? `${horaMatch[1].padStart(2, "0")}:${horaMatch[2]}` : "";

    if (/^\d{4}-\d{2}-\d{2}$/.test(dataStr)) {
      const [y, m, d] = dataStr.split("-").map(Number);
      if (horaMatch) {
        const dt = new Date(y, m - 1, d, Number(horaMatch[1]), Number(horaMatch[2]), Number(horaMatch[3] || 0));
        return { ms: dt.getTime(), data: dataStr, hora, hasHora: true };
      }
      const dt = new Date(y, m - 1, d, 12, 0, 0);
      return { ms: dt.getTime(), data: dataStr, hora: "", hasHora: false };
    }

    const fallbackMs = dataStr ? Date.parse(dataStr) : 0;
    return { ms: Number.isFinite(fallbackMs) ? fallbackMs : 0, data: dataStr, hora, hasHora: Boolean(hora) };
  }

  function isEventRecent(item) {
    if (item.nova) return true;
    if (!item.timestampMs) return false;
    const diffMs = Date.now() - item.timestampMs;
    return diffMs >= -3600000 && diffMs <= RECENT_HOURS_THRESHOLD * 3600000;
  }

  function formatRelativeTime(ms, hasHora) {
    if (!ms) return "";
    const diffMs = Date.now() - ms;
    const diffMin = Math.round(diffMs / 60000);
    if (hasHora && diffMin >= 0 && diffMin < 60) return diffMin <= 1 ? "agora" : `há ${diffMin} min`;
    const diffHours = Math.round(diffMs / 3600000);
    if (hasHora && diffHours >= 0 && diffHours < 24) return `há ${diffHours}h`;
    const today = new Date();
    today.setHours(12, 0, 0, 0);
    const diffDays = Math.round((today.getTime() - ms) / 86400000);
    if (diffDays <= 0) return "hoje";
    if (diffDays === 1) return "ontem";
    if (diffDays < 90) return `há ${diffDays}d`;
    return "";
  }

  function formatEventDateTime(item) {
    if (!item.timestampMs) return item.data || "";
    const d = new Date(item.timestampMs);
    const datePart = d.toLocaleDateString("pt-BR", { day: "2-digit", month: "short" });
    const timePart = item.hora ? ` · ${item.hora}` : "";
    const rel = formatRelativeTime(item.timestampMs, item.hasHora);
    return `${datePart}${timePart}${rel ? ` (${rel})` : ""}`;
  }

  function formatUpdatedPill(isoStr) {
    if (!isoStr) return "Sem atualização ainda";
    const t = Date.parse(isoStr);
    if (!Number.isFinite(t)) return `Atualizado: ${isoStr}`;
    const d = new Date(t);
    const hhmm = d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
    const diffMin = Math.max(0, Math.round((Date.now() - t) / 60000));
    if (diffMin < 2) return `Atualizado ${hhmm} · agora`;
    if (diffMin < 60) return `Atualizado ${hhmm} · há ${diffMin}m`;
    const diffH = Math.round(diffMin / 60);
    if (diffH < 24) return `Atualizado ${hhmm} · há ${diffH}h`;
    const dd = d.toLocaleDateString("pt-BR", { day: "2-digit", month: "short" });
    return `Atualizado ${dd} ${hhmm}`;
  }

  // ==================== TYPE RESOLVERS & GEOCODING ====================
  function resolveCrimeType(rawTipo) {
    const norm = normalizeText(rawTipo || "").replace(/[\s/-]+/g, "_");
    if (!norm) return "outro";
    if (CRIME_TYPES[norm]) return norm;
    const text = normalizeText(rawTipo || "");
    if (/\b(homicidio|latrocinio|feminicidio|assassinato|execucao|cadaver|morte violenta)\b/.test(text)) return "homicidio";
    if (/\b(maria da penha|violencia domestica|medida protetiva|domestica)\b/.test(text)) return "violencia_domestica";
    if (/\b(estupro|sexual|importunacao|assedio|abuso|ato obsceno)\b/.test(text)) return "violencia_sexual";
    if (/\b(veiculo|carro|moto|motocicleta|caminhonete|automovel|caminhao)\b/.test(text)) return "veiculo";
    if (/\b(invasao|arrombamento|burglary|residencia|domiciliar)\b/.test(text)) return "invasao";
    if (/\b(roubo|assalto|arrastao|sequestro|mao armada)\b/.test(text)) return "roubo";
    if (/\b(furto|subtracao|larceny|theft)\b/.test(text)) return "furto";
    if (/\b(trafico|droga|entorpecente|cocaina|maconha|crack|biqueira)\b/.test(text)) return "trafico";
    if (/\b(tiroteio|disparo|arma|armamento|municao|pistola|revolver|tiro)\b/.test(text)) return "arma";
    if (/\b(incendio|fogo|explosivo|arson)\b/.test(text)) return "incendio";
    if (/\b(vandalismo|dano|depredacao|pichacao|quebra)\b/.test(text)) return "vandalismo";
    if (/\b(estelionato|golpe|fraude|extorsao|falsificacao)\b/.test(text)) return "estelionato";
    if (/\b(agressao|lesao corporal|espancamento|esfaqueamento|briga|ameaca|vias de fato|violencia)\b/.test(text)) return "agressao";
    if (/\b(operacao|prisao|mandado|foragido|captura|flagrante|receptacao|policial)\b/.test(text)) return "operacao_policial";
    return "outro";
  }

  function resolveTrafficType(rawTipo) {
    const norm = normalizeText(rawTipo || "").replace(/[\s/-]+/g, "_");
    if (!norm) return "outro";
    if (TRAFFIC_TYPES[norm]) return norm;
    const text = normalizeText(rawTipo || "");
    if (/\b(fatal|morte|obito|morre|morreu|vitima fatal)\b/.test(text)) return "fatal";
    if (/\b(atropelamento|atropela|pedestre)\b/.test(text)) return "atropelamento";
    if (/\b(ciclista|bicicleta|bike|patinete|ciclovia)\b/.test(text)) return "ciclista";
    if (/\b(embriaguez|alcool|bafometro|embriagado|racha|direcao perigosa|fuga)\b/.test(text)) return "embriaguez";
    if (/\b(capotamento|capota|tombamento|tomba|saida de pista|ribanceira)\b/.test(text)) return "capotamento";
    if (/\b(onibus|caminhao|carreta|bitrem|pesado|van escolar)\b/.test(text)) return "onibus_caminhao";
    if (/\b(moto|motocicleta|motoneta|motoboy|motociclista)\b/.test(text)) return "moto";
    if (/\b(rodovia|estrada|trevo|contorno|anel viario|vicinal|br-\d+|ms-\d+|sp-\d+|pr-\d+)\b/.test(text)) return "rodovia";
    if (/\b(colisao|batida|engavetamento|choque|abalroamento|cruzamento)\b/.test(text)) return "colisao";
    return "outro";
  }

  function resolveEventType(rawTipo) {
    const norm = normalizeText(rawTipo || "").replace(/[\s/-]+/g, "_");
    if (!norm) return "outro_evento";
    if (EVENT_TYPES[norm]) return norm;
    const text = normalizeText(rawTipo || "");
    if (/\b(show|musica|concerto|banda|dj|sertanejo|rock|samba|pagode|orquestra)\b/.test(text)) return "show_musica";
    if (/\b(teatro|standup|stand up|comedia|espetaculo|peca|danca|circo)\b/.test(text)) return "teatro_standup";
    if (/\b(corrida|maratona|caminhada|esporte|ciclismo|pedal|torneio|campeonato|futebol)\b/.test(text)) return "esporte_corrida";
    if (/\b(festival|feira|gastronomia|natal|encantada|junina|carnaval|arrai|food truck)\b/.test(text)) return "festival_feira";
    if (/\b(exposicao|museu|galeria|arte|cinema|mostra|fotografia|livro)\b/.test(text)) return "exposicao_arte";
    if (/\b(familia|infantil|crianca|parque|lazer|piquenique|brinquedo|zoo)\b/.test(text)) return "familia_infantil";
    if (/\b(mutirao|comunidade|vacinacao|adocao|prefeitura|servico|acao social|saude)\b/.test(text)) return "comunidade_acao";
    return "outro_evento";
  }

  function resolveGravidade(rawGrav, resolvedTipo) {
    const g = normalizeText(rawGrav || "").replace(/[\s-]+/g, "_");
    if (GRAVIDADE_LABELS[g]) return g;
    if (g.includes("fatal") || g.includes("morte") || g.includes("obito")) return "fatal";
    if (g.includes("grave")) return "grave";
    if (g.includes("leve") || g.includes("ferido")) return "leve";
    if (g.includes("sem") || g.includes("material")) return "sem_vitimas";
    return resolvedTipo === "fatal" ? "fatal" : "";
  }

  function resolveCoords(raw, index, prefix = "evt") {
    const rawLat = Number(raw.lat);
    const rawLng = Number(raw.lng);
    if (Number.isFinite(rawLat) && Number.isFinite(rawLng) && rawLat !== 0 && rawLng !== 0) {
      const precNorm = normalizeText(raw.precisao || "");
      const precisao =
        precNorm === "rua"
          ? "rua"
          : precNorm === "cidade"
          ? "cidade"
          : precNorm === "bairro"
          ? "bairro"
          : raw.endereco || raw.local_nome
          ? "rua"
          : "bairro";
      return { lat: rawLat, lng: rawLng, precisao };
    }

    const bairros = state.cityGeo?.bairros || {};
    const keysToTry = [normalizeText(raw.bairro || ""), normalizeText(raw.endereco || "")].filter(Boolean);
    let match = null;
    for (const key of keysToTry) {
      if (bairros[key]) {
        match = bairros[key];
        break;
      }
      const found = Object.keys(bairros).find((k) => key.includes(k) || k.includes(key));
      if (found) {
        match = bairros[found];
        break;
      }
    }
    const center = state.cityGeo?.centro || state.cityMeta?.centro || { lat: -20.4697, lng: -54.6201 };
    const base = match || center;
    const seed = hashString(`${prefix}-${raw.id || raw.titulo || index}`);
    const angle = (seed % 360) * (Math.PI / 180);
    const dist = 0.001 + (seed % 6) * 0.0003;
    return {
      lat: Number((base.lat + Math.sin(angle) * dist).toFixed(5)),
      lng: Number((base.lng + Math.cos(angle) * dist).toFixed(5)),
      precisao: "bairro",
    };
  }

  function applySpiralJitter(items, angleOffset = 0) {
    const buckets = new Map();
    for (const item of items) {
      const key = `${item.lat.toFixed(4)},${item.lng.toFixed(4)}`;
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key).push(item);
    }
    for (const group of buckets.values()) {
      if (group.length <= 1) continue;
      group.forEach((item, i) => {
        if (i === 0) return;
        const angle = ((i * 137.508 + angleOffset) * Math.PI) / 180;
        const radius = 0.0004 + Math.floor(i / 6) * 0.00028;
        item.displayLat = Number((item.lat + Math.sin(angle) * radius).toFixed(5));
        item.displayLng = Number((item.lng + Math.cos(angle) * radius).toFixed(5));
      });
    }
  }

  // ==================== DATA INGESTION ====================
  function ingestCrimes(rawData) {
    if (!rawData) {
      state.crimesFeed = null;
      state.crimes = [];
      return;
    }
    const list = Array.isArray(rawData)
      ? rawData
      : Array.isArray(rawData.ocorrencias)
      ? rawData.ocorrencias
      : Array.isArray(rawData.crimes)
      ? rawData.crimes
      : [];
    state.crimesFeed = Array.isArray(rawData) ? null : rawData;

    const cityName = state.cityMeta?.nome || "Campo Grande";
    const normalized = list
      .filter((x) => x && typeof x === "object")
      .map((raw, idx) => {
        const tipo = resolveCrimeType(raw.tipo);
        const coords = resolveCoords(raw, idx, "crime");
        const ts = parseEventTimestamp(raw);
        const linkRaw = typeof raw.link === "string" ? raw.link.trim() : "";
        const link = /^https?:\/\//i.test(linkRaw) ? linkRaw : "";
        const bairro = String(raw.bairro || "").trim();
        return {
          kind: "crimes",
          id: String(raw.id || `crime-${idx + 1}-${hashString(`${raw.titulo || tipo}-${ts.data}-${ts.hora}`)}`),
          data: ts.data,
          hora: ts.hora,
          hasHora: ts.hasHora,
          timestampMs: ts.ms,
          tipo,
          tipoOriginal: String(raw.tipo || ""),
          titulo: String(raw.titulo || CRIME_TYPES[tipo].label),
          cidade: String(raw.cidade || cityName),
          uf: String(raw.uf || ""),
          bairro,
          bairroNorm: normalizeText(bairro),
          endereco: String(raw.endereco || "").trim(),
          lat: coords.lat,
          lng: coords.lng,
          displayLat: coords.lat,
          displayLng: coords.lng,
          precisao: coords.precisao,
          nova: Boolean(raw.nova),
          esfera: String(raw.esfera || "municipal"),
          origem: String(raw.origem || "midia"),
          fontesExtras: Number(raw.fontes_extras) || 0,
          fonte: String(raw.fonte || state.crimesFeed?.fonte || ""),
          link,
          descricao: String(raw.descricao || raw.resumo || ""),
        };
      });

    normalized.sort((a, b) => (b.timestampMs || 0) - (a.timestampMs || 0));
    applySpiralJitter(normalized, 0);
    state.crimes = normalized;
  }

  function isEventActiveNow(item) {
    if (item.kind !== "eventos") return false;
    const todayStr = new Date().toISOString().slice(0, 10);
    const start = item.data || "";
    const end = item.dataFim || start;
    if (!start) return false;
    return todayStr >= start && todayStr <= end;
  }

  function ingestEvents(rawData) {
    if (!rawData) {
      state.eventsFeed = null;
      state.events = [];
      return;
    }
    const list = Array.isArray(rawData)
      ? rawData
      : Array.isArray(rawData.ocorrencias)
      ? rawData.ocorrencias
      : Array.isArray(rawData.eventos)
      ? rawData.eventos
      : [];
    state.eventsFeed = Array.isArray(rawData) ? null : rawData;

    const cityName = state.cityMeta?.nome || "Campo Grande";
    const normalized = list
      .filter((x) => x && typeof x === "object")
      .map((raw, idx) => {
        const tipo = resolveEventType(raw.tipo);
        const coords = resolveCoords(raw, idx + 20000, "evento");
        const ts = parseEventTimestamp(raw);
        const linkRaw = typeof raw.link === "string" ? raw.link.trim() : "";
        const link = /^https?:\/\//i.test(linkRaw) ? linkRaw : "";
        const dataFim = typeof raw.data_fim === "string" ? raw.data_fim.trim() : "";
        const endTs = dataFim ? parseEventTimestamp({ data: dataFim, hora: raw.hora_fim || "23:59" }).ms : ts.ms;
        const bairro = String(raw.bairro || "").trim();
        return {
          kind: "eventos",
          id: String(raw.id || `evento-${idx + 1}-${hashString(`${raw.titulo || tipo}-${ts.data}-${ts.hora}`)}`),
          data: ts.data,
          hora: ts.hora,
          dataFim,
          horaFim: String(raw.hora_fim || "").trim(),
          hasHora: ts.hasHora,
          timestampMs: ts.ms,
          endTimestampMs: endTs || ts.ms,
          tipo,
          tipoOriginal: String(raw.tipo || ""),
          titulo: String(raw.titulo || EVENT_TYPES[tipo].label),
          cidade: String(raw.cidade || cityName),
          localNome: String(raw.local_nome || "").trim(),
          bairro,
          bairroNorm: normalizeText(bairro),
          endereco: String(raw.endereco || "").trim(),
          lat: coords.lat,
          lng: coords.lng,
          displayLat: coords.lat,
          displayLng: coords.lng,
          precisao: coords.precisao,
          nova: Boolean(raw.nova),
          gratuito: typeof raw.gratuito === "boolean" ? raw.gratuito : null,
          origem: String(raw.origem || "midia"),
          fontesExtras: Number(raw.fontes_extras) || 0,
          fonte: String(raw.fonte || state.eventsFeed?.fonte || ""),
          link,
          descricao: String(raw.descricao || raw.resumo || ""),
        };
      });

    normalized.sort((a, b) => (a.timestampMs || 0) - (b.timestampMs || 0));
    applySpiralJitter(normalized, 90);
    state.events = normalized;
  }

  function ingestTraffic(rawData) {
    if (!rawData) {
      state.trafficFeed = null;
      state.traffic = [];
      return;
    }
    const list = Array.isArray(rawData)
      ? rawData
      : Array.isArray(rawData.ocorrencias)
      ? rawData.ocorrencias
      : Array.isArray(rawData.acidentes)
      ? rawData.acidentes
      : [];
    state.trafficFeed = Array.isArray(rawData) ? null : rawData;

    const cityName = state.cityMeta?.nome || "Campo Grande";
    const normalized = list
      .filter((x) => x && typeof x === "object")
      .map((raw, idx) => {
        const tipo = resolveTrafficType(raw.tipo);
        const coords = resolveCoords(raw, idx + 10000, "traffic");
        const ts = parseEventTimestamp(raw);
        const linkRaw = typeof raw.link === "string" ? raw.link.trim() : "";
        const link = /^https?:\/\//i.test(linkRaw) ? linkRaw : "";
        const bairro = String(raw.bairro || "").trim();
        return {
          kind: "transito",
          id: String(raw.id || `transito-${idx + 1}-${hashString(`${raw.titulo || tipo}-${ts.data}-${ts.hora}`)}`),
          data: ts.data,
          hora: ts.hora,
          hasHora: ts.hasHora,
          timestampMs: ts.ms,
          tipo,
          tipoOriginal: String(raw.tipo || ""),
          gravidade: resolveGravidade(raw.gravidade, tipo),
          titulo: String(raw.titulo || TRAFFIC_TYPES[tipo].label),
          cidade: String(raw.cidade || cityName),
          bairro,
          bairroNorm: normalizeText(bairro),
          endereco: String(raw.endereco || "").trim(),
          lat: coords.lat,
          lng: coords.lng,
          displayLat: coords.lat,
          displayLng: coords.lng,
          precisao: coords.precisao,
          nova: Boolean(raw.nova),
          fonte: String(raw.fonte || state.trafficFeed?.fonte || ""),
          link,
          descricao: String(raw.descricao || raw.resumo || ""),
        };
      });

    normalized.sort((a, b) => (b.timestampMs || 0) - (a.timestampMs || 0));
    applySpiralJitter(normalized, 45);
    state.traffic = normalized;
  }

  // ==================== FILTERING (CLICK-TO-FOCUS + NEIGHBORHOOD) ====================
  function getCatalogByKind(kind) {
    if (kind === "transito") return TRAFFIC_TYPES;
    if (kind === "eventos") return EVENT_TYPES;
    return CRIME_TYPES;
  }

  function isLayerEnabled(kind) {
    if (kind === "transito") return state.showTraffic;
    if (kind === "eventos") return state.showEvents;
    return state.showCrimes;
  }

  function hasTypeFocus() {
    return state.focusedTypes.size > 0;
  }

  function isTypeAllowed(kind, tipo) {
    if (hasTypeFocus()) {
      return state.focusedTypes.has(`${kind}:${tipo}`);
    }
    return isLayerEnabled(kind);
  }

  function matchesTimeWindow(item) {
    if (state.timeWindow === "0") return true;
    if (state.timeWindow === "custom") {
      if (!state.dateFrom && !state.dateTo) return true;
      if (!item.data) return false;
      const itemEnd = item.dataFim || item.data;
      if (state.dateFrom && itemEnd < state.dateFrom) return false;
      if (state.dateTo && item.data > state.dateTo) return false;
      return true;
    }
    const win = TIME_WINDOWS.find((w) => w.id === state.timeWindow);
    if (!win) return true;
    if (!item.timestampMs) return false;

    if (item.kind === "eventos") {
      if (isEventActiveNow(item)) return true;
      const now = Date.now();
      const horizon = win.hours ? now + win.hours * 3600000 : now + (win.days || 30) * 86400000;
      const startFloor = win.hours ? now - win.hours * 3600000 : now - (win.days || 30) * 86400000;
      const endMs = item.endTimestampMs || item.timestampMs;
      return endMs >= startFloor && item.timestampMs <= horizon;
    }

    if (win.hours) return item.timestampMs >= Date.now() - win.hours * 3600000;
    if (win.days) {
      const startOfToday = new Date();
      startOfToday.setHours(0, 0, 0, 0);
      return item.timestampMs >= startOfToday.getTime() - (win.days - 1) * 86400000;
    }
    return true;
  }

  function filterItems(items, { kind, ignoreTypes = false, ignoreBairro = false } = {}) {
    const q = normalizeText(state.query);
    const catalog = getCatalogByKind(kind);

    return items.filter((item) => {
      if (!matchesTimeWindow(item)) return false;
      if (!ignoreTypes && !isTypeAllowed(kind, item.tipo)) return false;
      if (!ignoreBairro && state.selectedBairro && item.bairroNorm !== state.selectedBairro) return false;
      if (state.precisao !== "todas" && item.precisao !== state.precisao) return false;
      if (q) {
        const meta = catalog[item.tipo] || catalog.outro || catalog.outro_evento;
        const grav = item.gravidade ? GRAVIDADE_LABELS[item.gravidade] || "" : "";
        const freeTxt = item.gratuito === true ? "gratuito gratis free" : "";
        const hay = normalizeText(
          `${item.titulo} ${item.localNome || ""} ${item.bairro} ${item.endereco} ${item.cidade} ${item.fonte} ${item.descricao} ${meta.label} ${meta.short} ${item.tipoOriginal} ${grav} ${freeTxt} ${item.data} ${item.dataFim || ""} ${item.hora}`
        );
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function sortEvents(list) {
    return list.sort((a, b) => {
      if (state.sort === "antigo") return (a.timestampMs || 0) - (b.timestampMs || 0);
      if (state.sort === "tipo") {
        const catA = getCatalogByKind(a.kind);
        const catB = getCatalogByKind(b.kind);
        const la = (catA[a.tipo] || catA.outro || catA.outro_evento).label;
        const lb = (catB[b.tipo] || catB.outro || catB.outro_evento).label;
        const cmp = la.localeCompare(lb, "pt-BR");
        return cmp !== 0 ? cmp : (b.timestampMs || 0) - (a.timestampMs || 0);
      }
      if (state.sort === "bairro") {
        const cmp = (a.bairro || "zzz").localeCompare(b.bairro || "zzz", "pt-BR");
        return cmp !== 0 ? cmp : (b.timestampMs || 0) - (a.timestampMs || 0);
      }
      return (b.timestampMs || 0) - (a.timestampMs || 0);
    });
  }

  function getVisibleCrimes() {
    return sortEvents(filterItems(state.crimes, { kind: "crimes" }));
  }

  function getVisibleEvents() {
    return sortEvents(filterItems(state.events, { kind: "eventos" }));
  }

  function getVisibleTraffic() {
    return sortEvents(filterItems(state.traffic, { kind: "transito" }));
  }

  function getReportItems() {
    const combined = [
      ...filterItems(state.crimes, { kind: "crimes" }),
      ...filterItems(state.traffic, { kind: "transito" }),
      ...filterItems(state.events, { kind: "eventos" }),
    ];
    return sortEvents(combined);
  }

  function countActiveFilters() {
    let n = 0;
    if (state.timeWindow !== "0") n++;
    if (state.query.trim()) n++;
    if (state.precisao !== "todas") n++;
    if (state.selectedBairro) n++;
    if (hasTypeFocus()) {
      n += state.focusedTypes.size;
    } else {
      if (!state.showCrimes) n++;
      if (!state.cityMeta?.national && !state.showTraffic) n++;
      if (!state.cityMeta?.national && !state.showEvents) n++;
    }
    return n;
  }

  function syncBairroUrlParam() {
    const nextUrl = new URL(window.location.href);
    if (state.selectedBairro) nextUrl.searchParams.set("bairro", state.selectedBairro);
    else nextUrl.searchParams.delete("bairro");
    window.history.replaceState({}, "", nextUrl);
  }

  function selectBairro(bairroNorm, displayLabel = "", { fly = true } = {}) {
    if (!bairroNorm || state.selectedBairro === bairroNorm) {
      state.selectedBairro = "";
      state.selectedBairroLabel = "";
      syncBairroUrlParam();
      refreshRadarViews();
      if (fly) fitMapToCity(true);
      return;
    }

    state.selectedBairro = bairroNorm;
    state.selectedBairroLabel = displayLabel || bairroNorm;
    syncBairroUrlParam();
    refreshRadarViews();

    if (fly && map) {
      const geoEntry = state.cityGeo?.bairros?.[bairroNorm];
      const matchingPts = getReportItems().map((it) => [it.displayLat, it.displayLng]);
      if (matchingPts.length >= 2) {
        map.fitBounds(L.latLngBounds(matchingPts), {
          paddingTopLeft: [isDesktop() && !state.leftPanelCollapsed ? 330 : 40, 56],
          paddingBottomRight: [40, 64],
          maxZoom: 15,
          animate: true,
        });
      } else if (matchingPts.length === 1) {
        map.flyTo(matchingPts[0], 15, { duration: 0.45 });
      } else if (geoEntry) {
        map.flyTo([geoEntry.lat, geoEntry.lng], 14, { duration: 0.45 });
      }
      if (!isDesktop() && state.mobileTab === "bairros") {
        switchMobileTab("mapa");
      }
    }
  }

  function resetAllFilters() {
    state.timeWindow = "0";
    state.dateFrom = "";
    state.dateTo = "";
    state.query = "";
    state.precisao = "todas";
    state.sort = "recente";
    state.showCrimes = true;
    state.showTraffic = true;
    state.showEvents = true;
    state.focusedTypes.clear();
    state.selectedBairro = "";
    state.selectedBairroLabel = "";
    syncBairroUrlParam();
    const s = document.getElementById("reportSearchInput");
    if (s) s.value = "";
    refreshRadarViews();
    fitMapToCity(true);
  }

  // ==================== NEIGHBORHOOD STATISTICS ====================
  function computeNeighborhoodStats() {
    const pool = [
      ...filterItems(state.crimes, { kind: "crimes", ignoreBairro: true }),
      ...filterItems(state.traffic, { kind: "transito", ignoreBairro: true }),
      ...filterItems(state.events, { kind: "eventos", ignoreBairro: true }),
    ];

    const byBairro = new Map();
    let streetExactCount = 0;

    for (const item of pool) {
      if (item.precisao === "rua") streetExactCount++;
      const key = item.bairroNorm;
      if (!key) continue;

      if (!byBairro.has(key)) {
        byBairro.set(key, {
          key,
          label: item.bairro,
          total: 0,
          crimes: 0,
          transito: 0,
          eventos: 0,
          recent: 0,
          types: new Map(),
        });
      }
      const bucket = byBairro.get(key);
      bucket.total++;
      if (item.kind === "crimes") bucket.crimes++;
      else if (item.kind === "transito") bucket.transito++;
      else if (item.kind === "eventos") bucket.eventos++;
      if (item.kind !== "eventos" && isEventRecent(item)) bucket.recent++;

      const tKey = `${item.kind}:${item.tipo}`;
      bucket.types.set(tKey, (bucket.types.get(tKey) || 0) + 1);
    }

    const list = [...byBairro.values()].sort((a, b) => b.total - a.total || a.label.localeCompare(b.label, "pt-BR"));
    return {
      totalItems: pool.length,
      streetPct: pool.length ? Math.round((streetExactCount / pool.length) * 100) : 0,
      bairros: list,
    };
  }

  // ==================== MAP ENGINE ====================
  function initMap() {
    const center = state.cityGeo?.centro || state.cityMeta?.centro || { lat: -20.4697, lng: -54.6201 };
    const zoom = state.cityGeo?.zoom || state.cityMeta?.zoom || 12;

    map = L.map("map", {
      center: [center.lat, center.lng],
      zoom,
      zoomControl: false,
      preferCanvas: true,
    });
    L.control.zoom({ position: "bottomright" }).addTo(map);

    baseLayers = {
      clean: L.layerGroup([
        L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}", {
          attribution: "Tiles &copy; Esri &mdash; &copy; OpenStreetMap",
          maxZoom: 19,
          maxNativeZoom: 16,
        }),
        L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}", {
          maxZoom: 19,
          maxNativeZoom: 16,
        }),
      ]),
      streets: L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        maxZoom: 19,
      }),
      satellite: L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
        attribution: "Tiles &copy; Esri",
        maxZoom: 19,
      }),
    };

    currentBaseLayer = baseLayers.clean.addTo(map);
    eventLayer = L.layerGroup().addTo(map);
    trafficLayer = L.layerGroup().addTo(map);
    crimeLayer = L.layerGroup().addTo(map);
  }

  function setBasemap(name) {
    if (!baseLayers[name] || name === state.basemap) return;
    state.basemap = name;
    if (currentBaseLayer) map.removeLayer(currentBaseLayer);
    currentBaseLayer = baseLayers[name].addTo(map);

    const meta = BASEMAP_STEPS.find((b) => b.id === name);
    if (meta && el.cycleBasemapLabel) el.cycleBasemapLabel.textContent = meta.label;
    document.querySelectorAll("[data-basemap]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.basemap === name);
    });
  }

  function formatDateRangeLabel(item) {
    if (item.kind === "eventos" && item.dataFim && item.dataFim !== item.data) {
      const startParts = item.data.split("-");
      const endParts = item.dataFim.split("-");
      if (startParts.length === 3 && endParts.length === 3) {
        return `${startParts[2]}/${startParts[1]} a ${endParts[2]}/${endParts[1]}${item.hora ? ` · ${item.hora}` : ""}`;
      }
    }
    return formatEventDateTime(item);
  }

  function buildOriginBadgeHtml(item, compact = false) {
    if (item.esfera === "federal") {
      return `<span class="pf-pill">${compact ? "PF · Federal" : "PF · Nacional"}</span>`;
    }
    if (item.origem === "nota_policial") {
      return `<span class="origin-pill origin-pill--oficial">PC / PM Oficial</span>`;
    }
    if (item.origem === "microdado_ssp") {
      return `<span class="origin-pill origin-pill--ssp">Microdado SSP</span>`;
    }
    if (item.origem === "agenda_oficial" && item.kind === "eventos") {
      return `<span class="origin-pill origin-pill--agenda">Agenda Oficial</span>`;
    }
    return "";
  }

  function createEventPopupHtml(item) {
    const isTraffic = item.kind === "transito";
    const isEvento = item.kind === "eventos";
    const catalog = getCatalogByKind(item.kind);
    const meta = catalog[item.tipo] || catalog.outro || catalog.outro_evento;
    const recent = !isEvento && isEventRecent(item);
    const activeNow = isEvento && isEventActiveNow(item);
    const cityTag = state.cityMeta?.national && item.cidade ? `${item.cidade}${item.uf ? `/${item.uf}` : ""}` : "";
    const locParts = [cityTag, item.localNome, item.bairro, item.endereco].filter(Boolean);
    const precPill =
      item.precisao === "rua"
        ? `<span class="prec-pill prec-pill--rua">Local exato</span>`
        : item.precisao === "cidade"
        ? `<span class="prec-pill prec-pill--cidade">Cidade</span>`
        : `<span class="prec-pill prec-pill--bairro">Bairro aprox.</span>`;
    const gravPill =
      isTraffic && item.gravidade && GRAVIDADE_LABELS[item.gravidade]
        ? `<span class="grav-pill grav-pill--${item.gravidade}">${GRAVIDADE_LABELS[item.gravidade]}</span>`
        : "";
    const freePill = isEvento && item.gratuito === true ? `<span class="free-pill">Gratuito</span>` : "";
    const originPill = buildOriginBadgeHtml(item, false);
    const extraSources =
      item.fontesExtras > 0
        ? ` <span class="multi-source-pill">+${item.fontesExtras} ${item.fontesExtras === 1 ? "fonte" : "fontes"}</span>`
        : "";

    return `
      <div class="event-popup">
        <div class="event-popup__head">
          <span class="event-card__type" style="background:${meta.color}">${meta.icon}<span>${escapeHtml(meta.label)}</span></span>
          ${item.timestampMs ? `<span class="event-card__date">${escapeHtml(formatDateRangeLabel(item))}</span>` : ""}
        </div>
        <h4 class="event-popup__title">${escapeHtml(item.titulo)}</h4>
        ${locParts.length ? `<p class="event-popup__loc"><strong>Local:</strong> ${escapeHtml(locParts.join(" · "))}</p>` : ""}
        ${item.descricao ? `<p class="event-popup__desc">${escapeHtml(item.descricao)}</p>` : ""}
        <div class="event-popup__meta">
          <div class="event-popup__pills">
            ${recent ? `<span class="recent-pill">Recente</span>` : ""}
            ${activeNow ? `<span class="active-event-pill">Em cartaz</span>` : ""}
            ${freePill}
            ${originPill}
            ${gravPill}
            ${precPill}
          </div>
          <div class="event-popup__source">
            <span>${item.fonte ? `Fonte: ${escapeHtml(item.fonte)}` : "Registro local"}${extraSources}</span>
            ${item.link ? `<a href="${escapeHtml(item.link)}" target="_blank" rel="noopener noreferrer">Abrir ↗</a>` : ""}
          </div>
        </div>
      </div>
    `;
  }

  function clearRadarMapLayers() {
    if (crimeLayer) crimeLayer.clearLayers();
    if (eventLayer) eventLayer.clearLayers();
    if (trafficLayer) trafficLayer.clearLayers();
    crimeMarkers.clear();
    eventMarkers.clear();
    trafficMarkers.clear();
  }

  function renderRadarMapLayers() {
    if (!map) return;
    clearRadarMapLayers();

    for (const c of getVisibleCrimes()) {
      const meta = CRIME_TYPES[c.tipo] || CRIME_TYPES.outro;
      const approxCls = c.precisao !== "rua" ? "radar-pin--approx" : "";
      const recentCls = isEventRecent(c) ? "radar-pin--recent" : "";
      const icon = L.divIcon({
        className: "radar-pin-wrap",
        html: `<div class="radar-pin radar-pin--crime ${approxCls} ${recentCls}" style="background:${meta.color}" title="${escapeHtml(meta.label)}: ${escapeHtml(c.titulo)}">${meta.icon}</div>`,
        iconSize: [0, 0],
      });
      const marker = L.marker([c.displayLat, c.displayLng], { icon, zIndexOffset: recentCls ? 340 : 220 }).addTo(crimeLayer);
      marker.bindPopup(() => createEventPopupHtml(c));
      crimeMarkers.set(c.id, { marker, item: c });
    }

    for (const t of getVisibleTraffic()) {
      const meta = TRAFFIC_TYPES[t.tipo] || TRAFFIC_TYPES.outro;
      const approxCls = t.precisao !== "rua" ? "radar-pin--approx" : "";
      const recentCls = isEventRecent(t) ? "radar-pin--recent" : "";
      const icon = L.divIcon({
        className: "radar-pin-wrap",
        html: `<div class="radar-pin radar-pin--traffic ${approxCls} ${recentCls}" style="background:${meta.color}" title="${escapeHtml(meta.label)}: ${escapeHtml(t.titulo)}">${meta.icon}</div>`,
        iconSize: [0, 0],
      });
      const marker = L.marker([t.displayLat, t.displayLng], { icon, zIndexOffset: recentCls ? 330 : 200 }).addTo(trafficLayer);
      marker.bindPopup(() => createEventPopupHtml(t));
      trafficMarkers.set(t.id, { marker, item: t });
    }

    for (const ev of getVisibleEvents()) {
      const meta = EVENT_TYPES[ev.tipo] || EVENT_TYPES.outro_evento;
      const approxCls = ev.precisao !== "rua" ? "radar-pin--approx" : "";
      const activeCls = isEventActiveNow(ev) ? "radar-pin--active" : "";
      const icon = L.divIcon({
        className: "radar-pin-wrap",
        html: `<div class="radar-pin radar-pin--evento ${approxCls} ${activeCls}" style="background:${meta.color}" title="${escapeHtml(meta.label)}: ${escapeHtml(ev.titulo)}">${meta.icon}</div>`,
        iconSize: [0, 0],
      });
      const marker = L.marker([ev.displayLat, ev.displayLng], { icon, zIndexOffset: activeCls ? 320 : 180 }).addTo(eventLayer);
      marker.bindPopup(() => createEventPopupHtml(ev));
      eventMarkers.set(ev.id, { marker, item: ev });
    }
  }

  function fitMapToCity(preferPoints = true) {
    if (!map) return;

    const pts = [];
    if (preferPoints) {
      getReportItems().forEach((it) => pts.push([it.displayLat, it.displayLng]));
    }
    if (pts.length >= 2) {
      const leftPad = isDesktop() && !state.leftPanelCollapsed ? 328 : 40;
      map.fitBounds(L.latLngBounds(pts), {
        paddingTopLeft: [leftPad, isDesktop() ? 48 : 114],
        paddingBottomRight: [40, isDesktop() ? 72 : 60],
        maxZoom: 14,
        animate: true,
      });
      return;
    }
    if (pts.length === 1) {
      map.flyTo(pts[0], 14, { duration: 0.45 });
      return;
    }
    const center = state.cityGeo?.centro || state.cityMeta?.centro || { lat: -20.4697, lng: -54.6201 };
    const zoom = state.cityGeo?.zoom || state.cityMeta?.zoom || 12;
    map.flyTo([center.lat, center.lng], zoom, { duration: 0.45 });
  }

  function focusEventOnMap(kind, id) {
    const getMap = (k) => (k === "transito" ? trafficMarkers : k === "eventos" ? eventMarkers : crimeMarkers);
    let target = getMap(kind).get(id);
    if (!target) {
      state.focusedTypes.clear();
      if (kind === "transito") state.showTraffic = true;
      else if (kind === "eventos") state.showEvents = true;
      else state.showCrimes = true;
      refreshRadarViews();
      target = getMap(kind).get(id);
    }
    if (!target) return;
    if (!isDesktop()) switchMobileTab("mapa");
    map.flyTo([target.item.displayLat, target.item.displayLng], Math.max(map.getZoom(), 15), { duration: 0.45 });
    setTimeout(() => target.marker.openPopup(), 420);
  }

  // ==================== CITY SEARCH COMBOBOX ====================
  function getFilteredCityOptions() {
    const q = normalizeText(state.citySearchQuery);
    if (!q) return state.cities;
    return state.cities.filter((c) => {
      const hay = normalizeText(`${c.nome} ${c.uf} ${c.rotulo || ""} ${c.regiao || ""}`);
      return hay.includes(q);
    });
  }

  function openCityCombo() {
    state.cityComboOpen = true;
    state.citySearchQuery = "";
    state.cityHighlightedIndex = 0;
    el.cityComboPopover.hidden = false;
    el.cityComboTrigger.setAttribute("aria-expanded", "true");
    el.citySearchInput.value = "";
    renderCityComboList();
    setTimeout(() => el.citySearchInput.focus(), 10);
  }

  function closeCityCombo() {
    if (!state.cityComboOpen) return;
    state.cityComboOpen = false;
    el.cityComboPopover.hidden = true;
    el.cityComboTrigger.setAttribute("aria-expanded", "false");
  }

  function renderCityComboList() {
    const matches = getFilteredCityOptions();
    const maxShow = 40;
    const sliced = matches.slice(0, maxShow);
    state.cityHighlightedIndex = Math.max(0, Math.min(state.cityHighlightedIndex, Math.max(sliced.length - 1, 0)));

    if (!sliced.length) {
      el.cityComboList.innerHTML = `<div class="city-combo__empty">Nenhuma cidade encontrada para "${escapeHtml(state.citySearchQuery)}"</div>`;
      return;
    }

    const rowsHtml = sliced
      .map((c, idx) => {
        const active = c.slug === state.currentCitySlug;
        const highlighted = idx === state.cityHighlightedIndex;
        const badge = c.national ? "Nacional" : c.capital ? "Capital" : c.uf || "";
        return `
          <button type="button" class="city-combo__opt ${active ? "is-selected" : ""} ${highlighted ? "is-highlighted" : ""}" data-city-slug="${escapeHtml(c.slug)}" role="option" aria-selected="${active}">
            <span class="city-combo__opt-name">${escapeHtml(c.rotulo || `${c.nome} — ${c.uf}`)}</span>
            ${badge ? `<span class="city-combo__opt-tag">${escapeHtml(badge)}</span>` : ""}
          </button>
        `;
      })
      .join("");

    const moreHtml =
      matches.length > maxShow
        ? `<div class="city-combo__more">Mostrando ${maxShow} de ${matches.length} cidades — digite para refinar</div>`
        : "";

    el.cityComboList.innerHTML = rowsHtml + moreHtml;

    el.cityComboList.querySelectorAll("[data-city-slug]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const slug = btn.dataset.citySlug;
        closeCityCombo();
        if (slug && slug !== state.currentCitySlug) {
          state.selectedBairro = "";
          state.selectedBairroLabel = "";
          state.focusedTypes.clear();
          syncBairroUrlParam();
          loadCityData(slug, { silent: false, fit: true });
        }
      });
    });
  }

  // ==================== STATUS PILLS & LAYOUT STATE ====================
  function updateStatusPills() {
    const timestamps = [state.crimesFeed?.atualizado_em, state.eventsFeed?.atualizado_em, state.trafficFeed?.atualizado_em];
    const newestIso = timestamps.filter(Boolean).sort().reverse()[0] || "";
    const statusLabel = formatUpdatedPill(newestIso);
    if (el.feedStatusText) el.feedStatusText.textContent = statusLabel;
    if (el.mobileStatusText) el.mobileStatusText.textContent = statusLabel;

    const visibleCount = getReportItems().length;
    if (el.navReportsCount) {
      el.navReportsCount.textContent = String(visibleCount);
      el.navReportsCount.hidden = visibleCount === 0;
    }
    if (el.headerFeedCount) el.headerFeedCount.textContent = String(visibleCount);
    if (el.openRightCount) el.openRightCount.textContent = String(visibleCount);
  }

  function applyPanelsState() {
    document.body.classList.toggle("is-left-collapsed", state.leftPanelCollapsed);
    document.body.classList.toggle("is-mobile-left-open", state.mobileLeftOpen);
    document.body.classList.toggle("is-feed-collapsed", state.rightFeedCollapsed);

    if (el.leftPanelBackdrop) el.leftPanelBackdrop.hidden = !state.mobileLeftOpen;
    if (el.toggleFeedPanelBtn) {
      el.toggleFeedPanelBtn.classList.toggle("is-active", !state.rightFeedCollapsed);
      el.toggleFeedPanelBtn.setAttribute("aria-expanded", String(!state.rightFeedCollapsed));
    }

    if (map) {
      setTimeout(() => map.invalidateSize(), 210);
    }
  }

  function switchLeftTab(tab) {
    const next = tab === "bairros" ? "bairros" : "filtros";
    state.leftTab = next;
    document.querySelectorAll("[data-left-tab]").forEach((btn) => {
      const on = btn.dataset.leftTab === next;
      btn.classList.toggle("is-active", on);
      btn.setAttribute("aria-selected", String(on));
    });
    if (el.leftFiltersBody) el.leftFiltersBody.hidden = next !== "filtros";
    if (el.leftBairrosBody) el.leftBairrosBody.hidden = next !== "bairros";
  }

  // ==================== LEFT PANEL: ACTIVE FILTER BAR ====================
  function renderLeftActiveBar() {
    if (!el.leftActiveBar) return;
    const chips = [];

    if (state.selectedBairro) {
      chips.push(`
        <span class="active-chip active-chip--bairro">
          <span>Bairro: ${escapeHtml(state.selectedBairroLabel || state.selectedBairro)}</span>
          <button type="button" data-clear-bairro aria-label="Remover filtro de bairro">×</button>
        </span>
      `);
    }

    for (const key of state.focusedTypes) {
      const [kind, tipo] = key.split(":");
      const cat = getCatalogByKind(kind);
      const meta = cat[tipo] || cat.outro || cat.outro_evento;
      chips.push(`
        <span class="active-chip" style="--chip-dot:${meta.color}">
          <span class="active-chip__dot"></span>
          <span>${escapeHtml(meta.label)}</span>
          <button type="button" data-unfocus-key="${escapeHtml(key)}" aria-label="Remover foco ${escapeHtml(meta.label)}">×</button>
        </span>
      `);
    }

    if (!chips.length) {
      el.leftActiveBar.hidden = true;
      el.leftActiveBar.innerHTML = "";
      return;
    }

    el.leftActiveBar.hidden = false;
    el.leftActiveBar.innerHTML = `
      <div class="left-panel__active-chips">${chips.join("")}</div>
      <button type="button" class="link-btn" id="clearActiveFocusBtn">Limpar</button>
    `;

    const clearB = el.leftActiveBar.querySelector("[data-clear-bairro]");
    if (clearB) clearB.addEventListener("click", () => selectBairro("", "", { fly: true }));

    el.leftActiveBar.querySelectorAll("[data-unfocus-key]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.focusedTypes.delete(btn.dataset.unfocusKey);
        refreshRadarViews();
      });
    });

    const clearAll = document.getElementById("clearActiveFocusBtn");
    if (clearAll) {
      clearAll.addEventListener("click", () => {
        state.focusedTypes.clear();
        if (state.selectedBairro) {
          state.selectedBairro = "";
          state.selectedBairroLabel = "";
          syncBairroUrlParam();
        }
        refreshRadarViews();
      });
    }
  }

  // ==================== LEFT PANEL TAB 1: FILTROS (CLICK-TO-FOCUS) ====================
  function renderLeftFilters() {
    if (!el.leftFiltersBody) return;
    const prevScroll = el.leftFiltersBody.scrollTop;

    const isNational = Boolean(state.cityMeta?.national);
    const totalVisible = getReportItems().length;
    if (el.leftPanelTotal) el.leftPanelTotal.textContent = String(totalVisible);
    if (el.openLeftCount) el.openLeftCount.textContent = String(totalVisible);

    const activeFilters = countActiveFilters();
    if (el.openLeftBadge) {
      el.openLeftBadge.hidden = activeFilters === 0;
      el.openLeftBadge.textContent = String(activeFilters);
    }

    const sections = [
      {
        kind: "crimes",
        label: isNational ? "Operações PF / Crimes" : "Segurança & Crimes",
        color: "#881337",
        icon: UI_ICONS.shield,
        layerOn: state.showCrimes,
        rawSource: state.crimes,
        catalog: CRIME_TYPES,
      },
      ...(isNational
        ? []
        : [
            {
              kind: "transito",
              label: "Trânsito",
              color: "#b45309",
              icon: UI_ICONS.traffic,
              layerOn: state.showTraffic,
              rawSource: state.traffic,
              catalog: TRAFFIC_TYPES,
            },
            {
              kind: "eventos",
              label: "Eventos & Cultura",
              color: "#166534",
              icon: UI_ICONS.calendar,
              layerOn: state.showEvents,
              rawSource: state.events,
              catalog: EVENT_TYPES,
            },
          ]),
    ];

    const chevSvg = `<svg class="layer-acc__chev" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M6 3.5L10.5 8L6 12.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
    const focusActive = hasTypeFocus();

    const controlsHtml = `
      <div class="left-section">
        <div class="left-section__head">
          <span>Período</span>
          ${activeFilters > 0 ? `<button type="button" class="link-btn" id="leftResetAllBtn">Limpar tudo</button>` : ""}
        </div>
        <div class="time-chips" role="group" aria-label="Filtrar por período">
          ${TIME_WINDOWS.map(
            (w) => `<button type="button" class="time-chip ${state.timeWindow === w.id ? "is-active" : ""}" data-time-win="${w.id}">${w.label}</button>`
          ).join("")}
        </div>
        <div class="date-range-row" ${state.timeWindow !== "custom" ? "hidden" : ""}>
          <label><span>De</span><input type="date" id="leftDateFrom" value="${escapeHtml(state.dateFrom)}"></label>
          <label><span>Até</span><input type="date" id="leftDateTo" value="${escapeHtml(state.dateTo)}"></label>
        </div>
      </div>

      <div class="left-section left-section--inline">
        <span class="left-section__label">Precisão</span>
        <div class="segmented" role="group" aria-label="Precisão do local">
          <button type="button" class="segmented__btn ${state.precisao === "todas" ? "is-active" : ""}" data-prec="todas">Todas</button>
          <button type="button" class="segmented__btn ${state.precisao === "rua" ? "is-active" : ""}" data-prec="rua">Rua</button>
          <button type="button" class="segmented__btn ${state.precisao === "bairro" ? "is-active" : ""}" data-prec="bairro">Bairro</button>
        </div>
      </div>

      <div class="left-section__hint">
        ${focusActive
          ? `Foco ativo (${state.focusedTypes.size}) · clique em outro para somar ou desmarque`
          : `Clique em um tipo abaixo para focar só nele`}
      </div>
    `;

    const layersHtml = sections
      .map((sec) => {
        const baseList = filterItems(sec.rawSource, { kind: sec.kind, ignoreTypes: true });
        const visibleCount = filterItems(sec.rawSource, { kind: sec.kind }).length;
        const counts = {};
        for (const it of baseList) counts[it.tipo] = (counts[it.tipo] || 0) + 1;

        const allMeta = Object.values(sec.catalog);
        const expanded = state.expandedLayers.has(sec.kind);
        const layerHasFocused = [...state.focusedTypes].some((k) => k.startsWith(`${sec.kind}:`));
        const layerDimmed = focusActive ? !layerHasFocused : !sec.layerOn;

        // Sort categories with items first when collapsed? Keep stable order for muscle memory!
        const itemsHtml = expanded
          ? `
            <div class="layer-acc__panel">
              <div class="layer-acc__list" role="group" aria-label="Categorias de ${escapeHtml(sec.label)}">
                ${allMeta
                  .map((meta) => {
                    const cnt = counts[meta.id] || 0;
                    const key = `${sec.kind}:${meta.id}`;
                    const isFocused = state.focusedTypes.has(key);
                    const isMuted = focusActive ? !isFocused : !sec.layerOn;
                    return `
                      <button
                        type="button"
                        class="focus-item ${isFocused ? "is-focused" : ""} ${isMuted ? "is-muted" : ""} ${cnt === 0 ? "is-empty" : ""}"
                        data-focus-key="${key}"
                        aria-pressed="${isFocused}"
                        title="${escapeHtml(meta.label)} — ${escapeHtml(meta.short || "")}"
                      >
                        <span class="focus-item__ico" style="background:${meta.color}">${meta.icon}</span>
                        <span class="focus-item__label">${escapeHtml(meta.label)}</span>
                        <span class="focus-item__cnt">${cnt}</span>
                      </button>
                    `;
                  })
                  .join("")}
              </div>
            </div>
          `
          : "";

        return `
          <section class="layer-acc layer-acc--${sec.kind} ${expanded ? "is-expanded" : ""} ${layerDimmed ? "is-layer-off" : ""}">
            <div class="layer-acc__head">
              <button type="button" class="layer-acc__trigger" data-acc-toggle="${sec.kind}" aria-expanded="${expanded}">
                ${chevSvg}
                <span class="layer-acc__dot" style="background:${sec.color}">${sec.icon}</span>
                <span class="layer-acc__name">${escapeHtml(sec.label)}</span>
                <span class="layer-acc__cnt">${visibleCount}</span>
              </button>
              <button
                type="button"
                class="layer-switch ${!layerDimmed ? "is-on" : ""}"
                data-layer-switch="${sec.kind}"
                role="switch"
                aria-checked="${!layerDimmed}"
                aria-label="Ativar ou desativar ${escapeHtml(sec.label)}"
              ></button>
            </div>
            ${itemsHtml}
          </section>
        `;
      })
      .join("");

    el.leftFiltersBody.innerHTML = controlsHtml + layersHtml;

    const resetBtn = document.getElementById("leftResetAllBtn");
    if (resetBtn) resetBtn.addEventListener("click", resetAllFilters);

    el.leftFiltersBody.querySelectorAll("[data-time-win]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.timeWindow = btn.dataset.timeWin;
        refreshRadarViews();
      });
    });

    const df = document.getElementById("leftDateFrom");
    const dt = document.getElementById("leftDateTo");
    if (df) {
      df.addEventListener("change", (e) => {
        state.dateFrom = e.target.value;
        state.timeWindow = "custom";
        refreshRadarViews();
      });
    }
    if (dt) {
      dt.addEventListener("change", (e) => {
        state.dateTo = e.target.value;
        state.timeWindow = "custom";
        refreshRadarViews();
      });
    }

    el.leftFiltersBody.querySelectorAll("[data-prec]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.precisao = btn.dataset.prec;
        refreshRadarViews();
      });
    });

    el.leftFiltersBody.querySelectorAll("[data-acc-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const k = btn.dataset.accToggle;
        if (state.expandedLayers.has(k)) state.expandedLayers.delete(k);
        else state.expandedLayers.add(k);
        renderLeftFilters();
      });
    });

    el.leftFiltersBody.querySelectorAll("[data-layer-switch]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const k = btn.dataset.layerSwitch;
        if (hasTypeFocus()) {
          const hadInLayer = [...state.focusedTypes].some((fk) => fk.startsWith(`${k}:`));
          if (hadInLayer) {
            for (const fk of [...state.focusedTypes]) {
              if (fk.startsWith(`${k}:`)) state.focusedTypes.delete(fk);
            }
            if (!hasTypeFocus()) {
              if (k === "crimes") state.showCrimes = false;
              else if (k === "transito") state.showTraffic = false;
              else if (k === "eventos") state.showEvents = false;
            }
          } else {
            state.focusedTypes.clear();
            if (k === "crimes") state.showCrimes = true;
            else if (k === "transito") state.showTraffic = true;
            else if (k === "eventos") state.showEvents = true;
          }
        } else {
          if (k === "crimes") state.showCrimes = !state.showCrimes;
          else if (k === "transito") state.showTraffic = !state.showTraffic;
          else if (k === "eventos") state.showEvents = !state.showEvents;
        }
        refreshRadarViews();
      });
    });

    // Click-to-focus handler: clicking a type isolates ONLY it; clicking more adds; unchecking last restores all
    el.leftFiltersBody.querySelectorAll("[data-focus-key]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.focusKey;
        if (state.focusedTypes.has(key)) {
          state.focusedTypes.delete(key);
        } else {
          state.focusedTypes.add(key);
        }
        refreshRadarViews();
      });
    });

    el.leftFiltersBody.scrollTop = prevScroll;
  }

  // ==================== LEFT PANEL TAB 2: NEIGHBORHOOD STATS ====================
  function renderLeftBairros() {
    if (!el.leftBairrosBody) return;
    const prevScroll = el.leftBairrosBody.scrollTop;
    const stats = computeNeighborhoodStats();

    if (el.leftBairrosTotal) el.leftBairrosTotal.textContent = String(stats.bairros.length);

    const q = normalizeText(state.bairroSearchQuery);
    const filtered = q ? stats.bairros.filter((b) => normalizeText(b.label).includes(q)) : stats.bairros;
    const maxCount = stats.bairros[0]?.total || 1;

    const kpisHtml = `
      <div class="bairro-kpis">
        <div class="bairro-kpi">
          <strong>${stats.totalItems}</strong>
          <span>Registros</span>
        </div>
        <div class="bairro-kpi">
          <strong>${stats.bairros.length}</strong>
          <span>Bairros</span>
        </div>
        <div class="bairro-kpi">
          <strong>${stats.streetPct}%</strong>
          <span>Na rua</span>
        </div>
      </div>

      <label class="mini-search" aria-label="Filtrar bairros">
        <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <circle cx="9" cy="9" r="5.8" stroke="currentColor" stroke-width="1.7"/>
          <path d="M13.5 13.5L17 17" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>
        </svg>
        <input id="bairroSearchInput" type="search" placeholder="Filtrar bairro…" value="${escapeHtml(state.bairroSearchQuery)}" autocomplete="off">
      </label>
    `;

    if (!filtered.length) {
      el.leftBairrosBody.innerHTML =
        kpisHtml +
        `<div class="bairro-empty">${
          stats.bairros.length === 0
            ? "Nenhum bairro identificado nos registros deste período."
            : `Nenhum bairro encontrado para "${escapeHtml(state.bairroSearchQuery)}".`
        }</div>`;
    } else {
      const listHtml = filtered
        .map((b, idx) => {
          const isSelected = state.selectedBairro === b.key;
          const share = stats.totalItems ? Math.round((b.total / stats.totalItems) * 100) : 0;
          const wCrimes = (b.crimes / maxCount) * 100;
          const wTraffic = (b.transito / maxCount) * 100;
          const wEvents = (b.eventos / maxCount) * 100;

          const topTypes = [...b.types.entries()]
            .sort((a, c) => c[1] - a[1])
            .slice(0, 3)
            .map(([tk, cnt]) => {
              const [kind, tipo] = tk.split(":");
              const cat = getCatalogByKind(kind);
              const meta = cat[tipo] || cat.outro || cat.outro_evento;
              return `${cnt} ${meta.label.split(" / ")[0]}`;
            })
            .join(" · ");

          return `
            <button type="button" class="bairro-card ${isSelected ? "is-selected" : ""}" data-bairro-key="${escapeHtml(b.key)}" data-bairro-label="${escapeHtml(b.label)}">
              <div class="bairro-card__top">
                <span class="bairro-card__rank">#${idx + 1}</span>
                <span class="bairro-card__name">${escapeHtml(b.label)}</span>
                <span class="bairro-card__cnt">${b.total} <small>(${share}%)</small></span>
              </div>
              <div class="bairro-card__bar" aria-hidden="true">
                ${wCrimes > 0 ? `<span class="bairro-bar__seg bairro-bar__seg--crime" style="width:${wCrimes.toFixed(1)}%"></span>` : ""}
                ${wTraffic > 0 ? `<span class="bairro-bar__seg bairro-bar__seg--traffic" style="width:${wTraffic.toFixed(1)}%"></span>` : ""}
                ${wEvents > 0 ? `<span class="bairro-bar__seg bairro-bar__seg--evento" style="width:${wEvents.toFixed(1)}%"></span>` : ""}
              </div>
              <div class="bairro-card__sub">${escapeHtml(topTypes)}</div>
            </button>
          `;
        })
        .join("");

      el.leftBairrosBody.innerHTML = kpisHtml + `<div class="bairro-list">${listHtml}</div>`;
    }

    const bSearch = document.getElementById("bairroSearchInput");
    if (bSearch) {
      bSearch.addEventListener("input", () => {
        state.bairroSearchQuery = bSearch.value;
        renderLeftBairros();
        const nextInput = document.getElementById("bairroSearchInput");
        if (nextInput) {
          nextInput.focus();
          nextInput.setSelectionRange(nextInput.value.length, nextInput.value.length);
        }
      });
    }

    el.leftBairrosBody.querySelectorAll("[data-bairro-key]").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectBairro(btn.dataset.bairroKey, btn.dataset.bairroLabel, { fly: true });
      });
    });

    el.leftBairrosBody.scrollTop = prevScroll;
  }

  // ==================== RIGHT COLLAPSIBLE DRAWER: NEWS FEED ONLY ====================
  let reportShellReady = false;
  function ensureReportShell() {
    if (reportShellReady) return;
    el.reportView.innerHTML = `
      <div class="feed-head">
        <div class="feed-head__top">
          <div class="feed-head__title">
            <h2 id="reportHeadTitle">Notícias</h2>
            <span class="feed-head__badge" id="reportHeadCount">0</span>
          </div>
          <button type="button" class="feed-head__collapse" id="collapseFeedDrawerBtn" title="Recolher lista de notícias" aria-label="Recolher notícias">
            <svg class="ico" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <path d="M7.5 5l5 5-5 5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
          </button>
        </div>

        <p class="feed-head__sub" id="reportHeadSub">Campo Grande — MS</p>

        <div class="feed-head__controls">
          <label class="report-searchbox" aria-label="Buscar notícias por rua, bairro, título ou fonte">
            <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <circle cx="9" cy="9" r="5.8" stroke="currentColor" stroke-width="1.7"/>
              <path d="M13.5 13.5L17 17" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>
            </svg>
            <input id="reportSearchInput" type="search" placeholder="Buscar rua, título, fonte…" autocomplete="off" enterkeyhint="search">
            <button id="clearReportSearchBtn" class="report-searchbox__clear" type="button" hidden aria-label="Limpar busca">×</button>
          </label>

          <select id="reportSortSelect" class="select-pill" aria-label="Ordenar notícias">
            <option value="recente">Recentes</option>
            <option value="antigo">Antigas</option>
            <option value="tipo">Categoria</option>
            <option value="bairro">Bairro</option>
          </select>
        </div>
      </div>

      <div class="report-list" id="reportList" role="list"></div>
    `;

    const searchInput = document.getElementById("reportSearchInput");
    const clearSearch = document.getElementById("clearReportSearchBtn");
    searchInput.addEventListener("input", () => {
      state.query = searchInput.value;
      clearSearch.hidden = !state.query;
      refreshRadarViews();
    });
    clearSearch.addEventListener("click", () => {
      searchInput.value = "";
      state.query = "";
      clearSearch.hidden = true;
      refreshRadarViews();
    });

    document.getElementById("reportSortSelect").addEventListener("change", (e) => {
      state.sort = e.target.value;
      refreshRadarViews();
    });

    const collapseBtn = document.getElementById("collapseFeedDrawerBtn");
    if (collapseBtn) {
      collapseBtn.addEventListener("click", () => {
        state.rightFeedCollapsed = true;
        try { localStorage.setItem("radarbr_feed_collapsed", "1"); } catch {}
        applyPanelsState();
      });
    }

    reportShellReady = true;
  }

  function renderReportContent() {
    ensureReportShell();
    const items = getReportItems();
    const cityLabel = state.cityMeta?.rotulo || "Campo Grande — MS";
    const totalRaw = state.crimes.length + state.events.length + state.traffic.length;

    document.getElementById("reportHeadTitle").textContent = state.selectedBairro
      ? state.selectedBairroLabel || state.selectedBairro
      : state.cityMeta?.national
      ? "Operações PF / PRF"
      : "Notícias";
    document.getElementById("reportHeadCount").textContent = String(items.length);
    document.getElementById("reportHeadSub").textContent = state.selectedBairro
      ? `${cityLabel} · filtrado por bairro`
      : `${cityLabel} · ${state.usingApi ? "tempo real" : "dados locais"}`;

    document.getElementById("reportSortSelect").value = state.sort;
    document.getElementById("clearReportSearchBtn").hidden = !state.query;

    const listEl = document.getElementById("reportList");
    if (totalRaw === 0) {
      const slug = state.currentCitySlug;
      listEl.innerHTML = `
        <div class="empty-box">
          <h3>Radar ativo em ${escapeHtml(cityLabel)}</h3>
          <p>Sem ocorrências carregadas (${state.usingApi ? "API" : `data/${escapeHtml(slug)}`}).</p>
        </div>
      `;
      return;
    }

    if (items.length === 0) {
      listEl.innerHTML = `
        <div class="empty-box">
          <h3>Nenhuma notícia com este filtro</h3>
          <p>Amplie o período ou limpe o foco para ver todas as ocorrências.</p>
          <button type="button" class="btn-primary" id="emptyResetBtn">Mostrar todas</button>
        </div>
      `;
      document.getElementById("emptyResetBtn").addEventListener("click", resetAllFilters);
      return;
    }

    listEl.innerHTML = items
      .map((item) => {
        const isTraffic = item.kind === "transito";
        const isEvento = item.kind === "eventos";
        const catalog = getCatalogByKind(item.kind);
        const meta = catalog[item.tipo] || catalog.outro || catalog.outro_evento;
        const recent = !isEvento && isEventRecent(item);
        const activeNow = isEvento && isEventActiveNow(item);
        const cityTag = state.cityMeta?.national && item.cidade ? `${item.cidade}${item.uf ? `/${item.uf}` : ""}` : "";
        const locParts = [cityTag, item.localNome, item.endereco].filter(Boolean);
        const precPill =
          item.precisao === "rua"
            ? `<span class="prec-pill prec-pill--rua">Rua</span>`
            : item.precisao === "cidade"
            ? `<span class="prec-pill prec-pill--cidade">Cidade</span>`
            : `<span class="prec-pill prec-pill--bairro">Bairro</span>`;
        const gravPill =
          isTraffic && item.gravidade && GRAVIDADE_LABELS[item.gravidade]
            ? `<span class="grav-pill grav-pill--${item.gravidade}">${GRAVIDADE_LABELS[item.gravidade]}</span>`
            : "";
        const freePill = isEvento && item.gratuito === true ? `<span class="free-pill">Gratuito</span>` : "";
        const originPill = buildOriginBadgeHtml(item, true);
        const extraSources =
          item.fontesExtras > 0
            ? ` <span class="multi-source-pill">+${item.fontesExtras}</span>`
            : "";
        const bairroBtn = item.bairro
          ? `<button type="button" class="card-bairro-chip" data-card-bairro="${escapeHtml(item.bairroNorm)}" data-card-bairro-label="${escapeHtml(item.bairro)}" title="Filtrar bairro ${escapeHtml(item.bairro)}">${escapeHtml(item.bairro)}</button>`
          : "";

        return `
          <article class="event-card ${recent ? "event-card--recent" : ""}" style="--event-color:${meta.color}" data-evt-kind="${item.kind}" data-evt-id="${escapeHtml(item.id)}" role="listitem">
            <div class="event-card__top">
              <div class="event-card__badges">
                <span class="event-card__type" style="background:${meta.color}">${meta.icon}<span>${escapeHtml(meta.label)}</span></span>
                ${recent ? `<span class="recent-pill">Recente</span>` : ""}
                ${activeNow ? `<span class="active-event-pill">Em cartaz</span>` : ""}
                ${freePill}
                ${originPill}
              </div>
              ${item.timestampMs ? `<span class="event-card__date">${escapeHtml(formatDateRangeLabel(item))}</span>` : ""}
            </div>
            <h3 class="event-card__title">${escapeHtml(item.titulo)}</h3>
            <div class="event-card__loc">
              ${bairroBtn}
              ${locParts.length ? `<span>${escapeHtml(locParts.join(" · "))}</span>` : !bairroBtn ? `<span>${escapeHtml(item.cidade)}</span>` : ""}
              ${gravPill}
              ${precPill}
            </div>
            ${item.descricao ? `<p class="event-card__desc">${escapeHtml(item.descricao)}</p>` : ""}
            <div class="event-card__foot">
              <span class="event-card__source">${item.fonte ? escapeHtml(item.fonte) : "Registro local"}${extraSources}</span>
              <div class="event-card__actions">
                <button type="button" class="event-btn event-btn--map">Mapa</button>
                ${item.link ? `<a class="event-btn" href="${escapeHtml(item.link)}" target="_blank" rel="noopener noreferrer">Matéria ↗</a>` : ""}
              </div>
            </div>
          </article>
        `;
      })
      .join("");

    listEl.querySelectorAll("[data-card-bairro]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        selectBairro(btn.dataset.cardBairro, btn.dataset.cardBairroLabel, { fly: true });
      });
    });

    listEl.querySelectorAll(".event-card").forEach((card) => {
      const kind = card.dataset.evtKind;
      const id = card.dataset.evtId;
      card.addEventListener("click", (e) => {
        if (e.target.closest("a") || e.target.closest("[data-card-bairro]")) return;
        focusEventOnMap(kind, id);
      });
      card.addEventListener("mouseenter", () => {
        const entry =
          kind === "transito" ? trafficMarkers.get(id) : kind === "eventos" ? eventMarkers.get(id) : crimeMarkers.get(id);
        const pin = entry?.marker.getElement()?.querySelector(".radar-pin");
        if (pin) pin.classList.add("is-highlighted");
      });
      card.addEventListener("mouseleave", () => {
        document.querySelectorAll(".radar-pin.is-highlighted").forEach((n) => n.classList.remove("is-highlighted"));
      });
    });
  }

  // ==================== STATUS MODAL (OBSERVABILIDADE) ====================
  function formatRelativeIso(iso) {
    if (!iso) return "—";
    const ms = Date.parse(iso);
    if (!Number.isFinite(ms)) return "—";
    const diffMin = Math.max(0, Math.round((Date.now() - ms) / 60000));
    if (diffMin < 1) return "agora";
    if (diffMin < 60) return `há ${diffMin} min`;
    const diffH = Math.round(diffMin / 60);
    if (diffH < 48) return `há ${diffH}h`;
    return new Date(ms).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
  }

  async function loadRadarStatus(nocache = false) {
    if (!el.statusModalBody) return;
    if (!state.usingApi) {
      el.statusModalBody.innerHTML = `<p class="status-modal__loading">Modo offline/local ativo (arquivos estáticos em <code>./data/</code>). Conecte ao Worker Cloudflare para ver a telemetria em tempo real.</p>`;
      return;
    }
    el.statusModalBody.innerHTML = `<p class="status-modal__loading">Carregando telemetria dos robôs…</p>`;
    const data = await fetchJsonSafe(`${API_BASE}/api/status${nocache ? "?nocache=1" : ""}`);
    if (!data || !data.ok) {
      el.statusModalBody.innerHTML = `<p class="status-modal__loading">Não foi possível carregar <code>/api/status</code> agora.</p>`;
      return;
    }

    const runs = Array.isArray(data.ultimas_execucoes) ? data.ultimas_execucoes : [];
    const statusLabels = { ok: "OK", partial: "Parcial", error: "Erro", running: "Rodando" };

    const runsHtml = runs.length
      ? runs
          .map((r) => {
            const st = String(r.status || "ok").toLowerCase();
            const tokensTotal = (Number(r.tokens_groq) || 0) + (Number(r.tokens_gemini) || 0);
            return `
              <div class="status-run">
                <div class="status-run__main">
                  <div class="status-run__name">
                    <span>${escapeHtml(r.worker_name || "worker")}</span>
                    <span class="status-badge status-badge--${escapeHtml(st)}">${escapeHtml(statusLabels[st] || st)}</span>
                  </div>
                  <div class="status-run__meta">
                    ${escapeHtml(r.regiao || "geral")} · ${escapeHtml(r.escopo || "mixed")} · ${formatRelativeIso(r.finished_at || r.started_at)}
                  </div>
                </div>
                <div class="status-run__stats">
                  <span class="status-run__novos">+${Number(r.novos) || 0} novos</span>
                  <span class="status-run__meta">${Number(r.itens_lidos) || 0} lidos${tokensTotal ? ` · ${tokensTotal} tok` : ""}</span>
                </div>
              </div>
            `;
          })
          .join("")
      : `<p class="status-modal__loading">Nenhuma execução registrada em <code>ingestion_runs</code> ainda.</p>`;

    el.statusModalBody.innerHTML = `
      <div class="status-kpis">
        <div class="status-kpi">
          <span class="status-kpi__label">Cidades</span>
          <span class="status-kpi__val">${Number(data.cidades_ativas) || 0}</span>
          <span class="status-kpi__sub">ativas no radar</span>
        </div>
        <div class="status-kpi">
          <span class="status-kpi__label">Fontes</span>
          <span class="status-kpi__val">${Number(data.fontes_ativas) || 0}</span>
          <span class="status-kpi__sub">${Number(data.fontes_com_falha) || 0} em alerta</span>
        </div>
        <div class="status-kpi">
          <span class="status-kpi__label">Google Geo</span>
          <span class="status-kpi__val">${Number(data.google_geo_mes) || 0}</span>
          <span class="status-kpi__sub">de ${Number(data.google_geo_limite) || 8500}/mês</span>
        </div>
        <div class="status-kpi">
          <span class="status-kpi__label">Cron Pontual</span>
          <span class="status-kpi__val">${data.cron_github_ativo ? "Ativo" : "GHA"}</span>
          <span class="status-kpi__sub">${data.cron_github_ativo ? "Cloudflare → GHA" : "Schedule nativo"}</span>
        </div>
      </div>
      <div>
        <h4 class="status-runs__title">Últimas execuções dos robôs</h4>
        <div class="status-runs__list">${runsHtml}</div>
      </div>
    `;
  }

  function openStatusModal() {
    if (!el.statusModal) return;
    el.statusModal.hidden = false;
    loadRadarStatus(false);
  }

  function closeStatusModal() {
    if (!el.statusModal) return;
    el.statusModal.hidden = true;
  }

  function refreshRadarViews() {
    updateStatusPills();
    renderLeftActiveBar();
    renderLeftFilters();
    renderLeftBairros();
    renderRadarMapLayers();
    renderReportContent();
  }

  // ==================== MOBILE NAVIGATION ====================
  function switchMobileTab(tab) {
    if (tab === "bairros") {
      state.mobileTab = "mapa";
      document.body.dataset.tab = "mapa";
      switchLeftTab("bairros");
      state.mobileLeftOpen = true;
      applyPanelsState();
      document.querySelectorAll("#bottomNav [data-tab-btn]").forEach((btn) => {
        btn.classList.toggle("is-active", btn.dataset.tabBtn === "bairros");
      });
      return;
    }

    const next = tab === "relatorios" ? "relatorios" : "mapa";
    state.mobileTab = next;
    state.mobileLeftOpen = false;
    applyPanelsState();
    document.body.dataset.tab = next;

    document.querySelectorAll("#bottomNav [data-tab-btn]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.tabBtn === next);
    });

    if (next === "mapa" && map) {
      setTimeout(() => map.invalidateSize(), 160);
    }
  }

  // ==================== CITY LOADING (API WORKER + LOCAL FALLBACK) ====================
  async function fetchJsonSafe(url) {
    try {
      const r = await fetch(url, { cache: "no-cache" });
      return r.ok ? await r.json() : null;
    } catch {
      return null;
    }
  }

  async function loadCityData(slug, { silent = false, fit = true } = {}) {
    const cityObj = state.cities.find((c) => c.slug === slug) || state.cities[0];
    if (!cityObj) return;

    state.currentCitySlug = cityObj.slug;
    state.cityMeta = cityObj;
    if (el.cityComboValue) el.cityComboValue.textContent = cityObj.rotulo || `${cityObj.nome} — ${cityObj.uf}`;
    document.title = `RadarBR — ${cityObj.rotulo || cityObj.nome}`;

    const nextUrl = new URL(window.location.href);
    nextUrl.searchParams.set("cidade", cityObj.slug);
    window.history.replaceState({}, "", nextUrl);

    el.refreshFeedBtn.classList.add("is-spinning");

    const qSlug = encodeURIComponent(cityObj.slug);
    const localBase = `./data/${cityObj.slug}`;

    try {
      let cityGeo = null;
      let crimesJson = null;
      let eventsJson = null;
      let trafficJson = null;

      if (cityObj.national && state.usingApi) {
        cityGeo = {
          slug: cityObj.slug,
          nome: cityObj.nome,
          uf: cityObj.uf,
          centro: cityObj.centro,
          zoom: cityObj.zoom,
          bairros: {},
        };
        crimesJson = await fetchJsonSafe(`${API_BASE}/api/pf`);
        eventsJson = null;
        trafficJson = null;
        state.showCrimes = true;
        state.expandedLayers.add("crimes");
      } else if (state.usingApi) {
        [cityGeo, crimesJson, eventsJson, trafficJson] = await Promise.all([
          fetchJsonSafe(`${API_BASE}/api/city-geo?cidade=${qSlug}`),
          fetchJsonSafe(`${API_BASE}/api/feed?cidade=${qSlug}&escopo=crime`),
          fetchJsonSafe(`${API_BASE}/api/feed?cidade=${qSlug}&escopo=evento`),
          fetchJsonSafe(`${API_BASE}/api/feed?cidade=${qSlug}&escopo=transito`),
        ]);
      }

      if (!cityObj.national && !crimesJson && !eventsJson && !trafficJson) {
        state.usingApi = false;
        [cityGeo, crimesJson, eventsJson, trafficJson] = await Promise.all([
          fetchJsonSafe(`${localBase}/cidade.json`),
          fetchJsonSafe(`${localBase}/crimes.json`),
          fetchJsonSafe(`${localBase}/eventos.json`),
          fetchJsonSafe(`${localBase}/transito.json`),
        ]);
      }

      state.cityGeo = cityGeo;
      ingestCrimes(crimesJson);
      ingestEvents(eventsJson);
      ingestTraffic(trafficJson);

      // Resolve display label if URL pre-selected a neighborhood
      if (state.selectedBairro && !state.selectedBairroLabel) {
        const match = [...state.crimes, ...state.traffic, ...state.events].find((x) => x.bairroNorm === state.selectedBairro);
        if (match) state.selectedBairroLabel = match.bairro;
      }

      if (!map) initMap();
      refreshRadarViews();
      if (fit) fitMapToCity(true);

      if (!silent) showToast(`${cityObj.rotulo || cityObj.nome} atualizado`);
    } finally {
      setTimeout(() => el.refreshFeedBtn.classList.remove("is-spinning"), 240);
    }
  }

  function bindEvents() {
    // Searchable city combobox
    el.cityComboTrigger.addEventListener("click", () => {
      if (state.cityComboOpen) closeCityCombo();
      else openCityCombo();
    });

    el.citySearchInput.addEventListener("input", () => {
      state.citySearchQuery = el.citySearchInput.value;
      state.cityHighlightedIndex = 0;
      renderCityComboList();
    });

    el.citySearchInput.addEventListener("keydown", (e) => {
      const matches = getFilteredCityOptions().slice(0, 40);
      if (e.key === "ArrowDown") {
        e.preventDefault();
        state.cityHighlightedIndex = Math.min(state.cityHighlightedIndex + 1, Math.max(matches.length - 1, 0));
        renderCityComboList();
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        state.cityHighlightedIndex = Math.max(state.cityHighlightedIndex - 1, 0);
        renderCityComboList();
      } else if (e.key === "Enter" && matches[state.cityHighlightedIndex]) {
        e.preventDefault();
        const chosen = matches[state.cityHighlightedIndex];
        closeCityCombo();
        if (chosen.slug !== state.currentCitySlug) {
          state.selectedBairro = "";
          state.selectedBairroLabel = "";
          state.focusedTypes.clear();
          syncBairroUrlParam();
          loadCityData(chosen.slug, { silent: false, fit: true });
        }
      } else if (e.key === "Escape") {
        closeCityCombo();
      }
    });

    document.addEventListener("click", (e) => {
      if (state.cityComboOpen && el.cityCombo && !el.cityCombo.contains(e.target)) {
        closeCityCombo();
      }
    });

    el.refreshFeedBtn.addEventListener("click", () => {
      loadCityData(state.currentCitySlug, { silent: false, fit: false });
    });

    // Left panel tabs (Filtros / Bairros)
    document.querySelectorAll("[data-left-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchLeftTab(btn.dataset.leftTab));
    });

    // Left panel collapse / expand
    if (el.collapseLeftPanelBtn) {
      el.collapseLeftPanelBtn.addEventListener("click", () => {
        if (isDesktop()) {
          state.leftPanelCollapsed = true;
          try { localStorage.setItem("radarbr_filters_collapsed", "1"); } catch {}
        } else {
          state.mobileLeftOpen = false;
        }
        applyPanelsState();
      });
    }

    if (el.openLeftPanelBtn) {
      el.openLeftPanelBtn.addEventListener("click", () => {
        if (isDesktop()) {
          state.leftPanelCollapsed = false;
          try { localStorage.setItem("radarbr_filters_collapsed", "0"); } catch {}
        } else {
          state.mobileLeftOpen = true;
        }
        applyPanelsState();
      });
    }

    if (el.leftPanelBackdrop) {
      el.leftPanelBackdrop.addEventListener("click", () => {
        state.mobileLeftOpen = false;
        applyPanelsState();
      });
    }

    // Right feed drawer collapse / expand
    if (el.toggleFeedPanelBtn) {
      el.toggleFeedPanelBtn.addEventListener("click", () => {
        state.rightFeedCollapsed = !state.rightFeedCollapsed;
        try { localStorage.setItem("radarbr_feed_collapsed", state.rightFeedCollapsed ? "1" : "0"); } catch {}
        applyPanelsState();
      });
    }

    if (el.openRightFeedBtn) {
      el.openRightFeedBtn.addEventListener("click", () => {
        state.rightFeedCollapsed = false;
        try { localStorage.setItem("radarbr_feed_collapsed", "0"); } catch {}
        applyPanelsState();
      });
    }

    // Mobile bottom nav
    document.querySelectorAll("#bottomNav [data-tab-btn]").forEach((btn) => {
      btn.addEventListener("click", () => switchMobileTab(btn.dataset.tabBtn));
    });

    // Basemap controls
    el.cycleBasemapBtn.addEventListener("click", () => {
      const idx = BASEMAP_STEPS.findIndex((b) => b.id === state.basemap);
      const next = BASEMAP_STEPS[(idx + 1) % BASEMAP_STEPS.length];
      setBasemap(next.id);
      showToast(`Mapa: ${next.label}`);
    });
    document.querySelectorAll("[data-basemap]").forEach((btn) => {
      btn.addEventListener("click", () => setBasemap(btn.dataset.basemap));
    });

    el.fitBoundsBtn.addEventListener("click", () => fitMapToCity(true));
    el.fitBoundsMobileBtn.addEventListener("click", () => fitMapToCity(true));

    // Status modal
    if (el.feedStatus) el.feedStatus.addEventListener("click", openStatusModal);
    if (el.mobileStatusStrip) el.mobileStatusStrip.addEventListener("click", openStatusModal);
    if (el.statusModalClose) el.statusModalClose.addEventListener("click", closeStatusModal);
    if (el.statusModalBackdrop) el.statusModalBackdrop.addEventListener("click", closeStatusModal);
    if (el.statusModalRefresh) el.statusModalRefresh.addEventListener("click", () => loadRadarStatus(true));

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (state.cityComboOpen) {
          closeCityCombo();
          return;
        }
        if (el.statusModal && !el.statusModal.hidden) {
          closeStatusModal();
          return;
        }
        if (state.mobileLeftOpen) {
          state.mobileLeftOpen = false;
          applyPanelsState();
        }
      }
    });

    window.addEventListener("resize", () => {
      if (isDesktop() && state.mobileLeftOpen) {
        state.mobileLeftOpen = false;
        applyPanelsState();
      }
      if (map) map.invalidateSize();
    });
  }

  async function init() {
    try {
      const savedLeft = localStorage.getItem("radarbr_filters_collapsed");
      state.leftPanelCollapsed = savedLeft !== null ? savedLeft === "1" : window.innerWidth < 1024;
      const savedFeed = localStorage.getItem("radarbr_feed_collapsed");
      state.rightFeedCollapsed = savedFeed === "1";
    } catch {
      state.leftPanelCollapsed = window.innerWidth < 1024;
      state.rightFeedCollapsed = false;
    }

    const requestedBairro = normalizeText(URL_PARAMS.get("bairro") || "");
    if (requestedBairro) {
      state.selectedBairro = requestedBairro;
    }

    applyPanelsState();
    switchLeftTab("filtros");
    bindEvents();

    try {
      let registry = null;
      const canTryApi = Boolean(API_BASE) || /^https?:$/i.test(window.location.protocol);
      if (canTryApi) {
        registry = await fetchJsonSafe(`${API_BASE}/api/cities`);
        state.usingApi = Boolean(registry && Array.isArray(registry.cidades) && registry.cidades.length);
      }
      if (!state.usingApi) {
        const resp = await fetch("./data/cidades.json", { cache: "no-cache" });
        if (!resp.ok) throw new Error("Não foi possível carregar data/cidades.json");
        registry = await resp.json();
      }
      const localCities = (registry.cidades || []).filter((c) => c && c.ativa !== false);
      if (!localCities.length) throw new Error("Nenhuma cidade ativa encontrada");
      state.cities = sortCitiesByPopulation(state.usingApi ? [NATIONAL_PF_CITY, ...localCities] : localCities);

      const requestedSlug = URL_PARAMS.get("cidade");
      const initialSlug = state.cities.some((c) => c.slug === requestedSlug)
        ? requestedSlug
        : registry.cidade_padrao && localCities.some((c) => c.slug === registry.cidade_padrao)
        ? registry.cidade_padrao
        : localCities[0].slug;

      await loadCityData(initialSlug, { silent: true, fit: true });

      setInterval(() => {
        if (!document.hidden) {
          loadCityData(state.currentCitySlug, { silent: true, fit: false });
        }
      }, AUTO_REFRESH_MS);
    } catch (err) {
      console.error(err);
      if (el.feedStatusText) el.feedStatusText.textContent = "Erro ao carregar dados";
      showToast(err.message);
    }
  }

  init();
})();
