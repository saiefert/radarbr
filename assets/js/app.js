/* RadarBR — Multi-City Real-Time Crime, Events & Traffic Radar (Todos / Crimes / Eventos / Trânsito) */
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

  const NATIONAL_PF_CITY = {
    slug: "brasil-pf",
    nome: "Brasil",
    uf: "BR",
    regiao: "nacional",
    rotulo: "Brasil — Polícia Federal / PRF",
    capital: false,
    national: true,
    centro: { lat: -14.235, lng: -51.9253 },
    zoom: 4,
    ativa: true,
  };

  const UI_ICONS = {
    shieldAlert: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l7.5 3v5.5c0 4.8-3.2 8.7-7.5 9.8-4.3-1.1-7.5-5-7.5-9.8V6L12 3z"/><path d="M12 8.5v4.5"/><circle cx="12" cy="16.2" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    sparkle: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l2.2 6.2L20.5 11l-6.3 1.8L12 19l-2.2-6.2L3.5 11l6.3-1.8L12 3z" fill="currentColor" fill-opacity="0.2"/></svg>`,
    trafficAlert: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3L21 12L12 21L3 12L12 3z"/><path d="M12 8.2v4.3"/><circle cx="12" cy="15.8" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    radar: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><path d="M12 12l6.2-6.2"/><circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none"/></svg>`,
  };

  // CrimeReports-style catalog (15 categories)
  const CRIME_TYPES = {
    homicidio: {
      id: "homicidio", label: "Homicídio / Letal", short: "Homicídio, latrocínio, feminicídio", color: "#991b1b",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19.8 4.2C19.8 8.6 17.4 12.2 12.6 16.2L9.4 13L19.8 4.2z" fill="currentColor"/><path d="M8 11.8l5.8 5.8" stroke-width="2.1"/><path d="M10.2 15.2L5.5 19.9" stroke-width="3.2"/></svg>`,
    },
    roubo: {
      id: "roubo", label: "Roubo / Assalto", short: "Assalto, mão armada, arrastão", color: "#dc2626",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 11c0-3.5 3.4-6 8-6s8 2.5 8 6v2.2c0 3.2-3.4 5.8-8 5.8s-8-2.6-8-5.8V11z"/><path d="M4.5 11.5h15v2.2c0 .6-.5 1.1-1.1 1.1h-3.3c-.9 0-1.5-.5-2-1.2l-1.1-1.4-1.1 1.4c-.5.7-1.1 1.2-2 1.2H5.6c-.6 0-1.1-.5-1.1-1.1v-2.2z" fill="currentColor" fill-opacity="0.3"/><circle cx="8.8" cy="12.6" r="1" fill="currentColor" stroke="none"/><circle cx="15.2" cy="12.6" r="1" fill="currentColor" stroke="none"/></svg>`,
    },
    furto: {
      id: "furto", label: "Furto", short: "Celular, bike, comércio, fios", color: "#d97706",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="14.5" cy="5.5" r="2"/><path d="M12.5 9.5l-3 2.5-2.5-.5"/><path d="M12.5 9.5l3 2 2.5-1"/><path d="M12.5 9.5l-1.5 5 3.5 2.5-.5 3.5"/><path d="M11 14.5l-3.5 2.5-2 3"/><path d="M4.5 9.5c0-1 .8-1.8 1.8-1.8h1.4c1 0 1.8.8 1.8 1.8v2.2a2.5 2.5 0 0 1-5 0V9.5z" fill="currentColor" fill-opacity="0.28"/></svg>`,
    },
    invasao: {
      id: "invasao", label: "Invasão / Arromb.", short: "Arrombamento, invasão domiciliar", color: "#b45309",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 11L12 4l8.5 7"/><path d="M5.5 10.5V20h13v-9.5"/><path d="M9.5 20v-7.5l4.8-1.4V20" fill="currentColor" fill-opacity="0.28"/><circle cx="12.6" cy="15.8" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    },
    veiculo: {
      id: "veiculo", label: "Veículo (Furto/Roubo)", short: "Carro, moto, caminhonete", color: "#ca8a04",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 13.5l1.6-4.4A2 2 0 0 1 7 7.8h6.2"/><path d="M3.5 13.5h17v4h-2v-1.3H5.5v1.3h-2v-4z"/><path d="M20.5 13.5l-1.1-3"/><circle cx="7" cy="13.5" r="1.2" fill="currentColor" stroke="none"/><circle cx="17" cy="13.5" r="1.2" fill="currentColor" stroke="none"/><path d="M18.5 4v4"/><circle cx="18.5" cy="10.2" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    },
    trafico: {
      id: "trafico", label: "Tráfico / Drogas", short: "Entorpecentes, ponto de tráfico", color: "#7c3aed",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.5 6.5l7 7a4.2 4.2 0 1 1-6 6l-7-7a4.2 4.2 0 1 1 6-6z"/><path d="M8.5 15.5l7-7"/><path d="M11.5 18.5a4.2 4.2 0 0 0 6-6l-2-2-6 6 2 2z" fill="currentColor" fill-opacity="0.3"/></svg>`,
    },
    agressao: {
      id: "agressao", label: "Agressão / Violência", short: "Lesão corporal, briga, ameaça", color: "#ea580c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 11.5V8.3a1.5 1.5 0 0 1 3 0V11M9 11V7a1.5 1.5 0 0 1 3 0v4M12 11V7.3a1.5 1.5 0 0 1 3 0V11M15 11V8.5a1.5 1.5 0 0 1 3 0v5c0 2.9-1.9 5-4.8 5.4V21H8.8v-2.2C6.9 18 6 16.3 6 14.3v-2.8z" fill="currentColor" fill-opacity="0.22"/><path d="M6 11.5h6.5a1.5 1.5 0 0 1 0 3H9.2"/></svg>`,
    },
    violencia_domestica: {
      id: "violencia_domestica", label: "Violência Doméstica", short: "Maria da Penha, medida protetiva", color: "#e11d48",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 11L12 4l8.5 7"/><path d="M6 10.5V20h12v-9.5"/><path d="M12 10.5v4"/><circle cx="12" cy="17.2" r="1" fill="currentColor" stroke="none"/></svg>`,
    },
    violencia_sexual: {
      id: "violencia_sexual", label: "Crime Sexual", short: "Estupro, importunação, assédio", color: "#9d174d",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l7.5 3v5.5c0 4.8-3.2 8.7-7.5 9.8-4.3-1.1-7.5-5-7.5-9.8V6L12 3z"/><path d="M9.2 9.2l5.6 5.6M14.8 9.2l-5.6 5.6"/></svg>`,
    },
    arma: {
      id: "arma", label: "Arma / Disparo", short: "Tiroteio, disparo, porte ilegal", color: "#be123c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.8 7.5h16.4a.8.8 0 0 1 .8.8v2.7a.8.8 0 0 1-.8.8h-9.7l-1.8 6.9a1 1 0 0 1-1 .8H4.9a.9.9 0 0 1-.9-1.1L5.6 12H3.8a.8.8 0 0 1-.8-.8V8.3a.8.8 0 0 1 .8-.8z" fill="currentColor"/><path d="M10.2 11.8h4.5a1.2 1.2 0 0 1 1.1 1.6l-.5 1.4a1.2 1.2 0 0 1-1.1.8H9.6"/><path d="M12.7 12l-.6 2"/><path d="M19.2 7.5V6.2M4.4 7.5L3.2 6.3"/></svg>`,
    },
    incendio: {
      id: "incendio", label: "Incêndio Criminoso", short: "Fogo criminoso, explosivo", color: "#c2410c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12.5 3.5c.8 3.2-1.8 4.8-1.8 7 0 1.2.9 2 2 2 1.5 0 2.3-1.3 2.5-3 2 1.8 3.3 4.1 3.3 6.5a6.5 6.5 0 1 1-13 0c0-3.2 2-5.6 4.2-7.8 1-1 2.1-2.5 2.8-4.7z" fill="currentColor" fill-opacity="0.25"/></svg>`,
    },
    vandalismo: {
      id: "vandalismo", label: "Vandalismo / Dano", short: "Depredação, pichação, dano", color: "#475569",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="7.5" y="9" width="9" height="11.5" rx="1.8"/><path d="M9.5 9V6.8a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1V9"/><path d="M12 5.8V4.2M15.5 4.5l2-1M16.5 7h2"/></svg>`,
    },
    estelionato: {
      id: "estelionato", label: "Estelionato / Golpe", short: "Golpe presencial, fraude, extorsão", color: "#0369a1",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3.5" y="6" width="17" height="12" rx="2.2"/><path d="M3.5 10.2h17"/><path d="M14.2 13.3l2.6 2.6M16.8 13.3l-2.6 2.6"/></svg>`,
    },
    operacao_policial: {
      id: "operacao_policial", label: "Operação / Prisão", short: "Mandado, flagrante, receptação", color: "#1d4ed8",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="7.5" cy="14.5" r="3.8"/><circle cx="16.5" cy="14.5" r="3.8"/><path d="M9.6 11.3l1.2-2.8a1.4 1.4 0 0 1 2.4 0l1.2 2.8"/><path d="M11 8.5h2"/></svg>`,
    },
    outro: {
      id: "outro", label: "Outra Ocorrência", short: "Outros registros policiais", color: "#334155",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4L3.5 19h17L12 4z" fill="currentColor" fill-opacity="0.2"/><path d="M12 10v4.2"/><circle cx="12" cy="16.8" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    },
  };

  // Traffic accidents catalog (10 road-warning sign icons)
  const TRAFFIC_TYPES = {
    fatal: {
      id: "fatal", label: "Acidente Fatal", short: "Acidente com óbito / vítima fatal", color: "#991b1b",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4.5v15M7 9.5h10"/></svg>`,
    },
    atropelamento: {
      id: "atropelamento", label: "Atropelamento", short: "Pedestre atropelado na via", color: "#dc2626",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="5.5" r="2"/><path d="M12 8.5l-1 5.5-3 4.5M11 14l4.5 1.5 2 3M8.5 11l3.5-1.5 3.5 1.5"/></svg>`,
    },
    moto: {
      id: "moto", label: "Acidente de Moto", short: "Queda ou colisão com motocicleta", color: "#ea580c",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="6.2" cy="16.5" r="2.8"/><circle cx="17.8" cy="16.5" r="2.8"/><path d="M9 16.5h4.2l2.3-5.2h-4l-1.5 3H8M14.2 7.5h3l1.3 3.8"/></svg>`,
    },
    colisao: {
      id: "colisao", label: "Colisão / Batida", short: "Batida entre veículos, cruzamento", color: "#d97706",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 15l1.3-3.8a1.6 1.6 0 0 1 1.5-1.1h4.2l1.2 2.4H3.5v3.5h1.5v-1h5.8"/><path d="M20.5 15l-1.3-3.8a1.6 1.6 0 0 0-1.5-1.1h-3.2l-.8 2.4h6.8v3.5h-1.5v-1h-4.8"/><path d="M12 4.5v3M9.5 6l1.5 1.8M14.5 6L13 7.8"/></svg>`,
    },
    capotamento: {
      id: "capotamento", label: "Capotamento / Tomb.", short: "Veículo capotado ou saída de pista", color: "#b45309",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5.5 14.5l1.5-3.5a2 2 0 0 1 1.8-1.2h6.4a2 2 0 0 1 1.8 1.2l1.5 3.5H5.5z" transform="rotate(180 12 13)"/><path d="M18.5 7.5A7.5 7.5 0 0 0 6 7.5"/><path d="M16 4.8l2.8 2.7-3.2.8"/></svg>`,
    },
    ciclista: {
      id: "ciclista", label: "Ciclista / Bike", short: "Bicicleta, bike elétrica, ciclovia", color: "#0d9488",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="6.2" cy="16.2" r="3"/><circle cx="17.8" cy="16.2" r="3"/><path d="M6.2 16.2L10.3 9.5h4l3.5 6.7M10.3 9.5l1.7 6.7H6.2M9.2 7h2.8M14.3 9.5l1.1-2.5H18"/></svg>`,
    },
    onibus_caminhao: {
      id: "onibus_caminhao", label: "Ônibus / Caminhão", short: "Veículo pesado, carreta, ônibus", color: "#0369a1",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="7" width="11.5" height="9" rx="1.5"/><path d="M14.5 10h3.8l2.2 2.8V16h-6v-6z"/><circle cx="7" cy="17.2" r="1.7"/><circle cx="17.5" cy="17.2" r="1.7"/></svg>`,
    },
    embriaguez: {
      id: "embriaguez", label: "Embriaguez / Perigo", short: "Bafômetro, racha, fuga do local", color: "#7c3aed",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="7.5"/><circle cx="12" cy="12" r="2"/><path d="M5 11h5M14 11h5M12 14v5.5"/><path d="M4.5 4.5l15 15"/></svg>`,
    },
    rodovia: {
      id: "rodovia", label: "Rodovia / Trevo", short: "Rodovia, trevo, anel viário", color: "#475569",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 20L10 4M17 20L14 4M12 6.5v2.5M12 12v2.5M12 17.5V20"/></svg>`,
    },
    outro: {
      id: "outro", label: "Outro Acidente", short: "Pane/incêndio, carga, animal na via", color: "#ca8a04",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4.5L3.8 19h16.4L12 4.5z" fill="currentColor" fill-opacity="0.22"/><path d="M12 10v4"/><circle cx="12" cy="16.5" r="0.9" fill="currentColor" stroke="none"/></svg>`,
    },
  };

  // Cultural, Sports & Attractions catalog (8 categories)
  const EVENT_TYPES = {
    show_musica: {
      id: "show_musica", label: "Shows & Música", short: "Shows, música ao vivo, festivais", color: "#059669",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/></svg>`,
    },
    teatro_standup: {
      id: "teatro_standup", label: "Teatro & Stand-up", short: "Teatro, comédia, espetáculos", color: "#7c3aed",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v5a8 8 0 0 1-16 0V6z"/><circle cx="9" cy="9.5" r="1" fill="currentColor" stroke="none"/><circle cx="15" cy="9.5" r="1" fill="currentColor" stroke="none"/><path d="M9 13.5c1 1.2 5 1.2 6 0"/></svg>`,
    },
    esporte_corrida: {
      id: "esporte_corrida", label: "Corrida & Esportes", short: "Corrida de rua, pedal, torneios", color: "#0284c7",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="15" cy="5" r="2"/><path d="M9 11l3-2 3 2 3-1"/><path d="M12 9l-2 6 4 2 1 4"/><path d="M10 15l-4 3"/></svg>`,
    },
    festival_feira: {
      id: "festival_feira", label: "Festivais & Feiras", short: "Festas sazonais, gastronomia, feiras", color: "#15803d",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 10l9-6 9 6"/><path d="M5 10v9h14v-9"/><path d="M9 19v-5h6v5"/></svg>`,
    },
    exposicao_arte: {
      id: "exposicao_arte", label: "Exposições & Arte", short: "Museus, galerias, cinema ao ar livre", color: "#db2777",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="9" cy="10" r="1.5"/><path d="M4.5 17l5-5 4 4 3-3 3.5 3.5"/></svg>`,
    },
    familia_infantil: {
      id: "familia_infantil", label: "Família & Parques", short: "Atrações infantis, parques, lazer", color: "#0d9488",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l2.2 5.2L20 9l-4.2 3.8L17 19l-5-3-5 3 1.2-6.2L4 9l5.8-.8L12 3z"/></svg>`,
    },
    comunidade_acao: {
      id: "comunidade_acao", label: "Ações Comunitárias", short: "Mutirões, prefeitura, serviços, adoção", color: "#2563eb",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="8" r="2.5"/><circle cx="16" cy="9" r="2"/><path d="M4 19a5 5 0 0 1 10 0"/><path d="M14 19a4 4 0 0 1 6 0"/></svg>`,
    },
    outro_evento: {
      id: "outro_evento", label: "Outras Atrações", short: "Agenda cultural e atrações locais", color: "#047857",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="5" width="16" height="15" rx="2"/><path d="M8 3v4M16 3v4M4 10h16"/></svg>`,
    },
  };

  const GRAVIDADE_LABELS = { fatal: "Fatal", grave: "Grave", leve: "Leve", sem_vitimas: "Sem vítimas" };

  const TIME_WINDOWS = [
    { id: "0", label: "Todos", hourly: false },
    { id: "1h", label: "1h", hours: 1, hourly: true },
    { id: "6h", label: "6h", hours: 6, hourly: true },
    { id: "12h", label: "12h", hours: 12, hourly: true },
    { id: "24h", label: "24h", hours: 24, hourly: true },
    { id: "3d", label: "3 dias", days: 3, hourly: false },
    { id: "7d", label: "7 dias", days: 7, hourly: false },
    { id: "15d", label: "15 dias", days: 15, hourly: false },
    { id: "30d", label: "30 dias", days: 30, hourly: false },
    { id: "custom", label: "Período", hourly: false },
  ];

  const state = {
    mobileTab: "mapa", // "mapa" | "relatorios"
    cities: [],
    currentCitySlug: "campo-grande-ms",
    cityMeta: null,
    cityGeo: null,
    basemap: "clean",
    usingApi: Boolean(API_BASE),

    showCrimes: true,
    showEvents: true,
    showTraffic: true,

    crimesFeed: null,
    crimes: [],
    eventsFeed: null,
    events: [],
    trafficFeed: null,
    traffic: [],

    expandedLayers: new Set(["crimes"]), // acordeão aberto por padrão em Crimes
    leftFiltersCollapsed: false,
    mobileFiltersOpen: false,
    timeWindow: "0",
    dateFrom: "",
    dateTo: "",
    query: "",
    precisao: "todas",
    sort: "recente",
    activeCrimeTypes: new Set(Object.keys(CRIME_TYPES)),
    activeEventTypes: new Set(Object.keys(EVENT_TYPES)),
    activeTrafficTypes: new Set(Object.keys(TRAFFIC_TYPES)),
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
    citySelect: document.getElementById("citySelect"),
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
    leftFiltersPanel: document.getElementById("leftFiltersPanel"),
    leftFiltersBackdrop: document.getElementById("leftFiltersBackdrop"),
    leftFiltersTotal: document.getElementById("leftFiltersTotal"),
    leftFiltersBody: document.getElementById("leftFiltersBody"),
    collapseFiltersBtn: document.getElementById("collapseFiltersBtn"),
    openFiltersBtn: document.getElementById("openFiltersBtn"),
    openFiltersCount: document.getElementById("openFiltersCount"),
    openFiltersBadge: document.getElementById("openFiltersBadge"),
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
    }, 2600);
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
    if (diffDays < 30) return `há ${diffDays}d`;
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
    if (diffMin < 2) return `Atualizado às ${hhmm} · agora`;
    if (diffMin < 60) return `Atualizado às ${hhmm} · há ${diffMin} min`;
    const diffH = Math.round(diffMin / 60);
    if (diffH < 24) return `Atualizado às ${hhmm} · há ${diffH}h`;
    const dd = d.toLocaleDateString("pt-BR", { day: "2-digit", month: "short" });
    return `Atualizado ${dd} às ${hhmm}`;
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

  // ==================== RADAR INGESTION ====================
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
          bairro: String(raw.bairro || ""),
          endereco: String(raw.endereco || ""),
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
          bairro: String(raw.bairro || ""),
          endereco: String(raw.endereco || ""),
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
          bairro: String(raw.bairro || ""),
          endereco: String(raw.endereco || ""),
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

  // ==================== RADAR FILTERING ====================
  function getCatalogByKind(kind) {
    if (kind === "transito") return TRAFFIC_TYPES;
    if (kind === "eventos") return EVENT_TYPES;
    return CRIME_TYPES;
  }

  function getActiveSetByKind(kind) {
    if (kind === "transito") return state.activeTrafficTypes;
    if (kind === "eventos") return state.activeEventTypes;
    return state.activeCrimeTypes;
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

  function filterItems(items, { kind, ignoreTypes = false } = {}) {
    const q = normalizeText(state.query);
    const catalog = getCatalogByKind(kind);
    const activeSet = getActiveSetByKind(kind);

    return items.filter((item) => {
      if (!matchesTimeWindow(item)) return false;
      if (!ignoreTypes && !activeSet.has(item.tipo)) return false;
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
        const cmp = (a.bairro || "").localeCompare(b.bairro || "", "pt-BR");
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
    const combined = [];
    if (state.showCrimes) combined.push(...filterItems(state.crimes, { kind: "crimes" }));
    if (state.showEvents) combined.push(...filterItems(state.events, { kind: "eventos" }));
    if (state.showTraffic) combined.push(...filterItems(state.traffic, { kind: "transito" }));
    return sortEvents(combined);
  }

  function countActiveFilters() {
    let n = 0;
    if (state.timeWindow !== "0") n++;
    if (state.query.trim()) n++;
    if (state.precisao !== "todas") n++;
    if (!state.showCrimes) n++;
    if (!state.cityMeta?.national && !state.showEvents) n++;
    if (!state.cityMeta?.national && !state.showTraffic) n++;
    if (state.activeCrimeTypes.size < Object.keys(CRIME_TYPES).length) n++;
    if (state.activeEventTypes.size < Object.keys(EVENT_TYPES).length) n++;
    if (state.activeTrafficTypes.size < Object.keys(TRAFFIC_TYPES).length) n++;
    return n;
  }

  function resetAllFilters() {
    state.timeWindow = "0";
    state.dateFrom = "";
    state.dateTo = "";
    state.query = "";
    state.precisao = "todas";
    state.sort = "recente";
    state.showCrimes = true;
    state.showEvents = true;
    state.showTraffic = true;
    state.activeCrimeTypes = new Set(Object.keys(CRIME_TYPES));
    state.activeEventTypes = new Set(Object.keys(EVENT_TYPES));
    state.activeTrafficTypes = new Set(Object.keys(TRAFFIC_TYPES));
    const s = document.getElementById("reportSearchInput");
    if (s) s.value = "";
    const df = document.getElementById("reportDateFrom");
    if (df) df.value = "";
    const dt = document.getElementById("reportDateTo");
    if (dt) dt.value = "";
    refreshRadarViews();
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
    L.control.zoom({ position: "topright" }).addTo(map);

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
        ? `<span class="prec-pill prec-pill--rua">Local exato (rua)</span>`
        : item.precisao === "cidade"
        ? `<span class="prec-pill prec-pill--cidade">Abrangência cidade</span>`
        : `<span class="prec-pill prec-pill--bairro">Aproximado (bairro)</span>`;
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
            ${item.link ? `<a href="${escapeHtml(item.link)}" target="_blank" rel="noopener noreferrer">Ver fonte ↗</a>` : ""}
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

    if (state.showCrimes) {
      for (const c of getVisibleCrimes()) {
        const meta = CRIME_TYPES[c.tipo] || CRIME_TYPES.outro;
        const approxCls = c.precisao !== "rua" ? "crime-pin--approx" : "";
        const recentCls = isEventRecent(c) ? "crime-pin--recent" : "";
        const icon = L.divIcon({
          className: "crime-pin-wrap",
          html: `<div class="crime-pin ${approxCls} ${recentCls}" style="background:${meta.color}" title="${escapeHtml(meta.label)}: ${escapeHtml(c.titulo)}">${meta.icon}</div>`,
          iconSize: [0, 0],
        });
        const marker = L.marker([c.displayLat, c.displayLng], { icon, zIndexOffset: recentCls ? 340 : 200 }).addTo(crimeLayer);
        marker.bindPopup(() => createEventPopupHtml(c));
        crimeMarkers.set(c.id, { marker, item: c });
      }
    }

    if (state.showEvents) {
      for (const ev of getVisibleEvents()) {
        const meta = EVENT_TYPES[ev.tipo] || EVENT_TYPES.outro_evento;
        const approxCls = ev.precisao !== "rua" ? "evento-pin--approx" : "";
        const activeCls = isEventActiveNow(ev) ? "evento-pin--active" : "";
        const icon = L.divIcon({
          className: "evento-pin-wrap",
          html: `<div class="evento-pin ${approxCls} ${activeCls}" style="background:${meta.color}" title="${escapeHtml(meta.label)}: ${escapeHtml(ev.titulo)}">${meta.icon}</div>`,
          iconSize: [0, 0],
        });
        const marker = L.marker([ev.displayLat, ev.displayLng], { icon, zIndexOffset: activeCls ? 320 : 180 }).addTo(eventLayer);
        marker.bindPopup(() => createEventPopupHtml(ev));
        eventMarkers.set(ev.id, { marker, item: ev });
      }
    }

    if (state.showTraffic) {
      for (const t of getVisibleTraffic()) {
        const meta = TRAFFIC_TYPES[t.tipo] || TRAFFIC_TYPES.outro;
        const approxCls = t.precisao !== "rua" ? "traffic-pin--approx" : "";
        const recentCls = isEventRecent(t) ? "traffic-pin--recent" : "";
        const icon = L.divIcon({
          className: "traffic-pin-wrap",
          html: `<div class="traffic-pin ${approxCls} ${recentCls}" style="background:${meta.color}" title="${escapeHtml(meta.label)}: ${escapeHtml(t.titulo)}">${meta.icon}</div>`,
          iconSize: [0, 0],
        });
        const marker = L.marker([t.displayLat, t.displayLng], { icon, zIndexOffset: recentCls ? 330 : 190 }).addTo(trafficLayer);
        marker.bindPopup(() => createEventPopupHtml(t));
        trafficMarkers.set(t.id, { marker, item: t });
      }
    }
  }

  function fitMapToCity(preferPoints = true) {
    if (!map) return;

    const pts = [];
    if (preferPoints) {
      if (state.showCrimes) {
        getVisibleCrimes().forEach((c) => pts.push([c.displayLat, c.displayLng]));
      }
      if (state.showEvents) {
        getVisibleEvents().forEach((ev) => pts.push([ev.displayLat, ev.displayLng]));
      }
      if (state.showTraffic) {
        getVisibleTraffic().forEach((t) => pts.push([t.displayLat, t.displayLng]));
      }
    }
    if (pts.length >= 2) {
      const leftPad = isDesktop() && !state.leftFiltersCollapsed ? 322 : 40;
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

  // ==================== STATUS PILLS ====================
  function updateStatusPills() {
    const timestamps = [state.crimesFeed?.atualizado_em, state.eventsFeed?.atualizado_em, state.trafficFeed?.atualizado_em];
    const newestIso = timestamps.filter(Boolean).sort().reverse()[0] || "";
    const statusLabel = formatUpdatedPill(newestIso);
    if (el.feedStatusText) el.feedStatusText.textContent = statusLabel;
    if (el.mobileStatusText) el.mobileStatusText.textContent = statusLabel;

    const radarVisible = getReportItems().length;
    if (el.navReportsCount) {
      el.navReportsCount.textContent = String(radarVisible);
      el.navReportsCount.hidden = radarVisible === 0;
    }
  }

  // ==================== RIGHT SIDEBAR: SYNCHRONIZED FEED ====================
  let reportShellReady = false;
  function ensureReportShell() {
    if (reportShellReady) return;
    el.reportView.innerHTML = `
      <div class="report-head">
        <div class="report-head__top">
          <div class="report-head__title">
            <h2>
              <span class="report-head__ico" id="reportHeadIco">${UI_ICONS.radar}</span>
              <span id="reportHeadTitle">Radar de Ocorrências</span>
            </h2>
            <p id="reportHeadSub">Campo Grande — MS</p>
          </div>
        </div>

        <label class="report-searchbox" aria-label="Buscar bairro, rua, avenida, título ou fonte">
          <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
            <circle cx="9" cy="9" r="6" stroke="currentColor" stroke-width="1.9"/>
            <path d="M13.5 13.5L17 17" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>
          </svg>
          <input id="reportSearchInput" type="search" placeholder="Bairro, rua, avenida, título, fonte…" autocomplete="off" enterkeyhint="search">
          <button id="clearReportSearchBtn" class="report-searchbox__clear" type="button" hidden aria-label="Limpar busca">×</button>
        </label>

        <div class="filter-block">
          <div class="filter-block__head"><span>Janela de Hora / Data</span></div>
          <div class="time-chips" id="reportTimeChips" role="group" aria-label="Filtrar por hora ou data">
            ${TIME_WINDOWS.map(
              (w) => `<button type="button" class="time-chip ${w.hourly ? "time-chip--hourly" : ""}" data-time-win="${w.id}">${w.label}</button>`
            ).join("")}
          </div>
          <div class="date-range-row" id="reportDateRange" hidden>
            <label><span>De</span><input type="date" id="reportDateFrom"></label>
            <label><span>Até</span><input type="date" id="reportDateTo"></label>
          </div>
        </div>

        <div class="controls-row">
          <div class="segmented" role="group" aria-label="Precisão do local">
            <button type="button" class="segmented__btn is-active" data-prec="todas">Todas</button>
            <button type="button" class="segmented__btn" data-prec="rua">Rua</button>
            <button type="button" class="segmented__btn" data-prec="bairro">Bairro</button>
          </div>
          <select id="reportSortSelect" class="select-pill" aria-label="Ordenar registros">
            <option value="recente">Mais recentes</option>
            <option value="antigo">Mais antigas</option>
            <option value="tipo">Tipo</option>
            <option value="bairro">Bairro (A–Z)</option>
          </select>
        </div>

        <div class="report-meta">
          <span id="reportMetaCount">0 registros</span>
          <button type="button" class="link-btn" id="resetReportFiltersBtn" hidden>Limpar filtros</button>
        </div>
      </div>

      <div class="report-summary" id="reportSummary" hidden></div>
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

    el.reportView.querySelectorAll("[data-time-win]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.timeWindow = btn.dataset.timeWin;
        refreshRadarViews();
      });
    });

    document.getElementById("reportDateFrom").addEventListener("change", (e) => {
      state.dateFrom = e.target.value;
      state.timeWindow = "custom";
      refreshRadarViews();
    });
    document.getElementById("reportDateTo").addEventListener("change", (e) => {
      state.dateTo = e.target.value;
      state.timeWindow = "custom";
      refreshRadarViews();
    });

    el.reportView.querySelectorAll("[data-prec]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.precisao = btn.dataset.prec;
        refreshRadarViews();
      });
    });

    document.getElementById("reportSortSelect").addEventListener("change", (e) => {
      state.sort = e.target.value;
      refreshRadarViews();
    });

    document.getElementById("resetReportFiltersBtn").addEventListener("click", resetAllFilters);
    reportShellReady = true;
  }

  function renderReportContent() {
    ensureReportShell();
    const onlyCrimes = state.showCrimes && !state.showEvents && !state.showTraffic;
    const onlyEvents = !state.showCrimes && state.showEvents && !state.showTraffic;
    const onlyTraffic = !state.showCrimes && !state.showEvents && state.showTraffic;

    el.reportView.classList.toggle("report-view--crimes", onlyCrimes || Boolean(state.cityMeta?.national));
    el.reportView.classList.toggle("report-view--eventos", onlyEvents);
    el.reportView.classList.toggle("report-view--transito", onlyTraffic);

    const items = getReportItems();
    const cityLabel = state.cityMeta?.rotulo || "Campo Grande — MS";

    document.getElementById("reportHeadIco").innerHTML = state.cityMeta?.national || onlyCrimes
      ? UI_ICONS.shieldAlert
      : onlyEvents
      ? UI_ICONS.sparkle
      : onlyTraffic
      ? UI_ICONS.trafficAlert
      : UI_ICONS.radar;
    document.getElementById("reportHeadTitle").textContent = state.cityMeta?.national
      ? "Operações Federais (PF / PRF)"
      : onlyCrimes
      ? "Ocorrências de Crimes"
      : onlyEvents
      ? "Eventos & Atrações"
      : onlyTraffic
      ? "Acidentes de Trânsito"
      : "Ocorrências da Cidade";
    document.getElementById("reportHeadSub").textContent = `${cityLabel} · ${state.usingApi ? "API tempo real" : "dados locais"}`;

    el.reportView.querySelectorAll("[data-time-win]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.timeWin === state.timeWindow);
    });
    document.getElementById("reportDateRange").hidden = state.timeWindow !== "custom";

    el.reportView.querySelectorAll("[data-prec]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.prec === state.precisao);
    });
    document.getElementById("reportSortSelect").value = state.sort;
    document.getElementById("clearReportSearchBtn").hidden = !state.query;

    const totalRaw = state.crimes.length + state.events.length + state.traffic.length;
    document.getElementById("reportMetaCount").textContent =
      totalRaw === 0
        ? `Aguardando feed de ${state.cityMeta?.nome || "Campo Grande"}`
        : items.length === totalRaw
        ? `${items.length} ${items.length === 1 ? "registro" : "registros"}`
        : `Mostrando ${items.length} de ${totalRaw} registros`;
    document.getElementById("resetReportFiltersBtn").hidden = countActiveFilters() === 0;

    const summaryEl = document.getElementById("reportSummary");
    if (items.length === 0) {
      summaryEl.hidden = true;
      summaryEl.innerHTML = "";
    } else {
      const recentCount = items.filter((it) => it.kind !== "eventos" && isEventRecent(it)).length;
      const byCat = new Map();
      for (const it of items) {
        const key = `${it.kind}:${it.tipo}`;
        byCat.set(key, (byCat.get(key) || 0) + 1);
      }
      const statPills = [];
      if (recentCount > 0) {
        statPills.push(`<span class="stat-pill stat-pill--recent">${recentCount} ${recentCount === 1 ? "recente" : "recentes"} (3h)</span>`);
      }
      [...byCat.entries()]
        .sort((a, b) => b[1] - a[1])
        .slice(0, 6)
        .forEach(([key, cnt]) => {
          const [kind, tipo] = key.split(":");
          const cat = getCatalogByKind(kind);
          const meta = cat[tipo] || cat.outro || cat.outro_evento;
          statPills.push(`
            <span class="stat-pill">
              <span class="stat-pill__dot" style="background:${meta.color}">${meta.icon}</span>
              <span>${cnt} ${escapeHtml(meta.label)}</span>
            </span>
          `);
        });
      summaryEl.hidden = false;
      summaryEl.innerHTML = statPills.join("");
    }

    const listEl = document.getElementById("reportList");
    if (totalRaw === 0) {
      const slug = state.currentCitySlug;
      const emptyTarget = `sem ocorrências carregadas para ${cityLabel} (${state.usingApi ? "API" : `data/${slug}`}).`;
      listEl.innerHTML = `
        <div class="empty-box">
          <h3>Radar ativo em ${escapeHtml(cityLabel)}</h3>
          <p>${escapeHtml(emptyTarget)}</p>
        </div>
      `;
      return;
    }

    if (items.length === 0) {
      listEl.innerHTML = `
        <div class="empty-box">
          <h3>Nenhum registro nessa janela</h3>
          <p>Tente ampliar o período ou limpar a busca.</p>
          <button type="button" class="btn-primary" id="emptyResetBtn">Mostrar todos</button>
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
        const locParts = [cityTag, item.localNome, item.bairro, item.endereco].filter(Boolean);
        const precPill =
          item.precisao === "rua"
            ? `<span class="prec-pill prec-pill--rua">Rua</span>`
            : item.precisao === "cidade"
            ? `<span class="prec-pill prec-pill--cidade">Cidade</span>`
            : `<span class="prec-pill prec-pill--bairro">Bairro aprox.</span>`;
        const gravPill =
          isTraffic && item.gravidade && GRAVIDADE_LABELS[item.gravidade]
            ? `<span class="grav-pill grav-pill--${item.gravidade}">${GRAVIDADE_LABELS[item.gravidade]}</span>`
            : "";
        const freePill = isEvento && item.gratuito === true ? `<span class="free-pill">Gratuito</span>` : "";
        const originPill = buildOriginBadgeHtml(item, true);
        const extraSources =
      item.fontesExtras > 0
        ? ` <span class="multi-source-pill">+${item.fontesExtras} ${item.fontesExtras === 1 ? "fonte" : "fontes"}</span>`
        : "";
        const mapBtnCls = isTraffic
          ? "event-btn--map-traffic"
          : isEvento
          ? "event-btn--map-evento"
          : "event-btn--map";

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
            <p class="event-card__loc">
              <span>${escapeHtml(locParts.join(" · ") || item.cidade)}</span>
              ${gravPill}
              ${precPill}
            </p>
            ${item.descricao ? `<p class="event-card__desc">${escapeHtml(item.descricao)}</p>` : ""}
            <div class="event-card__foot">
              <span class="event-card__source">${item.fonte ? `Fonte: ${escapeHtml(item.fonte)}` : "Registro local"}${extraSources}</span>
              <div class="event-card__actions">
                <button type="button" class="event-btn ${mapBtnCls}">Ver no mapa</button>
                ${item.link ? `<a class="event-btn" href="${escapeHtml(item.link)}" target="_blank" rel="noopener noreferrer">${isEvento ? "Detalhes ↗" : "Matéria ↗"}</a>` : ""}
              </div>
            </div>
          </article>
        `;
      })
      .join("");

    listEl.querySelectorAll(".event-card").forEach((card) => {
      const kind = card.dataset.evtKind;
      const id = card.dataset.evtId;
      card.addEventListener("click", (e) => {
        if (e.target.closest("a")) return;
        focusEventOnMap(kind, id);
      });
      card.addEventListener("mouseenter", () => {
        const entry =
          kind === "transito" ? trafficMarkers.get(id) : kind === "eventos" ? eventMarkers.get(id) : crimeMarkers.get(id);
        const sel = kind === "transito" ? ".traffic-pin" : kind === "eventos" ? ".evento-pin" : ".crime-pin";
        const pin = entry?.marker.getElement()?.querySelector(sel);
        if (pin) pin.classList.add("is-highlighted");
      });
      card.addEventListener("mouseleave", () => {
        document
          .querySelectorAll(".crime-pin.is-highlighted, .evento-pin.is-highlighted, .traffic-pin.is-highlighted")
          .forEach((n) => n.classList.remove("is-highlighted"));
      });
    });
  }

  // ==================== FLOATING ACCORDION LAYERS & TYPE FILTERS ====================
  function applyLeftFiltersState() {
    document.body.classList.toggle("is-filters-collapsed", state.leftFiltersCollapsed);
    document.body.classList.toggle("is-mobile-filters-open", state.mobileFiltersOpen);
    if (el.leftFiltersBackdrop) {
      el.leftFiltersBackdrop.hidden = !state.mobileFiltersOpen;
    }
  }

  function renderLeftFilters() {
    if (!el.leftFiltersBody) return;
    const prevScroll = el.leftFiltersBody.scrollTop;

    const isNational = Boolean(state.cityMeta?.national);
    const totalVisible = getReportItems().length;
    if (el.leftFiltersTotal) el.leftFiltersTotal.textContent = String(totalVisible);
    if (el.openFiltersCount) el.openFiltersCount.textContent = String(totalVisible);

    const restrictedCount =
      (!state.showCrimes ? 1 : 0) +
      (!isNational && !state.showEvents ? 1 : 0) +
      (!isNational && !state.showTraffic ? 1 : 0) +
      (Object.keys(CRIME_TYPES).length - state.activeCrimeTypes.size) +
      (isNational ? 0 : Object.keys(EVENT_TYPES).length - state.activeEventTypes.size) +
      (isNational ? 0 : Object.keys(TRAFFIC_TYPES).length - state.activeTrafficTypes.size);
    if (el.openFiltersBadge) {
      el.openFiltersBadge.hidden = restrictedCount === 0;
      el.openFiltersBadge.textContent = String(restrictedCount);
    }

    const sections = [
      {
        kind: "crimes",
        label: isNational ? "Operações PF / Crimes" : "Crimes",
        color: "#b91c1c",
        icon: UI_ICONS.shieldAlert,
        layerOn: state.showCrimes,
        rawSource: state.crimes,
        catalog: CRIME_TYPES,
        activeSet: state.activeCrimeTypes,
        mod: "",
        icoMod: "",
        dotMod: "",
      },
      ...(isNational
        ? []
        : [
            {
              kind: "eventos",
              label: "Eventos & Cultura",
              color: "#15803d",
              icon: UI_ICONS.sparkle,
              layerOn: state.showEvents,
              rawSource: state.events,
              catalog: EVENT_TYPES,
              activeSet: state.activeEventTypes,
              mod: "left-filter-item--evento",
              icoMod: "left-filter-item__ico--evento",
              dotMod: "layer-acc__dot--evento",
            },
            {
              kind: "transito",
              label: "Trânsito",
              color: "#d97706",
              icon: UI_ICONS.trafficAlert,
              layerOn: state.showTraffic,
              rawSource: state.traffic,
              catalog: TRAFFIC_TYPES,
              activeSet: state.activeTrafficTypes,
              mod: "left-filter-item--transito",
              icoMod: "left-filter-item__ico--transito",
              dotMod: "",
            },
          ]),
    ];

    const chevSvg = `<svg class="layer-acc__chev" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M6 3.5L10.5 8L6 12.5" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
    const checkSvg = `<svg viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M2.2 6.2L4.8 8.8L9.8 3.4" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

    el.leftFiltersBody.innerHTML = sections
      .map((sec) => {
        const baseList = filterItems(sec.rawSource, { kind: sec.kind, ignoreTypes: true });
        const visibleCount = sec.layerOn ? filterItems(sec.rawSource, { kind: sec.kind }).length : 0;
        const counts = {};
        for (const it of baseList) counts[it.tipo] = (counts[it.tipo] || 0) + 1;

        const allMeta = Object.values(sec.catalog);
        const expanded = state.expandedLayers.has(sec.kind);

        const itemsHtml = expanded
          ? `
            <div class="layer-acc__panel">
              <div class="layer-acc__tools">
                <span class="layer-acc__sub">${sec.activeSet.size}/${allMeta.length} ativos</span>
                <div class="layer-acc__links">
                  <button type="button" data-acc-all="${sec.kind}">Todos</button>
                  <button type="button" data-acc-none="${sec.kind}">Nenhum</button>
                  ${!isNational ? `<button type="button" data-acc-only="${sec.kind}">Só esta</button>` : ""}
                </div>
              </div>
              <div class="layer-acc__list" role="group" aria-label="Tipos de ${escapeHtml(sec.label)}">
                ${allMeta
                  .map((meta) => {
                    const cnt = counts[meta.id] || 0;
                    const on = sec.activeSet.has(meta.id);
                    return `
                      <button type="button" class="left-filter-item ${sec.mod} ${on ? "" : "is-off"} ${cnt === 0 ? "is-empty" : ""}" data-left-kind="${sec.kind}" data-left-type-id="${meta.id}" aria-pressed="${on}" title="${escapeHtml(meta.label)} — ${escapeHtml(meta.short || "")}">
                        <span class="left-filter-item__ico ${sec.icoMod}" style="background:${meta.color}">${meta.icon}</span>
                        <span class="left-filter-item__body">
                          <span class="left-filter-item__label">${escapeHtml(meta.label)}</span>
                          <span class="left-filter-item__short">${escapeHtml(meta.short || "")}</span>
                        </span>
                        <span class="left-filter-item__cnt">${cnt}</span>
                        <span class="left-filter-item__check">${checkSvg}</span>
                      </button>
                    `;
                  })
                  .join("")}
              </div>
            </div>
          `
          : "";

        return `
          <section class="layer-acc layer-acc--${sec.kind} ${expanded ? "is-expanded" : ""} ${sec.layerOn ? "" : "is-layer-off"}">
            <div class="layer-acc__head">
              <button type="button" class="layer-acc__trigger" data-acc-toggle="${sec.kind}" aria-expanded="${expanded}">
                ${chevSvg}
                <span class="layer-acc__dot ${sec.dotMod}" style="background:${sec.color}">${sec.icon}</span>
                <span class="layer-acc__name">${escapeHtml(sec.label)}</span>
                <span class="layer-acc__cnt">${visibleCount}</span>
              </button>
              <button type="button" class="layer-switch ${sec.layerOn ? "is-on" : ""}" data-layer-switch="${sec.kind}" role="switch" aria-checked="${sec.layerOn}" aria-label="Ativar ou desativar ${escapeHtml(sec.label)}"></button>
            </div>
            ${itemsHtml}
          </section>
        `;
      })
      .join("");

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
        if (k === "crimes") state.showCrimes = !state.showCrimes;
        else if (k === "eventos") state.showEvents = !state.showEvents;
        else if (k === "transito") state.showTraffic = !state.showTraffic;
        refreshRadarViews();
      });
    });

    el.leftFiltersBody.querySelectorAll("[data-acc-all]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const k = btn.dataset.accAll;
        if (k === "crimes") {
          state.showCrimes = true;
          state.activeCrimeTypes = new Set(Object.keys(CRIME_TYPES));
        } else if (k === "eventos") {
          state.showEvents = true;
          state.activeEventTypes = new Set(Object.keys(EVENT_TYPES));
        } else if (k === "transito") {
          state.showTraffic = true;
          state.activeTrafficTypes = new Set(Object.keys(TRAFFIC_TYPES));
        }
        refreshRadarViews();
      });
    });

    el.leftFiltersBody.querySelectorAll("[data-acc-none]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const k = btn.dataset.accNone;
        getActiveSetByKind(k).clear();
        refreshRadarViews();
      });
    });

    el.leftFiltersBody.querySelectorAll("[data-acc-only]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const k = btn.dataset.accOnly;
        state.showCrimes = k === "crimes";
        state.showEvents = k === "eventos";
        state.showTraffic = k === "transito";
        state.expandedLayers = new Set([k]);
        refreshRadarViews();
      });
    });

    el.leftFiltersBody.querySelectorAll("[data-left-type-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const k = btn.dataset.leftKind;
        const id = btn.dataset.leftTypeId;
        const set = getActiveSetByKind(k);
        if (set.has(id)) {
          set.delete(id);
        } else {
          set.add(id);
          if (k === "crimes") state.showCrimes = true;
          else if (k === "eventos") state.showEvents = true;
          else if (k === "transito") state.showTraffic = true;
        }
        refreshRadarViews();
      });
    });

    el.leftFiltersBody.scrollTop = prevScroll;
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
    renderLeftFilters();
    renderRadarMapLayers();
    renderReportContent();
  }

  // ==================== MOBILE NAVIGATION ====================
  function switchMobileTab(tab) {
    const next = tab === "relatorios" ? "relatorios" : "mapa";
    state.mobileTab = next;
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
    el.citySelect.value = cityObj.slug;
    document.title = `RadarBR — ${cityObj.rotulo} · Crimes, Eventos & Trânsito`;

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

      // Fallback automático para arquivos locais caso API não esteja configurada ou falhe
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

      if (!map) initMap();
      refreshRadarViews();
      if (fit) fitMapToCity(true);

      if (!silent) showToast(`${cityObj.rotulo} atualizado`);
    } finally {
      setTimeout(() => el.refreshFeedBtn.classList.remove("is-spinning"), 260);
    }
  }

  function bindEvents() {
    el.citySelect.addEventListener("change", () => {
      loadCityData(el.citySelect.value, { silent: false, fit: true });
    });

    el.refreshFeedBtn.addEventListener("click", () => {
      loadCityData(state.currentCitySlug, { silent: false, fit: false });
    });

    document.querySelectorAll("#bottomNav [data-tab-btn]").forEach((btn) => {
      btn.addEventListener("click", () => switchMobileTab(btn.dataset.tabBtn));
    });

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

    if (el.collapseFiltersBtn) {
      el.collapseFiltersBtn.addEventListener("click", () => {
        if (isDesktop()) {
          state.leftFiltersCollapsed = true;
          try { localStorage.setItem("radarbr_filters_collapsed", "1"); } catch {}
        } else {
          state.mobileFiltersOpen = false;
        }
        applyLeftFiltersState();
      });
    }

    if (el.openFiltersBtn) {
      el.openFiltersBtn.addEventListener("click", () => {
        if (isDesktop()) {
          state.leftFiltersCollapsed = false;
          try { localStorage.setItem("radarbr_filters_collapsed", "0"); } catch {}
        } else {
          state.mobileFiltersOpen = true;
        }
        applyLeftFiltersState();
      });
    }

    if (el.leftFiltersBackdrop) {
      el.leftFiltersBackdrop.addEventListener("click", () => {
        state.mobileFiltersOpen = false;
        applyLeftFiltersState();
      });
    }

    if (el.feedStatus) el.feedStatus.addEventListener("click", openStatusModal);
    if (el.mobileStatusStrip) el.mobileStatusStrip.addEventListener("click", openStatusModal);
    if (el.statusModalClose) el.statusModalClose.addEventListener("click", closeStatusModal);
    if (el.statusModalBackdrop) el.statusModalBackdrop.addEventListener("click", closeStatusModal);
    if (el.statusModalRefresh) el.statusModalRefresh.addEventListener("click", () => loadRadarStatus(true));

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (el.statusModal && !el.statusModal.hidden) {
          closeStatusModal();
          return;
        }
        if (state.mobileFiltersOpen) {
          state.mobileFiltersOpen = false;
          applyLeftFiltersState();
        }
      }
    });

    window.addEventListener("resize", () => {
      if (isDesktop() && state.mobileFiltersOpen) {
        state.mobileFiltersOpen = false;
        applyLeftFiltersState();
      }
      if (map) map.invalidateSize();
    });
  }

  async function init() {
    try {
      const savedCollapsed = localStorage.getItem("radarbr_filters_collapsed");
      state.leftFiltersCollapsed = savedCollapsed !== null ? savedCollapsed === "1" : window.innerWidth < 1040;
    } catch {
      state.leftFiltersCollapsed = window.innerWidth < 1040;
    }
    applyLeftFiltersState();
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
      state.cities = state.usingApi ? [NATIONAL_PF_CITY, ...localCities] : localCities;

      if (state.usingApi) {
        el.citySelect.innerHTML = `
          <optgroup label="Nacional">
            <option value="${NATIONAL_PF_CITY.slug}">${escapeHtml(NATIONAL_PF_CITY.rotulo)}</option>
          </optgroup>
          <optgroup label="Capitais &amp; Cidades (${localCities.length})">
            ${localCities
              .map((c) => `<option value="${escapeHtml(c.slug)}">${escapeHtml(c.rotulo || `${c.nome} — ${c.uf}`)}</option>`)
              .join("")}
          </optgroup>
        `;
      } else {
        el.citySelect.innerHTML = localCities
          .map((c) => `<option value="${escapeHtml(c.slug)}">${escapeHtml(c.rotulo || `${c.nome} — ${c.uf}`)}</option>`)
          .join("");
      }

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
