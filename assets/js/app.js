/* RadarBR — Unified Docked Left Sidebar (2-Col Toggle Categories + Minimal Feed + Neighborhood Stats) */
(() => {
  "use strict";

  const URL_PARAMS = new URLSearchParams(window.location.search);
  const RECENT_HOURS_THRESHOLD = 3;
  const AUTO_REFRESH_MS = 15 * 60 * 1000;

  function resolveApiBase() {
    const fromQuery = (URL_PARAMS.get("api") || "").trim();
    const fromGlobal = typeof window.RADARBR_CONFIG?.apiBase === "string" ? window.RADARBR_CONFIG.apiBase.trim() : "";
    if (fromQuery || fromGlobal) return (fromQuery || fromGlobal).replace(/\/+$/, "");
    const host = String(window.location.hostname || "").toLowerCase();
    if (host === "localhost" || host === "127.0.0.1" || host === "[::1]") {
      return "";
    }
    const metaEl = document.querySelector('meta[name="radarbr-api-base"]');
    const fromMeta = metaEl ? String(metaEl.getAttribute("content") || "").trim() : "";
    return fromMeta ? fromMeta.replace(/\/+$/, "") : "";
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

  const NATIONAL_OVERVIEW_CITY = {
    slug: "brasil",
    nome: "Brasil",
    uf: "BR",
    regiao: "nacional",
    rotulo: "Brasil — Visão Nacional",
    capital: false,
    national: true,
    overview: true,
    populacao: 203080757,
    centro: { lat: -14.235, lng: -51.9253 },
    zoom: 4,
    ativa: true,
  };

  const NATIONAL_PF_CITY = {
    slug: "brasil-pf",
    nome: "Brasil",
    uf: "BR",
    regiao: "nacional",
    rotulo: "Brasil — Polícia Federal / PRF",
    capital: false,
    national: true,
    overview: false,
    populacao: 203080756,
    centro: { lat: -14.235, lng: -51.9253 },
    zoom: 4,
    ativa: true,
  };

  const UF_META_FRONTEND = {
    AC: ["Acre", -9.02, -70.81], AL: ["Alagoas", -9.57, -36.78], AM: ["Amazonas", -3.47, -65.10],
    AP: ["Amapá", 1.41, -51.77], BA: ["Bahia", -12.58, -41.70], CE: ["Ceará", -5.20, -39.53],
    DF: ["DF", -15.83, -47.86], ES: ["Espírito Santo", -19.19, -40.34], GO: ["Goiás", -15.98, -49.86],
    MA: ["Maranhão", -5.42, -45.44], MG: ["Minas Gerais", -18.51, -44.55], MS: ["Mato Grosso do Sul", -20.51, -54.54],
    MT: ["Mato Grosso", -12.64, -55.42], PA: ["Pará", -3.79, -52.48], PB: ["Paraíba", -7.28, -36.72],
    PE: ["Pernambuco", -8.38, -37.86], PI: ["Piauí", -6.60, -42.28], PR: ["Paraná", -24.89, -51.55],
    RJ: ["Rio de Janeiro", -22.25, -42.66], RN: ["Rio Grande do Norte", -5.81, -36.59], RO: ["Rondônia", -10.83, -63.34],
    RR: ["Roraima", 1.99, -61.33], RS: ["Rio Grande do Sul", -30.17, -53.50], SC: ["Santa Catarina", -27.45, -50.95],
    SE: ["Sergipe", -10.57, -37.45], SP: ["São Paulo", -22.19, -48.79], TO: ["Tocantins", -9.46, -48.26],
  };

  // Posição visual só no zoom 4 do Brasil inteiro para evitar sobreposição no Nordeste, DF e Sudeste
  const UF_ZOOM4_COORDS = {
    CE: [-3.6, -39.6], RN: [-4.4, -34.6], PB: [-7.4, -32.2], PE: [-8.6, -36.8],
    AL: [-11.3, -33.2], SE: [-13.6, -36.6], BA: [-13.2, -41.8], PI: [-7.6, -42.8], MA: [-4.4, -46.2],
    GO: [-16.6, -50.2], DF: [-14.4, -45.6], MG: [-18.8, -44.2], ES: [-19.2, -39.0],
    RJ: [-23.2, -41.6], SP: [-22.6, -48.4], PR: [-25.6, -52.2], SC: [-28.3, -49.0], RS: [-31.0, -53.8],
  };

  // Sober, semantic icon set (Homicídio = skull, Arma = handgun, crisp 1.8px geometry)
  const CRIME_TYPES = {
    homicidio: {
      id: "homicidio", label: "Homicídio", short: "Homicídio, latrocínio, feminicídio", color: "#991b1b",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5c-4.3 0-7.5 3-7.5 6.8 0 2.4 1.2 4.3 3 5.5v2.7a1.5 1.5 0 0 0 1.5 1.5h6a1.5 1.5 0 0 0 1.5-1.5v-2.7c1.8-1.2 3-3.1 3-5.5 0-3.8-3.2-6.8-7.5-6.8z"/><circle cx="9.2" cy="11" r="1.4" fill="currentColor" stroke="none"/><circle cx="14.8" cy="11" r="1.4" fill="currentColor" stroke="none"/><path d="M10.2 17.5V20M13.8 17.5V20"/></svg>`,
    },
    arma: {
      id: "arma", label: "Tiros / Arma", short: "Tiroteio, disparo, porte ilegal", color: "#b91c1c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 8.5h15.5a1 1 0 0 1 1 1v2a1 1 0 0 1-1 1h-8.5l-1.5 6a1 1 0 0 1-1 .8H6a1 1 0 0 1-1-1.2L6.4 12.5H4a1 1 0 0 1-1-1v-2a1 1 0 0 1 1-1z"/><path d="M11 12.5h3.5a1.2 1.2 0 0 1 1 1.7l-.5 1.2a1.2 1.2 0 0 1-1.1.7H10"/></svg>`,
    },
    roubo: {
      id: "roubo", label: "Assalto", short: "Roubo, mão armada, arrastão", color: "#c2410c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 10.5c0-3 3.2-5 7.5-5s7.5 2 7.5 5v2c0 2.8-3.2 5-7.5 5s-7.5-2.2-7.5-5v-2z"/><path d="M5.5 11.2h13"/><circle cx="9.2" cy="12.5" r="0.9" fill="currentColor" stroke="none"/><circle cx="14.8" cy="12.5" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    },
    agressao: {
      id: "agressao", label: "Agressão", short: "Lesão corporal, briga, ameaça", color: "#b45309",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 13.5V8.5a1.5 1.5 0 0 1 3 0a1.5 1.5 0 0 1 3 0a1.5 1.5 0 0 1 3 0a1.5 1.5 0 0 1 3 0v6c0 2.2-1.2 3.6-2.5 4.3V21M6 13.5c0 2.3 1.2 4 2.5 4.8V21"/><path d="M9 8.5v2.5M12 8.5v2.5M15 8.5v2.5"/><path d="M6 11.5h7.5a1.6 1.6 0 0 1 0 3.2H11"/><path d="M3.5 4.5l1.3 1.3M12 2.5v1.6M20.5 4.5l-1.3 1.3"/></svg>`,
    },
    violencia_domestica: {
      id: "violencia_domestica", label: "Doméstica", short: "Lei Maria da Penha, medida protetiva", color: "#9f1239",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 10.5L12 4.5l8 6"/><path d="M6.5 10.5v9h11v-9"/><path d="M12 10.5v3.5"/><circle cx="12" cy="16.5" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    },
    violencia_sexual: {
      id: "violencia_sexual", label: "Crime Sexual", short: "Estupro, importunação, assédio", color: "#86198f",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l7 2.8v5.2c0 4.5-3 8.2-7 9.2-4-1-7-4.7-7-9.2V6.3l7-2.8z"/><path d="M9.5 9.5l5 5M14.5 9.5l-5 5"/></svg>`,
    },
    veiculo: {
      id: "veiculo", label: "Veículos", short: "Furto ou roubo de carro e moto", color: "#1d4ed8",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 13.5l1.6-4.2A1.8 1.8 0 0 1 7.8 8h8.4a1.8 1.8 0 0 1 1.7 1.3l1.6 4.2"/><rect x="4" y="13.5" width="16" height="4.2" rx="1.2"/><circle cx="7.5" cy="15.6" r="0.9" fill="currentColor" stroke="none"/><circle cx="16.5" cy="15.6" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    },
    invasao: {
      id: "invasao", label: "Arrombamento", short: "Invasão residencial ou comercial", color: "#0f766e",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 10.5L12 4.5l8 6"/><path d="M6 10v9.5h12V10"/><path d="M10 19.5v-5.5h4v5.5"/></svg>`,
    },
    furto: {
      id: "furto", label: "Furto", short: "Celular, comércio, bicicleta, fios", color: "#15803d",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.5 9.5h11l-1 10H7.5l-1-10z"/><path d="M9 9.5V7.5a3 3 0 0 1 6 0v2"/><path d="M12 13v3"/></svg>`,
    },
    estelionato: {
      id: "estelionato", label: "Golpes", short: "Estelionato, fraude, extorsão", color: "#0369a1",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="6.5" width="16" height="11" rx="2"/><path d="M4 10.5h16"/><path d="M14.5 13.5l2.2 2.2M16.7 13.5l-2.2 2.2"/></svg>`,
    },
    trafico: {
      id: "trafico", label: "Drogas", short: "Tráfico e apreensão de entorpecentes", color: "#6d28d9",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.5 6.5l7 7a4 4 0 1 1-5.7 5.7l-7-7a4 4 0 1 1 5.7-5.7z"/><path d="M8.5 15.5l7-7"/></svg>`,
    },
    operacao_policial: {
      id: "operacao_policial", label: "Operação", short: "Mandado, flagrante, PF/PC/PM", color: "#334155",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l7 2.8v5.2c0 4.5-3 8.2-7 9.2-4-1-7-4.7-7-9.2V6.3l7-2.8z"/><path d="M9.5 12l1.8 1.8 3.6-3.8"/></svg>`,
    },
    incendio: {
      id: "incendio", label: "Incêndio", short: "Incêndio criminoso, explosivo", color: "#9a3412",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12.5 4c.6 2.8-1.6 4.4-1.6 6.4 0 1 .8 1.8 1.8 1.8 1.3 0 2.1-1.1 2.3-2.6 1.8 1.6 2.9 3.6 2.9 5.8a6 6 0 1 1-12 0c0-2.9 1.8-5.1 3.8-7.1 1-1 2.1-2.3 2.8-4.3z"/></svg>`,
    },
    vandalismo: {
      id: "vandalismo", label: "Vandalismo", short: "Depredação, pichação, dano", color: "#475569",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="7.5" y="9" width="9" height="10.5" rx="1.6"/><path d="M9.5 9V7a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v2"/><path d="M15.5 5l2-1M16.5 7.5h2"/></svg>`,
    },
    outro: {
      id: "outro", label: "Outros", short: "Outros registros policiais", color: "#475569",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4.5L4 18.5h16L12 4.5z"/><path d="M12 10v3.8"/><circle cx="12" cy="16.2" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    },
  };

  // Traffic catalog (10 categories)
  const TRAFFIC_TYPES = {
    fatal: {
      id: "fatal", label: "Fatal", short: "Acidente com óbito", color: "#7f1d1d",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 5v14M7.5 9.5h9"/></svg>`,
    },
    atropelamento: {
      id: "atropelamento", label: "Atropelamento", short: "Pedestre atingido na via", color: "#9a3412",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="5.8" r="1.8"/><path d="M12 8.5l-1 5-2.8 4.5M11 13.5l4.2 1.5 1.8 3M8.8 11l3.2-1.2 3.2 1.2"/></svg>`,
    },
    moto: {
      id: "moto", label: "Moto", short: "Queda ou colisão de moto", color: "#b45309",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="6.5" cy="16" r="2.6"/><circle cx="17.5" cy="16" r="2.6"/><path d="M9.2 16h3.8l2.2-5h-3.8l-1.4 2.8H8M14 7.8h2.8l1.2 3.4"/></svg>`,
    },
    colisao: {
      id: "colisao", label: "Colisão", short: "Batida entre veículos, cruzamento", color: "#a16207",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 15.5l1.4-3.5A1.5 1.5 0 0 1 6.8 11h3.5l1 2.2H4v2.3z"/><path d="M20 15.5l-1.4-3.5A1.5 1.5 0 0 0 17.2 11h-3.5l-1 2.2H20v2.3z"/><path d="M12 5v2.8M9.8 6.5l1.3 1.5M14.2 6.5l-1.3 1.5"/></svg>`,
    },
    capotamento: {
      id: "capotamento", label: "Capotamento", short: "Capotamento ou saída de pista", color: "#92400e",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8a7 7 0 0 0-12 0"/><path d="M15.8 5.5L18.2 8l-2.8.8"/><rect x="6.5" y="13" width="11" height="4" rx="1.2"/></svg>`,
    },
    ciclista: {
      id: "ciclista", label: "Ciclista", short: "Bicicleta ou ciclovia", color: "#0f766e",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="6.5" cy="16" r="2.8"/><circle cx="17.5" cy="16" r="2.8"/><path d="M6.5 16l3.8-6h3.8l3.4 6M10.3 10l1.5 6H6.5"/></svg>`,
    },
    onibus_caminhao: {
      id: "onibus_caminhao", label: "Pesados", short: "Ônibus, caminhão, carreta", color: "#1e40af",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3.5" y="7.5" width="11" height="8.5" rx="1.4"/><path d="M14.5 10.2h3.5l2 2.6V16h-5.5v-5.8z"/><circle cx="7.2" cy="17.2" r="1.5"/><circle cx="17.2" cy="17.2" r="1.5"/></svg>`,
    },
    embriaguez: {
      id: "embriaguez", label: "Embriaguez", short: "Bafômetro, racha, fuga", color: "#5b21b6",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="7"/><path d="M6.5 6.5l11 11"/></svg>`,
    },
    rodovia: {
      id: "rodovia", label: "Rodovia", short: "BR, rodovia, anel viário", color: "#475569",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7.5 19.5L10 4.5M16.5 19.5L14 4.5M12 7v2.3M12 12v2.3M12 17v2.5"/></svg>`,
    },
    outro: {
      id: "outro", label: "Outros", short: "Pane, carga ou via obstruída", color: "#64748b",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4.5L4 18.5h16L12 4.5z"/><path d="M12 10v3.8"/><circle cx="12" cy="16.2" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    },
  };

  // Events catalog (8 categories)
  const EVENT_TYPES = {
    show_musica: {
      id: "show_musica", label: "Shows", short: "Shows, concertos, música ao vivo", color: "#166534",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 17.5V6l10-2v11.5"/><circle cx="6.5" cy="17.5" r="2.5"/><circle cx="16.5" cy="15.5" r="2.5"/></svg>`,
    },
    teatro_standup: {
      id: "teatro_standup", label: "Teatro", short: "Teatro, stand-up, espetáculos", color: "#4338ca",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 6.5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v4.5a7 7 0 0 1-14 0V6.5z"/><circle cx="9.5" cy="9.5" r="0.9" fill="currentColor" stroke="none"/><circle cx="14.5" cy="9.5" r="0.9" fill="currentColor" stroke="none"/><path d="M9.5 13c1 1 4 1 5 0"/></svg>`,
    },
    esporte_corrida: {
      id: "esporte_corrida", label: "Esportes", short: "Corrida de rua, pedal, torneios", color: "#0369a1",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="14.5" cy="5.5" r="1.8"/><path d="M9 11l3-1.8 2.8 1.8 2.7-.8M12 9.2l-1.8 5.5 3.6 1.8.8 3.5M10.2 14.7L6.5 17.5"/></svg>`,
    },
    festival_feira: {
      id: "festival_feira", label: "Festivais", short: "Festas, gastronomia, feiras", color: "#15803d",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 10l8-5.5L20 10"/><path d="M6 10v8.5h12V10"/><path d="M10 18.5v-4.5h4v4.5"/></svg>`,
    },
    exposicao_arte: {
      id: "exposicao_arte", label: "Arte / Museu", short: "Exposições, galerias, cinema", color: "#6d28d9",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="5" width="16" height="14" rx="2"/><circle cx="9" cy="10" r="1.4"/><path d="M5 17l4.5-4.5 3.5 3.5 2.5-2.5L19 17"/></svg>`,
    },
    familia_infantil: {
      id: "familia_infantil", label: "Família", short: "Atrações infantis, parques, lazer", color: "#0f766e",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4l2 4.8 5.2.6-3.9 3.4 1.2 5.2-4.5-2.8-4.5 2.8 1.2-5.2L4.8 9.4 10 8.8 12 4z"/></svg>`,
    },
    comunidade_acao: {
      id: "comunidade_acao", label: "Comunidade", short: "Mutirões, serviços, vacinação, pets", color: "#1d4ed8",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="8.5" r="2.3"/><circle cx="15.8" cy="9.2" r="1.8"/><path d="M4.5 18.5a4.5 4.5 0 0 1 9 0"/><path d="M14 18.5a3.5 3.5 0 0 1 5.5 0"/></svg>`,
    },
    outro_evento: {
      id: "outro_evento", label: "Outros", short: "Agenda cultural local", color: "#047857",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4.5" y="5.5" width="15" height="14" rx="2"/><path d="M8.5 3.5v3.5M15.5 3.5v3.5M4.5 10h15"/></svg>`,
    },
  };

  // Essential services catalog (Entrega C): outages, works, closures, municipal upkeep
  const SERVICE_TYPES = {
    falta_energia: {
      id: "falta_energia", label: "Energia", short: "Corte ou falta de luz, desligamento programado", color: "#a16207",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 3.5L5.5 13h6l-1 7.5L18.5 11h-6l.5-7.5z"/></svg>`,
    },
    falta_agua: {
      id: "falta_agua", label: "Água", short: "Falta d'água, manutenção de rede, rodízio", color: "#0369a1",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5s6 6.4 6 10.6a6 6 0 0 1-12 0c0-4.2 6-10.6 6-10.6z"/><path d="M9.2 14.5a2.8 2.8 0 0 0 2.8 2.8"/></svg>`,
    },
    obra: {
      id: "obra", label: "Obras", short: "Asfalto, recape, praças, UBS, escolas", color: "#c2410c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.8 4h4.4l4.3 15.5h-13L9.8 4z"/><path d="M8.3 9.5h7.4M6.9 14.5h10.2M3.5 19.5h17"/></svg>`,
    },
    interdicao: {
      id: "interdicao", label: "Interdição", short: "Rua fechada, desvio, mudança de mão", color: "#b91c1c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3.5" y="7" width="17" height="6" rx="1"/><path d="M8 7l-3 6M13 7l-3 6M18 7l-3 6M6.5 13v6.5M17.5 13v6.5"/></svg>`,
    },
    zeladoria: {
      id: "zeladoria", label: "Zeladoria", short: "Coleta de lixo, cata-treco, poda, iluminação", color: "#15803d",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 7h15M9.5 7V4.8h5V7M6.5 7l1 12.7h9l1-12.7"/><path d="M10.2 10.5v6M13.8 10.5v6"/></svg>`,
    },
    outro_servico: {
      id: "outro_servico", label: "Outros", short: "Outros avisos de serviço público", color: "#475569",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8"/><path d="M12 8v4.5"/><circle cx="12" cy="15.6" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    },
  };

  // Weather & Civil Defense catalog (Entrega C)
  const CLIMA_TYPES = {
    temporal: {
      id: "temporal", label: "Temporal", short: "Chuva forte, vendaval, raios", color: "#4338ca",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 15.5a4 4 0 0 1-.5-8 5 5 0 0 1 9.7 1.3 3.4 3.4 0 0 1 .8 6.7"/><path d="M12.8 11.5l-2.3 4h3l-2.3 4"/></svg>`,
    },
    alagamento: {
      id: "alagamento", label: "Alagamento", short: "Ruas alagadas, enchente, transbordo", color: "#0369a1",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 8.5c1.4 0 1.4-1.3 2.8-1.3s1.4 1.3 2.8 1.3 1.4-1.3 2.9-1.3 1.4 1.3 2.8 1.3 1.4-1.3 2.8-1.3 1.4 1.3 2.9 1.3"/><path d="M3.5 13c1.4 0 1.4-1.3 2.8-1.3s1.4 1.3 2.8 1.3 1.4-1.3 2.9-1.3 1.4 1.3 2.8 1.3 1.4-1.3 2.8-1.3 1.4 1.3 2.9 1.3"/><path d="M3.5 17.5c1.4 0 1.4-1.3 2.8-1.3s1.4 1.3 2.8 1.3 1.4-1.3 2.9-1.3 1.4 1.3 2.8 1.3 1.4-1.3 2.8-1.3 1.4 1.3 2.9 1.3"/></svg>`,
    },
    deslizamento: {
      id: "deslizamento", label: "Deslizamento", short: "Risco geológico, queda de barreira", color: "#92400e",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 19.5L10 7.5l3.8 6.5 2-2.8 4.7 8.3h-17z"/><circle cx="17.5" cy="6" r="1.3"/><circle cx="20" cy="9.2" r="0.9"/></svg>`,
    },
    granizo: {
      id: "granizo", label: "Granizo", short: "Chuva de granizo", color: "#0f766e",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 14.5a4 4 0 0 1-.5-8 5 5 0 0 1 9.7 1.3 3.4 3.4 0 0 1 .8 6.7"/><circle cx="8.5" cy="18" r="1" fill="currentColor" stroke="none"/><circle cx="12" cy="20" r="1" fill="currentColor" stroke="none"/><circle cx="15.5" cy="18" r="1" fill="currentColor" stroke="none"/></svg>`,
    },
    calor_seca: {
      id: "calor_seca", label: "Calor / Seca", short: "Onda de calor, baixa umidade, fumaça", color: "#c2410c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 14.3V5.5a2 2 0 0 1 4 0v8.8a4 4 0 1 1-4 0z"/><path d="M12 9v7.2"/></svg>`,
    },
    outro_clima: {
      id: "outro_clima", label: "Outros alertas", short: "Outros alertas da Defesa Civil", color: "#475569",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4.5L4 18.5h16L12 4.5z"/><path d="M12 10v3.8"/><circle cx="12" cy="16.2" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    },
  };

  // Jobs catalog (8 consolidated areas from Radar de Empregos)
  const JOB_TYPES = {
    comercio_vendas: {
      id: "comercio_vendas", label: "Comércio & Vendas", short: "Varejo, loja, caixa, vendas", color: "#0f766e",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 9.5L6 5h12l1.5 4.5"/><path d="M4.5 9.5a2.5 2.5 0 0 0 5 0 2.5 2.5 0 0 0 5 0 2.5 2.5 0 0 0 5 0"/><path d="M6 12v7.5h12V12"/></svg>`,
    },
    operacoes_logistica: {
      id: "operacoes_logistica", label: "Operações & Log.", short: "Logística, produção, manutenção, obras", color: "#b45309",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 8.5L12 4.5l8 4v7l-8 4-8-4v-7z"/><path d="M12 12.5l8-4M12 12.5v7M12 12.5L4 8.5"/></svg>`,
    },
    adm_financas: {
      id: "adm_financas", label: "Adm. & Finanças", short: "Administrativo, financeiro, RH, compras", color: "#1d4ed8",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="7.5" width="16" height="12" rx="2"/><path d="M9 7.5V5.8A1.3 1.3 0 0 1 10.3 4.5h3.4A1.3 1.3 0 0 1 15 5.8v1.7"/><path d="M4 12.5h16"/></svg>`,
    },
    atendimento_servicos: {
      id: "atendimento_servicos", label: "Atendimento", short: "Atendimento, hotelaria, cozinha, limpeza", color: "#0369a1",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 13a7.5 7.5 0 0 1 15 0"/><rect x="3.5" y="13" width="3.5" height="5.5" rx="1.4"/><rect x="17" y="13" width="3.5" height="5.5" rx="1.4"/><path d="M17 18.5a3 3 0 0 1-3 2.5h-2"/></svg>`,
    },
    tecnologia_dados: {
      id: "tecnologia_dados", label: "Tecnologia", short: "TI, desenvolvimento, dados, engenharia", color: "#4338ca",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8.5 8.5L4 12l4.5 3.5M15.5 8.5L20 12l-4.5 3.5M13.5 6.5l-3 11"/></svg>`,
    },
    saude: {
      id: "saude", label: "Saúde", short: "Enfermagem, farmácia, clínica, hospital", color: "#be123c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="3"/><path d="M12 8v8M8 12h8"/></svg>`,
    },
    educacao_midia: {
      id: "educacao_midia", label: "Educação & Mídia", short: "Ensino, marketing, design, comunicação", color: "#6d28d9",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 9.5L12 5l9 4.5-9 4.5-9-4.5z"/><path d="M6.5 11.3v4.5c0 1.4 2.5 2.7 5.5 2.7s5.5-1.3 5.5-2.7v-4.5"/></svg>`,
    },
    outro_emprego: {
      id: "outro_emprego", label: "Outros", short: "Outras vagas abertas na cidade", color: "#475569",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8"/><path d="M12 8.5v4.2"/><circle cx="12" cy="15.8" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    },
  };

  const JOB_LEVEL_FILTERS = [
    { id: "todos", label: "Todos" },
    { id: "aprendiz_estagio", label: "Aprendiz / Estágio" },
    { id: "inicio", label: "1º Emprego / Jr" },
    { id: "experiencia", label: "Com experiência" },
    { id: "lideranca", label: "Liderança" },
    { id: "remoto", label: "Remoto" },
  ];

  // One registry for every map layer. The layer switcher is EXCLUSIVE: only one domain is ever on the map.
  const DOMAINS = [
    {
      kind: "crimes", escopo: "crime", label: "Crimes", noun: "crimes", color: "#991b1b", catalog: CRIME_TYPES, fallback: "outro", pinCls: "radar-pin--crime",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l7 2.8v5.2c0 4.5-3 8.2-7 9.2-4-1-7-4.7-7-9.2V6.3l7-2.8z"/><path d="M12 8.3v4.2"/><circle cx="12" cy="15.6" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    },
    {
      kind: "empregos", escopo: "emprego", label: "Empregos", noun: "vagas", color: "#0f766e", catalog: JOB_TYPES, fallback: "outro_emprego", pinCls: "radar-pin--emprego",
      activeLabel: "Vaga ativa",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="8" width="16" height="11.5" rx="2"/><path d="M9 8V6a1.5 1.5 0 0 1 1.5-1.5h3A1.5 1.5 0 0 1 15 6v2"/><path d="M4 12.8h16"/></svg>`,
    },
    {
      kind: "servicos", escopo: "servicos", label: "Serviços", noun: "avisos de serviço", color: "#1d4ed8", catalog: SERVICE_TYPES, fallback: "outro_servico", pinCls: "radar-pin--servico",
      activeLabel: "Em andamento",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.7 6.3a4 4 0 0 0-5.3 5.2l-4.9 4.8a1.6 1.6 0 0 0 2.3 2.3l4.8-4.9a4 4 0 0 0 5.2-5.3l-2.4 2.4-2.1-.4-.4-2.1 2.8-2z"/></svg>`,
    },
    {
      kind: "transito", escopo: "transito", label: "Trânsito", noun: "registros de trânsito", color: "#b45309", catalog: TRAFFIC_TYPES, fallback: "outro", pinCls: "radar-pin--traffic",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="8" y="3" width="8" height="18" rx="3"/><circle cx="12" cy="7.5" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="12" cy="16.5" r="1.3"/></svg>`,
    },
    {
      kind: "eventos", escopo: "evento", label: "Eventos", noun: "eventos", color: "#166534", catalog: EVENT_TYPES, fallback: "outro_evento", pinCls: "radar-pin--evento",
      activeLabel: "Em cartaz",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7.5h16v3a1.5 1.5 0 0 0 0 3v3H4v-3a1.5 1.5 0 0 0 0-3v-3z"/><path d="M14.5 7.5v9" stroke-dasharray="1.6 2"/></svg>`,
    },
    {
      kind: "clima", escopo: "clima", label: "Clima", noun: "alertas", color: "#6d28d9", catalog: CLIMA_TYPES, fallback: "outro_clima", pinCls: "radar-pin--clima",
      activeLabel: "Alerta vigente",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 15a4 4 0 0 1-.5-8 5 5 0 0 1 9.7 1.3A3.4 3.4 0 0 1 17 15H7z"/><path d="M9 18l-.8 2M12.5 18l-.8 2M16 18l-.8 2"/></svg>`,
    },
  ];
  const DOMAIN_BY_KIND = Object.fromEntries(DOMAINS.map((d) => [d.kind, d]));
  // Items in these domains have a start/end period (agenda, scheduled outage, alert validity).
  // Empregos uses data_fim only as internal expiry TTL; date filtering follows publication date.
  const FORWARD_KINDS = new Set(["eventos", "servicos", "clima"]);

  const GRAVIDADE_LABELS = { fatal: "Fatal", grave: "Grave", leve: "Leve", sem_vitimas: "Sem vítimas" };

  const TIME_WINDOWS = [
    { id: "6h", label: "6h", desc: "últimas 6h", hours: 6 },
    { id: "24h", label: "24h", desc: "últimas 24h", hours: 24 },
    { id: "3d", label: "3d", desc: "últimos 3 dias", days: 3 },
    { id: "7d", label: "7d", desc: "últimos 7 dias", days: 7 },
    { id: "30d", label: "30d", desc: "últimos 30 dias", days: 30 },
    { id: "90d", label: "90d", desc: "últimos 90 dias", days: 90 },
    { id: "0", label: "Tudo", desc: "até 90 dias" },
  ];

  const state = {
    mobileTab: "mapa", // "mapa" | "bairros" | "relatorios"
    leftTab: "feed", // "feed" | "bairros"
    // EXCLUSIVE map layer: "crimes" | "transito" | "eventos" | "servicos" | "clima" — map, list and stats show only this one
    activeDomainTab: DOMAIN_BY_KIND[URL_PARAMS.get("camada")] ? URL_PARAMS.get("camada") : "crimes",
    categoriesCollapsed: false,
    leftPanelCollapsed: false,

    cities: [],
    currentCitySlug: "brasil",
    cityMeta: null,
    cityGeo: null,
    basemap: "clean",
    usingApi: Boolean(API_BASE),


    showPointsLayer: true,
    showBairrosLayer: false,
    showLiveTrafficLayer: true,
    liveTrafficAvailable: false,
    liveTrafficSlug: "",
    liveTrafficIncidents: [],

    // Single-click alternates exclusively to clicked type (Ctrl/Shift+Click adds/removes)
    focusedTypes: new Set(),
    noneSelected: false,

    selectedUf: "",
    selectedBairro: "",
    selectedBairroLabel: "",

    crimesFeed: null,
    crimes: [],
    eventsFeed: null,
    events: [],
    trafficFeed: null,
    traffic: [],
    servicosFeed: null,
    servicos: [],
    climaFeed: null,
    clima: [],
    empregosFeed: null,
    empregos: [],
    jobLevelFilter: "todos",
    cityCardExpanded: false,
    cityCardHighlightId: "",
    overviewCities: [],
    overviewUpdatedAt: "",
    overviewLoadedKey: "",
    loadedWindowDays: 30,

    // Tempo (Open-Meteo): atual ao vivo + previsão gravada a cada 6h
    weather: null,
    weatherSlug: "",
    climateCardExpanded: false,

    timeWindow: "0",
    dateFrom: "",
    dateTo: "",
    query: "",
    precisao: "todas",
    sort: "recente",

    isLoading: false,
    loadingLabel: "",
    pendingDomains: new Set(),
  };

  let loadSeq = 0;
  let activeLoadAbort = null;
  const SESSION_CACHE_PREFIX = "radarbr_sc_v1_";

  let map = null;
  let baseLayers = {};
  let currentBaseLayer = null;
  let neighborhoodLayer = null;
  const BAIRRO_LABEL_PANE = "bairroLabels";
  let neighborhoodLabelLayer = null;
  let selectedBairroLayer = null;
  let overviewLayer = null;
  let climateAlertLayer = null;
  let liveTrafficTileLayer = null;
  let liveTrafficIncidentLayer = null;
  // Single point layer: only the active domain is ever rendered (no mixing)
  let pointLayer = null;
  const pointMarkers = new Map();
  let officialPolygonIndex = [];

  // Zoom progressivo (estilo livecrimemap): Brasil (<=5) -> Municípios (6..9) -> Pins da cidade (>=10)
  const ZOOM_STATE_MAX = 5;
  const ZOOM_DRILL_IN = 10;
  const ZOOM_DRILL_OUT = 8;
  let programmaticMoveUntil = 0;
  let zoomPanTimer = null;
  let autoDrillInFlight = false;

  function markProgrammaticMove(ms = 900) {
    programmaticMoveUntil = Math.max(programmaticMoveUntil, Date.now() + ms);
  }
  function isProgrammaticMove() {
    return Date.now() < programmaticMoveUntil;
  }
  function haversineKm(lat1, lng1, lat2, lng2) {
    const rad = Math.PI / 180;
    const dLat = (lat2 - lat1) * rad;
    const dLng = (lng2 - lng1) * rad;
    const a =
      Math.sin(dLat / 2) ** 2 +
      Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLng / 2) ** 2;
    return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  const el = {
    brandLink: document.querySelector(".brand"),
    mobileBackBtn: document.getElementById("mobileBackBtn"),
    mobileLocationBtn: document.getElementById("mobileLocationBtn"),
    mobileLocationLabel: document.getElementById("mobileLocationLabel"),
    mobileDomainStrip: document.getElementById("mobileDomainStrip"),
    refreshFeedBtn: document.getElementById("refreshFeedBtn"),
    feedStatus: document.getElementById("feedStatus"),
    feedStatusText: document.getElementById("feedStatusText"),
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
    togglePointsBtn: document.getElementById("togglePointsBtn"),
    toggleBairrosBtn: document.getElementById("toggleBairrosBtn"),
    toggleLiveTrafficBtn: document.getElementById("toggleLiveTrafficBtn"),
    mapBairroBanner: document.getElementById("mapBairroBanner"),
    mapClimateCard: document.getElementById("mapClimateCard"),
    mapCityCard: document.getElementById("mapCityCard"),

    leftPanel: document.getElementById("leftPanel"),
    leftPanelTotal: document.getElementById("leftPanelTotal"),
    leftBairrosTotal: document.getElementById("leftBairrosTotal"),
    leftGeoTabLabel: document.getElementById("leftGeoTabLabel"),
    navGeoBtn: document.getElementById("navGeoBtn"),
    navGeoLabel: document.getElementById("navGeoLabel"),
    leftActiveBar: document.getElementById("leftActiveBar"),
    leftFeedView: document.getElementById("leftFeedView"),
    leftBairrosView: document.getElementById("leftBairrosView"),

    reportSearchInput: document.getElementById("reportSearchInput"),
    unifiedSearch: document.getElementById("unifiedSearch"),
    searchSuggest: document.getElementById("searchSuggest"),
    clearReportSearchBtn: document.getElementById("clearReportSearchBtn"),
    timeBar: document.getElementById("timeBar"),
    dateRangeRow: document.getElementById("dateRangeRow"),
    dateFromInput: document.getElementById("dateFromInput"),
    dateToInput: document.getElementById("dateToInput"),

    catPanel: document.getElementById("catPanel"),
    feedDivider: document.getElementById("feedDivider"),
    reportList: document.getElementById("reportList"),

    collapseLeftPanelBtn: document.getElementById("collapseLeftPanelBtn"),
    openLeftPanelBtn: document.getElementById("openLeftPanelBtn"),
    openLeftCount: document.getElementById("openLeftCount"),

    mapLegend: document.getElementById("mapLegend"),
    mapProgress: document.getElementById("mapProgress"),
    mapLoadingPill: document.getElementById("mapLoadingPill"),
    mapLoadingText: document.getElementById("mapLoadingText"),
    weatherPill: document.getElementById("weatherPill"),
    weatherPillIco: document.getElementById("weatherPillIco"),
    weatherPillTemp: document.getElementById("weatherPillTemp"),
    weatherPillTxt: document.getElementById("weatherPillTxt"),
    weatherPillAlert: document.getElementById("weatherPillAlert"),
    weatherModal: document.getElementById("weatherModal"),
    weatherModalBackdrop: document.getElementById("weatherModalBackdrop"),
    weatherModalClose: document.getElementById("weatherModalClose"),
    weatherModalBody: document.getElementById("weatherModalBody"),
    weatherModalTitle: document.getElementById("weatherModalTitle"),
    weatherModalSub: document.getElementById("weatherModalSub"),
    navReportsCount: document.getElementById("navReportsCount"),
    toast: document.getElementById("toast"),
  };

  function isDesktop() {
    return window.innerWidth >= 860;
  }

  function trackEvent(name, params = {}) {
    if (typeof window.gtag !== "function") return;
    try {
      window.gtag("event", name, params);
    } catch {}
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

  function formatCompactAge(item) {
    if (!item.timestampMs) return item.data || "";
    const diffMs = Date.now() - item.timestampMs;
    const diffMin = Math.round(diffMs / 60000);
    if (item.hasHora && diffMin >= 0 && diffMin < 60) return diffMin <= 1 ? "agora" : `${diffMin} min`;
    const diffH = Math.round(diffMs / 3600000);
    if (item.hasHora && diffH >= 0 && diffH < 24) return `${diffH} h`;
    const diffD = Math.round(diffMs / 86400000);
    if (diffD >= 1 && diffD < 14) return `${diffD} d`;
    const d = new Date(item.timestampMs);
    return d.toLocaleDateString("pt-BR", { day: "2-digit", month: "short" });
  }

  function formatEventDateTime(item) {
    if (!item.timestampMs) return item.data || "";
    const d = new Date(item.timestampMs);
    const datePart = d.toLocaleDateString("pt-BR", { day: "2-digit", month: "short" });
    const timePart = item.hora ? ` · ${item.hora}` : "";
    return `${datePart}${timePart}`;
  }

  function formatUpdatedPill(isoStr) {
    if (!isoStr) return "Sem atualização ainda";
    const t = Date.parse(isoStr);
    if (!Number.isFinite(t)) return `Atualizado: ${isoStr}`;
    const now = Date.now();
    // Defesa extra: nunca exibir data futura (ex.: aviso INMET) como "Ao vivo"
    if (t > now + 60000) return "Atualizado recentemente";
    const d = new Date(t);
    const hhmm = d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
    const diffMin = Math.max(0, Math.round((now - t) / 60000));
    if (diffMin < 2) return `Ao vivo · ${hhmm}`;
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

  function resolveServiceType(rawTipo) {
    const norm = normalizeText(rawTipo || "").replace(/[\s/-]+/g, "_");
    if (SERVICE_TYPES[norm]) return norm;
    const text = normalizeText(rawTipo || "");
    if (/\b(energia|luz|eletric|desligamento|apagao|copel|cpfl|energisa|enel|cemig|light|neoenergia|equatorial)\b/.test(text)) return "falta_energia";
    if (/\b(agua|abastecimento|sanepar|sabesp|copasa|cedae|embasa|aguas guariroba|rodizio|esgoto)\b/.test(text)) return "falta_agua";
    if (/\b(interdi|bloqueio|desvio|rua fechada|mudanca de mao|fechamento)\b/.test(text)) return "interdicao";
    if (/\b(obra|asfalto|recape|pavimenta|tapa buraco|reforma|construcao|ciclovia|licitacao)\b/.test(text)) return "obra";
    if (/\b(coleta|lixo|cata treco|cata-treco|poda|iluminacao|zeladoria|limpeza)\b/.test(text)) return "zeladoria";
    return "outro_servico";
  }

  function resolveClimaType(rawTipo) {
    const norm = normalizeText(rawTipo || "").replace(/[\s/-]+/g, "_");
    if (CLIMA_TYPES[norm]) return norm;
    const text = normalizeText(rawTipo || "");
    if (/\b(granizo)\b/.test(text)) return "granizo";
    if (/\b(alagamento|alagad|enchente|inundacao|transbord|cheia)\b/.test(text)) return "alagamento";
    if (/\b(deslizamento|desabamento|barreira|risco geologico|erosao)\b/.test(text)) return "deslizamento";
    if (/\b(calor|seca|estiagem|umidade|fumaca|queimada)\b/.test(text)) return "calor_seca";
    if (/\b(temporal|tempestade|chuva|vendaval|ventania|raio|ciclone)\b/.test(text)) return "temporal";
    return "outro_clima";
  }

  function resolveJobType(rawTipo) {
    const norm = normalizeText(rawTipo || "").replace(/[\s/-]+/g, "_");
    if (JOB_TYPES[norm]) return norm;
    const text = normalizeText(rawTipo || "");
    if (/\b(comercio|vendas|varejo|loja)\b/.test(text)) return "comercio_vendas";
    if (/\b(operac|logistica|industria|manutencao|construcao|agro)\b/.test(text)) return "operacoes_logistica";
    if (/\b(adm|admin|financ|contabil|compras|rh|juridic)\b/.test(text)) return "adm_financas";
    if (/\b(atendimento|hotelaria|limpeza|seguranca|servico)\b/.test(text)) return "atendimento_servicos";
    if (/\b(tecnologia|dados|bi|engenharia|ti|software)\b/.test(text)) return "tecnologia_dados";
    if (/\b(saude|enferm|farmac|medic)\b/.test(text)) return "saude";
    if (/\b(educacao|marketing|design|midia)\b/.test(text)) return "educacao_midia";
    return "outro_emprego";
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

  // ==================== OFFICIAL IBGE POLYGON INDEX & POINT-IN-POLYGON ====================
  const GENERIC_BAIRRO_NAMES = new Set([
    "brasil",
    "zona rural",
    "area rural",
    "rural",
    "rodovia",
    "nao informado",
    "desconhecido",
    "indefinido",
    "regiao metropolitana",
    "toda a cidade",
    "cidade",
  ]);

  function cleanBairroSlug(norm) {
    return String(norm || "")
      .replace(/[-–—/]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function stripBairroAffixes(clean) {
    // "Jardins Colina Verde (I e II)" e "Jardim Colina Verde" -> "colina verde"
    return clean
      .replace(/[()]/g, " ")
      .replace(/^(?:conjunto residencial|conjunto habitacional|nucleo habitacional|parque residencial|jardim residencial|condominios|condominio|loteamento|residencial|conjunto|jardins|jardim|parque|vila|bairro|setor|chacara|nucleo|regiao do|regiao da|regiao dos|regiao das|regiao de|regiao)\s+/i, "")
      .replace(/(?:\s+(?:i{1,3}|iv|v|vi|e))+\s*$/i, "")
      .replace(/\s+(?:park|parque|bosque|clube|club)$/i, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  // Rodovias/vias expressas não são bairros (ex.: "PR-317", "BR 376", "Contorno Sul")
  const ROAD_LIKE_RE = /^(?:(?:br|pr|sp|ms|mg|rj|sc|rs|go|mt|ba|pe|ce|pa|am|es|df|to|ro|ac|ap|rr|al|se|pb|rn|pi|ma)\s?\d{2,3}\b|rodovia\b|contorno\b|anel viario\b|marginal\b)/;

  function isInvalidBairroName(norm) {
    if (!norm || norm.length < 3) return true;
    const clean = cleanBairroSlug(norm);
    if (GENERIC_BAIRRO_NAMES.has(clean)) return true;
    if (ROAD_LIKE_RE.test(clean)) return true;
    const cityNorm = cleanBairroSlug(normalizeText(state.cityMeta?.nome || ""));
    if (cityNorm && (clean === cityNorm || clean.startsWith(`${cityNorm} `))) return true;
    // "Paiçandu (RM Maringá)", "Centro (Sarandi)": o parêntese indica OUTRA cidade da região
    const paren = String(norm).match(/\(([^)]*)\)/);
    if (paren) {
      const inner = cleanBairroSlug(paren[1]);
      if (/^rm\b|regiao metropolitana/.test(inner) || (cityNorm && inner && inner !== cityNorm)) return true;
    }
    return false;
  }

  // Chave estável para bairro SEM polígono oficial: "Zona 01" e "Zona 1" viram a mesma chave
  function textBairroKey(norm) {
    return cleanBairroSlug(String(norm || "").replace(/\([^)]*\)/g, " "))
      .replace(/\b0+(\d)/g, "$1")
      .trim();
  }

  function computeGeomBbox(geom) {
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    const rings = geom.type === "Polygon" ? [geom.coordinates[0]] : geom.coordinates.map((p) => p[0]);
    for (const ring of rings) {
      if (!Array.isArray(ring)) continue;
      for (const pt of ring) {
        const x = pt[0], y = pt[1];
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
    return [minX, minY, maxX, maxY];
  }

  function pointInRing(x, y, ring) {
    let inside = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const xi = ring[i][0], yi = ring[i][1];
      const xj = ring[j][0], yj = ring[j][1];
      const intersects = (yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi || 1e-12) + xi;
      if (intersects) inside = !inside;
    }
    return inside;
  }

  function pointInGeoJson(lng, lat, geom, bbox) {
    if (bbox && (lng < bbox[0] || lng > bbox[2] || lat < bbox[1] || lat > bbox[3])) return false;
    if (geom.type === "Polygon") {
      return Array.isArray(geom.coordinates?.[0]) && pointInRing(lng, lat, geom.coordinates[0]);
    }
    if (geom.type === "MultiPolygon") {
      return (geom.coordinates || []).some((poly) => Array.isArray(poly?.[0]) && pointInRing(lng, lat, poly[0]));
    }
    return false;
  }

  function buildOfficialPolygonIndex(cityGeo) {
    officialPolygonIndex = [];
    const bairros = cityGeo?.bairros;
    if (!bairros || typeof bairros !== "object") return;
    for (const [key, info] of Object.entries(bairros)) {
      const geom = info?.polygon;
      if (!geom || (geom.type !== "Polygon" && geom.type !== "MultiPolygon")) continue;
      const clean = cleanBairroSlug(key);
      officialPolygonIndex.push({
        key,
        clean,
        textKey: textBairroKey(key),
        stripped: stripBairroAffixes(clean),
        nome: info.nome || key.replace(/\b\w/g, (c) => c.toUpperCase()),
        fonte: info.fonte || "",
        geom,
        bbox: computeGeomBbox(geom),
      });
    }
  }

  function hasOfficialPolygons() {
    return officialPolygonIndex.length >= 3;
  }

  function canonicalizeBairro(rawBairro, lat, lng, precisao = "bairro") {
    const rawStr = String(rawBairro || "").trim();
    const rawNorm = normalizeText(rawStr);
    const invalid = isInvalidBairroName(rawNorm);

    if (hasOfficialPolygons()) {
      // 1. Try name match (exact, hyphen-normalized, zero-padded like Zona 07/7, or affix-stripped)
      if (!invalid) {
        const clean = cleanBairroSlug(rawNorm);
        const tKey = textBairroKey(rawNorm);
        const stripped = stripBairroAffixes(clean);
        let hit = officialPolygonIndex.find((p) => p.key === rawNorm || p.clean === clean || (tKey && p.textKey === tKey));
        if (!hit && stripped.length >= 4) {
          hit = officialPolygonIndex.find(
            (p) => p.clean === stripped || p.stripped === stripped || (p.clean.length >= 5 && clean.includes(p.clean))
          );
        }
        if (hit) {
          return { bairro: rawStr, bairroNorm: hit.key, bairroOficial: hit.nome };
        }
      }

      // 2. Nome válido + coordenada aproximada: o nome citado na notícia é mais confiável que o ponto
      if (!invalid && precisao !== "rua") {
        return { bairro: rawStr, bairroNorm: textBairroKey(rawNorm), bairroOficial: rawStr };
      }

      // 3. Point-in-polygon: endereço exato (ou rótulo genérico com ponto real) dentro do polígono IBGE.
      //    Coordenada de nível "cidade" (centro do município, alertas INMET) nunca define bairro.
      if (precisao !== "cidade" && Number.isFinite(lat) && Number.isFinite(lng) && lat !== 0 && lng !== 0) {
        const inside = officialPolygonIndex.find((p) => pointInGeoJson(lng, lat, p.geom, p.bbox));
        if (inside) {
          return {
            bairro: invalid ? inside.nome : rawStr,
            bairroNorm: inside.key,
            bairroOficial: inside.nome,
          };
        }
      }

      // 4. A malha do IBGE costuma ser INCOMPLETA (em Maringá faltam Zona 01–09, Centro, Vila Operária...).
      //    Bairro citado com nome válido continua contando na lista/ranking pelo nome — só não ganha polígono
      //    (nada de círculo falso no mapa).
      if (invalid) return { bairro: "", bairroNorm: "", bairroOficial: "" };
      return { bairro: rawStr, bairroNorm: textBairroKey(rawNorm), bairroOficial: rawStr };
    }

    if (invalid) return { bairro: "", bairroNorm: "", bairroOficial: "" };
    return { bairro: rawStr, bairroNorm: textBairroKey(rawNorm), bairroOficial: rawStr };
  }

  // Corte de água/luz ou interdição que atinge vários bairros (bairros_afetados da API): chave canônica e nome de
  // cada um, sem repetição. O filtro, a contagem por bairro e o esmaecimento dos pinos consideram todos.
  function canonicalizeAfetados(rawList) {
    if (!Array.isArray(rawList)) return [];
    const out = [];
    const seen = new Set();
    for (const raw of rawList) {
      const c = canonicalizeBairro(raw, NaN, NaN, "bairro");
      if (!c.bairroNorm || seen.has(c.bairroNorm)) continue;
      seen.add(c.bairroNorm);
      out.push({ key: c.bairroNorm, label: c.bairroOficial || c.bairro });
    }
    return out;
  }

  function itemBairroEntries(item) {
    const out = item.bairroNorm ? [{ key: item.bairroNorm, label: item.bairroOficial || item.bairro }] : [];
    for (const a of item.afetados || []) if (!out.some((x) => x.key === a.key)) out.push(a);
    return out;
  }

  function itemInBairro(item, key) {
    return item.bairroNorm === key || (item.afetados || []).some((a) => a.key === key);
  }

  // Matérias do MESMO caso agrupadas pelo backend (cada uma com fonte, título e link próprio)
  function normalizeFontes(raw) {
    if (!Array.isArray(raw)) return [];
    const seen = new Set();
    return raw
      .filter((f) => f && typeof f.link === "string" && /^https?:\/\//i.test(f.link))
      .filter((f) => (seen.has(f.link) ? false : seen.add(f.link)))
      .slice(0, 30)
      .map((f) => ({ fonte: String(f.fonte || "Fonte"), link: f.link, titulo: String(f.titulo || "") }));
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
        const canonB = canonicalizeBairro(raw.bairro, coords.lat, coords.lng, coords.precisao);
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
          bairro: canonB.bairro,
          bairroNorm: canonB.bairroNorm,
          bairroOficial: canonB.bairroOficial,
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
          fontes: normalizeFontes(raw.fontes),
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
    if (!FORWARD_KINDS.has(item.kind)) return false;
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
        const canonB = canonicalizeBairro(raw.bairro, coords.lat, coords.lng, coords.precisao);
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
          bairro: canonB.bairro,
          bairroNorm: canonB.bairroNorm,
          bairroOficial: canonB.bairroOficial,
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
          fontes: normalizeFontes(raw.fontes),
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
        const canonB = canonicalizeBairro(raw.bairro, coords.lat, coords.lng, coords.precisao);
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
          bairro: canonB.bairro,
          bairroNorm: canonB.bairroNorm,
          bairroOficial: canonB.bairroOficial,
          endereco: String(raw.endereco || "").trim(),
          lat: coords.lat,
          lng: coords.lng,
          displayLat: coords.lat,
          displayLng: coords.lng,
          precisao: coords.precisao,
          nova: Boolean(raw.nova),
          fontesExtras: Number(raw.fontes_extras) || 0,
          fontes: normalizeFontes(raw.fontes),
          fonte: String(raw.fonte || state.trafficFeed?.fonte || ""),
          link,
          descricao: String(raw.descricao || raw.resumo || ""),
        };
      });

    normalized.sort((a, b) => (b.timestampMs || 0) - (a.timestampMs || 0));
    applySpiralJitter(normalized, 45);
    state.traffic = normalized;
  }

  // Generic ingest for the period-based domains (Serviços, Clima, Empregos)
  function ingestPeriodDomain(kind, rawData) {
    const dom = DOMAIN_BY_KIND[kind];
    const feedKey = `${kind}Feed`;
    if (!rawData) {
      state[feedKey] = null;
      state[kind] = [];
      return;
    }
    const list = Array.isArray(rawData)
      ? rawData
      : Array.isArray(rawData.ocorrencias)
      ? rawData.ocorrencias
      : Array.isArray(rawData[kind])
      ? rawData[kind]
      : [];
    state[feedKey] = Array.isArray(rawData) ? null : rawData;

    const resolveTipo = kind === "clima" ? resolveClimaType : kind === "empregos" ? resolveJobType : resolveServiceType;
    const cityName = state.cityMeta?.nome || "Campo Grande";
    const seedOffset = kind === "empregos" ? 50000 : kind === "clima" ? 40000 : 30000;
    const normalized = list
      .filter((x) => x && typeof x === "object")
      .map((raw, idx) => {
        const tipo = resolveTipo(raw.tipo);
        const coords = resolveCoords(raw, idx + seedOffset, kind);
        const ts = parseEventTimestamp(raw);
        const linkRaw = typeof raw.link === "string" ? raw.link.trim() : "";
        const link = /^https?:\/\//i.test(linkRaw) ? linkRaw : "";
        const dataFim = typeof raw.data_fim === "string" ? raw.data_fim.trim() : "";
        const endTs = dataFim ? parseEventTimestamp({ data: dataFim, hora: raw.hora_fim || "23:59" }).ms : ts.ms;
        const canonB = canonicalizeBairro(raw.bairro, coords.lat, coords.lng, coords.precisao);
        const extra = raw.extra && typeof raw.extra === "object" && !Array.isArray(raw.extra) ? raw.extra : {};
        return {
          kind,
          id: String(raw.id || `${kind}-${idx + 1}-${hashString(`${raw.titulo || tipo}-${ts.data}-${ts.hora}`)}`),
          data: ts.data,
          hora: ts.hora,
          dataFim,
          horaFim: String(raw.hora_fim || "").trim(),
          hasHora: ts.hasHora,
          timestampMs: ts.ms,
          endTimestampMs: endTs || ts.ms,
          tipo,
          tipoOriginal: String(raw.tipo || ""),
          titulo: String(raw.titulo || dom.catalog[tipo].label),
          cidade: String(raw.cidade || cityName),
          localNome: String(raw.local_nome || extra.empresa || "").trim(),
          bairro: canonB.bairro,
          bairroNorm: canonB.bairroNorm,
          bairroOficial: canonB.bairroOficial,
          afetados: canonicalizeAfetados(raw.bairros_afetados),
          area: raw.area && typeof raw.area === "object" ? raw.area : null,
          endereco: String(raw.endereco || "").trim(),
          lat: coords.lat,
          lng: coords.lng,
          displayLat: coords.lat,
          displayLng: coords.lng,
          precisao: coords.precisao,
          nova: Boolean(raw.nova),
          origem: String(raw.origem || "midia"),
          fontesExtras: Number(raw.fontes_extras) || 0,
          fontes: normalizeFontes(raw.fontes),
          fonte: String(raw.fonte || state[feedKey]?.fonte || ""),
          link,
          descricao: String(raw.descricao || raw.resumo || ""),
          extra,
        };
      });

    normalized.sort((a, b) => (b.timestampMs || 0) - (a.timestampMs || 0));
    if (kind === "empregos") {
      // Empregos com local exato da empresa ficam agrupados na mesma coordenada (1 pino por empresa);
      // apenas pinos de bairro recebem espalhamento leve para não sobrepor.
      const bairroOnly = normalized.filter((it) => it.precisao === "bairro");
      applySpiralJitter(bairroOnly, 120);
    } else {
      applySpiralJitter(normalized, kind === "clima" ? 135 : 180);
    }
    state[kind] = normalized;
  }

  // ==================== FILTERING (ALTERNATING FOCUS + NEIGHBORHOOD) ====================
  function getDomain(kind) {
    return DOMAIN_BY_KIND[kind] || DOMAINS[0];
  }

  function getActiveDomain() {
    return getDomain(state.activeDomainTab);
  }

  function getCatalogByKind(kind) {
    return getDomain(kind).catalog;
  }

  function getTypeMeta(kind, tipo) {
    const dom = getDomain(kind);
    return dom.catalog[tipo] || dom.catalog[dom.fallback];
  }

  function getSourceByKind(kind) {
    if (kind === "transito") return state.traffic;
    if (kind === "eventos") return state.events;
    if (kind === "servicos") return state.servicos;
    if (kind === "clima") return state.clima;
    if (kind === "empregos") return state.empregos;
    return state.crimes;
  }

  function getFeedMetaByKind(kind) {
    if (kind === "transito") return state.trafficFeed;
    if (kind === "eventos") return state.eventsFeed;
    if (kind === "servicos") return state.servicosFeed;
    if (kind === "clima") return state.climaFeed;
    if (kind === "empregos") return state.empregosFeed;
    return state.crimesFeed;
  }

  // Exclusive layer: a domain is visible only when it is the selected one
  function isLayerEnabled(kind) {
    return kind === state.activeDomainTab;
  }

  function setActiveDomain(kind) {
    if (!DOMAIN_BY_KIND[kind]) return;
    if (state.cityMeta?.national && !state.cityMeta?.overview && kind !== "crimes") return;
    const changed = state.activeDomainTab !== kind;
    state.activeDomainTab = kind;
    state.focusedTypes.clear();
    state.noneSelected = false;
    state.jobLevelFilter = "todos";
    state.cityCardExpanded = false;
    state.cityCardHighlightId = "";
    state.categoriesCollapsed = !isDesktop();
    const nextUrl = new URL(window.location.href);
    if (kind === "crimes") nextUrl.searchParams.delete("camada");
    else nextUrl.searchParams.set("camada", kind);
    window.history.replaceState({}, "", nextUrl);
    if (changed) {
      trackEvent("switch_layer", { layer: kind, city_slug: state.currentCitySlug || "brasil" });
      refreshRadarViews();
      if (kind === "transito") loadLiveTraffic(state.cityMeta);
    }
  }

  function hasTypeFocus() {
    return state.focusedTypes.size > 0;
  }

  function isTypeAllowed(kind, tipo) {
    if (!isLayerEnabled(kind)) return false;
    if (state.noneSelected) return false;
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
      const itemEnd = FORWARD_KINDS.has(item.kind) ? (item.dataFim || item.data) : item.data;
      if (state.dateFrom && itemEnd < state.dateFrom) return false;
      if (state.dateTo && item.data > state.dateTo) return false;
      return true;
    }
    const win = TIME_WINDOWS.find((w) => w.id === state.timeWindow);
    if (!win) return true;
    if (!item.timestampMs) return false;

    if (FORWARD_KINDS.has(item.kind)) {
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

  function matchesJobLevelFilter(item, filterId = state.jobLevelFilter) {
    if (!filterId || filterId === "todos") return true;
    const ex = item.extra || {};
    if (filterId === "remoto") return ex.modalidade === "remoto";
    return ex.nivel === filterId;
  }

  function filterItems(items, { kind, ignoreTypes = false, ignoreBairro = false, ignoreJobLevel = false } = {}) {
    const q = normalizeText(state.query);

    return items.filter((item) => {
      if (!matchesTimeWindow(item)) return false;
      if (!ignoreTypes && !isTypeAllowed(kind, item.tipo)) return false;
      if (kind === "empregos" && !ignoreJobLevel && !matchesJobLevelFilter(item)) return false;
      if (!ignoreBairro && state.selectedBairro && !itemInBairro(item, state.selectedBairro)) return false;
      if (state.precisao !== "todas" && item.precisao !== state.precisao) return false;
      if (q) {
        const meta = getTypeMeta(kind, item.tipo);
        const grav = item.gravidade ? GRAVIDADE_LABELS[item.gravidade] || "" : "";
        const freeTxt = item.gratuito === true ? "gratuito gratis free" : "";
        const ex = item.extra || {};
        const jobTxt = kind === "empregos"
          ? `${ex.empresa || ""} ${ex.nivel_label || ""} ${ex.modalidade || ""} ${ex.salario || ""} ${(ex.habilidades || []).join(" ")}`
          : "";
        const hay = normalizeText(
          `${item.titulo} ${item.localNome || ""} ${item.bairro} ${item.endereco} ${item.cidade} ${item.fonte} ${item.descricao} ${meta.label} ${meta.short} ${item.tipoOriginal} ${grav} ${freeTxt} ${jobTxt} ${item.data} ${item.dataFim || ""} ${item.hora}`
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
        const la = getTypeMeta(a.kind, a.tipo).label;
        const lb = getTypeMeta(b.kind, b.tipo).label;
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

  // Only the active domain ever reaches the map, the list or the stats (never mixed)
  function getReportItems({ ignoreBairro = false } = {}) {
    const kind = state.activeDomainTab;
    return sortEvents(filterItems(getSourceByKind(kind), { kind, ignoreBairro }));
  }

  function getAllLoadedItems() {
    return DOMAINS.flatMap((d) => getSourceByKind(d.kind));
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
    trackEvent("select_bairro", {
      city_slug: state.currentCitySlug || "",
      bairro: state.selectedBairroLabel,
    });
    syncBairroUrlParam();
    refreshRadarViews();

    if (fly && map) {
      const stats = computeNeighborhoodStats();
      const bEntry = stats.bairros.find((b) => b.key === bairroNorm) || null;
      const geom = getNeighborhoodGeoJson(bairroNorm, bEntry);
      if (geom) {
        const tmpLayer = L.geoJSON(geom);
        const bounds = tmpLayer.getBounds();
        if (bounds.isValid()) {
          map.fitBounds(bounds, { padding: [64, 64], maxZoom: 15, animate: true });
          if (!isDesktop()) switchMobileTab("mapa");
          return;
        }
      }
      const geoEntry = state.cityGeo?.bairros?.[bairroNorm];
      const matchingPts = getReportItems().map((it) => [it.displayLat, it.displayLng]);
      if (matchingPts.length >= 2) {
        map.fitBounds(L.latLngBounds(matchingPts), { padding: [56, 56], maxZoom: 15, animate: true });
      } else if (matchingPts.length === 1) {
        map.flyTo(matchingPts[0], 15, { duration: 0.45 });
      } else if (geoEntry) {
        map.flyTo([geoEntry.lat, geoEntry.lng], 14, { duration: 0.45 });
      }
      if (!isDesktop()) switchMobileTab("mapa");
    }
  }

  function resetAllFilters() {
    state.timeWindow = "0";
    state.dateFrom = "";
    state.dateTo = "";
    state.query = "";
    state.precisao = "todas";
    state.sort = "recente";
    state.focusedTypes.clear();
    state.noneSelected = false;
    state.jobLevelFilter = "todos";
    state.selectedBairro = "";
    state.selectedBairroLabel = "";
    syncBairroUrlParam();
    if (el.reportSearchInput) el.reportSearchInput.value = "";
    if (el.clearReportSearchBtn) el.clearReportSearchBtn.hidden = true;
    refreshRadarViews();
    fitMapToCity(true);
  }

  // ==================== NEIGHBORHOOD STATISTICS ====================
  function computeNeighborhoodStats() {
    const pool = getReportItems({ ignoreBairro: true });

    const byBairro = new Map();
    let streetExactCount = 0;

    for (const item of pool) {
      if (item.precisao === "rua") streetExactCount++;
      for (const { key, label } of itemBairroEntries(item)) {
        if (!byBairro.has(key)) byBairro.set(key, { key, label, total: 0, types: new Map() });
        const bucket = byBairro.get(key);
        bucket.total++;
        const tKey = `${item.kind}:${item.tipo}`;
        bucket.types.set(tKey, (bucket.types.get(tKey) || 0) + 1);
      }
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
    const center = state.cityGeo?.centro || state.cityMeta?.centro || NATIONAL_OVERVIEW_CITY.centro;
    const zoom = state.cityGeo?.zoom || state.cityMeta?.zoom || NATIONAL_OVERVIEW_CITY.zoom;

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
    // Etiquetas de bairro ficam numa camada própria ENTRE os polígonos (400) e os pinos (600):
    // os pinos de notícia sempre ficam por cima, qualquer que seja o zIndexOffset
    map.createPane(BAIRRO_LABEL_PANE);
    map.getPane(BAIRRO_LABEL_PANE).style.zIndex = "450";
    neighborhoodLayer = L.layerGroup().addTo(map);
    selectedBairroLayer = L.layerGroup().addTo(map);
    neighborhoodLabelLayer = L.layerGroup().addTo(map);
    overviewLayer = L.layerGroup().addTo(map);
    climateAlertLayer = L.layerGroup().addTo(map);
    liveTrafficIncidentLayer = L.layerGroup().addTo(map);
    pointLayer = L.layerGroup().addTo(map);

    map.on("zoomend", () => {
      if (state.cityMeta?.overview) {
        renderNationalOverviewLayer();
      } else if (state.cityMeta && !state.cityMeta.national) {
        renderNationalOverviewLayer({ excludeSlug: state.currentCitySlug });
        if (state.showBairrosLayer || state.selectedBairro) {
          renderNeighborhoodMapLayers();
        }
      }
      scheduleViewportCitySync();
    });
    map.on("moveend", () => {
      if (state.cityMeta?.overview && map.getZoom() > ZOOM_STATE_MAX) {
        renderNationalOverviewLayer();
      } else if (state.cityMeta && !state.cityMeta.national) {
        renderNationalOverviewLayer({ excludeSlug: state.currentCitySlug });
      }
      scheduleViewportCitySync();
    });
    map.on("popupopen", (e) => centerMapOnPopup(e.popup));
  }

  const POPUP_OPTIONS = { autoPan: false };

  function centerMapOnPopup(popup) {
    if (!map || !popup) return;
    const latLng = popup.getLatLng?.();
    if (!latLng) return;

    requestAnimationFrame(() => {
      if (!map || !popup.isOpen?.()) return;
      const mapSize = map.getSize();
      if (!mapSize || mapSize.y <= 0) return;

      const popupEl = popup.getElement?.();
      const popupH = popupEl ? popupEl.offsetHeight : 220;
      const mobile = !isDesktop();
      // O balão abre acima do pino: desloca o centro para cima para centralizar pino + balão na área livre
      const topSafe = mobile ? 56 : 52;
      const bottomSafe = mobile ? 44 : 52;
      const freeCenterBias = (topSafe - bottomSafe) * 0.5;
      const maxOffset = Math.max(40, mapSize.y * 0.36);
      const yOffset = Math.min((popupH + 18) * 0.5 + freeCenterBias, maxOffset);

      const zoom = map.getZoom();
      const pinPx = map.project(latLng, zoom);
      const targetLatLng = map.unproject(L.point(pinPx.x, pinPx.y - yOffset), zoom);
      markProgrammaticMove(600);
      map.panTo(targetLatLng, { animate: true, duration: 0.35, easeLinearity: 0.25 });
    });
  }

  function ensureOverviewCityRegistered(c) {
    const slug = c?.city_slug || c?.slug;
    if (!slug) return "";
    if (!state.cities.some((x) => x.slug === slug)) {
      state.cities = sortCitiesByPopulation([
        ...state.cities,
        {
          slug,
          nome: c.nome,
          uf: c.uf,
          regiao: c.regiao || "",
          rotulo: `${c.nome} — ${c.uf}`,
          capital: Boolean(c.capital),
          populacao: Number(c.populacao) || 0,
          centro: { lat: Number(c.lat ?? c.centro?.lat), lng: Number(c.lng ?? c.centro?.lng) },
          zoom: 12,
          ativa: true,
        },
      ]);
    }
    return slug;
  }

  function findNearestCityForViewport(maxDistKm = 45) {
    if (!map) return null;
    const center = map.getCenter();
    const bounds = map.getBounds().pad(0.15);
    const pool = (state.overviewCities && state.overviewCities.length)
      ? state.overviewCities
      : state.cities.filter((c) => c && !c.national && !c.overview);

    let best = null;
    let bestScore = Infinity;
    for (const c of pool) {
      const lat = Number(c.lat ?? c.centro?.lat);
      const lng = Number(c.lng ?? c.centro?.lng);
      if (!Number.isFinite(lat) || !Number.isFinite(lng)) continue;
      if (!bounds.contains([lat, lng])) continue;
      const dist = haversineKm(center.lat, center.lng, lat, lng);
      if (dist > maxDistKm) continue;
      const domCnt = getOverviewCount(c);
      const anyCnt = Number(c.total) || domCnt;
      // Prefere a cidade mais próxima do centro; entre vizinhas (<8 km), dá leve vantagem a quem tem mais casos
      const score = dist - Math.min(anyCnt, 80) * 0.05;
      if (score < bestScore) {
        bestScore = score;
        best = { city: c, dist };
      }
    }
    return best;
  }

  function scheduleViewportCitySync() {
    clearTimeout(zoomPanTimer);
    zoomPanTimer = setTimeout(() => {
      syncCityWithViewport();
    }, 220);
  }

  async function syncCityWithViewport() {
    if (!map || autoDrillInFlight || isProgrammaticMove()) return;
    const zoom = map.getZoom();

    // 1. No Brasil (gráficos de pizza): aproximou >= 10 -> abre automaticamente a cidade sob o mapa
    if (state.cityMeta?.overview) {
      if (zoom < ZOOM_DRILL_IN) return;
      const hit = findNearestCityForViewport(45);
      if (!hit) return;
      const slug = ensureOverviewCityRegistered(hit.city);
      if (!slug) return;
      autoDrillInFlight = true;
      try {
        await loadCityData(slug, { silent: true, fit: false });
      } finally {
        autoDrillInFlight = false;
      }
      return;
    }

    // 2. Dentro de uma cidade: afastou <= 8 -> volta suavemente para os gráficos de pizza do Brasil
    if (!state.cityMeta?.national) {
      if (zoom <= ZOOM_DRILL_OUT) {
        autoDrillInFlight = true;
        try {
          state.selectedBairro = "";
          state.selectedBairroLabel = "";
          syncBairroUrlParam();
          await loadCityData(NATIONAL_OVERVIEW_CITY.slug, { silent: true, fit: false });
        } finally {
          autoDrillInFlight = false;
        }
        return;
      }

      // 3. Ainda bem aproximado (>= 10), mas arrastou para outra cidade vizinha (inclusive regiões metropolitanas)
      if (zoom >= ZOOM_DRILL_IN) {
        const curCenter = state.cityGeo?.centro || state.cityMeta?.centro;
        if (curCenter) {
          const mapCenter = map.getCenter();
          const distCur = haversineKm(mapCenter.lat, mapCenter.lng, Number(curCenter.lat), Number(curCenter.lng));
          if (distCur > 8) {
            const hit = findNearestCityForViewport(30);
            const hitSlug = hit ? (hit.city.city_slug || hit.city.slug) : "";
            if (hit && hitSlug && hitSlug !== state.currentCitySlug && hit.dist < distCur * 0.72) {
              ensureOverviewCityRegistered(hit.city);
              autoDrillInFlight = true;
              try {
                state.selectedBairro = "";
                state.selectedBairroLabel = "";
                syncBairroUrlParam();
                await loadCityData(hitSlug, { silent: true, fit: false });
              } finally {
                autoDrillInFlight = false;
              }
            }
          }
        }
      }
    }
  }

  // ==================== NATIONAL OVERVIEW (PROGRESSIVE ZOOM: UF -> CITY) ====================
  // Ring split by category (never mixes layers: only the active domain's categories).
  // segments = [{ color, n }]; one segment draws a full ring.
  function buildDonutRingSvg(segments, size = 40, label = "") {
    const r = 15.5;
    const circ = 2 * Math.PI * r;
    const total = segments.reduce((s, seg) => s + seg.n, 0) || 1;
    const gap = segments.length > 1 ? 0.9 : 0;
    let offset = 0;
    const arcs = segments
      .map((seg) => {
        const len = Math.max((seg.n / total) * circ - gap, 0.8);
        const arc = `<circle cx="20" cy="20" r="${r}" fill="none" stroke="${seg.color}" stroke-width="5.2" stroke-dasharray="${len.toFixed(2)} ${(circ - len).toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}"/>`;
        offset += (seg.n / total) * circ;
        return arc;
      })
      .join("");
    const numStr = String(label);
    const fontSize = numStr.length >= 4 ? 9.2 : numStr.length === 3 ? 10.5 : 11.5;
    const textEl = numStr
      ? `<text x="20" y="20.4" text-anchor="middle" dominant-baseline="central" fill="#ffffff" font-family="Plus Jakarta Sans, system-ui, sans-serif" font-size="${fontSize}" font-weight="800">${escapeHtml(numStr)}</text>`
      : "";
    return `<svg viewBox="0 0 40 40" width="${size}" height="${size}" aria-hidden="true"><circle cx="20" cy="20" r="13" fill="#0f172a"/><g transform="rotate(-90 20 20)">${arcs}</g>${textEl}</svg>`;
  }

  // Counts per category of the active domain, honouring the category filter. Rows from an older
  // get_national_overview (no `tipos` column) fall back to the domain total.
  function getOverviewBreakdown(row, kind = state.activeDomainTab) {
    const dom = getDomain(kind);
    const out = new Map();
    const tipos = row?.tipos;
    if (!tipos || typeof tipos !== "object") {
      const n = Number(row?.[kind]) || 0;
      if (n > 0 && !state.noneSelected && !hasTypeFocus()) out.set(dom.fallback, n);
      return out;
    }
    for (const [key, n] of Object.entries(tipos)) {
      const sep = key.indexOf(":");
      if (key.slice(0, sep) !== dom.escopo) continue;
      const meta = getTypeMeta(kind, key.slice(sep + 1));
      const tipo = meta?.id || dom.fallback;
      if (!isTypeAllowed(kind, tipo)) continue;
      out.set(tipo, (out.get(tipo) || 0) + (Number(n) || 0));
    }
    return out;
  }

  function getOverviewCount(row, kind = state.activeDomainTab) {
    let total = 0;
    for (const n of getOverviewBreakdown(row, kind).values()) total += n;
    return total;
  }

  function breakdownSegments(breakdown, kind = state.activeDomainTab) {
    const dom = getDomain(kind);
    return [...breakdown.entries()]
      .filter(([, n]) => n > 0)
      .sort((a, b) => b[1] - a[1])
      .map(([tipo, n]) => ({ color: getTypeMeta(kind, tipo)?.color || dom.color, n }));
  }

  function mergeBreakdown(into, from) {
    for (const [tipo, n] of from) into.set(tipo, (into.get(tipo) || 0) + n);
  }

  function renderNationalOverviewLayer({ excludeSlug = "" } = {}) {
    if (!map || !overviewLayer) return;
    overviewLayer.clearLayers();
    const isOverview = Boolean(state.cityMeta?.overview);
    if (!isOverview && !excludeSlug) return;

    const zoom = map.getZoom();
    const rows = state.overviewCities || [];
    if (!rows.length) return;
    const dom = getActiveDomain();

    if (isOverview && zoom <= ZOOM_STATE_MAX) {
      // State-level aggregation (Brasil -> Estados)
      const byUf = new Map();
      for (const r of rows) {
        const uf = String(r.uf || "").toUpperCase();
        if (!uf) continue;
        if (!byUf.has(uf)) {
          const meta = UF_META_FRONTEND[uf] || [uf, r.lat, r.lng];
          byUf.set(uf, {
            uf,
            nome: meta[0],
            lat: meta[1],
            lng: meta[2],
            total: 0,
            citiesCount: 0,
            breakdown: new Map(),
          });
        }
        const bd = getOverviewBreakdown(r);
        let cnt = 0;
        for (const n of bd.values()) cnt += n;
        if (cnt <= 0) continue;
        const b = byUf.get(uf);
        b.total += cnt;
        b.citiesCount += 1;
        mergeBreakdown(b.breakdown, bd);
      }

      const compact = zoom <= 4;
      for (const ufItem of byUf.values()) {
        if (ufItem.total <= 0) continue;
        const size = compact
          ? ufItem.total >= 500 ? 42 : ufItem.total >= 150 ? 38 : 34
          : ufItem.total >= 500 ? 50 : ufItem.total >= 150 ? 45 : 40;
        const chipLabel = compact ? ufItem.uf : ufItem.nome;
        const pos = compact && UF_ZOOM4_COORDS[ufItem.uf] ? UF_ZOOM4_COORDS[ufItem.uf] : [ufItem.lat, ufItem.lng];
        const icon = L.divIcon({
          className: "overview-ring-wrap",
          html: `
            <div class="overview-ring ${compact ? "overview-ring--compact" : ""}" title="${escapeHtml(ufItem.nome)}: ${ufItem.total} ${escapeHtml(dom.noun)} em ${ufItem.citiesCount} ${ufItem.citiesCount === 1 ? "cidade" : "cidades"}">
              <div class="overview-ring__circle" style="width:${size}px;height:${size}px">
                ${buildDonutRingSvg(breakdownSegments(ufItem.breakdown), size, ufItem.total)}
              </div>
              <span class="overview-ring__label">${escapeHtml(chipLabel)}</span>
            </div>
          `,
          iconSize: [0, 0],
        });
        const marker = L.marker(pos, { icon, zIndexOffset: 200 + Math.min(ufItem.total, 200) }).addTo(overviewLayer);
        marker.on("click", () => {
          selectUf(ufItem.uf, { fly: true });
        });
      }
    } else {
      // Municipality-level bubbles (Estado -> Municípios), filtradas pela área visível para manter o mapa fluido.
      // Quando uma cidade está aberta (excludeSlug), os municípios vizinhos continuam visíveis ao redor dela!
      const bounds = map.getBounds().pad(0.25);
      const ringZ = excludeSlug ? 160 : 240;
      for (const c of rows) {
        const cSlug = c.city_slug || c.slug || "";
        if (excludeSlug && cSlug === excludeSlug) continue;
        const lat = Number(c.lat);
        const lng = Number(c.lng);
        if (!Number.isFinite(lat) || !Number.isFinite(lng) || !bounds.contains([lat, lng])) continue;
        const breakdown = getOverviewBreakdown(c);
        let total = 0;
        for (const n of breakdown.values()) total += n;
        if (total <= 0) continue;
        const size = total >= 100 ? 46 : total >= 20 ? 40 : 36;
        const icon = L.divIcon({
          className: "overview-ring-wrap",
          html: `
            <div class="overview-ring overview-ring--city" title="Abrir ${escapeHtml(c.nome)} — ${escapeHtml(c.uf)} (${total})">
              <div class="overview-ring__circle" style="width:${size}px;height:${size}px">
                ${buildDonutRingSvg(breakdownSegments(breakdown), size, total)}
              </div>
              <span class="overview-ring__label">${escapeHtml(c.nome)}</span>
            </div>
          `,
          iconSize: [0, 0],
        });
        const marker = L.marker([lat, lng], { icon, zIndexOffset: ringZ }).addTo(overviewLayer);
        marker.on("click", () => {
          const slug = ensureOverviewCityRegistered(c);
          if (slug) {
            state.selectedUf = "";
            state.selectedBairro = "";
            state.selectedBairroLabel = "";
            syncBairroUrlParam();
            loadCityData(slug, { silent: false, fit: true });
          }
        });
      }
    }
  }

  // ==================== NEIGHBORHOOD POLYGONS (IBGE GEOJSON + SMART FALLBACK) ====================
  function buildCircleGeoJson(lat, lng, radiusDeg = 0.0062, steps = 28) {
    const cosLat = Math.max(0.2, Math.cos((lat * Math.PI) / 180));
    const ring = [];
    for (let i = 0; i <= steps; i++) {
      const a = (i / steps) * 2 * Math.PI;
      ring.push([
        Number((lng + (Math.cos(a) * radiusDeg) / cosLat).toFixed(4)),
        Number((lat + Math.sin(a) * radiusDeg).toFixed(4)),
      ]);
    }
    return { type: "Polygon", coordinates: [ring] };
  }

  function getNeighborhoodCenter(bairroNorm, itemsInBairro = []) {
    const geo = state.cityGeo?.bairros?.[bairroNorm];
    if (geo && Number.isFinite(Number(geo.lat)) && Number.isFinite(Number(geo.lng))) {
      return [Number(geo.lat), Number(geo.lng)];
    }
    if (itemsInBairro.length) {
      const lat = itemsInBairro.reduce((s, it) => s + it.lat, 0) / itemsInBairro.length;
      const lng = itemsInBairro.reduce((s, it) => s + it.lng, 0) / itemsInBairro.length;
      return [lat, lng];
    }
    return null;
  }

  function getNeighborhoodGeoJson(bairroNorm, statsEntry = null) {
    const geo = state.cityGeo?.bairros?.[bairroNorm];
    if (geo?.polygon && (geo.polygon.type === "Polygon" || geo.polygon.type === "MultiPolygon")) {
      return geo.polygon;
    }

    // If this city already has official IBGE polygons, never draw synthetic circles/hulls on top
    if (hasOfficialPolygons() || isInvalidBairroName(bairroNorm)) {
      return null;
    }

    const matching = getReportItems({ ignoreBairro: true }).filter((it) => itemInBairro(it, bairroNorm));
    const center = getNeighborhoodCenter(bairroNorm, matching);
    if (center) {
      const radius = statsEntry && statsEntry.total >= 5 ? 0.0068 : 0.0052;
      return buildCircleGeoJson(center[0], center[1], radius);
    }
    return null;
  }

  function getChoroplethFill(count, maxCount) {
    const domColor = getActiveDomain().color || "#475569";
    if (count <= 0) {
      return { fillColor: "#64748b", fillOpacity: 0.045, color: "#64748b", weight: 0.9, opacity: 0.34 };
    }
    const ratio = maxCount > 0 ? count / maxCount : 0;
    if (ratio >= 0.65) return { fillColor: domColor, fillOpacity: 0.34, color: domColor, weight: 1.8, opacity: 0.85 };
    if (ratio >= 0.32) return { fillColor: domColor, fillOpacity: 0.24, color: domColor, weight: 1.5, opacity: 0.72 };
    if (ratio >= 0.12) return { fillColor: domColor, fillOpacity: 0.17, color: domColor, weight: 1.25, opacity: 0.6 };
    return { fillColor: domColor, fillOpacity: 0.11, color: domColor, weight: 1.1, opacity: 0.48 };
  }

  function buildBairroTooltipHtml(label, entry, geoInfo, isSelected) {
    const dom = getActiveDomain();
    const count = entry?.total || 0;
    const topTypes = entry
      ? [...entry.types.entries()]
          .sort((a, b) => b[1] - a[1])
          .slice(0, 2)
          .map(([tk, cnt]) => {
            const [kind, tipo] = tk.split(":");
            return `${cnt} ${getTypeMeta(kind, tipo).label}`;
          })
          .join(" · ")
      : "";
    const approxNote = geoInfo?.fonte === "cnefe_hull" ? `<span class="bairro-tip__src">Área CNEFE</span>` : "";
    return `
      <div class="bairro-tip">
        <div class="bairro-tip__head">
          <strong>${escapeHtml(label)}</strong>
          ${approxNote}
        </div>
        <div class="bairro-tip__cnt" style="color:${count > 0 ? dom.color : "#64748b"}">
          ${count > 0 ? `${count} ${escapeHtml(count === 1 ? dom.label.toLowerCase().replace(/s$/, "") : dom.noun)}` : "Sem registros no período"}
        </div>
        ${topTypes ? `<div class="bairro-tip__sub">${escapeHtml(topTypes)}</div>` : ""}
        <div class="bairro-tip__hint">${isSelected ? "Clique para mostrar toda a cidade" : "Clique para filtrar este bairro"}</div>
      </div>
    `;
  }

  function renderNeighborhoodMapLayers() {
    if (!map || !neighborhoodLayer || !selectedBairroLayer || !neighborhoodLabelLayer) return;
    neighborhoodLayer.clearLayers();
    selectedBairroLayer.clearLayers();
    neighborhoodLabelLayer.clearLayers();

    if (state.cityMeta?.national) return;

    const stats = computeNeighborhoodStats();
    const statsByKey = new Map(stats.bairros.map((b) => [b.key, b]));
    const maxCount = stats.bairros[0]?.total || 1;
    const dom = getActiveDomain();
    const zoom = map.getZoom();

    const allKeys = new Set();
    const geoMap = state.cityGeo?.bairros || {};
    if (hasOfficialPolygons()) {
      for (const p of officialPolygonIndex) allKeys.add(p.key);
    } else {
      for (const b of stats.bairros) {
        if (!isInvalidBairroName(b.key)) allKeys.add(b.key);
      }
      for (const [k, info] of Object.entries(geoMap)) {
        if (info?.polygon && !isInvalidBairroName(k)) allKeys.add(k);
      }
    }

    const labelCandidates = [];

    for (const key of allKeys) {
      // Selected neighborhood is rendered exclusively in selectedBairroLayer
      if (key === state.selectedBairro || !state.showBairrosLayer) continue;

      const entry = statsByKey.get(key) || null;
      const geoInfo = geoMap[key] || null;
      const label = entry?.label || geoInfo?.nome || key.replace(/\b\w/g, (c) => c.toUpperCase());
      const count = entry?.total || 0;
      const geom = getNeighborhoodGeoJson(key, entry);
      if (!geom) continue;

      const baseStyle = getChoroplethFill(count, maxCount);
      const layer = L.geoJSON(geom, { interactive: true, style: () => baseStyle }).addTo(neighborhoodLayer);
      layer.bindTooltip(() => buildBairroTooltipHtml(label, entry, geoInfo, false), {
        sticky: true,
        direction: "top",
        offset: [0, -8],
        className: "bairro-hover-tip",
      });
      layer.on("mouseover", () => {
        layer.setStyle({
          color: dom.color,
          fillColor: dom.color,
          weight: 2.3,
          opacity: 0.92,
          fillOpacity: Math.min(0.42, (baseStyle.fillOpacity || 0.08) + 0.14),
        });
        if (layer.bringToFront) layer.bringToFront();
      });
      layer.on("mouseout", () => {
        layer.setStyle(baseStyle);
      });
      layer.on("click", (e) => {
        L.DomEvent.stopPropagation(e);
        selectBairro(key, label, { fly: true });
      });

      if (state.showBairrosLayer && (count > 0 || zoom >= 14)) {
        const center = getNeighborhoodCenter(key) || [layer.getBounds().getCenter().lat, layer.getBounds().getCenter().lng];
        labelCandidates.push({ key, label, count, center });
      }
    }

    // Selected neighborhood: crisp highlight + clickable interior to deselect immediately
    const placedPx = [];
    const tryPlaceLabel = (center, minDx = 94, minDy = 24, force = false) => {
      const pt = map.latLngToContainerPoint(center);
      if (!force && placedPx.some((p) => Math.abs(p.x - pt.x) < minDx && Math.abs(p.y - pt.y) < minDy)) {
        return false;
      }
      placedPx.push(pt);
      return true;
    };

    if (state.selectedBairro) {
      const selEntry = statsByKey.get(state.selectedBairro) || null;
      const selGeo = geoMap[state.selectedBairro] || null;
      const selLabel = state.selectedBairroLabel || selEntry?.label || selGeo?.nome || state.selectedBairro;
      const selCount = selEntry?.total || 0;
      const selGeom = getNeighborhoodGeoJson(state.selectedBairro, selEntry);

      if (selGeom) {
        // White halo stroke underneath for legibility across Clean, Streets, and Satellite
        L.geoJSON(selGeom, {
          interactive: false,
          style: {
            fill: false,
            color: "#ffffff",
            weight: 8,
            opacity: 0.9,
          },
        }).addTo(selectedBairroLayer);

        const selLayer = L.geoJSON(selGeom, {
          interactive: true,
          style: {
            fill: true,
            fillColor: dom.color || "#2563eb",
            fillOpacity: 0.18,
            color: dom.color || "#1d4ed8",
            weight: 3.4,
            opacity: 1,
          },
        }).addTo(selectedBairroLayer);
        selLayer.bindTooltip(() => buildBairroTooltipHtml(selLabel, selEntry, selGeo, true), {
          sticky: true,
          direction: "top",
          offset: [0, -8],
          className: "bairro-hover-tip",
        });
        selLayer.on("click", (e) => {
          L.DomEvent.stopPropagation(e);
          selectBairro(state.selectedBairro, selLabel, { fly: true });
        });

        const bounds = selLayer.getBounds();
        const bCenter = getNeighborhoodCenter(state.selectedBairro) || [bounds.getCenter().lat, bounds.getCenter().lng];
        tryPlaceLabel(bCenter, 94, 24, true);
        const badgeIcon = L.divIcon({
          className: "bairro-badge-wrap",
          html: `<span class="bairro-map-badge is-selected" style="--dom-color:${dom.color}"><span>${escapeHtml(selLabel)}</span><strong>${selCount}</strong></span>`,
          iconSize: [0, 0],
        });
        L.marker(bCenter, { icon: badgeIcon, pane: BAIRRO_LABEL_PANE, zIndexOffset: 10, interactive: false }).addTo(
          neighborhoodLabelLayer
        );
      }
    }

    // Collision-free neighborhood badges (leaders first; quiet neighborhoods appear when zoomed in)
    if (state.showBairrosLayer && labelCandidates.length) {
      labelCandidates.sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, "pt-BR"));
      const minDx = zoom >= 14 ? 78 : 96;
      const minDy = zoom >= 14 ? 22 : 25;
      for (const item of labelCandidates) {
        if (!tryPlaceLabel(item.center, minDx, minDy, false)) continue;
        const quietCls = item.count === 0 ? "bairro-map-badge--quiet" : "";
        const cntHtml = item.count > 0 ? `<strong style="background:${dom.color}">${item.count}</strong>` : "";
        const badgeIcon = L.divIcon({
          className: "bairro-badge-wrap",
          html: `<span class="bairro-map-badge ${quietCls}"><span>${escapeHtml(item.label)}</span>${cntHtml}</span>`,
          iconSize: [0, 0],
        });
        L.marker(item.center, { icon: badgeIcon, pane: BAIRRO_LABEL_PANE, interactive: false }).addTo(neighborhoodLabelLayer);
      }
    }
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
    if (FORWARD_KINDS.has(item.kind) && item.dataFim && item.dataFim !== item.data) {
      const startParts = item.data.split("-");
      const endParts = item.dataFim.split("-");
      if (startParts.length === 3 && endParts.length === 3) {
        return `${startParts[2]}/${startParts[1]} a ${endParts[2]}/${endParts[1]}${item.hora ? ` · ${item.hora}` : ""}`;
      }
    }
    return formatEventDateTime(item);
  }

  function buildOriginBadgeHtml(item) {
    if (item.esfera === "federal" && item.kind === "crimes") return `<span class="pf-pill">PF</span>`;
    if (item.origem === "nota_policial") return `<span class="origin-pill origin-pill--oficial">PC/PM</span>`;
    if (item.origem === "microdado_ssp") return `<span class="origin-pill origin-pill--ssp">SSP</span>`;
    if (item.origem === "agenda_oficial") return `<span class="origin-pill origin-pill--agenda">Oficial</span>`;
    if (item.origem === "alerta_inmet") return `<span class="origin-pill origin-pill--alerta">INMET</span>`;
    if (item.origem === "concessionaria") return `<span class="origin-pill origin-pill--oficial">Concessionária</span>`;
    return "";
  }

  // "Cobertura": todas as matérias agrupadas no mesmo caso, cada uma com seu link
  function buildCoverageListHtml(item) {
    const fontes = item.fontes || [];
    if (!fontes.length) return "";
    const rows = fontes
      .map(
        (f) => `
          <li>
            <span class="coverage__src">${escapeHtml(f.fonte)}</span>
            ${f.titulo ? `<span class="coverage__title">${escapeHtml(f.titulo)}</span>` : ""}
            <a href="${escapeHtml(f.link)}" target="_blank" rel="noopener noreferrer">Ver matéria ↗</a>
          </li>`
      )
      .join("");
    return `
      <details class="coverage">
        <summary>Cobertura: mais ${fontes.length} ${fontes.length === 1 ? "matéria" : "matérias"} sobre este caso</summary>
        <ul>${rows}</ul>
      </details>
    `;
  }

  function afetadosHtml(item, max = 15) {
    const list = item.afetados || [];
    if (list.length < 2) return "";
    const names = list.slice(0, max).map((a) => a.label);
    const more = list.length > max ? ` e mais ${list.length - max}` : "";
    return `<p class="event-popup__loc"><strong>Bairros afetados (${list.length}):</strong> ${escapeHtml(names.join(", "))}${more}</p>`;
  }

  function buildWazeLinkHtml(lat, lng, label = "Waze ↗") {
    const nLat = Number(lat);
    const nLng = Number(lng);
    if (!Number.isFinite(nLat) || !Number.isFinite(nLng)) return "";
    const href = `https://www.waze.com/ul?ll=${nLat.toFixed(5)},${nLng.toFixed(5)}&navigate=yes`;
    return `<a class="waze-link" href="${href}" target="_blank" rel="noopener noreferrer" title="Abrir rota no Waze">${escapeHtml(label)}</a>`;
  }

  function buildGoogleMapsLinkHtml(lat, lng, label = "Maps ↗") {
    const nLat = Number(lat);
    const nLng = Number(lng);
    if (!Number.isFinite(nLat) || !Number.isFinite(nLng)) return "";
    const href = `https://www.google.com/maps/search/?api=1&query=${nLat.toFixed(6)},${nLng.toFixed(6)}`;
    return `<a class="map-ext-link map-ext-link--maps" href="${href}" target="_blank" rel="noopener noreferrer" title="Abrir localização no Google Maps">${escapeHtml(label)}</a>`;
  }

  function buildStreetViewLinkHtml(lat, lng, label = "Street View ↗") {
    const nLat = Number(lat);
    const nLng = Number(lng);
    if (!Number.isFinite(nLat) || !Number.isFinite(nLng)) return "";
    const href = `https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${nLat.toFixed(6)},${nLng.toFixed(6)}`;
    return `<a class="map-ext-link map-ext-link--street" href="${href}" target="_blank" rel="noopener noreferrer" title="Ver fachada / rua no Google Street View">${escapeHtml(label)}</a>`;
  }

  function buildMapQuickLinksHtml(lat, lng, { waze = false, maps = false, streetView = false } = {}) {
    const links = [
      waze ? buildWazeLinkHtml(lat, lng) : "",
      maps ? buildGoogleMapsLinkHtml(lat, lng) : "",
      streetView ? buildStreetViewLinkHtml(lat, lng) : "",
    ].filter(Boolean);
    return links.length ? `<div class="event-popup__map-links">${links.join("")}</div>` : "";
  }

  function buildJobBadgesHtml(item, { includeConsultoria = true } = {}) {
    if (!item || item.kind !== "empregos") return "";
    const ex = item.extra || {};
    const out = [];
    if (ex.nivel === "aprendiz_estagio") {
      out.push(`<span class="job-badge job-badge--aprendiz">${escapeHtml(ex.nivel_label || "Aprendiz / Estágio")}</span>`);
    } else if (ex.nivel === "inicio" && ex.nivel_label) {
      out.push(`<span class="job-badge job-badge--inicio">${escapeHtml(ex.nivel_label)}</span>`);
    } else if (ex.nivel === "experiencia" && ex.nivel_label) {
      out.push(`<span class="job-badge job-badge--experiencia">${escapeHtml(ex.nivel_label)}</span>`);
    } else if (ex.nivel === "lideranca") {
      out.push(`<span class="job-badge job-badge--lideranca">${escapeHtml(ex.nivel_label || "Liderança")}</span>`);
    }
    if (ex.modalidade === "remoto") {
      out.push(`<span class="job-badge job-badge--remoto">Remoto</span>`);
    } else if (ex.modalidade === "hibrido") {
      out.push(`<span class="job-badge job-badge--remoto">Híbrido</span>`);
    }
    if (ex.salario) {
      out.push(`<span class="job-badge job-badge--salario">${escapeHtml(ex.salario)}</span>`);
    }
    if (includeConsultoria && ex.via_consultoria) {
      out.push(`<span class="job-badge job-badge--consultoria">Via consultoria</span>`);
    } else if (includeConsultoria && ex.multi_unidade && item.precisao === "cidade") {
      out.push(`<span class="job-badge job-badge--consultoria">Várias unidades</span>`);
    }
    return out.join("");
  }

  function createEventPopupHtml(item) {
    const isTraffic = item.kind === "transito";
    const isEvento = item.kind === "eventos";
    const isJob = item.kind === "empregos";
    const isForward = FORWARD_KINDS.has(item.kind);
    const meta = getTypeMeta(item.kind, item.tipo);
    const recent = !isForward && isEventRecent(item);
    const activeNow = isForward && isEventActiveNow(item);
    const activeLabel = getDomain(item.kind).activeLabel || "Agora";
    const cityTag = state.cityMeta?.national && item.cidade ? `${item.cidade}${item.uf ? `/${item.uf}` : ""}` : "";
    const locParts = [cityTag, item.localNome, item.bairro, item.endereco].filter(Boolean);
    const precPill =
      item.precisao === "rua"
        ? `<span class="prec-pill prec-pill--rua">${isJob ? "Endereço da empresa" : "Local exato"}</span>`
        : item.precisao === "cidade"
        ? `<span class="prec-pill prec-pill--cidade" title="${isJob ? "A vaga não informa endereço exato" : "A notícia não diz o bairro"}">${isJob ? "Local a confirmar" : "Só a cidade"}</span>`
        : `<span class="prec-pill prec-pill--bairro">Bairro aprox.</span>`;
    const gravPill =
      isTraffic && item.gravidade && GRAVIDADE_LABELS[item.gravidade]
        ? `<span class="grav-pill grav-pill--${item.gravidade}">${GRAVIDADE_LABELS[item.gravidade]}</span>`
        : "";
    const freePill = isEvento && item.gratuito === true ? `<span class="free-pill">Gratuito</span>` : "";
    const jobBadges = isJob ? buildJobBadgesHtml(item) : "";
    const originPill = buildOriginBadgeHtml(item);
    const extraSources =
      item.fontesExtras > 0
        ? ` <span class="multi-source-pill">${item.fontesExtras + 1} fontes</span>`
        : "";
    const isTrafficOrRoad =
      isTraffic || (item.kind === "servicos" && (item.tipo === "interdicao" || item.tipo === "obra"));
    const isExact = item.precisao === "rua";
    const mapQuickLinks = buildMapQuickLinksHtml(item.lat, item.lng, {
      waze: isTrafficOrRoad && item.precisao !== "cidade",
      maps: isExact || (isTrafficOrRoad && item.precisao !== "cidade"),
      streetView: isExact,
    });
    const linkLabel = isJob ? "Ver vaga ↗" : "Matéria ↗";
    const sourceLink = item.link
      ? `<a href="${escapeHtml(item.link)}" target="_blank" rel="noopener noreferrer">${linkLabel}</a>`
      : "";

    return `
      <div class="event-popup">
        <div class="event-popup__head">
          <span class="event-card__type" style="background:${meta.color}">${meta.icon}<span>${escapeHtml(meta.label)}</span></span>
          ${item.timestampMs ? `<span class="event-card__date">${escapeHtml(isJob ? formatCompactAge(item) : formatDateRangeLabel(item))}</span>` : ""}
        </div>
        <h4 class="event-popup__title">${escapeHtml(item.titulo)}</h4>
        ${locParts.length ? `<p class="event-popup__loc"><strong>${isJob ? "Empresa / Local:" : "Local:"}</strong> ${escapeHtml(locParts.join(" · "))}</p>` : ""}
        ${afetadosHtml(item)}
        ${item.descricao && !isJob ? `<p class="event-popup__desc">${escapeHtml(item.descricao)}</p>` : ""}
        <div class="event-popup__meta">
          <div class="event-popup__pills">
            ${recent ? `<span class="recent-pill">Recente</span>` : ""}
            ${activeNow ? `<span class="active-event-pill">${escapeHtml(activeLabel)}</span>` : ""}
            ${freePill}
            ${jobBadges}
            ${originPill}
            ${gravPill}
            ${precPill}
          </div>
          ${mapQuickLinks}
          <div class="event-popup__source">
            <span>${item.fonte ? escapeHtml(item.fonte) : "Registro local"}${extraSources}</span>
            ${sourceLink ? `<span class="event-popup__actions">${sourceLink}</span>` : ""}
          </div>
          ${buildCoverageListHtml(item)}
        </div>
      </div>
    `;
  }

  function createCompanyJobsPopupHtml(group) {
    const first = group.items[0];
    const companyLabel = group.company || first.localNome || first.bairro || "Empresa local";
    const locParts = [first.bairro, first.endereco].filter(Boolean);
    const mapQuickLinks =
      group.precisao === "rua"
        ? buildMapQuickLinksHtml(group.lat, group.lng, { maps: true, streetView: true })
        : "";
    const dom = getDomain("empregos");
    const rowsHtml = group.items
      .map((it) => {
        const meta = getTypeMeta("empregos", it.tipo);
        const badges = buildJobBadgesHtml(it, { includeConsultoria: false });
        return `
          <li class="job-company-popup__item">
            <div class="job-company-popup__top">
              <span class="job-company-popup__area"><span class="job-company-popup__dot" style="background:${meta.color}"></span>${escapeHtml(meta.label)}</span>
              <span class="event-card__date">${escapeHtml(formatCompactAge(it))}</span>
            </div>
            <div class="job-company-popup__title">${escapeHtml(it.titulo)}</div>
            <div class="job-company-popup__foot">
              <span class="event-popup__pills">${badges}</span>
              ${it.link ? `<a class="job-company-popup__link" href="${escapeHtml(it.link)}" target="_blank" rel="noopener noreferrer">Ver vaga ↗</a>` : ""}
            </div>
          </li>
        `;
      })
      .join("");

    return `
      <div class="event-popup job-company-popup">
        <div class="event-popup__head">
          <span class="event-card__type" style="background:${dom.color}">${dom.icon}<span>${group.items.length} vagas abertas</span></span>
          <span class="prec-pill ${group.precisao === "rua" ? "prec-pill--rua" : "prec-pill--bairro"}">${group.precisao === "rua" ? "Endereço da empresa" : "Bairro aprox."}</span>
        </div>
        <h4 class="event-popup__title">${escapeHtml(companyLabel)}</h4>
        ${locParts.length ? `<p class="event-popup__loc"><strong>Local:</strong> ${escapeHtml(locParts.join(" · "))}</p>` : ""}
        <ul class="job-company-popup__list">${rowsHtml}</ul>
        ${mapQuickLinks}
        <div class="event-popup__source">
          <span>${escapeHtml(first.fonte || "Radar de Empregos")}</span>
        </div>
      </div>
    `;
  }

  function clearRadarMapLayers() {
    if (overviewLayer) overviewLayer.clearLayers();
    if (climateAlertLayer) climateAlertLayer.clearLayers();
    if (liveTrafficIncidentLayer) liveTrafficIncidentLayer.clearLayers();
    if (pointLayer) pointLayer.clearLayers();
    pointMarkers.clear();
  }

  const LIVE_TRAFFIC_STYLES = {
    acidente: {
      color: "#dc2626",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4.5L4 18.5h16L12 4.5z"/><path d="M12 10v3.5"/><circle cx="12" cy="16" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    },
    interdicao: {
      color: "#b91c1c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="7.5"/><path d="M7.5 12h9"/></svg>`,
    },
    congestionamento: {
      color: "#ea580c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 14.5l1.5-4.5h11L19 14.5v3h-2v-1H7v1H5v-3z"/><circle cx="8" cy="13.5" r="0.8" fill="currentColor" stroke="none"/><circle cx="16" cy="13.5" r="0.8" fill="currentColor" stroke="none"/></svg>`,
    },
    obra: {
      color: "#d97706",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 4.5h4l3.5 14h-11l3.5-14z"/><path d="M4.5 18.5h15"/></svg>`,
    },
    alerta: {
      color: "#475569",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M12 7v6"/><circle cx="12" cy="16.5" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    },
  };

  function isLiveTrafficContext() {
    return Boolean(
      state.usingApi &&
        state.cityMeta &&
        !state.cityMeta.overview &&
        !state.cityMeta.national &&
        state.activeDomainTab === "transito"
    );
  }

  function detachLiveTrafficTileLayer() {
    if (liveTrafficTileLayer && map && map.hasLayer(liveTrafficTileLayer)) {
      map.removeLayer(liveTrafficTileLayer);
    }
  }

  function createLiveTrafficPopupHtml(inc) {
    const st = LIVE_TRAFFIC_STYLES[inc.categoria] || LIVE_TRAFFIC_STYLES.alerta;
    const stretch = [inc.de, inc.para].filter(Boolean).join(" → ");
    const roads = Array.isArray(inc.rodovias) && inc.rodovias.length ? inc.rodovias.join(", ") : "";
    const lenLabel = inc.extensao_m >= 1000
      ? `${(inc.extensao_m / 1000).toFixed(1).replace(".", ",")} km`
      : inc.extensao_m >= 50
      ? `${inc.extensao_m} m`
      : "";
    const mapQuickLinks = buildMapQuickLinksHtml(inc.lat, inc.lng, { waze: true, maps: true, streetView: true });

    return `
      <div class="event-popup">
        <div class="event-popup__head">
          <span class="event-card__type" style="background:${st.color}">${st.icon}<span>${escapeHtml(inc.categoria_label || "Trânsito")}</span></span>
          <span class="live-traffic-pill">Ao vivo</span>
        </div>
        <h4 class="event-popup__title">${escapeHtml(inc.descricao || inc.categoria_label || "Ocorrência viária")}</h4>
        ${stretch ? `<p class="event-popup__loc"><strong>Trecho:</strong> ${escapeHtml(stretch)}</p>` : ""}
        ${roads ? `<p class="event-popup__loc"><strong>Via:</strong> ${escapeHtml(roads)}</p>` : ""}
        <div class="event-popup__meta">
          <div class="event-popup__pills">
            ${inc.atraso_min > 0 ? `<span class="delay-pill">+${inc.atraso_min} min de atraso</span>` : ""}
            ${lenLabel ? `<span class="prec-pill prec-pill--rua">${escapeHtml(lenLabel)}</span>` : ""}
          </div>
          ${mapQuickLinks}
          <div class="event-popup__source">
            <span>TomTom Traffic</span>
          </div>
        </div>
      </div>
    `;
  }

  function renderLiveTrafficLayer() {
    if (!map) return;
    if (liveTrafficIncidentLayer) liveTrafficIncidentLayer.clearLayers();
    if (!isLiveTrafficContext() || !state.liveTrafficAvailable || !state.showLiveTrafficLayer) {
      detachLiveTrafficTileLayer();
      return;
    }

    if (!liveTrafficTileLayer) {
      liveTrafficTileLayer = L.tileLayer(`${API_BASE}/api/traffic-tile/{z}/{x}/{y}.png`, {
        opacity: 0.78,
        minZoom: 10,
        maxZoom: 17,
        zIndex: 350,
        attribution: 'Trânsito: <a href="https://www.tomtom.com/" target="_blank" rel="noopener noreferrer">TomTom</a>',
      });
    }
    if (!map.hasLayer(liveTrafficTileLayer)) {
      liveTrafficTileLayer.addTo(map);
    }

    if (!liveTrafficIncidentLayer) return;
    for (const inc of state.liveTrafficIncidents || []) {
      const st = LIVE_TRAFFIC_STYLES[inc.categoria] || LIVE_TRAFFIC_STYLES.alerta;
      if (inc.geometry?.type === "LineString" && Array.isArray(inc.geometry.coordinates) && inc.geometry.coordinates.length >= 2) {
        const latlngs = inc.geometry.coordinates
          .map((pt) => [Number(pt[1]), Number(pt[0])])
          .filter(([lat, lng]) => Number.isFinite(lat) && Number.isFinite(lng));
        if (latlngs.length >= 2) {
          const line = L.polyline(latlngs, {
            color: st.color,
            weight: 4,
            opacity: 0.85,
            lineCap: "round",
          }).addTo(liveTrafficIncidentLayer);
          line.bindPopup(() => createLiveTrafficPopupHtml(inc), POPUP_OPTIONS);
        }
      }
      const icon = L.divIcon({
        className: "live-traffic-pin-wrap",
        html: `<div class="live-traffic-pin" style="background:${st.color}" title="${escapeHtml(inc.categoria_label || "Trânsito ao vivo")}: ${escapeHtml(inc.descricao || "")}">${st.icon}</div>`,
        iconSize: [0, 0],
      });
      const marker = L.marker([inc.lat, inc.lng], {
        icon,
        zIndexOffset: 280,
      }).addTo(liveTrafficIncidentLayer);
      marker.bindPopup(() => createLiveTrafficPopupHtml(inc), POPUP_OPTIONS);
    }
  }

  async function loadLiveTraffic(cityObj, { force = false } = {}) {
    const slug = cityObj?.slug || "";
    if (!state.usingApi || !slug || cityObj.overview || cityObj.national) {
      state.liveTrafficSlug = "";
      state.liveTrafficIncidents = [];
      detachLiveTrafficTileLayer();
      if (liveTrafficIncidentLayer) liveTrafficIncidentLayer.clearLayers();
      syncMapToggleButtons();
      return;
    }
    if (state.activeDomainTab !== "transito") {
      detachLiveTrafficTileLayer();
      if (liveTrafficIncidentLayer) liveTrafficIncidentLayer.clearLayers();
      syncMapToggleButtons();
      return;
    }
    if (!force && state.liveTrafficSlug === slug) {
      syncMapToggleButtons();
      renderLiveTrafficLayer();
      return;
    }

    const data = await fetchJsonSafe(`${API_BASE}/api/traffic-live?cidade=${encodeURIComponent(slug)}`);
    if (state.currentCitySlug !== slug) return; // usuário trocou de cidade enquanto carregava
    state.liveTrafficSlug = slug;
    state.liveTrafficAvailable = Boolean(data && data.ativo);
    state.liveTrafficIncidents = Array.isArray(data?.incidentes) ? data.incidentes : [];
    syncMapToggleButtons();
    renderLiveTrafficLayer();
  }

  function isCityWideClimateAlert(item) {
    return Boolean(item && item.kind === "clima" && item.origem === "alerta_inmet");
  }

  function isCityLevelOnly(item) {
    if (!item || state.cityMeta?.national || state.cityMeta?.overview) return false;
    if (isCityWideClimateAlert(item)) return false;
    if (item.area) return false;
    if (item.precisao === "cidade") return true;
    // Sem rua e sem bairro válido: não deve virar pino falso no centro da cidade
    return item.precisao !== "rua" && !item.bairroNorm && !(item.afetados && item.afetados.length);
  }

  function syncMapCardBodyClasses() {
    const climateVisible = Boolean(el.mapClimateCard && !el.mapClimateCard.hidden);
    const cityVisible = Boolean(el.mapCityCard && !el.mapCityCard.hidden);
    const hasCard = climateVisible || cityVisible;
    const isOpen = (climateVisible && Boolean(state.climateCardExpanded)) || (cityVisible && Boolean(state.cityCardExpanded));
    document.body.classList.toggle("has-map-card", hasCard);
    document.body.classList.toggle("has-map-card-open", isOpen);
  }

  function hideCityCard() {
    if (!el.mapCityCard) return;
    el.mapCityCard.hidden = true;
    el.mapCityCard.innerHTML = "";
    syncMapCardBodyClasses();
  }

  const CITY_CARD_COPY = {
    crimes: {
      kicker: "Segurança · Sem bairro definido",
      singular: "ocorrência na cidade sem bairro",
      plural: "ocorrências na cidade sem bairro",
      cta: "Ver lista",
      linkLabel: "Ver matéria ↗",
      bg: "#fef2f2",
    },
    transito: {
      kicker: "Trânsito · Sem local exato",
      singular: "registro na cidade sem local",
      plural: "registros na cidade sem local",
      cta: "Ver lista",
      linkLabel: "Ver matéria ↗",
      bg: "#fffbeb",
    },
    eventos: {
      kicker: "Eventos · Local a confirmar",
      singular: "evento na cidade sem endereço",
      plural: "eventos na cidade sem endereço",
      cta: "Ver eventos",
      linkLabel: "Ver evento ↗",
      bg: "#f0fdf4",
    },
    servicos: {
      kicker: "Serviços · Toda a cidade",
      singular: "aviso sem bairro específico",
      plural: "avisos sem bairro específico",
      cta: "Ver avisos",
      linkLabel: "Ver aviso ↗",
      bg: "#eff6ff",
    },
    clima: {
      kicker: "Clima · Na cidade",
      singular: "registro climático sem bairro",
      plural: "registros climáticos sem bairro",
      cta: "Ver lista",
      linkLabel: "Ver matéria ↗",
      bg: "#f5f3ff",
    },
    empregos: {
      kicker: "Empregos · Local a confirmar",
      singular: "vaga na cidade sem endereço",
      plural: "vagas na cidade sem endereço",
      cta: "Ver vagas",
      linkLabel: "Ver vaga original ↗",
      bg: "#f0fdfa",
    },
  };

  function buildCityCardItemHtml(item, kind) {
    const meta = getTypeMeta(kind, item.tipo);
    const copy = CITY_CARD_COPY[kind] || CITY_CARD_COPY.crimes;
    const isJob = kind === "empregos";
    const isHighlighted = state.cityCardHighlightId && state.cityCardHighlightId === item.id;
    const ex = item.extra || {};
    const company = isJob ? ex.empresa || item.localNome || "Empresa confidencial" : "";
    const badges = isJob ? buildJobBadgesHtml(item) : "";
    const originPill = !isJob ? buildOriginBadgeHtml(item) : "";
    const rawDesc = isJob ? (ex.via_consultoria ? `Via ${company}` : company) : (item.descricao || "").trim();
    const shortDesc = rawDesc.length > 165 ? `${rawDesc.slice(0, 162).trim()}…` : rawDesc;
    const extraSrcs = item.fontesExtras > 0 ? ` · +${item.fontesExtras} ${item.fontesExtras === 1 ? "fonte" : "fontes"}` : "";
    const srcText = !isJob && item.fonte ? `${item.fonte}${extraSrcs}` : "";
    const timeText = FORWARD_KINDS.has(kind) ? formatDateRangeLabel(item) : formatCompactAge(item);

    return `
      <div class="map-climate-item ${isHighlighted ? "is-highlighted" : ""}" data-city-card-id="${escapeHtml(item.id)}" style="--item-sev:${meta.color}">
        <div class="map-climate-item__top">
          <span class="map-climate-item__sev">${escapeHtml(meta.label)}${originPill ? ` ${originPill}` : ""}</span>
          <span class="map-climate-item__time">${escapeHtml(timeText)}</span>
        </div>
        <div class="map-climate-item__title">${escapeHtml(item.titulo)}</div>
        ${shortDesc ? `<p class="map-climate-item__desc">${escapeHtml(shortDesc)}</p>` : ""}
        ${badges ? `<div class="map-jobs-item__badges">${badges}</div>` : ""}
        ${
          srcText || item.link
            ? `<div class="map-climate-item__foot">
                ${srcText ? `<span class="map-climate-item__src">${escapeHtml(srcText)}</span>` : "<span></span>"}
                ${item.link ? `<a class="map-climate-item__link" href="${escapeHtml(item.link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(copy.linkLabel)}</a>` : ""}
              </div>`
            : ""
        }
      </div>
    `;
  }

  function scrollHighlightedCityCardItem(container) {
    if (!container || !state.cityCardHighlightId) return;
    const safeId = window.CSS?.escape
      ? window.CSS.escape(state.cityCardHighlightId)
      : state.cityCardHighlightId.replace(/"/g, '\\"');
    const row = container.querySelector(`[data-city-card-id="${safeId}"]`);
    if (row) row.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  function renderCityUnlocalizedCard(cityOnlyItems, localizedCount, pinCount = localizedCount) {
    if (!el.mapCityCard) return;
    const dom = getActiveDomain();
    if (!cityOnlyItems.length || state.cityMeta?.overview || state.cityMeta?.national || dom.kind === "clima") {
      hideCityCard();
      return;
    }

    const copy = CITY_CARD_COPY[dom.kind] || CITY_CARD_COPY.crimes;
    const expanded = Boolean(state.cityCardExpanded);
    const n = cityOnlyItems.length;
    const isJob = dom.kind === "empregos";
    let pointSummary = "";

    if (isJob) {
      const remoteCnt = cityOnlyItems.filter((j) => j.extra?.modalidade === "remoto").length;
      const consultCnt = cityOnlyItems.filter((j) => j.extra?.via_consultoria).length;
      const reasonParts = [];
      if (consultCnt > 0) reasonParts.push("consultorias");
      if (remoteCnt > 0) reasonParts.push("remotas");
      if (n > consultCnt + remoteCnt) reasonParts.push("várias unidades ou sem endereço");
      pointSummary =
        localizedCount > 0
          ? `${localizedCount} ${localizedCount === 1 ? "vaga" : "vagas"} em ${pinCount} ${pinCount === 1 ? "local" : "locais"} no mapa`
          : reasonParts.length
          ? `Vagas na cidade (${reasonParts.join(", ")})`
          : "Vagas na cidade sem endereço definido";
    } else {
      pointSummary =
        localizedCount > 0
          ? `${localizedCount} ${localizedCount === 1 ? "ponto localizado" : "pontos localizados"} no mapa`
          : "Sem bairro na notícia · fora do mapa";
    }

    el.mapCityCard.style.setProperty("--sev-color", dom.color);
    el.mapCityCard.style.setProperty("--sev-bg", copy.bg);
    el.mapCityCard.classList.toggle("map-climate-card--below-banner", Boolean(state.selectedBairro));
    el.mapCityCard.hidden = false;

    const maxShow = 50;
    const listHtml = expanded
      ? `
        <div class="map-climate-card__body">
          ${cityOnlyItems.slice(0, maxShow).map((it) => buildCityCardItemHtml(it, dom.kind)).join("")}
          <div class="map-climate-card__foot">
            <span>${n > maxShow ? `Mostrando ${maxShow} de ${n} · veja todos na lista lateral` : "Sem pino no centro para manter o mapa limpo"}</span>
          </div>
        </div>
      `
      : "";

    el.mapCityCard.innerHTML = `
      <button type="button" class="map-climate-card__head" id="cityCardToggleBtn" aria-expanded="${expanded}">
        <span class="map-climate-card__ico">${dom.icon}</span>
        <span class="map-climate-card__main">
          <span class="map-climate-card__kicker">${escapeHtml(copy.kicker)}</span>
          <span class="map-climate-card__title">${n} ${escapeHtml(n === 1 ? copy.singular : copy.plural)}</span>
          <span class="map-climate-card__sub">${escapeHtml(pointSummary)}</span>
        </span>
        <span class="map-climate-card__toggle">${expanded ? "Fechar" : escapeHtml(copy.cta)}</span>
      </button>
      ${listHtml}
    `;

    if (!el.mapCityCard.dataset.bound) {
      el.mapCityCard.dataset.bound = "1";
      L.DomEvent.disableClickPropagation(el.mapCityCard);
      L.DomEvent.disableScrollPropagation(el.mapCityCard);
    }
    document.getElementById("cityCardToggleBtn")?.addEventListener("click", () => {
      state.cityCardExpanded = !state.cityCardExpanded;
      if (!state.cityCardExpanded) state.cityCardHighlightId = "";
      renderCityUnlocalizedCard(cityOnlyItems, localizedCount, pinCount);
    });
    syncMapCardBodyClasses();
    if (expanded) scrollHighlightedCityCardItem(el.mapCityCard);
  }

  function groupJobPins(items) {
    const groups = new Map();
    for (const it of items) {
      const compNorm = normalizeText(it.localNome || it.extra?.empresa || "");
      // Agrupa vagas da mesma empresa no mesmo endereço (ex.: Cocamar com 12 vagas -> 1 pino com contador)
      const coordKey = `${Number(it.displayLat).toFixed(4)},${Number(it.displayLng).toFixed(4)}`;
      const key = it.precisao === "rua" && compNorm ? `rua:${compNorm}:${coordKey}` : `single:${it.id}`;
      if (!groups.has(key)) {
        groups.set(key, {
          key,
          company: it.localNome || it.extra?.empresa || "",
          lat: it.displayLat,
          lng: it.displayLng,
          precisao: it.precisao,
          items: [],
        });
      }
      groups.get(key).items.push(it);
    }
    return [...groups.values()];
  }

  function getInmetSeverity(item) {
    const t = normalizeText(item?.titulo || "");
    if (t.includes("grande perigo") || item?.gravidade === "fatal") {
      return { level: 3, label: "Grande Perigo", short: "Vermelho", color: "#dc2626", bg: "#fef2f2" };
    }
    if (t.includes("perigo potencial")) {
      return { level: 1, label: "Perigo Potencial", short: "Amarelo", color: "#ca8a04", bg: "#fefce8" };
    }
    if (t.includes("perigo") || item?.gravidade === "grave") {
      return { level: 2, label: "Perigo", short: "Laranja", color: "#ea580c", bg: "#fff7ed" };
    }
    return { level: 1, label: "Perigo Potencial", short: "Amarelo", color: "#ca8a04", bg: "#fefce8" };
  }

  function estimateCityHaloRadiusMeters() {
    const center = state.cityGeo?.centro || state.cityMeta?.centro;
    if (!center) return 9000;
    let maxDistKm = 0;
    for (const p of officialPolygonIndex) {
      if (!p?.bbox) continue;
      const [minLng, minLat, maxLng, maxLat] = p.bbox;
      const d1 = haversineKm(center.lat, center.lng, minLat, minLng);
      const d2 = haversineKm(center.lat, center.lng, maxLat, maxLng);
      maxDistKm = Math.max(maxDistKm, d1, d2);
    }
    if (maxDistKm >= 4) {
      return Math.round(Math.max(6500, Math.min(maxDistKm * 820, 15000)));
    }
    return 9000;
  }

  function formatClimateValidity(item) {
    const fmtDate = (isoDate) => {
      if (!isoDate || !/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) return "";
      const [, m, d] = isoDate.split("-");
      return `${d}/${m}`;
    };
    const startD = fmtDate(item.data);
    const endD = fmtDate(item.dataFim);
    const endH = item.horaFim || "";
    if (endD && endD !== startD) return `até ${endD}${endH ? ` ${endH}` : ""}`;
    if (endD && endH) return `até ${endD} ${endH}`;
    if (startD && item.hora) return `${startD} · ${item.hora}`;
    return startD || "";
  }

  function hideClimateCard() {
    if (!el.mapClimateCard) return;
    el.mapClimateCard.hidden = true;
    el.mapClimateCard.innerHTML = "";
    syncMapCardBodyClasses();
  }

  function renderClimateCityVisuals(inmetAlerts, localizedCount, cityOnlyNews = []) {
    if (climateAlertLayer) climateAlertLayer.clearLayers();
    if (
      (!inmetAlerts.length && !cityOnlyNews.length) ||
      state.cityMeta?.overview ||
      state.cityMeta?.national ||
      state.activeDomainTab !== "clima"
    ) {
      hideClimateCard();
      return;
    }

    const dom = getDomain("clima");
    const hasInmet = inmetAlerts.length > 0;
    const sorted = [...inmetAlerts].sort((a, b) => {
      const sa = getInmetSeverity(a).level;
      const sb = getInmetSeverity(b).level;
      if (sb !== sa) return sb - sa;
      return (b.timestampMs || 0) - (a.timestampMs || 0);
    });
    const top = sorted[0] || null;
    const topSev = top ? getInmetSeverity(top) : { label: "Na cidade", color: dom.color, bg: "#f5f3ff" };
    const topMeta = top ? getTypeMeta("clima", top.tipo) : dom;
    const extraCount = Math.max(0, sorted.length - 1) + cityOnlyNews.length;
    const cleanTitle = top
      ? String(top.titulo || "")
          .replace(/^Aviso de\s+/i, "")
          .replace(/\s*·\s*(Grande Perigo|Perigo Potencial|Perigo)\s*\(INMET\)\s*$/i, "")
          .trim()
      : `${cityOnlyNews.length} ${cityOnlyNews.length === 1 ? "registro climático sem bairro" : "registros climáticos sem bairro"}`;
    const validity = top ? formatClimateValidity(top) : "";

    // 1. Véu atmosférico suave sobre a cidade + emblema único clicável no centro (quando há aviso INMET vigente)
    const center = state.cityGeo?.centro || state.cityMeta?.centro;
    if (hasInmet && map && climateAlertLayer && center && Number.isFinite(Number(center.lat)) && Number.isFinite(Number(center.lng))) {
      const lat = Number(center.lat);
      const lng = Number(center.lng);
      const radius = estimateCityHaloRadiusMeters();
      L.circle([lat, lng], {
        radius,
        color: topSev.color,
        weight: 1.6,
        opacity: 0.5,
        dashArray: "6 6",
        fillColor: topSev.color,
        fillOpacity: 0.08,
        interactive: false,
      }).addTo(climateAlertLayer);

      const badgeIcon = L.divIcon({
        className: "climate-city-badge-wrap",
        html: `
          <div class="climate-city-badge" style="--sev-color:${topSev.color}" title="Clique para ver ${sorted.length === 1 ? "o aviso oficial do INMET" : `os ${sorted.length} avisos oficiais do INMET`}">
            <span class="climate-city-badge__ico">${topMeta.icon}</span>
            <span class="climate-city-badge__txt">
              <strong>INMET · ${escapeHtml(topSev.label)}</strong>
              <small>${escapeHtml(cleanTitle || topMeta.label)}${sorted.length > 1 ? ` · +${sorted.length - 1}` : ""}</small>
            </span>
          </div>
        `,
        iconSize: [0, 0],
      });
      const badgeMarker = L.marker([lat, lng], { icon: badgeIcon, zIndexOffset: 185 }).addTo(climateAlertLayer);
      badgeMarker.on("click", () => {
        state.climateCardExpanded = !state.climateCardExpanded;
        renderClimateCityVisuals(sorted, localizedCount, cityOnlyNews);
      });
    }

    // 2. Card flutuante oficial no topo-direito do mapa
    if (!el.mapClimateCard) return;
    const expanded = Boolean(state.climateCardExpanded);
    const pointSummary = hasInmet
      ? localizedCount > 0
        ? `Toda a cidade · ${localizedCount} ${localizedCount === 1 ? "ponto no mapa" : "pontos no mapa"}${cityOnlyNews.length ? ` · +${cityOnlyNews.length} sem bairro` : ""}`
        : cityOnlyNews.length
        ? `Toda a cidade · +${cityOnlyNews.length} ${cityOnlyNews.length === 1 ? "registro sem bairro" : "registros sem bairro"}`
        : "Abrange toda a cidade · sem pontos isolados"
      : localizedCount > 0
      ? `${localizedCount} ${localizedCount === 1 ? "ponto localizado" : "pontos localizados"} no mapa`
      : "Sem bairro definido · fora do mapa";
    const toggleLabel = expanded
      ? "Fechar"
      : hasInmet
      ? extraCount > 0
        ? `+${extraCount} ${extraCount === 1 ? "item" : "itens"}`
        : "Detalhes"
      : "Ver lista";

    el.mapClimateCard.style.setProperty("--sev-color", topSev.color);
    el.mapClimateCard.style.setProperty("--sev-bg", topSev.bg);
    el.mapClimateCard.classList.toggle("map-climate-card--below-banner", Boolean(state.selectedBairro));
    el.mapClimateCard.hidden = false;

    const inmetItemsHtml = sorted
      .map((al) => {
        const sev = getInmetSeverity(al);
        const val = formatClimateValidity(al);
        const desc = (al.descricao || "").trim();
        const shortDesc = desc.length > 180 ? `${desc.slice(0, 178).trim()}…` : desc;
        const hi = state.cityCardHighlightId && state.cityCardHighlightId === al.id ? "is-highlighted" : "";
        return `
          <div class="map-climate-item ${hi}" data-city-card-id="${escapeHtml(al.id)}" style="--item-sev:${sev.color}">
            <div class="map-climate-item__top">
              <span class="map-climate-item__sev">${escapeHtml(sev.short)} · ${escapeHtml(sev.label)}</span>
              ${val ? `<span class="map-climate-item__time">${escapeHtml(val)}</span>` : ""}
            </div>
            <div class="map-climate-item__title">${escapeHtml(al.titulo)}</div>
            ${shortDesc ? `<p class="map-climate-item__desc">${escapeHtml(shortDesc)}</p>` : ""}
            ${al.link ? `<a class="map-climate-item__link" href="${escapeHtml(al.link)}" target="_blank" rel="noopener noreferrer">Abrir aviso oficial no INMET ↗</a>` : ""}
          </div>
        `;
      })
      .join("");

    const otherNewsHtml = cityOnlyNews.length
      ? `${hasInmet ? `<div class="map-climate-card__section-label">Na cidade sem bairro (${cityOnlyNews.length})</div>` : ""}
         ${cityOnlyNews.slice(0, 30).map((it) => buildCityCardItemHtml(it, "clima")).join("")}`
      : "";

    const listHtml = expanded
      ? `
        <div class="map-climate-card__body">
          ${inmetItemsHtml}
          ${otherNewsHtml}
          <div class="map-climate-card__foot">
            <span>${hasInmet ? "Fonte: INMET · área urbana inteira" : "Sem pino no centro para manter o mapa limpo"}</span>
            <button type="button" class="map-climate-card__wx-btn" id="climateCardOpenWxBtn">Ver previsão</button>
          </div>
        </div>
      `
      : "";

    const kickerText = hasInmet
      ? `INMET · ${topSev.label}${validity ? ` · ${validity}` : ""}`
      : "Clima · Sem bairro definido";

    el.mapClimateCard.innerHTML = `
      <button type="button" class="map-climate-card__head" id="climateCardToggleBtn" aria-expanded="${expanded}">
        <span class="map-climate-card__ico">${topMeta.icon}</span>
        <span class="map-climate-card__main">
          <span class="map-climate-card__kicker">${escapeHtml(kickerText)}</span>
          <span class="map-climate-card__title">${escapeHtml(cleanTitle || top?.titulo || "")}</span>
          <span class="map-climate-card__sub">${escapeHtml(pointSummary)}</span>
        </span>
        <span class="map-climate-card__toggle">${escapeHtml(toggleLabel)}</span>
      </button>
      ${listHtml}
    `;

    if (!el.mapClimateCard.dataset.bound) {
      el.mapClimateCard.dataset.bound = "1";
      L.DomEvent.disableClickPropagation(el.mapClimateCard);
      L.DomEvent.disableScrollPropagation(el.mapClimateCard);
    }
    document.getElementById("climateCardToggleBtn")?.addEventListener("click", () => {
      state.climateCardExpanded = !state.climateCardExpanded;
      if (!state.climateCardExpanded) state.cityCardHighlightId = "";
      renderClimateCityVisuals(sorted, localizedCount, cityOnlyNews);
    });
    document.getElementById("climateCardOpenWxBtn")?.addEventListener("click", () => {
      openWeatherModal();
    });
    syncMapCardBodyClasses();
    if (expanded) scrollHighlightedCityCardItem(el.mapClimateCard);
  }

  function renderRadarMapLayers() {
    if (!map) return;
    clearRadarMapLayers();
    if (state.cityMeta?.overview) {
      hideClimateCard();
      hideCityCard();
      detachLiveTrafficTileLayer();
      if (neighborhoodLayer) neighborhoodLayer.clearLayers();
      if (selectedBairroLayer) selectedBairroLayer.clearLayers();
      if (neighborhoodLabelLayer) neighborhoodLabelLayer.clearLayers();
      renderNationalOverviewLayer();
      return;
    }
    renderNeighborhoodMapLayers();
    renderLiveTrafficLayer();
    if (!state.cityMeta?.national) {
      renderNationalOverviewLayer({ excludeSlug: state.currentCitySlug });
    }

    const dom = getActiveDomain();
    const allItems = getReportItems({ ignoreBairro: true });
    const todayIso = new Date().toISOString().slice(0, 10);
    const inmetAlerts = dom.kind === "clima"
      ? allItems.filter((it) => isCityWideClimateAlert(it) && (it.dataFim || it.data || "") >= todayIso)
      : [];
    const cityOnlyItems = allItems.filter((it) => isCityLevelOnly(it));
    const pinItems = allItems.filter((it) => !isCityWideClimateAlert(it) && !isCityLevelOnly(it));

    if (dom.kind === "clima" && !state.cityMeta?.national) {
      renderClimateCityVisuals(inmetAlerts, pinItems.length, cityOnlyItems);
      hideCityCard();
    } else if (dom.kind === "empregos" && !state.cityMeta?.national) {
      hideClimateCard();
      const jobGroups = groupJobPins(pinItems);
      renderCityUnlocalizedCard(cityOnlyItems, pinItems.length, jobGroups.length);
      if (!state.showPointsLayer) return;

      const hasSelBairro = Boolean(state.selectedBairro);
      for (const group of jobGroups) {
        const first = group.items[0];
        const isCluster = group.items.length > 1;
        const meta = isCluster ? dom : getTypeMeta("empregos", first.tipo);
        const approxCls = group.precisao === "rua" ? "" : "radar-pin--approx";
        const outsideCls =
          hasSelBairro && !group.items.some((it) => itemInBairro(it, state.selectedBairro)) ? "radar-pin--outside" : "";
        const clusterCls = isCluster ? "radar-pin--cluster" : "";
        const cntBadge = isCluster ? `<span class="radar-pin__cnt">${group.items.length}</span>` : "";
        const pinTitle = isCluster
          ? `${group.company || "Empresa"} — ${group.items.length} vagas abertas`
          : `${meta.label}: ${first.titulo}`;
        const icon = L.divIcon({
          className: "radar-pin-wrap",
          html: `<div class="radar-pin ${dom.pinCls} ${approxCls} ${outsideCls} ${clusterCls}" style="background:${meta.color}" title="${escapeHtml(pinTitle)}">${meta.icon}${cntBadge}</div>`,
          iconSize: [0, 0],
        });
        const marker = L.marker([group.lat, group.lng], {
          icon,
          zIndexOffset: outsideCls ? 130 : isCluster ? 320 : 250,
        }).addTo(pointLayer);
        marker.bindPopup(() => (isCluster ? createCompanyJobsPopupHtml(group) : createEventPopupHtml(first)), POPUP_OPTIONS);
        for (const it of group.items) {
          pointMarkers.set(it.id, { marker, item: it });
        }
      }
      return;
    } else {
      hideClimateCard();
      renderCityUnlocalizedCard(cityOnlyItems, pinItems.length, pinItems.length);
    }

    if (!state.showPointsLayer) return;

    const hasSelBairro = Boolean(state.selectedBairro);
    const isForward = FORWARD_KINDS.has(dom.kind);

    // Only localized items (rua, bairro, or area GeoJSON) become map pins; city-only items live in the right card.
    for (const it of pinItems) {
      const meta = getTypeMeta(it.kind, it.tipo);
      const approxCls = it.precisao === "rua" ? "" : "radar-pin--approx";
      const liveCls = isForward
        ? isEventActiveNow(it) ? "radar-pin--active" : ""
        : isEventRecent(it) ? "radar-pin--recent" : "";
      const outsideCls = hasSelBairro && !itemInBairro(it, state.selectedBairro) ? "radar-pin--outside" : "";
      const icon = L.divIcon({
        className: "radar-pin-wrap",
        html: `<div class="radar-pin ${dom.pinCls} ${approxCls} ${liveCls} ${outsideCls}" style="background:${meta.color}" title="${escapeHtml(meta.label)}: ${escapeHtml(it.titulo)}">${meta.icon}</div>`,
        iconSize: [0, 0],
      });
      if (it.area) {
        L.geoJSON(it.area, {
          interactive: false,
          style: {
            color: meta.color,
            weight: 1.5,
            opacity: outsideCls ? 0.3 : 0.75,
            dashArray: "5 4",
            fillColor: meta.color,
            fillOpacity: outsideCls ? 0.03 : 0.1,
          },
        }).addTo(pointLayer);
      }
      const marker = L.marker([it.displayLat, it.displayLng], {
        icon,
        zIndexOffset: outsideCls ? 130 : liveCls ? 350 : 240,
      }).addTo(pointLayer);
      marker.bindPopup(() => createEventPopupHtml(it), POPUP_OPTIONS);
      pointMarkers.set(it.id, { marker, item: it });
    }
  }

  function fitMapToCity(preferPoints = true) {
    if (!map) return;

    markProgrammaticMove(950);
    if (state.cityMeta?.overview) {
      map.flyTo([NATIONAL_OVERVIEW_CITY.centro.lat, NATIONAL_OVERVIEW_CITY.centro.lng], NATIONAL_OVERVIEW_CITY.zoom, {
        duration: 0.45,
      });
      return;
    }

    const pts = [];
    if (preferPoints) {
      getReportItems()
        .filter((it) => !isCityWideClimateAlert(it) && !isCityLevelOnly(it))
        .forEach((it) => pts.push([it.displayLat, it.displayLng]));
    }
    if (pts.length >= 2) {
      map.fitBounds(L.latLngBounds(pts), {
        paddingTopLeft: [40, isDesktop() ? 40 : 88],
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
    const center = state.cityGeo?.centro || state.cityMeta?.centro || NATIONAL_OVERVIEW_CITY.centro;
    const zoom = state.cityGeo?.zoom || state.cityMeta?.zoom || NATIONAL_OVERVIEW_CITY.zoom;
    map.flyTo([center.lat, center.lng], zoom, { duration: 0.45 });
  }

  function focusEventOnMap(kind, id) {
    const sourceList = getSourceByKind(kind) || [];
    const item = sourceList.find((x) => x.id === id) || null;

    // Aviso oficial INMET ou registro climático sem bairro: abre o card de Clima à direita destacando o item
    if (item && kind === "clima" && (isCityWideClimateAlert(item) || isCityLevelOnly(item))) {
      state.cityCardHighlightId = id;
      state.climateCardExpanded = true;
      if (kind !== state.activeDomainTab) setActiveDomain(kind);
      else refreshRadarViews();
      if (!isDesktop()) switchMobileTab("mapa");
      if (isCityWideClimateAlert(item)) {
        const c = state.cityGeo?.centro || state.cityMeta?.centro;
        if (map && c) {
          markProgrammaticMove(700);
          map.flyTo([Number(c.lat), Number(c.lng)], Math.min(Math.max(map.getZoom(), 11), 12), { duration: 0.45 });
        }
      }
      return;
    }
    // Qualquer ocorrência sem endereço/bairro definido (em qualquer camada): abre o card à direita e destaca
    if (item && isCityLevelOnly(item)) {
      state.cityCardHighlightId = id;
      state.cityCardExpanded = true;
      if (kind !== state.activeDomainTab) setActiveDomain(kind);
      else refreshRadarViews();
      if (!isDesktop()) switchMobileTab("mapa");
      return;
    }
    let target = kind === state.activeDomainTab ? pointMarkers.get(id) : null;
    if (!target) {
      state.focusedTypes.clear();
      state.noneSelected = false;
      if (kind !== state.activeDomainTab) setActiveDomain(kind);
      else refreshRadarViews();
      target = pointMarkers.get(id);
    }
    if (!target) return;
    if (!isDesktop()) switchMobileTab("mapa");
    markProgrammaticMove(950);
    map.flyTo([target.item.displayLat, target.item.displayLng], Math.max(map.getZoom(), 15), { duration: 0.45 });
    setTimeout(() => target.marker.openPopup(), 460);
  }

  // ==================== UNIFIED SEARCH (cidade, bairro, ocorrência) ====================
  // Um campo só: digitar filtra o feed (como antes) e abre sugestões de cidades e bairros.
  // Nunca lista municípios soltos: vazio mostra recentes e as cidades com mais ocorrências.
  const RECENT_CITIES_KEY = "radarbr_recent_cities";
  const SUGGEST_ICONS = {
    city: `<svg class="search-suggest__ico" viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M10 17.5s5.5-4.7 5.5-9.2a5.5 5.5 0 1 0-11 0c0 4.5 5.5 9.2 5.5 9.2z" stroke="currentColor" stroke-width="1.7"/><circle cx="10" cy="8.3" r="2" stroke="currentColor" stroke-width="1.6"/></svg>`,
    uf: `<svg class="search-suggest__ico" viewBox="0 0 20 20" fill="none" aria-hidden="true"><circle cx="10" cy="10" r="7" stroke="currentColor" stroke-width="1.6"/><path d="M3.5 10h13M10 3a10 10 0 0 1 0 14M10 3a10 10 0 0 0 0 14" stroke="currentColor" stroke-width="1.4"/></svg>`,
    bairro: `<svg class="search-suggest__ico" viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M4 5.5l4-1.5 4 1.5 4-1.5v10.5l-4 1.5-4-1.5-4 1.5V5.5z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M8 4v10.5M12 5.5V16" stroke="currentColor" stroke-width="1.6"/></svg>`,
    occ: `<svg class="search-suggest__ico" viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M4 5h12M4 10h12M4 15h8" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>`,
  };
  const search = { open: false, options: [], highlighted: 0, remote: [], totals: null, top: [], timer: null };

  function getRecentCities() {
    try {
      const list = JSON.parse(localStorage.getItem(RECENT_CITIES_KEY) || "[]");
      return Array.isArray(list) ? list.slice(0, 4) : [];
    } catch {
      return [];
    }
  }

  function rememberCity(c) {
    if (!c?.slug || c.national) return;
    const entry = { slug: c.slug, nome: c.nome, uf: c.uf };
    const next = [entry, ...getRecentCities().filter((x) => x.slug !== c.slug)].slice(0, 6);
    try { localStorage.setItem(RECENT_CITIES_KEY, JSON.stringify(next)); } catch {}
  }

  // Totais dos últimos 7 dias por cidade (uma chamada, em cache no Worker): ranking e "mais ocorrências"
  async function ensureSearchTotals() {
    if (search.totals || !state.usingApi) return;
    search.totals = new Map();
    const ov = await fetchJsonSafe(`${API_BASE}/api/overview?days=7`);
    const rows = Array.isArray(ov?.cidades) ? ov.cidades : [];
    for (const r of rows) search.totals.set(r.city_slug, Number(r.total) || 0);
    search.top = rows
      .map((r) => ({ slug: r.city_slug, nome: r.nome, uf: r.uf, total: Number(r.total) || 0 }))
      .sort((a, b) => b.total - a.total)
      .slice(0, 5);
    if (search.open) renderSearchSuggest();
  }

  function highlightMatch(text, q) {
    const safe = escapeHtml(text);
    if (!q) return safe;
    // Só tira acento e caixa (sem juntar espaços), para os índices baterem com o texto original
    const folded = String(text).toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
    const idx = folded.length === text.length ? folded.indexOf(q) : -1;
    if (idx < 0) return safe;
    return `${escapeHtml(text.slice(0, idx))}<mark>${escapeHtml(text.slice(idx, idx + q.length))}</mark>${escapeHtml(text.slice(idx + q.length))}`;
  }

  // 0 = começa com o texto, 1 = alguma palavra começa com ele, 2 = aparece no meio
  function matchRank(name, q) {
    const n = normalizeText(name);
    if (n.startsWith(q)) return 0;
    return n.includes(` ${q}`) ? 1 : 2;
  }

  function cityMeta(c) {
    const total = search.totals?.get(c.slug);
    if (total) return `${total.toLocaleString("pt-BR")} em 7 dias`;
    return c.capital ? `Capital · ${c.uf}` : c.uf || "";
  }

  function buildSearchOptions() {
    const raw = (el.reportSearchInput?.value || "").trim();
    const q = normalizeText(raw);
    const options = [];
    if (!q) {
      const recent = getRecentCities().filter((c) => c.slug !== state.currentCitySlug);
      if (recent.length) {
        options.push({ group: "Recentes" });
        for (const c of recent) options.push({ type: "city", city: c, label: `${c.nome} — ${c.uf}`, meta: cityMeta(c) });
      }
      if (search.top.length) {
        options.push({ group: "Mais ocorrências nos últimos 7 dias" });
        for (const c of search.top) {
          options.push({ type: "city", city: c, label: `${c.nome} — ${c.uf}`, meta: `${c.total.toLocaleString("pt-BR")} ocorrências` });
        }
      }
      return options;
    }

    // Estados (UF ou nome completo, ex.: "Paraná", "MS", "Bahia") e visão Brasil
    if (q.length >= 2) {
      const ufHits = [];
      if ("brasil".includes(q) && !state.cityMeta?.overview) {
        ufHits.push({ type: "uf", uf: "BR", nome: "Brasil — Visão Nacional", lat: NATIONAL_OVERVIEW_CITY.centro.lat, lng: NATIONAL_OVERVIEW_CITY.centro.lng, zoom: NATIONAL_OVERVIEW_CITY.zoom, label: "Brasil — Visão Nacional", meta: "Mapa nacional", q });
      }
      for (const [uf, [nome, lat, lng]] of Object.entries(UF_META_FRONTEND)) {
        const ufNorm = uf.toLowerCase();
        const nomeNorm = normalizeText(nome);
        if (ufNorm === q || nomeNorm.includes(q)) {
          ufHits.push({ type: "uf", uf, nome, lat, lng, zoom: 7, label: `${nome} (${uf})`, meta: "Estado", q });
        }
      }
      if (ufHits.length) {
        options.push({ group: "Estados" });
        for (const u of ufHits.slice(0, 4)) options.push(u);
      }

      const bySlug = new Map();
      for (const c of [...state.cities, ...search.remote]) {
        if (c?.slug && !c.national && !bySlug.has(c.slug) && normalizeText(c.nome || "").includes(q)) bySlug.set(c.slug, c);
      }
      const cities = [...bySlug.values()]
        .sort((a, b) => {
          const ra = matchRank(a.nome, q);
          const rb = matchRank(b.nome, q);
          if (ra !== rb) return ra - rb;
          const ta = search.totals?.get(a.slug) || 0;
          const tb = search.totals?.get(b.slug) || 0;
          if ((ta > 0) !== (tb > 0)) return tb - ta;
          return (Number(b.populacao) || 0) - (Number(a.populacao) || 0);
        })
        .slice(0, 5);
      if (cities.length) {
        options.push({ group: "Cidades" });
        for (const c of cities) {
          options.push({ type: "city", city: c, label: `${c.nome} — ${c.uf}`, meta: cityMeta(c), q });
        }
      }
    }

    // Bairros da cidade aberta
    const bairros = state.cityMeta?.national ? {} : state.cityGeo?.bairros || {};
    const hits = Object.entries(bairros)
      .map(([key, info]) => ({ key, nome: info?.nome || key }))
      .filter((b) => normalizeText(b.nome).includes(q))
      .sort((a, b) => matchRank(a.nome, q) - matchRank(b.nome, q) || a.nome.localeCompare(b.nome, "pt-BR"))
      .slice(0, 5);
    if (hits.length) {
      options.push({ group: `Bairros de ${state.cityMeta?.nome || "cidade atual"}` });
      for (const b of hits) options.push({ type: "bairro", key: b.key, label: b.nome, q });
    }

    // Ocorrências: o feed já está filtrado pelo texto
    const count = getReportItems().length;
    options.push({ group: "Ocorrências" });
    options.push({
      type: "occ",
      label: count ? `Ver ${count.toLocaleString("pt-BR")} ${count === 1 ? "ocorrência" : "ocorrências"} com “${raw}”` : `Nenhuma ocorrência com “${raw}” aqui`,
      meta: state.cityMeta?.nome || "",
    });
    return options;
  }

  function renderSearchSuggest() {
    if (!el.searchSuggest) return;
    search.options = buildSearchOptions();
    const selectable = search.options.filter((o) => o.type);
    search.highlighted = Math.max(0, Math.min(search.highlighted, selectable.length - 1));
    if (!search.options.length) {
      el.searchSuggest.innerHTML = `<div class="search-suggest__empty">Digite o nome de uma cidade, bairro ou assunto.</div>`;
    } else {
      let idx = -1;
      el.searchSuggest.innerHTML = search.options
        .map((o) => {
          if (!o.type) return `<div class="search-suggest__group">${escapeHtml(o.group)}</div>`;
          idx += 1;
          return `<button type="button" class="search-suggest__opt ${idx === search.highlighted ? "is-highlighted" : ""}" role="option" data-suggest-idx="${idx}">
              ${SUGGEST_ICONS[o.type]}
              <span class="search-suggest__name">${highlightMatch(o.label, o.q)}</span>
              ${o.meta ? `<span class="search-suggest__meta">${escapeHtml(o.meta)}</span>` : ""}
            </button>`;
        })
        .join("");
      el.searchSuggest.querySelectorAll("[data-suggest-idx]").forEach((btn) => {
        btn.addEventListener("mousedown", (e) => e.preventDefault()); // não tira o foco do campo
        btn.addEventListener("click", () => chooseSuggestion(selectable[Number(btn.dataset.suggestIdx)]));
      });
    }
    el.searchSuggest.hidden = false;
    el.reportSearchInput?.setAttribute("aria-expanded", "true");
    search.open = true;
  }

  function closeSearchSuggest() {
    if (!el.searchSuggest) return;
    el.searchSuggest.hidden = true;
    el.reportSearchInput?.setAttribute("aria-expanded", "false");
    search.open = false;
  }

  function clearSearchQuery() {
    if (el.reportSearchInput) el.reportSearchInput.value = "";
    if (el.clearReportSearchBtn) el.clearReportSearchBtn.hidden = true;
    state.query = "";
  }

  function selectUf(uf, { fly = true } = {}) {
    const cleanUf = String(uf || "").trim().toUpperCase();
    const targetUf = cleanUf && cleanUf !== "BR" && UF_META_FRONTEND[cleanUf] ? cleanUf : "";
    state.selectedUf = targetUf;
    if (targetUf) trackEvent("select_uf", { uf: targetUf });
    state.selectedBairro = "";
    state.selectedBairroLabel = "";
    syncBairroUrlParam();

    const flyTarget = () => {
      if (!fly || !map) return;
      markProgrammaticMove(950);
      if (targetUf) {
        const [, lat, lng] = UF_META_FRONTEND[targetUf];
        map.flyTo([lat, lng], 7, { duration: 0.5 });
      } else {
        map.flyTo([NATIONAL_OVERVIEW_CITY.centro.lat, NATIONAL_OVERVIEW_CITY.centro.lng], NATIONAL_OVERVIEW_CITY.zoom, {
          duration: 0.45,
        });
      }
    };

    if (state.cityMeta?.overview) {
      refreshRadarViews();
      flyTarget();
    } else {
      loadCityData(NATIONAL_OVERVIEW_CITY.slug, { silent: true, fit: false }).then(flyTarget);
    }
  }

  function getGeoNavMeta() {
    if (state.cityMeta?.national && !state.cityMeta?.overview) {
      return { show: false, level: "none", label: "Bairros", placeholder: "Buscar cidade, estado ou ocorrência…" };
    }
    if (state.cityMeta?.overview) {
      if (state.selectedUf && UF_META_FRONTEND[state.selectedUf]) {
        const ufNome = UF_META_FRONTEND[state.selectedUf][0];
        return {
          show: true,
          level: "cidades",
          label: "Cidades",
          placeholder: state.leftTab === "bairros" ? `Filtrar cidades em ${ufNome}…` : `Buscar cidade em ${ufNome} ou assunto…`,
        };
      }
      return {
        show: true,
        level: "estados",
        label: "Estados",
        placeholder: state.leftTab === "bairros" ? "Filtrar estado ou buscar cidade…" : "Buscar cidade, estado ou assunto…",
      };
    }
    const cityNome = state.cityMeta?.nome || "esta cidade";
    return {
      show: true,
      level: "bairros",
      label: "Bairros",
      placeholder: state.leftTab === "bairros" ? `Filtrar bairro em ${cityNome}…` : `Buscar bairro, cidade ou ocorrência…`,
    };
  }

  function syncGeoTabControls() {
    const geo = getGeoNavMeta();
    if (el.leftGeoTabLabel) el.leftGeoTabLabel.textContent = geo.label;
    if (el.navGeoLabel) el.navGeoLabel.textContent = geo.label;
    if (el.navGeoBtn) el.navGeoBtn.hidden = !geo.show;
    const tabsWrap = document.querySelector(".left-panel__tabs");
    if (tabsWrap) {
      tabsWrap.hidden = !geo.show;
      if (!geo.show && state.leftTab === "bairros") switchLeftTab("feed");
    }
    if (el.reportSearchInput && el.reportSearchInput.placeholder !== geo.placeholder) {
      el.reportSearchInput.placeholder = geo.placeholder;
    }
  }

  function chooseSuggestion(opt) {
    if (!opt) return;
    if (opt.type === "uf") {
      closeSearchSuggest();
      clearSearchQuery();
      selectUf(opt.uf === "BR" ? "" : opt.uf, { fly: true });
      return;
    }
    if (opt.type === "city") {
      closeSearchSuggest();
      clearSearchQuery();
      rememberCity(opt.city);
      if (opt.city.slug !== state.currentCitySlug) {
        if (!state.cities.some((x) => x.slug === opt.city.slug)) {
          state.cities = sortCitiesByPopulation([...state.cities, opt.city]);
        }
        state.selectedUf = "";
        state.selectedBairro = "";
        state.selectedBairroLabel = "";
        syncBairroUrlParam();
        loadCityData(opt.city.slug, { silent: false, fit: true });
      } else {
        refreshRadarViews();
      }
      if (!isDesktop()) switchMobileTab("mapa");
    } else if (opt.type === "bairro") {
      closeSearchSuggest();
      clearSearchQuery();
      selectBairro(opt.key, opt.label);
      refreshRadarViews();
    } else {
      closeSearchSuggest();
      el.reportSearchInput?.blur();
    }
  }

  function scheduleRemoteCitySearch() {
    const q = (el.reportSearchInput?.value || "").trim();
    clearTimeout(search.timer);
    if (!state.usingApi || q.length < 2) return;
    search.timer = setTimeout(async () => {
      const resp = await fetchJsonSafe(`${API_BASE}/api/cities?q=${encodeURIComponent(q)}&limit=20`);
      if (Array.isArray(resp?.cidades)) {
        search.remote = resp.cidades;
        if (search.open) renderSearchSuggest();
      }
    }, 220);
  }

  // ==================== UNIFIED LEFT SIDEBAR RENDERING ====================
  function updateStatusPills() {
    const now = Date.now();
    const rawTimestamps = state.cityMeta?.overview
      ? [state.overviewUpdatedAt]
      : DOMAINS.map((d) => getFeedMetaByKind(d.kind)?.atualizado_em);
    const timestamps = rawTimestamps.filter((iso) => {
      const t = Date.parse(iso);
      return Number.isFinite(t) && t <= now + 60000;
    });
    const newestIso = timestamps.sort((a, b) => Date.parse(b) - Date.parse(a))[0] || "";
    const statusLabel = formatUpdatedPill(newestIso);
    if (el.feedStatusText) el.feedStatusText.textContent = statusLabel;
    if (el.mobileStatusText) el.mobileStatusText.textContent = statusLabel;

    const visibleCount = state.cityMeta?.overview
      ? (state.overviewCities || [])
          .filter((c) => !state.selectedUf || String(c.uf || "").toUpperCase() === state.selectedUf)
          .reduce((s, c) => s + getOverviewCount(c), 0)
      : getReportItems().length;
    if (el.leftPanelTotal) el.leftPanelTotal.textContent = visibleCount.toLocaleString("pt-BR");
    if (el.openLeftCount) el.openLeftCount.textContent = visibleCount.toLocaleString("pt-BR");
    if (el.navReportsCount) {
      el.navReportsCount.textContent = visibleCount.toLocaleString("pt-BR");
      el.navReportsCount.hidden = visibleCount === 0;
    }
    syncGeoTabControls();
  }

  function applyPanelLayoutState() {
    document.body.classList.toggle("is-left-collapsed", state.leftPanelCollapsed);
    if (map) {
      setTimeout(() => map.invalidateSize(), 210);
    }
  }

  function switchLeftTab(tab) {
    const next = tab === "bairros" ? "bairros" : "feed";
    state.leftTab = next;
    document.querySelectorAll("[data-left-tab]").forEach((btn) => {
      const on = btn.dataset.leftTab === next;
      btn.classList.toggle("is-active", on);
      btn.setAttribute("aria-selected", String(on));
    });
    if (el.leftFeedView) el.leftFeedView.hidden = next !== "feed";
    if (el.leftBairrosView) el.leftBairrosView.hidden = next !== "bairros";
    syncGeoTabControls();
  }

  function renderTimeBar() {
    if (!el.timeBar) return;
    el.timeBar.innerHTML = TIME_WINDOWS.map(
      (w) => `<button type="button" class="time-seg ${state.timeWindow === w.id ? "is-active" : ""}" data-time-win="${w.id}">${w.label}</button>`
    ).join("");

    if (el.dateRangeRow) el.dateRangeRow.hidden = state.timeWindow !== "custom";
    if (el.dateFromInput && el.dateFromInput.value !== state.dateFrom) el.dateFromInput.value = state.dateFrom;
    if (el.dateToInput && el.dateToInput.value !== state.dateTo) el.dateToInput.value = state.dateTo;

    el.timeBar.querySelectorAll("[data-time-win]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextWin = btn.dataset.timeWin;
        state.timeWindow = nextWin;
        const needs90 = nextWin === "90d" || nextWin === "0";
        if (state.cityMeta?.overview) {
          loadCityData(state.currentCitySlug, { silent: true, fit: false });
          return;
        }
        if (state.usingApi && needs90 && state.loadedWindowDays < 90) {
          loadCityData(state.currentCitySlug, { silent: true, fit: false });
          return;
        }
        refreshRadarViews();
      });
    });
  }

  function renderLeftActiveBar() {
    if (!el.leftActiveBar) return;
    const inCity = Boolean(state.cityMeta && !state.cityMeta.overview);
    const inUf = Boolean(state.cityMeta?.overview && state.selectedUf && UF_META_FRONTEND[state.selectedUf]);
    if (!inCity && !inUf && !state.selectedBairro) {
      el.leftActiveBar.hidden = true;
      el.leftActiveBar.innerHTML = "";
      renderMapBairroBanner();
      return;
    }

    const parts = [];
    if (inUf) {
      const ufNome = UF_META_FRONTEND[state.selectedUf][0];
      parts.push(`
        <div class="city-context-bar">
          <button type="button" class="city-context-bar__back" id="backToBrasilBtn" title="Voltar para visão nacional">
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M10 3.5L5.5 8 10 12.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
            Brasil
          </button>
          <span class="city-context-bar__sep" aria-hidden="true">›</span>
          <span class="city-context-bar__name">${escapeHtml(ufNome)} (${escapeHtml(state.selectedUf)})</span>
        </div>
      `);
    } else if (inCity) {
      const uf = String(state.cityMeta.uf || "").toUpperCase();
      const hasUfCrumb = Boolean(uf && uf !== "BR" && UF_META_FRONTEND[uf]);
      const cityNameOnly = state.cityMeta.nome || state.cityMeta.rotulo || "";
      parts.push(`
        <div class="city-context-bar">
          <button type="button" class="city-context-bar__back" id="backToBrasilBtn" title="Voltar para visão nacional">
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M10 3.5L5.5 8 10 12.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
            Brasil
          </button>
          ${
            hasUfCrumb
              ? `<span class="city-context-bar__sep" aria-hidden="true">›</span>
                 <button type="button" class="city-context-bar__crumb" id="backToUfBtn" data-uf="${escapeHtml(uf)}" title="Ver cidades de ${escapeHtml(UF_META_FRONTEND[uf][0])}">${escapeHtml(uf)}</button>`
              : ""
          }
          <span class="city-context-bar__sep" aria-hidden="true">›</span>
          <span class="city-context-bar__name">${escapeHtml(cityNameOnly)}</span>
        </div>
      `);
    }
    if (state.selectedBairro) {
      const label = state.selectedBairroLabel || state.selectedBairro;
      parts.push(`
        <div class="bairro-active-box">
          <span class="bairro-active-box__pin" aria-hidden="true">
            <svg viewBox="0 0 20 20" fill="none"><path d="M10 17s5-4.3 5-8.5a5 5 0 1 0-10 0C5 12.7 10 17 10 17z" stroke="currentColor" stroke-width="1.7"/><circle cx="10" cy="8.5" r="1.8" stroke="currentColor" stroke-width="1.5"/></svg>
          </span>
          <div class="bairro-active-box__txt">
            <strong>Só ${escapeHtml(label)}</strong>
            <span>O mapa mostra tudo</span>
          </div>
          <button type="button" class="bairro-active-box__btn" id="clearBairroTextBtn">Mostrar tudo</button>
        </div>
      `);
    }

    el.leftActiveBar.hidden = false;
    el.leftActiveBar.innerHTML = parts.join("");

    document.getElementById("backToBrasilBtn")?.addEventListener("click", () => {
      selectUf("", { fly: true });
    });
    document.getElementById("backToUfBtn")?.addEventListener("click", (e) => {
      const targetUf = e.currentTarget.dataset.uf;
      if (targetUf) selectUf(targetUf, { fly: true });
    });
    document.getElementById("clearBairroTextBtn")?.addEventListener("click", () => selectBairro("", "", { fly: true }));
    renderMapBairroBanner();
  }

  function renderMapBairroBanner() {
    if (!el.mapBairroBanner) return;
    if (!state.selectedBairro) {
      el.mapBairroBanner.hidden = true;
      el.mapBairroBanner.innerHTML = "";
      return;
    }

    const label = state.selectedBairroLabel || state.selectedBairro;
    const count = getReportItems().length;
    el.mapBairroBanner.hidden = false;
    el.mapBairroBanner.innerHTML = `
      <span class="map-bairro-banner__pin" aria-hidden="true">
        <svg viewBox="0 0 20 20" fill="none"><path d="M10 17s5-4.3 5-8.5a5 5 0 1 0-10 0C5 12.7 10 17 10 17z" stroke="currentColor" stroke-width="1.7"/><circle cx="10" cy="8.5" r="1.8" stroke="currentColor" stroke-width="1.5"/></svg>
      </span>
      <div class="map-bairro-banner__txt">
        <strong>A lista mostra só ${escapeHtml(label)} · ${count} ${count === 1 ? "ocorrência" : "ocorrências"}</strong>
        <span>O mapa continua mostrando tudo</span>
      </div>
      <button type="button" class="map-bairro-banner__btn" id="mapBannerResetBtn">Mostrar tudo</button>
    `;

    document.getElementById("mapBannerResetBtn")?.addEventListener("click", () => selectBairro("", "", { fly: true }));
  }

  function syncMapToggleButtons() {
    renderMapLegend();
    if (el.togglePointsBtn) {
      el.togglePointsBtn.classList.toggle("is-on", state.showPointsLayer);
      el.togglePointsBtn.setAttribute("aria-checked", String(state.showPointsLayer));
    }
    if (el.toggleBairrosBtn) {
      el.toggleBairrosBtn.classList.toggle("is-on", state.showBairrosLayer);
      el.toggleBairrosBtn.setAttribute("aria-checked", String(state.showBairrosLayer));
      el.toggleBairrosBtn.hidden = Boolean(state.cityMeta?.national);
    }
    if (el.toggleLiveTrafficBtn) {
      const showLiveBtn = isLiveTrafficContext() && state.liveTrafficAvailable;
      el.toggleLiveTrafficBtn.hidden = !showLiveBtn;
      el.toggleLiveTrafficBtn.classList.toggle("is-on", state.showLiveTrafficLayer);
      el.toggleLiveTrafficBtn.setAttribute("aria-checked", String(state.showLiveTrafficLayer));
    }
  }

  function readSessionCache(key, maxAgeMs) {
    try {
      const raw = sessionStorage.getItem(SESSION_CACHE_PREFIX + key);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed.ts !== "number") return null;
      if (Date.now() - parsed.ts > maxAgeMs) return null;
      return parsed.data;
    } catch {
      return null;
    }
  }

  function writeSessionCache(key, data) {
    try {
      sessionStorage.setItem(SESSION_CACHE_PREFIX + key, JSON.stringify({ ts: Date.now(), data }));
    } catch {
      // Quota cheia ou modo privado: ignora cache silenciosamente
    }
  }

  function setMapLoading(on, label = "") {
    state.isLoading = Boolean(on);
    state.loadingLabel = on ? label || "Carregando…" : "";
    if (el.mapProgress) el.mapProgress.hidden = !state.isLoading;
    if (el.mapLoadingPill) el.mapLoadingPill.hidden = !state.isLoading || !state.loadingLabel;
    if (el.mapLoadingText && state.loadingLabel) el.mapLoadingText.textContent = state.loadingLabel;
  }

  function renderSkeletonRowsHtml(count = 6) {
    let rows = "";
    for (let i = 0; i < count; i++) {
      rows += `
        <div class="skeleton-row" aria-hidden="true">
          <span class="skeleton-dot"></span>
          <div class="skeleton-body">
            <span class="skeleton-line skeleton-line--short"></span>
            <span class="skeleton-line skeleton-line--title"></span>
            <span class="skeleton-line skeleton-line--sub"></span>
          </div>
        </div>
      `;
    }
    return `<div class="skeleton-list" role="status" aria-label="Carregando registros">${rows}</div>`;
  }

  function ingestDomainByKind(kind, json) {
    if (kind === "crimes") ingestCrimes(json);
    else if (kind === "eventos") ingestEvents(json);
    else if (kind === "transito") ingestTraffic(json);
    else ingestPeriodDomain(kind, json);
  }

  function clearLoadedCityFeeds() {
    ingestCrimes(null);
    ingestEvents(null);
    ingestTraffic(null);
    ingestPeriodDomain("servicos", null);
    ingestPeriodDomain("clima", null);
    ingestPeriodDomain("empregos", null);
  }

  // Exclusive layer switcher: picking a layer shows ONLY that layer on the map, list and stats
  function buildDomainSwitcherHtml(countFor) {
    const isOverview = Boolean(state.cityMeta?.overview);
    return `
      <div class="domain-pills" role="radiogroup" aria-label="Camada exibida no mapa">
        ${DOMAINS.map((d) => {
          const on = d.kind === state.activeDomainTab;
          const isPending = !isOverview && state.pendingDomains.has(d.kind);
          const cnt = countFor(d.kind);
          const cntLabel = isPending ? "…" : cnt.toLocaleString("pt-BR");
          return `
            <button type="button" class="domain-pill ${on ? "is-active" : ""} ${!isPending && cnt === 0 ? "is-empty" : ""} ${isPending ? "is-loading" : ""}" data-domain-tab="${d.kind}" role="radio" aria-checked="${on}" style="--dom-color:${d.color}" title="Mostrar só ${escapeHtml(d.label)} no mapa">
              <span class="domain-pill__ico">${d.icon}</span>
              <span class="domain-pill__label">${escapeHtml(d.label)}</span>
              <span class="domain-pill__cnt">${cntLabel}</span>
            </button>
          `;
        }).join("")}
      </div>
    `;
  }

  function bindDomainSwitcher() {
    el.catPanel.querySelectorAll("[data-domain-tab]").forEach((btn) => {
      btn.addEventListener("click", () => setActiveDomain(btn.dataset.domainTab));
    });
  }

  // Compact 2-column category grid with single-click toggle-switch behavior
  function renderCategoryPanel() {
    if (!el.catPanel) return;
    const isOverview = Boolean(state.cityMeta?.overview);
    const isNational = Boolean(state.cityMeta?.national && !isOverview);
    if (isNational) state.activeDomainTab = "crimes";

    const kind = state.activeDomainTab;
    const catalog = getCatalogByKind(kind);
    const allMeta = Object.values(catalog);
    const counts = {};
    if (isOverview) {
      const dom = getDomain(kind);
      for (const row of state.overviewCities || []) {
        const tipos = row?.tipos;
        if (!tipos || typeof tipos !== "object") continue;
        for (const [key, n] of Object.entries(tipos)) {
          const sep = key.indexOf(":");
          if (key.slice(0, sep) !== dom.escopo) continue;
          const meta = getTypeMeta(kind, key.slice(sep + 1));
          const tipo = meta?.id || dom.fallback;
          counts[tipo] = (counts[tipo] || 0) + (Number(n) || 0);
        }
      }
    } else {
      const baseList = filterItems(getSourceByKind(kind), { kind, ignoreTypes: true });
      for (const it of baseList) counts[it.tipo] = (counts[it.tipo] || 0) + 1;
    }

    const focusActive = hasTypeFocus();
    const statusText = state.noneSelected
      ? "Nenhuma"
      : focusActive
      ? `${state.focusedTypes.size} de ${allMeta.length}`
      : `Todas as ${allMeta.length}`;

    // Domain counts ignore the category focus (so the user sees what each layer holds) but respect time/search/precision
    const domainTabsHtml = isNational
      ? ""
      : isOverview
      ? buildDomainSwitcherHtml((k) =>
          (state.overviewCities || []).reduce((s, c) => s + (Number(c?.[k]) || 0), 0)
        )
      : buildDomainSwitcherHtml((k) => filterItems(getSourceByKind(k), { kind: k, ignoreTypes: true, ignoreJobLevel: true }).length);

    const overviewHintHtml = isOverview
      ? `<div class="overview-hint">
          <strong>Brasil · Zoom Progressivo</strong>
          <span>Aproxime o mapa para abrir os pontos de cada cidade ou busque por cidade/estado acima.</span>
        </div>`
      : "";

    const chevSvg = `<svg class="cat-head__chev ${state.categoriesCollapsed ? "is-collapsed" : ""}" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4 10l4-4 4 4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

    const gridHtml = state.categoriesCollapsed
      ? ""
      : `
        <div class="cat-grid" role="group" aria-label="Categorias">
          ${allMeta
            .map((meta) => {
              const cnt = counts[meta.id] || 0;
              const key = `${kind}:${meta.id}`;
              const isSelected = !state.noneSelected && (focusActive ? state.focusedTypes.has(key) : isLayerEnabled(kind));
              const isFocusedSingle = !state.noneSelected && focusActive && state.focusedTypes.has(key);
              const isDimmed = state.noneSelected || (focusActive && !state.focusedTypes.has(key)) || (!focusActive && !isLayerEnabled(kind));

              return `
                <button
                  type="button"
                  class="cat-tile ${isFocusedSingle ? "is-focused" : ""} ${isDimmed ? "is-dimmed" : ""} ${cnt === 0 ? "is-zero" : ""}"
                  data-cat-key="${key}"
                  aria-pressed="${isSelected}"
                  title="${escapeHtml(meta.label)} — ${escapeHtml(meta.short)} (clique para alternar; Ctrl+clique para somar)"
                >
                  <span class="cat-tile__ico" style="--tile-color:${meta.color}">${meta.icon}</span>
                  <span class="cat-tile__name">${escapeHtml(meta.label)}</span>
                  <span class="cat-tile__cnt">${cnt}</span>
                </button>
              `;
            })
            .join("")}
        </div>
      `;

    const jobLevelBarHtml =
      kind === "empregos" && !isOverview && !state.categoriesCollapsed
        ? (() => {
            const jobPool = filterItems(getSourceByKind("empregos"), { kind: "empregos", ignoreJobLevel: true });
            return `
              <div class="job-level-bar" role="group" aria-label="Perfil e experiência da vaga">
                ${JOB_LEVEL_FILTERS.map((f) => {
                  const cnt = f.id === "todos" ? jobPool.length : jobPool.filter((it) => matchesJobLevelFilter(it, f.id)).length;
                  const on = state.jobLevelFilter === f.id;
                  return `
                    <button type="button" class="job-level-chip ${on ? "is-active" : ""} ${cnt === 0 ? "is-zero" : ""}" data-job-level="${f.id}" aria-pressed="${on}">
                      <span>${escapeHtml(f.label)}</span>
                      <span class="job-level-chip__cnt">${cnt}</span>
                    </button>
                  `;
                }).join("")}
              </div>
            `;
          })()
        : "";

    el.catPanel.innerHTML = `
      ${domainTabsHtml}
      ${overviewHintHtml}
      <div class="cat-head">
        <div class="cat-head__left">
          <strong class="cat-head__title">${kind === "empregos" ? "Áreas" : "Categorias"}</strong>
          <span class="cat-head__ratio">${statusText}</span>
        </div>
        <div class="cat-head__actions">
          <button type="button" class="cat-head__link" id="catAllBtn">Todas</button>
          <button type="button" class="cat-head__link" id="catNoneBtn">Nenhuma</button>
          <button type="button" class="cat-head__toggle" id="catCollapseBtn" aria-expanded="${!state.categoriesCollapsed}" aria-label="Recolher ou expandir categorias">${chevSvg}</button>
        </div>
      </div>
      ${gridHtml}
      ${jobLevelBarHtml}
    `;

    bindDomainSwitcher();

    el.catPanel.querySelectorAll("[data-job-level]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextLevel = btn.dataset.jobLevel || "todos";
        state.jobLevelFilter = state.jobLevelFilter === nextLevel && nextLevel !== "todos" ? "todos" : nextLevel;
        refreshRadarViews();
      });
    });

    document.getElementById("catAllBtn")?.addEventListener("click", () => {
      state.focusedTypes.clear();
      state.noneSelected = false;
      refreshRadarViews();
    });

    document.getElementById("catNoneBtn")?.addEventListener("click", () => {
      state.focusedTypes.clear();
      state.noneSelected = true;
      refreshRadarViews();
    });

    document.getElementById("catCollapseBtn")?.addEventListener("click", () => {
      state.categoriesCollapsed = !state.categoriesCollapsed;
      renderCategoryPanel();
    });

    // Single-click ALTERNATES exclusively to clicked category; clicking same again restores all
    // Ctrl/Meta/Shift + click allows multi-select for power users
    el.catPanel.querySelectorAll("[data-cat-key]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        const key = btn.dataset.catKey;
        const multi = e.ctrlKey || e.metaKey || e.shiftKey;
        state.noneSelected = false;

        if (multi) {
          if (state.focusedTypes.has(key)) state.focusedTypes.delete(key);
          else state.focusedTypes.add(key);
        } else {
          if (state.focusedTypes.size === 1 && state.focusedTypes.has(key)) {
            state.focusedTypes.clear();
          } else {
            state.focusedTypes = new Set([key]);
          }
        }
        refreshRadarViews();
      });
    });
  }

  // Minimal news list directly inside the left sidebar
  function renderNewsFeed() {
    if (!el.feedDivider || !el.reportList) return;

    // In Brasil National Overview mode, show ranked cities list to drill straight into any municipality
    if (state.cityMeta?.overview) {
      const q = normalizeText(state.query);
      const dom = getActiveDomain();
      if (state.isLoading && !state.overviewCities.length) {
        el.feedDivider.innerHTML = `
          <div class="feed-divider__count">
            <strong>Carregando</strong>
            <span>visão nacional…</span>
          </div>
        `;
        el.reportList.innerHTML = renderSkeletonRowsHtml(7);
        return;
      }
      const list = (state.overviewCities || [])
        .filter((c) => !state.selectedUf || String(c.uf || "").toUpperCase() === state.selectedUf)
        .filter((c) => getOverviewCount(c) > 0)
        .filter((c) => !q || normalizeText(`${c.nome} ${c.uf} ${c.regiao || ""}`).includes(q))
        .sort((a, b) => getOverviewCount(b) - getOverviewCount(a));
      const totalOcc = list.reduce((s, c) => s + getOverviewCount(c), 0);
      const ufTag = state.selectedUf && UF_META_FRONTEND[state.selectedUf] ? ` · ${UF_META_FRONTEND[state.selectedUf][0]}` : "";
      el.feedDivider.innerHTML = `
        <div class="feed-divider__count">
          <strong>${totalOcc.toLocaleString("pt-BR")}</strong>
          <span>${escapeHtml(dom.noun)} · ${list.length} ${list.length === 1 ? "cidade" : "cidades"}${escapeHtml(ufTag)}</span>
        </div>
      `;
      if (!list.length) {
        el.reportList.innerHTML = `<div class="empty-box"><h3>Visão Nacional · ${escapeHtml(dom.label)}</h3><p>Nenhuma cidade com ${escapeHtml(dom.noun)} neste período.</p></div>`;
        return;
      }
      el.reportList.innerHTML = list
        .map((c) => {
          const slug = c.city_slug || c.slug;
          const total = getOverviewCount(c);
          const parts = `${total} ${dom.noun}`;
          return `
            <article class="news-row news-row--overview" data-open-city="${escapeHtml(slug)}" role="listitem">
              <span class="overview-row-badge" style="background:${dom.color}">${total}</span>
              <div class="news-row__body">
                <div class="news-row__head">
                  <span class="news-row__cat">${escapeHtml(c.nome)} — ${escapeHtml(c.uf)}</span>
                  <span class="news-row__age">${c.capital ? "Capital" : "Município"}</span>
                </div>
                <div class="news-row__loc">${escapeHtml(parts || "Abrir mapa da cidade")}</div>
              </div>
            </article>
          `;
        })
        .join("");
      el.reportList.querySelectorAll("[data-open-city]").forEach((row) => {
        row.addEventListener("click", () => {
          const slug = row.dataset.openCity;
          if (slug) {
            state.selectedUf = "";
            loadCityData(slug, { silent: false, fit: true });
            if (!isDesktop()) switchMobileTab("mapa");
          }
        });
      });
      return;
    }

    const dom = getActiveDomain();
    const items = getReportItems();
    const mapTotal = state.selectedBairro ? getReportItems({ ignoreBairro: true }).length : items.length;
    const winMeta = TIME_WINDOWS.find((w) => w.id === state.timeWindow);
    const periodDesc = winMeta ? winMeta.desc : "todo o período";
    const subCountLabel = state.selectedBairro
      ? `de ${mapTotal.toLocaleString("pt-BR")} no mapa`
      : `${dom.noun} · ${periodDesc}`;

    el.feedDivider.innerHTML = `
      <div class="feed-divider__count">
        <strong>${items.length.toLocaleString("pt-BR")}</strong>
        <span>${escapeHtml(subCountLabel)}</span>
      </div>
      <select id="reportSortSelect" class="feed-divider__sort" aria-label="Ordenar ocorrências">
        <option value="recente" ${state.sort === "recente" ? "selected" : ""}>Recentes</option>
        <option value="antigo" ${state.sort === "antigo" ? "selected" : ""}>Antigas</option>
        <option value="tipo" ${state.sort === "tipo" ? "selected" : ""}>Categoria</option>
        <option value="bairro" ${state.sort === "bairro" ? "selected" : ""}>Bairro</option>
      </select>
    `;

    document.getElementById("reportSortSelect")?.addEventListener("change", (e) => {
      state.sort = e.target.value;
      refreshRadarViews();
    });

    const totalRawInLayer = getSourceByKind(dom.kind).length;
    if (totalRawInLayer === 0 && (state.isLoading || state.pendingDomains.has(dom.kind))) {
      el.reportList.innerHTML = renderSkeletonRowsHtml(6);
      return;
    }
    if (totalRawInLayer === 0) {
      const cityLabel = state.cityMeta?.rotulo || "esta cidade";
      el.reportList.innerHTML = `
        <div class="empty-box">
          <span class="empty-box__ico" style="background:${dom.color}">${dom.icon}</span>
          <h3>Sem ${escapeHtml(dom.noun)} em ${escapeHtml(cityLabel)}</h3>
          <p>O radar ainda não registrou ${escapeHtml(dom.noun)} nesta cidade. Experimente outra camada acima.</p>
        </div>
      `;
      return;
    }

    if (items.length === 0) {
      el.reportList.innerHTML = `
        <div class="empty-box">
          <span class="empty-box__ico" style="background:${dom.color}">${dom.icon}</span>
          <h3>Nada em ${escapeHtml(dom.label)} com esses filtros</h3>
          <p>Altere a categoria, o período ou limpe os filtros.</p>
          <button type="button" class="btn-primary" id="emptyResetBtn">Limpar filtros</button>
        </div>
      `;
      document.getElementById("emptyResetBtn")?.addEventListener("click", resetAllFilters);
      return;
    }

    el.reportList.innerHTML = items
      .map((item) => {
        const meta = getTypeMeta(item.kind, item.tipo);
        const cityTag = state.cityMeta?.national && item.cidade ? `${item.cidade}/${item.uf}` : "";
        const locParts = [item.endereco, item.bairro, cityTag].filter(Boolean);
        const sourcesBadge =
          item.fontesExtras > 0
            ? `<span class="news-row__sources">${item.fontesExtras + 1} fontes</span>`
            : "";
        const isInmet = isCityWideClimateAlert(item);
        const isJob = item.kind === "empregos";
        const isCityOnly = isCityLevelOnly(item);
        const inmetSev = isInmet ? getInmetSeverity(item) : null;
        const originPill = isInmet
          ? `<span class="inmet-sev-tag" style="--item-sev:${inmetSev.color}">INMET · ${escapeHtml(inmetSev.label)}</span>`
          : isJob
          ? buildJobBadgesHtml(item)
          : buildOriginBadgeHtml(item);
        const icoBg = isInmet ? inmetSev.color : meta.color;
        const jobCompany = isJob ? item.extra?.empresa || item.localNome || "" : "";
        const jobLocText = isJob
          ? [jobCompany ? (item.extra?.via_consultoria ? `Via ${jobCompany}` : jobCompany) : "", isCityOnly ? (item.extra?.modalidade === "remoto" ? "Remoto" : "Local a confirmar") : item.bairro || item.endereco]
              .filter(Boolean)
              .join(" · ")
          : "";

        return `
          <article class="news-row" data-evt-kind="${item.kind}" data-evt-id="${escapeHtml(item.id)}" role="listitem">
            <span class="news-row__ico" style="background:${icoBg}">${meta.icon}</span>
            <div class="news-row__body">
              <div class="news-row__head">
                <span class="news-row__cat">${escapeHtml(meta.label)}</span>
                ${originPill}
                <span class="news-row__age">${escapeHtml(formatCompactAge(item))}</span>
              </div>
              <h3 class="news-row__title">${escapeHtml(item.titulo)}</h3>
              <div class="news-row__meta">
                ${
                  isInmet
                    ? `<span class="news-row__loc">Toda a cidade${formatClimateValidity(item) ? ` · ${escapeHtml(formatClimateValidity(item))}` : ""}</span>`
                    : isJob && isCityOnly
                    ? `<span class="news-row__loc">${escapeHtml(jobLocText || "Local a confirmar")}</span>`
                    : isCityOnly
                    ? `<span class="news-row__loc">Sem bairro definido · ver no card</span>`
                    : isJob && !item.bairroNorm
                    ? `<span class="news-row__loc">${escapeHtml(jobLocText || locParts.join(" · ") || item.cidade)}</span>`
                    : (item.afetados || []).length > 1
                    ? `<span class="news-row__loc" title="${escapeHtml(item.afetados.map((a) => a.label).join(", "))}">${item.afetados.length} bairros afetados</span>`
                    : item.bairroNorm
                    ? `<button type="button" class="news-row__loc-btn" data-card-bairro="${escapeHtml(item.bairroNorm)}" data-card-bairro-label="${escapeHtml(item.bairroOficial || item.bairro)}" title="Filtrar bairro ${escapeHtml(item.bairroOficial || item.bairro)}">${escapeHtml(isJob ? jobLocText : locParts.join(" · ") || item.bairroOficial || item.bairro)}</button>`
                    : `<span class="news-row__loc">${escapeHtml(locParts.join(" · ") || item.cidade)}</span>`
                }
                <span class="news-row__right">
                  ${sourcesBadge}
                  ${item.link ? `<a class="news-row__ext" href="${escapeHtml(item.link)}" target="_blank" rel="noopener noreferrer" title="${isJob ? "Abrir vaga original" : "Abrir matéria original"}">↗</a>` : ""}
                </span>
              </div>
            </div>
          </article>
        `;
      })
      .join("");

    el.reportList.querySelectorAll("[data-card-bairro]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        selectBairro(btn.dataset.cardBairro, btn.dataset.cardBairroLabel, { fly: true });
      });
    });

    el.reportList.querySelectorAll(".news-row").forEach((card) => {
      const kind = card.dataset.evtKind;
      const id = card.dataset.evtId;
      card.addEventListener("click", (e) => {
        if (e.target.closest("a") || e.target.closest("[data-card-bairro]")) return;
        focusEventOnMap(kind, id);
      });
      card.addEventListener("mouseenter", () => {
        const entry = pointMarkers.get(id);
        const pin = entry?.marker.getElement()?.querySelector(".radar-pin");
        if (pin) pin.classList.add("is-highlighted");
      });
      card.addEventListener("mouseleave", () => {
        document.querySelectorAll(".radar-pin.is-highlighted").forEach((n) => n.classList.remove("is-highlighted"));
      });
    });
  }

  // ==================== PROGRESSIVE GEO VIEW (ESTADOS -> CIDADES -> BAIRROS) ====================
  function renderLeftBairros() {
    if (!el.leftBairrosView) return;
    const prevScroll = el.leftBairrosView.scrollTop;
    const dom = getActiveDomain();
    const q = normalizeText(state.query);

    // NÍVEL 1 & 2: VISÃO NACIONAL (Estados) -> ESTADO FOCADO (Cidades)
    if (state.cityMeta?.overview) {
      if (state.isLoading && !state.overviewCities.length) {
        if (el.leftBairrosTotal) el.leftBairrosTotal.textContent = "…";
        el.leftBairrosView.innerHTML = renderSkeletonRowsHtml(7);
        return;
      }

      if (state.selectedUf && UF_META_FRONTEND[state.selectedUf]) {
        // NÍVEL 2: Cidades do Estado selecionado
        const uf = state.selectedUf;
        const ufNome = UF_META_FRONTEND[uf][0];
        const allUfCities = (state.overviewCities || [])
          .filter((c) => String(c.uf || "").toUpperCase() === uf && getOverviewCount(c) > 0)
          .sort((a, b) => getOverviewCount(b) - getOverviewCount(a));
        const filteredCities = q
          ? allUfCities.filter((c) => normalizeText(`${c.nome} ${c.uf}`).includes(q))
          : allUfCities;
        const totalInUf = allUfCities.reduce((s, c) => s + getOverviewCount(c), 0);
        const maxCount = allUfCities[0] ? getOverviewCount(allUfCities[0]) : 1;

        if (el.leftBairrosTotal) el.leftBairrosTotal.textContent = String(allUfCities.length);

        const kpisHtml = `
          <div class="bairro-kpis">
            <div class="bairro-kpi">
              <strong>${totalInUf.toLocaleString("pt-BR")}</strong>
              <span>${escapeHtml(dom.label)}</span>
            </div>
            <div class="bairro-kpi">
              <strong>${allUfCities.length}</strong>
              <span>Cidades</span>
            </div>
            <div class="bairro-kpi">
              <strong>${escapeHtml(uf)}</strong>
              <span>Estado</span>
            </div>
          </div>
        `;

        if (!filteredCities.length) {
          el.leftBairrosView.innerHTML =
            kpisHtml +
            `<div class="bairro-empty">${
              allUfCities.length === 0
                ? `Nenhuma cidade com ${escapeHtml(dom.noun)} em ${escapeHtml(ufNome)} neste período.`
                : `Nenhuma cidade encontrada para "${escapeHtml(state.query)}" em ${escapeHtml(ufNome)}.`
            }</div>`;
        } else {
          const listHtml = filteredCities
            .map((c, idx) => {
              const slug = c.city_slug || c.slug;
              const cnt = getOverviewCount(c);
              const share = totalInUf ? Math.round((cnt / totalInUf) * 100) : 0;
              const wBar = (cnt / Math.max(1, maxCount)) * 100;
              return `
                <button type="button" class="bairro-card" data-geo-city="${escapeHtml(slug)}">
                  <div class="bairro-card__top">
                    <span class="bairro-card__rank">#${idx + 1}</span>
                    <span class="bairro-card__name">${escapeHtml(c.nome)}</span>
                    <span class="bairro-card__cnt">${cnt.toLocaleString("pt-BR")} <small>(${share}%)</small></span>
                  </div>
                  <div class="bairro-card__bar" aria-hidden="true">
                    <span class="bairro-bar__seg" style="width:${wBar.toFixed(1)}%;background:${dom.color}"></span>
                  </div>
                  <div class="bairro-card__sub">${c.capital ? "Capital · " : ""}Abrir mapa e bairros</div>
                </button>
              `;
            })
            .join("");
          el.leftBairrosView.innerHTML = kpisHtml + `<div class="bairro-list">${listHtml}</div>`;
        }

        el.leftBairrosView.querySelectorAll("[data-geo-city]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const slug = btn.dataset.geoCity;
            if (!slug) return;
            const found = (state.overviewCities || []).find((x) => (x.city_slug || x.slug) === slug);
            if (found) ensureOverviewCityRegistered(found);
            state.selectedUf = "";
            clearSearchQuery();
            loadCityData(slug, { silent: false, fit: true });
            if (!isDesktop()) switchMobileTab("mapa");
          });
        });
        el.leftBairrosView.scrollTop = prevScroll;
        return;
      }

      // NÍVEL 1: Estados do Brasil ranqueados
      const byUf = new Map();
      let totalCitiesAll = 0;
      for (const c of state.overviewCities || []) {
        const uf = String(c.uf || "").toUpperCase();
        if (!uf || !UF_META_FRONTEND[uf]) continue;
        const cnt = getOverviewCount(c);
        if (cnt <= 0) continue;
        totalCitiesAll++;
        if (!byUf.has(uf)) {
          byUf.set(uf, { uf, nome: UF_META_FRONTEND[uf][0], total: 0, cities: 0 });
        }
        const b = byUf.get(uf);
        b.total += cnt;
        b.cities += 1;
      }
      const allStates = [...byUf.values()].sort((a, b) => b.total - a.total || a.nome.localeCompare(b.nome, "pt-BR"));
      const filteredStates = q
        ? allStates.filter((s) => normalizeText(`${s.nome} ${s.uf}`).includes(q))
        : allStates;
      const totalBrasil = allStates.reduce((s, u) => s + u.total, 0);
      const maxCount = allStates[0]?.total || 1;

      if (el.leftBairrosTotal) el.leftBairrosTotal.textContent = String(allStates.length);

      const kpisHtml = `
        <div class="bairro-kpis">
          <div class="bairro-kpi">
            <strong>${totalBrasil.toLocaleString("pt-BR")}</strong>
            <span>${escapeHtml(dom.label)}</span>
          </div>
          <div class="bairro-kpi">
            <strong>${allStates.length}</strong>
            <span>Estados</span>
          </div>
          <div class="bairro-kpi">
            <strong>${totalCitiesAll}</strong>
            <span>Cidades</span>
          </div>
        </div>
      `;

      if (!filteredStates.length) {
        el.leftBairrosView.innerHTML =
          kpisHtml +
          `<div class="bairro-empty">${
            allStates.length === 0
              ? `Nenhum estado com ${escapeHtml(dom.noun)} neste período.`
              : `Nenhum estado encontrado para "${escapeHtml(state.query)}".`
          }</div>`;
      } else {
        const listHtml = filteredStates
          .map((s) => {
            const share = totalBrasil ? Math.round((s.total / totalBrasil) * 100) : 0;
            const wBar = (s.total / Math.max(1, maxCount)) * 100;
            return `
              <button type="button" class="bairro-card" data-geo-uf="${escapeHtml(s.uf)}">
                <div class="bairro-card__top">
                  <span class="geo-card__uf">${escapeHtml(s.uf)}</span>
                  <span class="bairro-card__name">${escapeHtml(s.nome)}</span>
                  <span class="bairro-card__cnt">${s.total.toLocaleString("pt-BR")} <small>(${share}%)</small></span>
                </div>
                <div class="bairro-card__bar" aria-hidden="true">
                  <span class="bairro-bar__seg" style="width:${wBar.toFixed(1)}%;background:${dom.color}"></span>
                </div>
                <div class="bairro-card__sub">${s.cities} ${s.cities === 1 ? "cidade monitorada" : "cidades monitoradas"} · ver cidades ›</div>
              </button>
            `;
          })
          .join("");
        el.leftBairrosView.innerHTML = kpisHtml + `<div class="bairro-list">${listHtml}</div>`;
      }

      el.leftBairrosView.querySelectorAll("[data-geo-uf]").forEach((btn) => {
        btn.addEventListener("click", () => {
          clearSearchQuery();
          selectUf(btn.dataset.geoUf, { fly: true });
        });
      });
      el.leftBairrosView.scrollTop = prevScroll;
      return;
    }

    // NÍVEL 3: Bairros da cidade aberta (usa a busca unificada state.query — sem segunda barra de busca!)
    const stats = computeNeighborhoodStats();

    // Monta também os bairros cadastrados da cidade que estão com 0 ocorrências no período
    const activeKeys = new Set(stats.bairros.map((b) => b.key));
    const quietBairros = Object.entries(state.cityGeo?.bairros || {})
      .filter(([key]) => !activeKeys.has(key) && !isInvalidBairroName(key))
      .map(([key, info]) => ({
        key,
        label: info?.nome || key.replace(/\b\w/g, (c) => c.toUpperCase()),
        hasPoly: Boolean(info?.polygon),
      }))
      .sort((a, b) => a.label.localeCompare(b.label, "pt-BR"));

    const totalKnownBairros = stats.bairros.length + quietBairros.length;
    if (el.leftBairrosTotal) el.leftBairrosTotal.textContent = String(totalKnownBairros || stats.bairros.length);

    const filteredActive = q ? stats.bairros.filter((b) => normalizeText(b.label).includes(q)) : stats.bairros;
    const filteredQuiet = q ? quietBairros.filter((b) => normalizeText(b.label).includes(q)) : quietBairros;
    const maxCount = stats.bairros[0]?.total || 1;

    const kpisHtml = `
      <div class="bairro-kpis">
        <div class="bairro-kpi">
          <strong>${stats.totalItems}</strong>
          <span>${escapeHtml(dom.label)}</span>
        </div>
        <div class="bairro-kpi">
          <strong>${stats.bairros.length}${totalKnownBairros > stats.bairros.length ? `<small>/${totalKnownBairros}</small>` : ""}</strong>
          <span>Com registros</span>
        </div>
        <div class="bairro-kpi">
          <strong>${stats.streetPct}%</strong>
          <span>Na rua</span>
        </div>
      </div>
    `;

    const activeListHtml = filteredActive
      .map((b, idx) => {
        const isSelected = state.selectedBairro === b.key;
        const share = stats.totalItems ? Math.round((b.total / stats.totalItems) * 100) : 0;
        const wBar = (b.total / maxCount) * 100;

        const topTypes = [...b.types.entries()]
          .sort((a, c) => c[1] - a[1])
          .slice(0, 3)
          .map(([tk, cnt]) => {
            const [kind, tipo] = tk.split(":");
            return `${cnt} ${getTypeMeta(kind, tipo).label}`;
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
              ${wBar > 0 ? `<span class="bairro-bar__seg" style="width:${wBar.toFixed(1)}%;background:${dom.color}"></span>` : ""}
            </div>
            <div class="bairro-card__sub">${escapeHtml(topTypes)}</div>
          </button>
        `;
      })
      .join("");

    const quietOpen = Boolean(q || !filteredActive.length);
    const quietSectionHtml = filteredQuiet.length
      ? `
        <details class="bairro-quiet-group" ${quietOpen ? "open" : ""}>
          <summary>Outros bairros sem registros (${filteredQuiet.length})</summary>
          <div class="bairro-quiet-list">
            ${filteredQuiet
              .map((b) => {
                const isSelected = state.selectedBairro === b.key;
                return `
                  <button type="button" class="bairro-quiet-row ${isSelected ? "is-selected" : ""}" data-bairro-key="${escapeHtml(b.key)}" data-bairro-label="${escapeHtml(b.label)}">
                    <span class="bairro-quiet-row__name">${escapeHtml(b.label)}</span>
                    <span class="bairro-quiet-row__cnt">0</span>
                  </button>
                `;
              })
              .join("")}
          </div>
        </details>
      `
      : "";

    if (!filteredActive.length && !filteredQuiet.length) {
      el.leftBairrosView.innerHTML =
        kpisHtml +
        `<div class="bairro-empty">${
          totalKnownBairros === 0
            ? "Nenhum bairro identificado nos registros deste período."
            : `Nenhum bairro encontrado para "${escapeHtml(state.query)}".`
        }</div>`;
    } else {
      el.leftBairrosView.innerHTML =
        kpisHtml +
        (filteredActive.length ? `<div class="bairro-list">${activeListHtml}</div>` : "") +
        quietSectionHtml;
    }

    el.leftBairrosView.querySelectorAll("[data-bairro-key]").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectBairro(btn.dataset.bairroKey, btn.dataset.bairroLabel, { fly: true });
      });
    });

    el.leftBairrosView.scrollTop = prevScroll;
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
      el.statusModalBody.innerHTML = `<p class="status-modal__loading">Sem conexão com a API do banco no momento. Tente de novo em instantes.</p>`;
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
          <span class="status-kpi__sub">de ${Number(data.google_geo_limite) || 3500}/mês</span>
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

  // ==================== TEMPO (Open-Meteo) — WIDGET + PAINEL ====================
  const WX_SVG = (inner) =>
    `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${inner}</svg>`;
  const WX_CLOUD_HIGH = `<path d="M7 14.5a4 4 0 0 1-.5-8 5 5 0 0 1 9.7 1.3 3.4 3.4 0 0 1 .8 6.7H7z"/>`;
  const WX_ICONS = {
    sol: WX_SVG(`<circle cx="12" cy="12" r="4"/><path d="M12 2.8v2M12 19.2v2M2.8 12h2M19.2 12h2M5.5 5.5l1.4 1.4M17.1 17.1l1.4 1.4M5.5 18.5l1.4-1.4M17.1 6.9l1.4-1.4"/>`),
    lua: WX_SVG(`<path d="M19 14.5A7.5 7.5 0 0 1 9.5 5a7.5 7.5 0 1 0 9.5 9.5z"/>`),
    sol_nuvem: WX_SVG(`<circle cx="8.5" cy="8.5" r="3"/><path d="M8.5 3v1.2M3 8.5h1.2M4.6 4.6l.9.9M12.4 4.6l-.9.9"/><path d="M9 19.5a3.5 3.5 0 0 1-.4-7 4.5 4.5 0 0 1 8.7 1.2 3 3 0 0 1 .7 5.8H9z"/>`),
    nuvem: WX_SVG(`<path d="M7 18a4 4 0 0 1-.5-8 5 5 0 0 1 9.7 1.3A3.4 3.4 0 0 1 17 18H7z"/>`),
    nevoeiro: WX_SVG(`<path d="M7 11.5a4 4 0 0 1-.5-8 5 5 0 0 1 9.7 1.3 3.4 3.4 0 0 1 .8 6.7"/><path d="M4 15h16M6 18.5h12M8 22h8"/>`),
    garoa: WX_SVG(`${WX_CLOUD_HIGH}<path d="M8.5 18v.5M12 19v.5M15.5 18v.5M10 21.5v.3M14 21.5v.3"/>`),
    chuva: WX_SVG(`${WX_CLOUD_HIGH}<path d="M8.5 17.5l-1 2.8M12.5 17.5l-1 2.8M16.5 17.5l-1 2.8"/>`),
    trovoada: WX_SVG(`${WX_CLOUD_HIGH}<path d="M12.8 16l-2.2 3.4h2.8L11.2 23"/>`),
    neve: WX_SVG(`${WX_CLOUD_HIGH}<path d="M9 18.5v3M7.7 20h2.6M15 18.5v3M13.7 20h2.6"/>`),
  };
  const WX_DROP = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5s6 6.4 6 10.6a6 6 0 0 1-12 0c0-4.2 6-10.6 6-10.6z"/></svg>`;

  // Códigos de tempo WMO (usados pelo Open-Meteo) -> rótulo PT-BR + ícone
  function describeWeatherCode(code, isDay = true) {
    const c = Number(code);
    if (c === 0) return { label: isDay ? "Céu limpo" : "Céu limpo", icon: isDay ? "sol" : "lua", tone: "sun" };
    if (c === 1) return { label: "Predomínio de sol", icon: isDay ? "sol_nuvem" : "lua", tone: "sun" };
    if (c === 2) return { label: "Parcialmente nublado", icon: isDay ? "sol_nuvem" : "nuvem", tone: "cloud" };
    if (c === 3) return { label: "Nublado", icon: "nuvem", tone: "cloud" };
    if (c === 45 || c === 48) return { label: "Nevoeiro", icon: "nevoeiro", tone: "cloud" };
    if (c >= 51 && c <= 57) return { label: "Garoa", icon: "garoa", tone: "rain" };
    if (c === 61 || c === 80) return { label: "Chuva fraca", icon: "chuva", tone: "rain" };
    if (c === 63 || c === 81 || c === 66) return { label: "Chuva", icon: "chuva", tone: "rain" };
    if (c === 65 || c === 82 || c === 67) return { label: "Chuva forte", icon: "chuva", tone: "rain" };
    if ((c >= 71 && c <= 77) || c === 85 || c === 86) return { label: "Neve", icon: "neve", tone: "cloud" };
    if (c === 95) return { label: "Trovoadas", icon: "trovoada", tone: "storm" };
    if (c === 96 || c === 99) return { label: "Trovoadas com granizo", icon: "trovoada", tone: "storm" };
    return { label: "—", icon: "nuvem", tone: "cloud" };
  }

  const WX_PERIOD_LABELS = { madrugada: "Madrugada", manha: "Manhã", tarde: "Tarde", noite: "Noite" };
  const WX_WEEKDAYS = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"];

  function wxDayLabel(dateStr, todayStr) {
    if (!dateStr) return "";
    if (dateStr === todayStr) return "Hoje";
    const [y, m, d] = dateStr.split("-").map(Number);
    const dt = new Date(Date.UTC(y, m - 1, d));
    const [ty, tm, td] = (todayStr || dateStr).split("-").map(Number);
    const diffDays = Math.round((dt - Date.UTC(ty, tm - 1, td)) / 86400000);
    if (diffDays === 1) return "Amanhã";
    return `${WX_WEEKDAYS[dt.getUTCDay()]} ${String(d).padStart(2, "0")}/${String(m).padStart(2, "0")}`;
  }

  function wxFmt(v, suffix = "") {
    return v === null || v === undefined || !Number.isFinite(Number(v)) ? "—" : `${Number(v).toLocaleString("pt-BR")}${suffix}`;
  }

  function mapOpenMeteoDailyClient(daily) {
    const times = daily?.time || [];
    const col = (k, i) => {
      const v = (daily?.[k] || [])[i];
      return v === null || v === undefined ? null : Math.round(Number(v));
    };
    return times.map((d, i) => ({
      data: d,
      temp_min: col("temperature_2m_min", i),
      temp_max: col("temperature_2m_max", i),
      chance_chuva: col("precipitation_probability_max", i),
      precipitacao_mm: (daily?.precipitation_sum || [])[i] ?? null,
      umidade_min: col("relative_humidity_2m_min", i),
      umidade_max: col("relative_humidity_2m_max", i),
      vento_max_kmh: col("wind_speed_10m_max", i),
      weather_code: col("weather_code", i),
    }));
  }

  // Modo sem API (site estático): busca direto no Open-Meteo pelo navegador, mesmo formato do /api/weather
  async function fetchWeatherDirect(cityObj) {
    const center = state.cityGeo?.centro || cityObj?.centro;
    if (!center || !Number.isFinite(Number(center.lat))) return null;
    const params = new URLSearchParams({
      latitude: Number(center.lat).toFixed(4),
      longitude: Number(center.lng).toFixed(4),
      current: "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,pressure_msl,precipitation,is_day",
      daily: "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,relative_humidity_2m_max,relative_humidity_2m_min,wind_speed_10m_max",
      timezone: "auto",
      forecast_days: "7",
      wind_speed_unit: "kmh",
    });
    const om = await fetchJsonSafe(`https://api.open-meteo.com/v1/forecast?${params.toString()}`);
    if (!om) return null;
    const cur = om.current || {};
    return {
      cidade: { slug: cityObj.slug, nome: cityObj.nome, uf: cityObj.uf, timezone: om.timezone },
      atual: {
        horario: cur.time,
        temperatura: Math.round(cur.temperature_2m),
        sensacao: Math.round(cur.apparent_temperature),
        umidade: Math.round(cur.relative_humidity_2m),
        vento_kmh: Math.round(cur.wind_speed_10m),
        pressao_hpa: Math.round(cur.pressure_msl),
        precipitacao_mm: cur.precipitation,
        weather_code: cur.weather_code,
        dia: cur.is_day === 1,
      },
      previsao: { origem: "ao_vivo", gerado_em: null, periodos: [], diario: mapOpenMeteoDailyClient(om.daily) },
      atribuicao: { texto: "Dados meteorológicos: Open-Meteo.com", url: "https://open-meteo.com/", licenca: "CC BY 4.0" },
    };
  }

  async function loadWeather(cityObj) {
    const slug = cityObj?.slug;
    state.weatherSlug = slug || "";
    if (!slug || cityObj.overview || cityObj.national) {
      state.weather = null;
      renderWeatherPill();
      return;
    }
    let data = null;
    if (state.usingApi) data = await fetchJsonSafe(`${API_BASE}/api/weather?cidade=${encodeURIComponent(slug)}`);
    if (!data) data = await fetchWeatherDirect(cityObj);
    if (state.weatherSlug !== slug) return; // usuário trocou de cidade enquanto carregava
    state.weather = data && (data.atual || data.previsao?.diario?.length) ? data : null;
    renderWeatherPill();
    if (el.weatherModal && !el.weatherModal.hidden) renderWeatherModal();
  }

  // Avisos oficiais do INMET vigentes na cidade (vêm da camada Clima)
  function getActiveInmetAlerts() {
    const today = new Date().toISOString().slice(0, 10);
    return (state.clima || [])
      .filter((it) => it.origem === "alerta_inmet" && (it.dataFim || it.data) >= today)
      .sort((a, b) => (a.timestampMs || 0) - (b.timestampMs || 0));
  }

  function renderWeatherPill() {
    if (!el.weatherPill) return;
    const w = state.weather;
    if (!w) {
      el.weatherPill.hidden = true;
      return;
    }
    const today = w.previsao?.diario?.[0] || null;
    const code = w.atual ? w.atual.weather_code : today?.weather_code;
    const desc = describeWeatherCode(code, w.atual ? w.atual.dia : true);
    const temp = w.atual ? w.atual.temperatura : today?.temp_max;
    el.weatherPill.hidden = false;
    el.weatherPill.dataset.tone = desc.tone;
    el.weatherPillIco.innerHTML = WX_ICONS[desc.icon] || WX_ICONS.nuvem;
    el.weatherPillTemp.textContent = `${wxFmt(temp)}°`;
    el.weatherPillTxt.textContent = today ? `${desc.label} · ${wxFmt(today.temp_max)}°/${wxFmt(today.temp_min)}°` : desc.label;
    const alerts = getActiveInmetAlerts();
    el.weatherPillAlert.hidden = alerts.length === 0;
    el.weatherPill.title = alerts.length
      ? `${desc.label} · ${alerts.length} ${alerts.length === 1 ? "aviso" : "avisos"} do INMET vigente${alerts.length === 1 ? "" : "s"}`
      : `${desc.label} — clique para ver a previsão`;
  }

  function renderWeatherModal() {
    if (!el.weatherModalBody) return;
    const w = state.weather;
    const cityLabel = state.cityMeta?.rotulo || state.cityMeta?.nome || "";
    if (el.weatherModalTitle) el.weatherModalTitle.textContent = `Tempo em ${cityLabel}`;
    if (!w) {
      el.weatherModalBody.innerHTML = `<p class="status-modal__loading">Previsão indisponível para esta cidade no momento.</p>`;
      return;
    }

    const diario = w.previsao?.diario || [];
    const periodos = w.previsao?.periodos || [];
    const todayStr = diario[0]?.data || new Date().toISOString().slice(0, 10);
    if (el.weatherModalSub) {
      el.weatherModalSub.textContent = w.previsao?.gerado_em
        ? `Previsão de ${new Date(w.previsao.gerado_em).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })} · atualizada a cada 6 horas · tempo atual ao vivo`
        : "Previsão e tempo atual ao vivo";
    }

    let nowHtml = "";
    if (w.atual) {
      const d = describeWeatherCode(w.atual.weather_code, w.atual.dia);
      nowHtml = `
        <section class="wx-now" data-tone="${d.tone}">
          <span class="wx-now__ico">${WX_ICONS[d.icon] || WX_ICONS.nuvem}</span>
          <div class="wx-now__main">
            <strong class="wx-now__temp">${wxFmt(w.atual.temperatura)}°</strong>
            <span class="wx-now__label">${escapeHtml(d.label)}</span>
            <span class="wx-now__feels">Sensação de ${wxFmt(w.atual.sensacao)}°</span>
          </div>
          <dl class="wx-now__grid">
            <div><dt>Umidade</dt><dd>${wxFmt(w.atual.umidade, "%")}</dd></div>
            <div><dt>Vento</dt><dd>${wxFmt(w.atual.vento_kmh, " km/h")}</dd></div>
            <div><dt>Pressão</dt><dd>${wxFmt(w.atual.pressao_hpa, " hPa")}</dd></div>
            <div><dt>Chuva agora</dt><dd>${wxFmt(w.atual.precipitacao_mm, " mm")}</dd></div>
          </dl>
        </section>
      `;
    }

    const alerts = getActiveInmetAlerts();
    const alertsHtml = alerts.length
      ? `
        <section class="wx-alerts">
          <div class="wx-section-head">
            <h4>Avisos do INMET vigentes</h4>
            <button type="button" class="wx-link" id="wxShowClimaBtn">Ver no mapa</button>
          </div>
          ${alerts
            .slice(0, 4)
            .map((a) => {
              const meta = getTypeMeta("clima", a.tipo);
              const until = a.dataFim ? a.dataFim.split("-").reverse().slice(0, 2).join("/") : "";
              return `
                <div class="wx-alert">
                  <span class="wx-alert__ico" style="background:${meta.color}">${meta.icon}</span>
                  <span class="wx-alert__txt"><strong>${escapeHtml(a.titulo)}</strong>${until ? `<small>até ${escapeHtml(until)}</small>` : ""}</span>
                </div>
              `;
            })
            .join("")}
        </section>
      `
      : "";

    const periodsHtml = periodos.length
      ? `
        <section>
          <h4 class="wx-h">Próximas 48 horas</h4>
          <div class="wx-periods">
            ${periodos
              .map((p) => {
                const d = describeWeatherCode(p.weather_code, p.periodo !== "noite" && p.periodo !== "madrugada");
                return `
                  <div class="wx-period" title="${escapeHtml(d.label)}">
                    <span class="wx-period__when">${escapeHtml(wxDayLabel(p.data, todayStr))}<small>${escapeHtml(WX_PERIOD_LABELS[p.periodo] || p.periodo)}</small></span>
                    <span class="wx-period__ico" data-tone="${d.tone}">${WX_ICONS[d.icon] || WX_ICONS.nuvem}</span>
                    <span class="wx-period__temp">${wxFmt(p.temp_max)}° <small>${wxFmt(p.temp_min)}°</small></span>
                    <span class="wx-rain">${WX_DROP}${wxFmt(p.chance_chuva, "%")}</span>
                  </div>
                `;
              })
              .join("")}
          </div>
        </section>
      `
      : "";

    const mins = diario.map((d) => d.temp_min).filter((v) => Number.isFinite(v));
    const maxs = diario.map((d) => d.temp_max).filter((v) => Number.isFinite(v));
    const lo = mins.length ? Math.min(...mins) : 0;
    const hi = maxs.length ? Math.max(...maxs) : 1;
    const span = Math.max(1, hi - lo);
    const daysHtml = diario.length
      ? `
        <section>
          <h4 class="wx-h">Próximos dias</h4>
          <div class="wx-days">
            ${diario
              .map((d) => {
                const desc = describeWeatherCode(d.weather_code, true);
                const left = Number.isFinite(d.temp_min) ? ((d.temp_min - lo) / span) * 100 : 0;
                const width = Number.isFinite(d.temp_max) && Number.isFinite(d.temp_min) ? Math.max(4, ((d.temp_max - d.temp_min) / span) * 100) : 0;
                const mm = Number(d.precipitacao_mm) > 0 ? ` · ${wxFmt(Math.round(Number(d.precipitacao_mm) * 10) / 10, " mm")}` : "";
                return `
                  <div class="wx-day">
                    <span class="wx-day__name">${escapeHtml(wxDayLabel(d.data, todayStr))}</span>
                    <span class="wx-day__ico" data-tone="${desc.tone}" title="${escapeHtml(desc.label)}">${WX_ICONS[desc.icon] || WX_ICONS.nuvem}</span>
                    <span class="wx-rain">${WX_DROP}${wxFmt(d.chance_chuva, "%")}<small>${mm}</small></span>
                    <span class="wx-day__min">${wxFmt(d.temp_min)}°</span>
                    <span class="wx-day__bar"><span style="left:${left.toFixed(1)}%;width:${width.toFixed(1)}%"></span></span>
                    <span class="wx-day__max">${wxFmt(d.temp_max)}°</span>
                  </div>
                `;
              })
              .join("")}
          </div>
        </section>
      `
      : "";

    const attr = w.atribuicao || { texto: "Dados meteorológicos: Open-Meteo.com", url: "https://open-meteo.com/", licenca: "CC BY 4.0" };
    el.weatherModalBody.innerHTML = `
      ${nowHtml}
      ${alertsHtml}
      ${periodsHtml}
      ${daysHtml}
      <p class="wx-attr">${escapeHtml(attr.texto.replace("Open-Meteo.com", ""))}<a href="${escapeHtml(attr.url)}" target="_blank" rel="noopener noreferrer">Open-Meteo.com</a> (${escapeHtml(attr.licenca)}) · Avisos: INMET</p>
    `;

    document.getElementById("wxShowClimaBtn")?.addEventListener("click", () => {
      closeWeatherModal();
      setActiveDomain("clima");
      if (!isDesktop()) switchMobileTab("mapa");
    });
  }

  function openWeatherModal() {
    if (!el.weatherModal) return;
    el.weatherModal.hidden = false;
    trackEvent("open_weather", { city_slug: state.currentCitySlug || "" });
    renderWeatherModal();
  }

  function closeWeatherModal() {
    if (!el.weatherModal) return;
    el.weatherModal.hidden = true;
  }

  // Legenda minimalista horizontal ao lado de "Enquadrar"
  function legendPin(color, icon, extraCls = "") {
    const dom = getActiveDomain();
    return `<span class="radar-pin radar-pin--sample ${dom.pinCls} ${extraCls}" style="background:${color}" aria-hidden="true">${icon}</span>`;
  }

  function legendRow(sample, title, tooltip, count) {
    return `
      <li class="map-legend__row" title="${escapeHtml(tooltip)}">
        <span class="map-legend__sample">${sample}</span>
        <strong>${escapeHtml(title)}</strong>
        <span class="map-legend__cnt">${count}</span>
      </li>`;
  }

  function renderMapLegend() {
    if (!el.mapLegend) return;
    if (!el.mapLegend.dataset.bound) {
      el.mapLegend.dataset.bound = "1";
      L.DomEvent.disableClickPropagation(el.mapLegend);
      L.DomEvent.disableScrollPropagation(el.mapLegend);
    }
    if (state.cityMeta?.overview || !state.showPointsLayer) {
      el.mapLegend.hidden = true;
      return;
    }

    const dom = getActiveDomain();
    const isJob = dom.kind === "empregos";
    const prec = { rua: 0, bairro: 0 };
    let cityCardCount = 0;
    const todayIso = new Date().toISOString().slice(0, 10);
    for (const it of getReportItems({ ignoreBairro: true })) {
      if (isCityWideClimateAlert(it)) {
        if ((it.dataFim || it.data || "") >= todayIso) cityCardCount++;
        continue;
      }
      if (isCityLevelOnly(it)) {
        cityCardCount++;
        continue;
      }
      prec[it.precisao === "rua" ? "rua" : "bairro"]++;
    }
    el.mapLegend.hidden = false;
    el.mapLegend.innerHTML = `
      <span class="map-legend__label">Legenda</span>
      <ul class="map-legend__list">
        ${legendRow(legendPin(dom.color, dom.icon), isJob ? "Empresa" : "Local exato", isJob ? "Endereço físico da empresa contratante" : "Rua, endereço ou local citado na notícia", prec.rua)}
        ${legendRow(legendPin(dom.color, dom.icon, "radar-pin--approx"), "Bairro", isJob ? "Bairro citado na vaga" : "Ponto aproximado no bairro citado", prec.bairro)}
        ${
          cityCardCount > 0 && !state.cityMeta?.national
            ? `<li class="map-legend__row">
                <button type="button" class="map-legend__card-btn" id="legendCityCardBtn" title="Ver itens na cidade sem bairro definido no card à direita">
                  <span class="map-legend__card-dot" style="background:${dom.color}"></span>
                  <span>No card</span>
                  <span class="map-legend__cnt">${cityCardCount}</span>
                </button>
              </li>`
            : ""
        }
      </ul>`;
    document.getElementById("legendCityCardBtn")?.addEventListener("click", () => {
      if (dom.kind === "clima") state.climateCardExpanded = !state.climateCardExpanded;
      else state.cityCardExpanded = !state.cityCardExpanded;
      renderRadarMapLayers();
    });
  }

  function renderMobileTopControls() {
    const isOverview = Boolean(state.cityMeta?.overview);
    const isNational = Boolean(state.cityMeta?.national && !isOverview);
    const inUf = Boolean(isOverview && state.selectedUf && UF_META_FRONTEND[state.selectedUf]);
    const inCity = Boolean(state.cityMeta && !isOverview && !isNational);

    if (el.mobileLocationLabel) {
      if (inCity && state.selectedBairro) {
        el.mobileLocationLabel.textContent = `${state.cityMeta.nome} · ${state.selectedBairroLabel || state.selectedBairro}`;
      } else if (inCity) {
        el.mobileLocationLabel.textContent = `${state.cityMeta.nome} — ${state.cityMeta.uf}`;
      } else if (inUf) {
        el.mobileLocationLabel.textContent = `${UF_META_FRONTEND[state.selectedUf][0]} (${state.selectedUf})`;
      } else if (isNational) {
        el.mobileLocationLabel.textContent = "Brasil · Polícia Federal";
      } else {
        el.mobileLocationLabel.textContent = "Brasil · Buscar cidade ou estado…";
      }
    }

    if (el.mobileBackBtn) {
      el.mobileBackBtn.hidden = !(inCity || inUf || isNational || Boolean(state.selectedBairro));
    }

    if (el.mobileDomainStrip) {
      if (isNational) {
        el.mobileDomainStrip.hidden = true;
        el.mobileDomainStrip.innerHTML = "";
      } else {
        el.mobileDomainStrip.hidden = false;
        const countFor = isOverview
          ? (k) =>
              (state.overviewCities || [])
                .filter((c) => !state.selectedUf || String(c.uf || "").toUpperCase() === state.selectedUf)
                .reduce((s, c) => s + (Number(c?.[k]) || 0), 0)
          : (k) => filterItems(getSourceByKind(k), { kind: k, ignoreTypes: true, ignoreJobLevel: true }).length;

        el.mobileDomainStrip.innerHTML = DOMAINS.map((d) => {
          const on = d.kind === state.activeDomainTab;
          const isPending = !isOverview && state.pendingDomains.has(d.kind);
          const cnt = countFor(d.kind);
          const cntLabel = isPending ? "…" : cnt.toLocaleString("pt-BR");
          return `
            <button type="button" class="mobile-domain-chip ${on ? "is-active" : ""}" data-mobile-domain="${d.kind}" role="radio" aria-checked="${on}" style="--dom-color:${d.color}">
              <span class="mobile-domain-chip__ico">${d.icon}</span>
              <span>${escapeHtml(d.label)}</span>
              <span class="mobile-domain-chip__cnt">${cntLabel}</span>
            </button>
          `;
        }).join("");

        el.mobileDomainStrip.querySelectorAll("[data-mobile-domain]").forEach((btn) => {
          btn.addEventListener("click", () => setActiveDomain(btn.dataset.mobileDomain));
        });
        if (!el.mobileDomainStrip.dataset.bound) {
          el.mobileDomainStrip.dataset.bound = "1";
          L.DomEvent.disableClickPropagation(el.mobileDomainStrip);
        }
      }
    }
  }

  function refreshRadarViews() {
    renderWeatherPill();
    updateStatusPills();
    renderMobileTopControls();
    syncMapToggleButtons();
    renderTimeBar();
    renderLeftActiveBar();
    renderCategoryPanel();
    renderNewsFeed();
    renderLeftBairros();
    renderRadarMapLayers();
  }

  // ==================== MOBILE NAVIGATION ====================
  function switchMobileTab(tab) {
    if (tab === "bairros") {
      state.mobileTab = "relatorios";
      document.body.dataset.tab = "relatorios";
      switchLeftTab("bairros");
      document.querySelectorAll("#bottomNav [data-tab-btn]").forEach((btn) => {
        btn.classList.toggle("is-active", btn.dataset.tabBtn === "bairros");
      });
      return;
    }

    if (tab === "relatorios") {
      state.mobileTab = "relatorios";
      document.body.dataset.tab = "relatorios";
      switchLeftTab("feed");
      document.querySelectorAll("#bottomNav [data-tab-btn]").forEach((btn) => {
        btn.classList.toggle("is-active", btn.dataset.tabBtn === "relatorios");
      });
      return;
    }

    state.mobileTab = "mapa";
    document.body.dataset.tab = "mapa";
    document.querySelectorAll("#bottomNav [data-tab-btn]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.tabBtn === "mapa");
    });

    if (map) setTimeout(() => map.invalidateSize(), 160);
  }

  // ==================== CITY LOADING ====================
  async function fetchJsonSafe(url, { signal } = {}) {
    try {
      const r = await fetch(url, { cache: "no-cache", signal });
      return r.ok ? await r.json() : null;
    } catch {
      return null;
    }
  }

  function getRequestedOverviewParams() {
    if (state.timeWindow === "6h") return { days: 1, hours: 6, key: "6h", query: "days=1&hours=6" };
    if (state.timeWindow === "24h") return { days: 1, hours: 0, key: "1d", query: "days=1" };
    if (state.timeWindow === "3d") return { days: 3, hours: 0, key: "3d", query: "days=3" };
    if (state.timeWindow === "7d") return { days: 7, hours: 0, key: "7d", query: "days=7" };
    if (state.timeWindow === "30d") return { days: 30, hours: 0, key: "30d", query: "days=30" };
    return { days: 90, hours: 0, key: "90d", query: "days=90" };
  }

  async function loadCityData(slug, { silent = false, fit = true, forceOverview = false } = {}) {
    const cityObj = state.cities.find((c) => c.slug === slug) || state.cities[0];
    if (!cityObj) return;

    const seq = ++loadSeq;
    if (activeLoadAbort) {
      try { activeLoadAbort.abort(); } catch {}
    }
    const controller = new AbortController();
    activeLoadAbort = controller;
    const { signal } = controller;

    const prevSlug = state.currentCitySlug;
    const isCitySwitch = prevSlug !== cityObj.slug;

    if (isCitySwitch) {
      state.climateCardExpanded = false;
      state.cityCardExpanded = false;
      state.cityCardHighlightId = "";
      state.liveTrafficSlug = "";
      state.liveTrafficIncidents = [];
    }
    state.currentCitySlug = cityObj.slug;
    state.cityMeta = cityObj;
    document.title = cityObj.overview
      ? "RadarBR — Radar Urbano por Cidade & Bairro"
      : `RadarBR — ${cityObj.rotulo || cityObj.nome}`;

    const nextUrl = new URL(window.location.href);
    if (cityObj.overview) {
      nextUrl.searchParams.delete("cidade");
      nextUrl.searchParams.delete("bairro");
    } else {
      nextUrl.searchParams.set("cidade", cityObj.slug);
    }
    window.history.replaceState({}, "", nextUrl);

    if (!map) initMap();
    el.refreshFeedBtn.classList.add("is-spinning");

    const qSlug = encodeURIComponent(cityObj.slug);
    const ovReq = getRequestedOverviewParams();
    const reqDays = cityObj.overview
      ? ovReq.days
      : state.timeWindow === "90d" || state.timeWindow === "0"
      ? 90
      : 30;
    state.loadedWindowDays = reqDays;

    try {
      // 1. VISÃO NACIONAL (BRASIL): mapa aparece na hora + cache instantâneo + revalidação fluida
      if (cityObj.overview) {
        state.pendingDomains.clear();
        state.cityGeo = {
          slug: cityObj.slug,
          nome: cityObj.nome,
          uf: cityObj.uf,
          centro: cityObj.centro,
          zoom: cityObj.zoom,
          bairros: {},
        };
        buildOfficialPolygonIndex(state.cityGeo);
        clearLoadedCityFeeds();

        if (fit && map) {
          markProgrammaticMove(950);
          map.flyTo([NATIONAL_OVERVIEW_CITY.centro.lat, NATIONAL_OVERVIEW_CITY.centro.lng], NATIONAL_OVERVIEW_CITY.zoom, {
            duration: 0.45,
          });
        }

        const cachedOv = !forceOverview ? readSessionCache(`overview_${ovReq.key}`, 5 * 60 * 1000) : null;
        if (state.overviewLoadedKey !== ovReq.key && Array.isArray(cachedOv?.cidades) && cachedOv.cidades.length) {
          state.overviewCities = cachedOv.cidades;
          state.overviewUpdatedAt = cachedOv.atualizado_em || state.overviewUpdatedAt || "";
          state.overviewLoadedKey = ovReq.key;
        }

        const needsFetch = forceOverview || !state.overviewCities.length || state.overviewLoadedKey !== ovReq.key;
        if (needsFetch) {
          setMapLoading(true, "Carregando visão nacional…");
          refreshRadarViews();
          const ov = await fetchJsonSafe(`${API_BASE}/api/overview?${ovReq.query}`, { signal });
          if (seq !== loadSeq) return;
          if (Array.isArray(ov?.cidades)) {
            state.overviewCities = ov.cidades;
            state.overviewUpdatedAt = ov.atualizado_em || state.overviewUpdatedAt || "";
            state.overviewLoadedKey = ovReq.key;
            writeSessionCache(`overview_${ovReq.key}`, { cidades: ov.cidades, atualizado_em: state.overviewUpdatedAt });
          }
          setMapLoading(false);
        } else {
          setMapLoading(false);
        }

        refreshRadarViews();
        loadWeather(cityObj);
        loadLiveTraffic(cityObj, { force: forceOverview });
        if (!silent) showToast(`${cityObj.rotulo || cityObj.nome} atualizado`);
        return;
      }

      // 2. VISÃO NACIONAL POLÍCIA FEDERAL
      if (cityObj.national && state.usingApi) {
        state.pendingDomains.clear();
        state.cityGeo = {
          slug: cityObj.slug,
          nome: cityObj.nome,
          uf: cityObj.uf,
          centro: cityObj.centro,
          zoom: cityObj.zoom,
          bairros: {},
        };
        buildOfficialPolygonIndex(state.cityGeo);
        clearLoadedCityFeeds();
        state.activeDomainTab = "crimes";
        setMapLoading(true, "Carregando operações federais…");
        refreshRadarViews();
        if (fit) fitMapToCity(false);

        const crimesJson = await fetchJsonSafe(`${API_BASE}/api/pf?days=${reqDays}`, { signal });
        if (seq !== loadSeq) return;
        ingestCrimes(crimesJson);
        setMapLoading(false);
        refreshRadarViews();
        loadWeather(cityObj);
        loadLiveTraffic(cityObj, { force: forceOverview });
        if (!silent) showToast(`${cityObj.rotulo || cityObj.nome} atualizado`);
        return;
      }

      // 3. CIDADE: voo imediato + Fase 1 (geo + camada ativa) -> Fase 2 (demais camadas em segundo plano)
      const activeDom = getActiveDomain();
      const feedUrl = (escopo) => `${API_BASE}/api/feed?cidade=${qSlug}&escopo=${escopo}&days=${reqDays}`;
      const hasImmediateCenter =
        cityObj.centro && Number.isFinite(Number(cityObj.centro.lat)) && Number.isFinite(Number(cityObj.centro.lng));

      if (isCitySwitch) {
        trackEvent("open_city", {
          city_slug: cityObj.slug,
          city_name: cityObj.nome,
          uf: cityObj.uf || "",
        });
        clearLoadedCityFeeds();
        state.cityGeo = {
          slug: cityObj.slug,
          nome: cityObj.nome,
          uf: cityObj.uf,
          centro: cityObj.centro,
          zoom: cityObj.zoom || 12,
          bairros: {},
        };
        buildOfficialPolygonIndex(state.cityGeo);
        state.pendingDomains = new Set(DOMAINS.map((d) => d.kind));
        setMapLoading(true, `Carregando ${cityObj.nome}…`);
        clearRadarMapLayers();
        hideClimateCard();
        hideCityCard();
        refreshRadarViews();

        if (fit && map && hasImmediateCenter) {
          markProgrammaticMove(1100);
          map.flyTo([Number(cityObj.centro.lat), Number(cityObj.centro.lng)], cityObj.zoom || 12, {
            duration: 0.45,
          });
        }
      } else {
        setMapLoading(true, `Atualizando ${cityObj.nome}…`);
      }

      // Fase 1: apenas city-geo + camada ativa (2 requisições em vez de bloquear nas 7)
      const [cityGeo, activeJson] = await Promise.all([
        fetchJsonSafe(`${API_BASE}/api/city-geo?cidade=${qSlug}`, { signal }),
        fetchJsonSafe(feedUrl(activeDom.escopo), { signal }),
      ]);
      if (seq !== loadSeq) return;

      if (cityGeo) {
        state.cityGeo = cityGeo;
        buildOfficialPolygonIndex(cityGeo);
      }
      if (activeJson) {
        ingestDomainByKind(activeDom.kind, activeJson);
      }
      state.pendingDomains.delete(activeDom.kind);
      setMapLoading(false);

      if (state.selectedBairro && !state.selectedBairroLabel) {
        const match = getAllLoadedItems()
          .flatMap((x) => itemBairroEntries(x))
          .find((b) => b.key === state.selectedBairro);
        if (match) state.selectedBairroLabel = match.label;
      }

      refreshRadarViews();
      if (fit && (!isCitySwitch || !hasImmediateCenter)) {
        fitMapToCity(true);
      }
      loadWeather(cityObj); // assíncrono: não atrasa o mapa
      loadLiveTraffic(cityObj, { force: forceOverview }); // assíncrono e só busca na aba Trânsito

      // Fase 2: carrega as outras 5 camadas em segundo plano, atualizando cada pílula assim que chega
      const otherDomains = DOMAINS.filter((d) => d.kind !== activeDom.kind);
      let anySuccess = Boolean(activeJson);
      const phase2Promises = otherDomains.map((dom) =>
        fetchJsonSafe(feedUrl(dom.escopo), { signal }).then((json) => {
          if (seq !== loadSeq) return;
          if (json) {
            anySuccess = true;
            ingestDomainByKind(dom.kind, json);
          }
          state.pendingDomains.delete(dom.kind);
          if (state.activeDomainTab === dom.kind) {
            refreshRadarViews();
          } else {
            renderCategoryPanel();
            updateStatusPills();
            renderMobileTopControls();
          }
        })
      );

      Promise.all(phase2Promises).then(() => {
        if (seq !== loadSeq) return;
        if (!anySuccess && !cityGeo) {
          if (el.feedStatusText) el.feedStatusText.textContent = "Sem conexão com o banco";
          showToast("Não foi possível carregar os dados agora. Tente de novo em instantes.");
        }
      });

      // Se abriu direto numa cidade (ex.: link ?cidade=), carrega os vizinhos em segundo plano
      if (!state.overviewCities.length && state.usingApi) {
        const bgOv = getRequestedOverviewParams();
        fetchJsonSafe(`${API_BASE}/api/overview?${bgOv.query}`).then((ov) => {
          if (Array.isArray(ov?.cidades) && ov.cidades.length) {
            state.overviewCities = ov.cidades;
            state.overviewUpdatedAt = ov.atualizado_em || state.overviewUpdatedAt || "";
            state.overviewLoadedKey = bgOv.key;
            writeSessionCache(`overview_${bgOv.key}`, { cidades: ov.cidades, atualizado_em: state.overviewUpdatedAt });
            if (state.cityMeta && !state.cityMeta.overview && !state.cityMeta.national) {
              renderNationalOverviewLayer({ excludeSlug: state.currentCitySlug });
            }
          }
        });
      }

      if (!silent) showToast(`${cityObj.rotulo || cityObj.nome} atualizado`);
    } finally {
      if (seq === loadSeq) {
        setTimeout(() => el.refreshFeedBtn.classList.remove("is-spinning"), 240);
      }
    }
  }

  function bindEvents() {
    if (el.brandLink) {
      el.brandLink.addEventListener("click", (e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        selectUf("", { fly: true });
      });
    }

    if (el.mobileBackBtn) {
      el.mobileBackBtn.addEventListener("click", () => {
        if (state.selectedBairro) {
          selectBairro("", "", { fly: true });
          return;
        }
        if (state.cityMeta && !state.cityMeta.overview && !state.cityMeta.national) {
          const uf = String(state.cityMeta.uf || "").toUpperCase();
          selectUf(UF_META_FRONTEND[uf] ? uf : "", { fly: true });
          return;
        }
        selectUf("", { fly: true });
      });
    }

    if (el.mobileLocationBtn) {
      el.mobileLocationBtn.addEventListener("click", () => {
        if (!isDesktop() && state.mobileTab === "mapa") {
          switchMobileTab("relatorios");
        }
        setTimeout(() => {
          if (el.reportSearchInput) {
            el.reportSearchInput.focus();
            ensureSearchTotals();
            renderSearchSuggest();
          }
        }, 60);
      });
    }

    el.refreshFeedBtn.addEventListener("click", () => {
      loadCityData(state.currentCitySlug, { silent: false, fit: false, forceOverview: true });
    });

    // Unified search box inside left sidebar: filtra o feed e sugere cidades/bairros
    el.reportSearchInput.addEventListener("input", () => {
      state.query = el.reportSearchInput.value;
      el.clearReportSearchBtn.hidden = !state.query;
      refreshRadarViews();
      search.highlighted = 0;
      renderSearchSuggest();
      scheduleRemoteCitySearch();
    });
    el.reportSearchInput.addEventListener("focus", () => {
      ensureSearchTotals();
      renderSearchSuggest();
    });
    el.reportSearchInput.addEventListener("keydown", (e) => {
      const selectable = search.options.filter((o) => o.type);
      if (e.key === "ArrowDown" && selectable.length) {
        e.preventDefault();
        if (!search.open) renderSearchSuggest();
        search.highlighted = Math.min(search.highlighted + 1, selectable.length - 1);
        renderSearchSuggest();
      } else if (e.key === "ArrowUp" && selectable.length) {
        e.preventDefault();
        search.highlighted = Math.max(search.highlighted - 1, 0);
        renderSearchSuggest();
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (search.open && selectable[search.highlighted]) chooseSuggestion(selectable[search.highlighted]);
        else closeSearchSuggest();
      } else if (e.key === "Escape") {
        closeSearchSuggest();
      }
    });
    document.addEventListener("click", (e) => {
      if (search.open && el.unifiedSearch && !el.unifiedSearch.contains(e.target)) closeSearchSuggest();
    });
    el.clearReportSearchBtn.addEventListener("click", () => {
      clearSearchQuery();
      refreshRadarViews();
      search.highlighted = 0;
      el.reportSearchInput.focus();
      renderSearchSuggest();
    });

    el.dateFromInput.addEventListener("change", (e) => {
      state.dateFrom = e.target.value;
      state.timeWindow = "custom";
      refreshRadarViews();
    });
    el.dateToInput.addEventListener("change", (e) => {
      state.dateTo = e.target.value;
      state.timeWindow = "custom";
      refreshRadarViews();
    });

    // Left tabs (Ocorrências / Bairros)
    document.querySelectorAll("[data-left-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchLeftTab(btn.dataset.leftTab));
    });

    // Collapse / Reopen docked left sidebar on desktop
    el.collapseLeftPanelBtn.addEventListener("click", () => {
      state.leftPanelCollapsed = true;
      try { localStorage.setItem("radarbr_left_collapsed", "1"); } catch {}
      applyPanelLayoutState();
    });
    el.openLeftPanelBtn.addEventListener("click", () => {
      state.leftPanelCollapsed = false;
      try { localStorage.setItem("radarbr_left_collapsed", "0"); } catch {}
      applyPanelLayoutState();
    });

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

    // Map layer toggles (Pontos | Bairros)
    if (el.togglePointsBtn) {
      el.togglePointsBtn.addEventListener("click", () => {
        state.showPointsLayer = !state.showPointsLayer;
        syncMapToggleButtons();
        renderRadarMapLayers();
      });
    }
    if (el.toggleBairrosBtn) {
      el.toggleBairrosBtn.addEventListener("click", () => {
        state.showBairrosLayer = !state.showBairrosLayer;
        trackEvent("toggle_bairros_layer", {
          city_slug: state.currentCitySlug || "",
          enabled: state.showBairrosLayer,
        });
        try { localStorage.setItem("radarbr_bairros_layer", state.showBairrosLayer ? "1" : "0"); } catch {}
        syncMapToggleButtons();
        renderNeighborhoodMapLayers();
      });
    }
    if (el.toggleLiveTrafficBtn) {
      el.toggleLiveTrafficBtn.addEventListener("click", () => {
        state.showLiveTrafficLayer = !state.showLiveTrafficLayer;
        try { localStorage.setItem("radarbr_live_traffic", state.showLiveTrafficLayer ? "1" : "0"); } catch {}
        syncMapToggleButtons();
        renderLiveTrafficLayer();
      });
    }

    // Status modal
    if (el.feedStatus) el.feedStatus.addEventListener("click", openStatusModal);
    if (el.mobileStatusStrip) el.mobileStatusStrip.addEventListener("click", openStatusModal);
    if (el.statusModalClose) el.statusModalClose.addEventListener("click", closeStatusModal);
    if (el.statusModalBackdrop) el.statusModalBackdrop.addEventListener("click", closeStatusModal);
    if (el.statusModalRefresh) el.statusModalRefresh.addEventListener("click", () => loadRadarStatus(true));

    // Tempo (widget + painel)
    if (el.weatherPill) el.weatherPill.addEventListener("click", openWeatherModal);
    if (el.weatherModalClose) el.weatherModalClose.addEventListener("click", closeWeatherModal);
    if (el.weatherModalBackdrop) el.weatherModalBackdrop.addEventListener("click", closeWeatherModal);

    // Analytics: rastreia cliques em links externos (vagas, matérias, Google Maps, Street View, Waze)
    document.addEventListener("click", (e) => {
      const link = e.target.closest(
        "a.news-row__ext, a.map-climate-item__link, a.job-company-popup__link, .event-popup__source a, a.map-ext-link, a.waze-link"
      );
      if (!link) return;
      const linkType = link.classList.contains("waze-link")
        ? "waze"
        : link.classList.contains("map-ext-link--street")
        ? "street_view"
        : link.classList.contains("map-ext-link--maps")
        ? "google_maps"
        : state.activeDomainTab === "empregos"
        ? "job"
        : "news";
      trackEvent("click_outbound", {
        link_type: linkType,
        layer: state.activeDomainTab,
        city_slug: state.currentCitySlug || "brasil",
      });
    });

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (el.statusModal && !el.statusModal.hidden) {
          closeStatusModal();
        }
        if (el.weatherModal && !el.weatherModal.hidden) {
          closeWeatherModal();
        }
      }
    });

    window.addEventListener("resize", () => {
      if (map) map.invalidateSize();
    });
  }

  async function init() {
    try {
      state.leftPanelCollapsed = localStorage.getItem("radarbr_left_collapsed") === "1";
      state.showBairrosLayer = localStorage.getItem("radarbr_bairros_layer") === "1";
      state.showLiveTrafficLayer = localStorage.getItem("radarbr_live_traffic") !== "0";
    } catch {
      state.leftPanelCollapsed = false;
      state.showBairrosLayer = false;
      state.showLiveTrafficLayer = true;
    }

    const requestedBairro = normalizeText(URL_PARAMS.get("bairro") || "");
    if (requestedBairro) state.selectedBairro = requestedBairro;

    state.categoriesCollapsed = !isDesktop();
    applyPanelLayoutState();
    switchLeftTab("feed");
    bindEvents();

    // 1. Inicializa o mapa IMEDIATAMENTE (tiles do Brasil começam a renderizar no frame 0, sem tela branca)
    const requestedSlug = (URL_PARAMS.get("cidade") || "").trim().toLowerCase();
    const initialOv = getRequestedOverviewParams();
    const cachedCities = readSessionCache("cities", 30 * 60 * 1000);
    const cachedOverview = readSessionCache(`overview_${initialOv.key}`, 5 * 60 * 1000);

    state.cities = Array.isArray(cachedCities) && cachedCities.length
      ? sortCitiesByPopulation([NATIONAL_OVERVIEW_CITY, NATIONAL_PF_CITY, ...cachedCities])
      : [NATIONAL_OVERVIEW_CITY, NATIONAL_PF_CITY];
    state.cityMeta = NATIONAL_OVERVIEW_CITY;
    initMap();

    const hasCachedOverview = !requestedSlug && Array.isArray(cachedOverview?.cidades) && cachedOverview.cidades.length > 0;
    if (hasCachedOverview) {
      state.overviewCities = cachedOverview.cidades;
      state.overviewUpdatedAt = cachedOverview.atualizado_em || "";
      state.overviewLoadedKey = initialOv.key;
      refreshRadarViews();
    } else {
      setMapLoading(true, requestedSlug ? "Carregando cidade…" : "Carregando visão nacional…");
      refreshRadarViews();
    }

    try {
      // 2. Dispara /api/cities e /api/overview EM PARALELO (em vez de esperar uma pela outra)
      const citiesPromise = fetchJsonSafe(`${API_BASE}/api/cities`);
      const overviewPromise = !requestedSlug
        ? fetchJsonSafe(`${API_BASE}/api/overview?${initialOv.query}`).then((ov) => {
            if (Array.isArray(ov?.cidades) && ov.cidades.length) {
              state.overviewCities = ov.cidades;
              state.overviewUpdatedAt = ov.atualizado_em || state.overviewUpdatedAt || "";
              state.overviewLoadedKey = initialOv.key;
              writeSessionCache(`overview_${initialOv.key}`, {
                cidades: ov.cidades,
                atualizado_em: state.overviewUpdatedAt,
              });
              // Pinta os anéis nacionais assim que o overview chega, mesmo antes de /api/cities terminar!
              if (state.cityMeta?.overview) {
                setMapLoading(false);
                refreshRadarViews();
              }
            }
            return ov;
          })
        : Promise.resolve(null);

      const [registry] = await Promise.all([citiesPromise, overviewPromise]);
      state.usingApi = Boolean(registry && Array.isArray(registry.cidades) && registry.cidades.length);
      if (!state.usingApi) throw new Error("Não foi possível conectar ao banco de dados. Recarregue a página em instantes.");
      const localCities = (registry.cidades || []).filter((c) => c && c.ativa !== false);
      if (!localCities.length) throw new Error("Nenhuma cidade ativa encontrada");
      writeSessionCache("cities", localCities);
      state.cities = sortCitiesByPopulation([NATIONAL_OVERVIEW_CITY, NATIONAL_PF_CITY, ...localCities]);

      if (requestedSlug && !state.cities.some((c) => c.slug === requestedSlug)) {
        const probe = await fetchJsonSafe(
          `${API_BASE}/api/cities?q=${encodeURIComponent(requestedSlug.replace(/-/g, " ").replace(/\s+[a-z]{2}$/, ""))}&limit=20`
        );
        const found = (probe?.cidades || []).find((c) => c.slug === requestedSlug);
        if (found) state.cities = sortCitiesByPopulation([...state.cities, found]);
      }
      const initialSlug =
        requestedSlug && state.cities.some((c) => c.slug === requestedSlug)
          ? requestedSlug
          : NATIONAL_OVERVIEW_CITY.slug;

      if (initialSlug === NATIONAL_OVERVIEW_CITY.slug && state.overviewCities.length && state.overviewLoadedKey === initialOv.key) {
        setMapLoading(false);
        refreshRadarViews();
      } else {
        await loadCityData(initialSlug, { silent: true, fit: true });
      }

      setInterval(() => {
        if (!document.hidden) {
          loadCityData(state.currentCitySlug, { silent: true, fit: false, forceOverview: true });
        }
      }, AUTO_REFRESH_MS);
    } catch (err) {
      console.error(err);
      setMapLoading(false);
      if (el.feedStatusText) el.feedStatusText.textContent = "Erro ao carregar dados";
      showToast(err.message);
    }
  }

  init();
})();
