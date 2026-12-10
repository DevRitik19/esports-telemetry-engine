/* SideQuest SIG — Live Esports Telemetry & Editorial Portal Client */

const ADMIN_STORAGE_KEY = "sidequest_poc_admin_key";

const GAME_ORDER = ["codm", "bgmi", "free_fire", "fifa", "smash_karts"];

const GAME_CONFIG = {
  codm: {
    key: "codm",
    name: "Call of Duty: Mobile",
    shortName: "CODM",
    kicker: "5v5 Competitive Series",
    formatLabel: "5v5 BO3 Bracket",
    accent: "#22d3ee",
    asset: "/static/assets/codm.png",
    defaultFormat: "head_to_head",
    defaultMapPool: ["Summit", "Hacienda", "Apocalypse", "Firing Range", "Coastal", "Raid", "Standoff"],
  },
  bgmi: {
    key: "bgmi",
    name: "Battlegrounds Mobile India",
    shortName: "BGMI",
    kicker: "Squads Battle Royale",
    formatLabel: "Squads BR Lobby",
    accent: "#f59e0b",
    asset: "/static/assets/bgmi.png?v=20261210",
    defaultFormat: "battle_royale",
    defaultMapPool: ["Erangel", "Miramar", "Sanhok", "Vikendi"],
  },
  free_fire: {
    key: "free_fire",
    name: "Garena Free Fire",
    shortName: "Free Fire",
    kicker: "BR Squads Clash",
    formatLabel: "BR Squads Lobby",
    accent: "#f43f5e",
    asset: "/static/assets/freefire.png?v=20261210",
    defaultFormat: "battle_royale",
    defaultMapPool: ["Bermuda", "Purgatory", "Kalahari", "Alpine"],
  },
  fifa: {
    key: "fifa",
    name: "FIFA / EA FC",
    shortName: "FIFA / EA FC",
    kicker: "1v1 Pitch Knockout",
    formatLabel: "1v1 Knockout",
    accent: "#34d399",
    asset: "/static/assets/fifa.png?v=20261210",
    defaultFormat: "head_to_head",
    defaultMapPool: ["Parc des Princes", "Santiago Bernabeu", "Anfield", "Allianz Arena"],
  },
  smash_karts: {
    key: "smash_karts",
    name: "Smash Karts",
    shortName: "Smash Karts",
    kicker: "Solo Arena Deathmatch",
    formatLabel: "Solo FFA Lobby",
    accent: "#a78bfa",
    asset: "/static/assets/smashkarts.png?v=20261210",
    defaultFormat: "ffa_lobby",
    defaultMapPool: ["Graveyard", "Lava Pit", "Sky Arena", "Neon Track"],
  },
};

const BO1_STEPS = [
  { step: 1, slot: "A", action: "ban" },
  { step: 2, slot: "B", action: "ban" },
  { step: 3, slot: "A", action: "ban" },
  { step: 4, slot: "B", action: "ban" },
  { step: 5, slot: "A", action: "ban" },
  { step: 6, slot: "B", action: "ban" },
  { step: 7, slot: null, action: "decider" },
];

const BO3_STEPS = [
  { step: 1, slot: "A", action: "ban" },
  { step: 2, slot: "B", action: "ban" },
  { step: 3, slot: "A", action: "pick" },
  { step: 4, slot: "B", action: "pick" },
  { step: 5, slot: "A", action: "ban" },
  { step: 6, slot: "B", action: "ban" },
  { step: 7, slot: null, action: "decider" },
];

const BO5_STEPS = [
  { step: 1, slot: "A", action: "ban" },
  { step: 2, slot: "B", action: "ban" },
  { step: 3, slot: "A", action: "pick" },
  { step: 4, slot: "B", action: "pick" },
  { step: 5, slot: "A", action: "pick" },
  { step: 6, slot: "B", action: "pick" },
  { step: 7, slot: null, action: "decider" },
];

const MAX_SEEN_EVENT_IDS = 300;
const MAX_PER_MATCH_SEEN_IDS = 100;
const MAX_TRACKED_MATCH_CACHES = 32;
const MAX_CACHED_EVENTS_PER_MATCH = 50;
const WS_BASE_RECONNECT_MS = 1000;
const WS_MAX_RECONNECT_MS = 16000;

const state = {
  tournaments: [],
  detailsById: new Map(),
  matchEventsByMatchId: new Map(),
  seenEventIds: new Set(),
  seenEventQueue: [],
  seenIdsByMatchId: new Map(),
  seenEvicted: false,
  inFlightEventIds: new Set(),
  seenScopeTournamentId: null,
  lastRestSyncByMatchId: new Map(),
  lastWsEventAtByMatchId: new Map(),
  matchUpdateGenByMatchId: new Map(),
  tournamentSelectGen: 0,
  tournamentSwitchGen: 0,
  pendingTournamentId: null,
  filterGame: "all",
  activeTournament: null,
  selectedMatchId: null,
  refereeMatchId: null,
  activeLobbyTab: "overall",
  editingLobbyId: null,
  heroSlideIndex: 0,
  ws: null,
  wsRoomType: null,
  wsTargetId: null,
  wsRoomKey: null,
  wsTournamentId: null,
  wsReconnectTimer: null,
  wsReconnectAttempts: 0,
  wsConnectionGen: 0,
  wsClosingIntentionally: false,
  pocUnlocked: false,
  adminKey: typeof sessionStorage !== "undefined" ? sessionStorage.getItem(ADMIN_STORAGE_KEY) || "" : "",
  lastTickerMessage: "Awaiting live tournament telemetry updates...",
  lastTickerTime: "LIVE",
};

const el = {};

function cacheElements() {
  const ids = [
    "nav-poc-link", "mobile-poc-link", "mobile-menu-btn", "mobile-nav-drawer",
    "ws-status-badge", "ws-status-text",
    "poc-login-btn", "poc-lock-btn", "nav-create-btn", "nav-seed-btn",
    "hero-backdrop-art", "hero-status-pill", "hero-poc-pill", "hero-game-kicker",
    "hero-title", "hero-subtitle", "hero-chips", "hero-timeline",
    "hero-primary-cta", "hero-secondary-cta", "hero-artwork",
    "hero-dots", "hero-prev-btn", "hero-next-btn",
    "show-all-games-btn", "refresh-btn", "poster-grid", "tournament-switcher-bar",
    "live-ticker-text", "live-ticker-time",
    "stage-empty-state", "stage-content", "stage-game-badge", "stage-format-badge",
    "stage-status-badge", "stage-title", "stage-rules-hint", "stage-timeline",
    "h2h-stage", "bracket-grid", "h2h-awaiting-bracket",
    "lobby-stage", "lobby-tabs", "lobby-tab-actions", "podium-strip",
    "lobby-table-wrap", "standings-thead", "standings-tbody", "lobby-pending-empty",
    "broadcast-empty", "broadcast-h2h", "broadcast-lobby",
    "bc-match-label", "bc-match-status", "bc-team-a-tag", "bc-team-a-name",
    "bc-score-a", "bc-score-b", "bc-team-b-tag", "bc-team-b-name",
    "bc-series-progress", "bc-veto-section", "bc-veto-hint", "bc-veto-pills",
    "bc-no-veto-banner", "bc-events-list",
    "bc-lobby-title", "bc-lobby-status", "bc-lobby-leader", "bc-lobby-rules", "bc-lobby-jump-btn",
    "fixtures-list", "highlights-grid",
    "stat-active-games", "stat-total-events", "stat-total-teams", "stat-telemetry-state",
    "poc-studio", "poc-studio-create-btn", "poc-studio-seed-btn",
    "poc-studio-timeline-btn", "poc-studio-delete-btn", "poc-studio-lock-btn",
    "poc-roster-form", "poc-team-name", "poc-team-tag", "poc-team-seed",
    "poc-roster-count", "poc-roster-pills", "poc-generate-bracket-wrap",
    "poc-bracket-bo", "poc-generate-bracket-btn",
    "poc-h2h-controls", "poc-veto-panel", "veto-team-select", "veto-action-select",
    "veto-map-select", "submit-veto-btn",
    "h2h-input-mode", "h2h-input-game", "h2h-input-map-a", "h2h-input-map-b",
    "h2h-input-series-a", "h2h-input-series-b", "submit-h2h-event-btn",
    "h2h-win-a-btn", "h2h-win-b-btn",
    "poc-lobby-controls", "lobby-select", "lobby-new-name", "create-lobby-btn",
    "auto-fill-ranks-btn", "lobby-dup-warning", "lobby-sheet-rows", "submit-lobby-results-btn",
    "poc-modal", "poc-login-form", "poc-key-input", "poc-modal-error", "poc-close-btn", "poc-cancel-btn",
    "create-tournament-modal", "create-tournament-form", "ct-title", "ct-game",
    "ct-format", "ct-bo-wrap", "ct-best-of", "ct-reg-closes", "ct-starts-at",
    "ct-teams", "ct-error", "ct-submit-btn", "ct-close-btn", "ct-cancel-btn",
    "edit-schedule-modal", "edit-schedule-form", "es-reg-closes", "es-starts-at",
    "es-status", "es-error", "es-submit-btn", "es-close-btn", "es-cancel-btn",
    "toast-banner",
  ];
  ids.forEach((id) => {
    const camel = id.replace(/-([a-z0-9])/g, (_, ch) => ch.toUpperCase());
    el[camel] = document.getElementById(id);
  });
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function getGameMeta(gameTitle) {
  return GAME_CONFIG[gameTitle] || GAME_CONFIG.codm;
}

function getTeamCrestSvg(tag) {
  const clean = (tag || "SQ").toUpperCase().slice(0, 4);
  let hash = 0;
  for (let i = 0; i < clean.length; i += 1) {
    hash = (hash * 31 + clean.charCodeAt(i)) % 360;
  }
  const hue = hash;
  const accent = `hsl(${hue}, 78%, 60%)`;
  const bg = `hsl(${hue}, 42%, 14%)`;
  return `
    <span style="display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;width:28px;height:28px;border-radius:6px;background:${bg};border:1px solid ${accent};color:${accent};font-size:10px;font-weight:800;letter-spacing:0.04em;">
      ${escapeHtml(clean.slice(0, 3))}
    </span>
  `;
}

function getGameSvg(gameTitle) {
  const meta = getGameMeta(gameTitle);
  return `
    <svg viewBox="0 0 400 500" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="${escapeHtml(meta.name)}">
      <rect width="400" height="500" fill="#0d121a" />
      <circle cx="200" cy="180" r="120" fill="${meta.accent}" fill-opacity="0.14" />
      <path d="M200 72 L308 134 V266 L200 328 L92 266 V134 Z" fill="none" stroke="${meta.accent}" stroke-width="3" stroke-opacity="0.7" />
      <text x="200" y="212" text-anchor="middle" fill="#f4f6fa" font-family="Barlow Condensed, sans-serif" font-weight="800" font-size="44" letter-spacing="4">${escapeHtml(meta.shortName.toUpperCase())}</text>
      <text x="200" y="246" text-anchor="middle" fill="${meta.accent}" font-family="Inter, sans-serif" font-weight="700" font-size="13" letter-spacing="3">SIDEQUEST SIG</text>
    </svg>
  `;
}

window.handleKeyArtFallback = function handleKeyArtFallback(imgEl, gameTitle) {
  if (!imgEl || !imgEl.parentElement) return;
  const wrapper = document.createElement("div");
  wrapper.style.width = "100%";
  wrapper.style.height = "100%";
  wrapper.innerHTML = getGameSvg(gameTitle);
  imgEl.replaceWith(wrapper);
};

function renderKeyArtImg(gameTitle, altText) {
  const meta = getGameMeta(gameTitle);
  return `<img src="${meta.asset}" alt="${escapeHtml(altText || meta.name)}" decoding="async" onerror="handleKeyArtFallback(this, '${escapeHtml(meta.key)}')" />`;
}

/* =========================================================
   TIME & COUNTDOWN UTILITIES
   ========================================================= */
function formatLocalDateTime(iso) {
  if (!iso) return "TBA";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "TBA";
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function toDatetimeLocalValue(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatDuration(ms) {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const days = Math.floor(totalSec / 86400);
  const hours = Math.floor((totalSec % 86400) / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  if (days > 0) return `${days}d ${hours}h ${mins}m`;
  if (hours > 0) return `${hours}h ${mins}m ${secs}s`;
  return `${mins}m ${secs}s`;
}

function computeTimelineInfo(t, detail) {
  const now = Date.now();
  const regMs = t?.registration_closes_at ? new Date(t.registration_closes_at).getTime() : null;
  const startMs = t?.starts_at ? new Date(t.starts_at).getTime() : null;
  const isCompleted = t?.status === "completed";

  let regLabel = "Open / Rolling";
  let regTone = "";
  if (isCompleted) {
    regLabel = "Closed (Event Ended)";
    regTone = "is-closed";
  } else if (regMs) {
    if (now < regMs) {
      regLabel = `Open • Closes in ${formatDuration(regMs - now)}`;
      regTone = "";
    } else {
      regLabel = "Registration Closed";
      regTone = "is-closed";
    }
  }

  let kickLabel = "Live / Active";
  let kickTone = "";
  if (isCompleted) {
    kickLabel = "Event Completed";
    kickTone = "";
  } else if (startMs && now < startMs) {
    kickLabel = `Starts in ${formatDuration(startMs - now)}`;
    kickTone = "is-warn";
  } else if (t?.status === "live" || t?.status === "active") {
    kickLabel = "Matches In Progress";
  }

  let stageProgress = "Ready";
  if (detail) {
    if (detail.format_type === "head_to_head") {
      const total = (detail.matches || []).length;
      const done = (detail.matches || []).filter((m) => m.status === "completed").length;
      stageProgress = total > 0 ? `${done}/${total} Bracket Matches` : `${(detail.teams || []).length} Teams Registered`;
    } else {
      const totalL = (detail.lobbies || []).length;
      const doneL = (detail.lobbies || []).filter((l) => l.status === "completed").length;
      stageProgress = totalL > 0 ? `${doneL}/${totalL} Lobbies Scored` : `${(detail.teams || []).length} Participants`;
    }
  }

  return { regLabel, regTone, kickLabel, kickTone, stageProgress };
}

function renderTimelineCardsHtml(t, detail) {
  const info = computeTimelineInfo(t, detail);
  return `
    <div class="timeline-card">
      <div class="timeline-label">1. Reg Window</div>
      <div class="timeline-value">${escapeHtml(formatLocalDateTime(t?.registration_closes_at))}</div>
      <span class="timeline-badge ${info.regTone}">${escapeHtml(info.regLabel)}</span>
    </div>
    <div class="timeline-card">
      <div class="timeline-label">2. Event Kickoff</div>
      <div class="timeline-value">${escapeHtml(formatLocalDateTime(t?.starts_at))}</div>
      <span class="timeline-badge ${info.kickTone}">${escapeHtml(info.kickLabel)}</span>
    </div>
    <div class="timeline-card">
      <div class="timeline-label">3. Stage Progress</div>
      <div class="timeline-value">${escapeHtml(getGameMeta(t?.game_title).formatLabel)}</div>
      <span class="timeline-badge">${escapeHtml(info.stageProgress)}</span>
    </div>
  `;
}

/* =========================================================
   TOASTS, TICKER & POC AUTHENTICATION
   ========================================================= */
let toastTimer = null;
function showToast(message, isError = false) {
  if (!el.toastBanner) return;
  el.toastBanner.textContent = message;
  el.toastBanner.className = `toast-banner${isError ? " is-error" : ""}`;
  el.toastBanner.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.toastBanner.classList.add("hidden"), 4000);
}

function setTicker(message, timestampStr) {
  state.lastTickerMessage = message;
  state.lastTickerTime = timestampStr || new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  if (el.liveTickerText) el.liveTickerText.textContent = state.lastTickerMessage;
  if (el.liveTickerTime) el.liveTickerTime.textContent = state.lastTickerTime;
}

function setWsStatus(mode) {
  const normalized =
    mode === true ? "online" : mode === false ? "offline" : String(mode || "offline").toLowerCase();
  if (!el.wsStatusBadge || !el.wsStatusText) return;
  el.wsStatusBadge.className = `ws-badge ${normalized === "online" ? "is-online" : "is-offline"}`;
  el.wsStatusText.textContent =
    normalized === "online" ? "ONLINE" : normalized === "reconnecting" ? "RECONNECTING" : "OFFLINE";
  if (el.statTelemetryState) {
    el.statTelemetryState.textContent =
      normalized === "online" ? "LIVE WS" : normalized === "reconnecting" ? "RECONNECTING" : "STANDBY";
  }
}

async function verifyAdminKey(key) {
  if (!key) return false;
  try {
    const resp = await fetch("/api/v1/admin/verify", {
      method: "POST",
      headers: { "X-Admin-Key": key },
    });
    return resp.ok;
  } catch {
    return false;
  }
}

function applyPocUiState() {
  const unlocked = state.pocUnlocked;
  el.pocLoginBtn?.classList.toggle("hidden", unlocked);
  el.pocLockBtn?.classList.toggle("hidden", !unlocked);
  el.navCreateBtn?.classList.toggle("hidden", !unlocked);
  el.navSeedBtn?.classList.toggle("hidden", !unlocked);
  el.navPocLink?.classList.toggle("hidden", !unlocked);
  el.mobilePocLink?.classList.toggle("hidden", !unlocked);
  el.heroPocPill?.classList.toggle("hidden", !unlocked);
  el.pocStudio?.classList.toggle("hidden", !unlocked);
}

function lockPocMode(silent = false) {
  state.pocUnlocked = false;
  state.adminKey = "";
  sessionStorage.removeItem(ADMIN_STORAGE_KEY);
  applyPocUiState();
  if (!silent) showToast("POC Command Studio locked.");
}

async function adminFetch(url, options = {}) {
  const headers = { ...(options.headers || {}), "X-Admin-Key": state.adminKey };
  const resp = await fetch(url, { ...options, headers });
  if (resp.status === 401) {
    lockPocMode(true);
    showToast("POC authorization expired or invalid. Please log in again.", true);
    el.pocModal?.classList.remove("hidden");
  }
  return resp;
}

/* =========================================================
   WEBSOCKET LIVE TELEMETRY & DEDUPLICATION
   ========================================================= */
/*
 * Bounded two-tier deduplication strategy:
 * 1) Primary tournament-scoped FIFO Set (`MAX_SEEN_EVENT_IDS = 300`).
 * 2) Per-match bounded ID ring (`MAX_PER_MATCH_SEEN_IDS = 100` across at most
 *    `MAX_TRACKED_MATCH_CACHES = 32` LRU matches) plus preserved `MapVeto`s and
 *    latest `MAX_CACHED_EVENTS_PER_MATCH = 50` retained events across tournament refreshes.
 * Limitation: arbitrarily old duplicates evicted past both bounded caches with
 * out-of-window timestamps cannot be strictly rejected without persistent server-side
 * deduplication or a monotonic server replay sequence cursor.
 */
function resetSeenEvents(tournamentId = null) {
  const prevScope = state.seenScopeTournamentId;
  state.seenEventIds.clear();
  state.seenEventQueue = [];
  state.seenIdsByMatchId.clear();
  state.seenEvicted = false;
  state.inFlightEventIds.clear();
  state.seenScopeTournamentId = tournamentId;
  if (prevScope && tournamentId !== prevScope) {
    state.matchEventsByMatchId.clear();
  }
}

function isMatchInActiveScope(matchId) {
  if (!matchId || !state.activeTournament?.matches) return false;
  return state.activeTournament.matches.some((m) => m.id === matchId);
}

function recordMatchScopedSeenId(matchId, key) {
  if (!matchId || !key || !isMatchInActiveScope(matchId)) return;
  let bucket = state.seenIdsByMatchId.get(matchId);
  if (!bucket) {
    bucket = { set: new Set(), queue: [] };
  } else {
    // Refresh LRU insertion order for active match
    state.seenIdsByMatchId.delete(matchId);
  }
  state.seenIdsByMatchId.set(matchId, bucket);
  while (state.seenIdsByMatchId.size > MAX_TRACKED_MATCH_CACHES) {
    const oldestMatchId = state.seenIdsByMatchId.keys().next().value;
    if (oldestMatchId === undefined) break;
    state.seenIdsByMatchId.delete(oldestMatchId);
  }

  if (bucket.set.has(key)) return;
  bucket.set.add(key);
  bucket.queue.push(key);
  while (bucket.queue.length > MAX_PER_MATCH_SEEN_IDS) {
    const evicted = bucket.queue.shift();
    if (evicted !== undefined) bucket.set.delete(evicted);
  }
}

function isEventSeen(eventId, matchId = null) {
  if (!eventId) return false;
  const key = String(eventId);
  if (state.seenEventIds.has(key)) return true;

  if (matchId && isMatchInActiveScope(matchId)) {
    const bucket = state.seenIdsByMatchId.get(matchId);
    if (bucket?.set.has(key)) return true;

    const activeMatch = state.activeTournament.matches.find((m) => m.id === matchId);
    if (activeMatch) {
      if ((activeMatch.vetoes || []).some((v) => String(v?.id || "") === key)) return true;
      const retained = state.matchEventsByMatchId.get(matchId) || [];
      if (retained.some((ev) => String(ev?.event_id || ev?.id || "") === key)) return true;
      if ((activeMatch.events || []).some((ev) => String(ev?.id || "") === key)) return true;
    }
  }
  return false;
}

function recordSeenEvent(eventId, matchId = null, scopeTournamentId = null) {
  if (!eventId) return;
  if (scopeTournamentId && state.seenScopeTournamentId && scopeTournamentId !== state.seenScopeTournamentId) {
    return;
  }
  const key = String(eventId);
  if (matchId) {
    recordMatchScopedSeenId(matchId, key);
  }
  if (state.seenEventIds.has(key)) return;
  state.seenEventIds.add(key);
  state.seenEventQueue.push(key);
  while (state.seenEventQueue.length > MAX_SEEN_EVENT_IDS) {
    const oldest = state.seenEventQueue.shift();
    if (oldest !== undefined) {
      state.seenEventIds.delete(oldest);
      state.seenEvicted = true;
    }
  }
}

function computeWsReconnectDelay(attempt) {
  const exp = Math.min(Math.max(0, attempt), 6);
  return Math.min(WS_BASE_RECONNECT_MS * (2 ** exp), WS_MAX_RECONNECT_MS);
}

function recordLiveMatchEvent(matchId, eventObj) {
  if (!matchId || !eventObj) return;
  const list = [...(state.matchEventsByMatchId.get(matchId) || [])];
  const key = eventObj.event_id || eventObj.id || `${eventObj.game_number}-${eventObj.created_at || ""}`;
  if (key && list.some((x) => (x.event_id || x.id) === key)) return;
  list.push(eventObj);
  state.matchEventsByMatchId.set(matchId, list.slice(-MAX_CACHED_EVENTS_PER_MATCH));
}

function formatTickerFromEvent(payload, knownTitle = null) {
  const type = payload.event_type;
  const d = payload.data || {};
  if (type === "veto_update") {
    return `Map Veto Step ${d.step_order || ""}: ${String(d.action || "").toUpperCase()} — ${d.map_name || "Map"}`;
  }
  if (type === "score_update") {
    const p = d.payload || {};
    const sa = d.score_a ?? d.series_score_a ?? 0;
    const sb = d.score_b ?? d.series_score_b ?? 0;
    return `Live Score • Game ${d.game_number || 1} (${p.mode || "Series"}): ${p.score_a ?? 0} - ${p.score_b ?? 0} | Series ${sa}-${sb}`;
  }
  if (type === "match_completed") {
    return `Match Completed • Final series score ${d.score_a ?? 0}-${d.score_b ?? 0}. Bracket updated!`;
  }
  if (type === "match_status_updated") {
    const reasonSuffix = d.reason ? ` (${d.reason})` : "";
    return `Match status: ${String(d.previous_status || "").toUpperCase()} -> ${String(d.new_status || "").toUpperCase()}${reasonSuffix}`;
  }
  if (type === "result_corrected") {
    const after = d.after || {};
    return `Official Result Corrected (${after.score_a ?? 0}-${after.score_b ?? 0}): ${d.reason || "Score verified"}`;
  }
  if (type === "standings_update") {
    const leader = d.standings && d.standings[0] ? `${d.standings[0].team_name} leads with ${d.standings[0].total_points} pts` : "Standings recalculated";
    return `${d.lobby_name || "Lobby"} scored — ${leader}`;
  }
  if (type === "bracket_update") {
    const count = d.total_matches ?? d.match_count ?? 0;
    return `Bracket generated (${count} ${count === 1 ? "match" : "matches"} ready)`;
  }
  if (type === "schedule_update") {
    return `Tournament schedule & timeline updated (${d.status || "live"})`;
  }
  if (type === "tournament_deleted") {
    const title = d.title || knownTitle || "Tournament";
    return `Event "${title}" was removed by POC.`;
  }
  return `Telemetry update received (${type})`;
}

function closeActiveWebSocket() {
  clearTimeout(state.wsReconnectTimer);
  state.wsReconnectTimer = null;
  state.wsConnectionGen += 1;
  if (state.ws) {
    state.wsClosingIntentionally = true;
    try {
      state.ws.close();
    } catch {
      // Ignore close error on already-closed socket
    }
    state.ws = null;
  }
  state.wsRoomType = null;
  state.wsTargetId = null;
  state.wsRoomKey = null;
  state.wsTournamentId = null;
}

function mergeMatchEvents(existingList, incomingList) {
  const merged = [...(existingList || [])];
  const seenKeys = new Set(
    merged.map((ev) => String(ev?.event_id || ev?.id || `${ev?.game_number || 0}-${ev?.created_at || ""}`)),
  );
  (incomingList || []).forEach((ev) => {
    const k = String(ev?.event_id || ev?.id || `${ev?.game_number || 0}-${ev?.created_at || ""}`);
    if (!seenKeys.has(k)) {
      seenKeys.add(k);
      merged.push(ev);
    }
  });
  return merged.slice(-MAX_CACHED_EVENTS_PER_MATCH);
}

function bumpMatchUpdateGen(matchId) {
  if (!matchId) return 0;
  const nextGen = (state.matchUpdateGenByMatchId.get(matchId) || 0) + 1;
  state.matchUpdateGenByMatchId.set(matchId, nextGen);
  return nextGen;
}

function applyWsMatchState(payload) {
  if (!payload || !payload.match_id) return;
  const nowMs = Date.now();
  const prevWsMs = state.lastWsEventAtByMatchId.get(payload.match_id) || 0;
  state.lastWsEventAtByMatchId.set(payload.match_id, Math.max(prevWsMs, nowMs));
  bumpMatchUpdateGen(payload.match_id);

  const t = state.activeTournament;
  if (!t || !Array.isArray(t.matches)) return;
  const idx = t.matches.findIndex((m) => m.id === payload.match_id);
  if (idx < 0) return;

  const d = payload.data || {};
  const m = { ...t.matches[idx] };
  if (payload.event_type === "score_update") {
    if (d.score_a !== undefined) m.score_a = d.score_a;
    if (d.score_b !== undefined) m.score_b = d.score_b;
    if (m.status === "pending" || m.status === "scheduled") m.status = "in_progress";
  } else if (payload.event_type === "match_status_updated" && d.new_status) {
    m.status = d.new_status;
  } else if (payload.event_type === "match_completed") {
    m.status = "completed";
    if (d.winner_id !== undefined) m.winner_id = d.winner_id;
    if (d.score_a !== undefined) m.score_a = d.score_a;
    if (d.score_b !== undefined) m.score_b = d.score_b;
  } else if (payload.event_type === "result_corrected") {
    const after = d.after || {};
    if (after.winner_id !== undefined) m.winner_id = after.winner_id;
    if (after.score_a !== undefined) m.score_a = after.score_a;
    if (after.score_b !== undefined) m.score_b = after.score_b;
  } else if (payload.event_type === "veto_update" && d.step_order) {
    const vetoes = [...(m.vetoes || [])];
    if (!vetoes.some((v) => v.step_order === d.step_order)) {
      vetoes.push({
        id: payload.event_id || null,
        step_order: d.step_order,
        team_id: d.team_id ?? null,
        action: d.action,
        map_name: d.map_name,
      });
      m.vetoes = vetoes;
    }
  }
  t.matches[idx] = m;
}

async function hydrateActiveMatchDetailed(matchId, expectedConnGen = null, expectedTournamentId = null) {
  if (!matchId) return { status: "error", detail: null };
  const fetchStartedAt = Date.now();
  const requestTournamentId = expectedTournamentId ?? (state.activeTournament?.id || null);
  const startMatchGen = state.matchUpdateGenByMatchId.get(matchId) || 0;
  const startSelectGen = state.tournamentSelectGen;

  try {
    const resp = await fetch(`/api/v1/matches/${matchId}`);
    if (!resp.ok) return { status: "error", detail: null };
    const detail = await resp.json();

    // Discard late hydration responses if the user switched match, tournament, or WS connection.
    if (state.selectedMatchId !== matchId) return { status: "switched", detail: null };
    if (state.tournamentSelectGen !== startSelectGen) return { status: "switched", detail: null };
    if (expectedConnGen !== null && expectedConnGen !== state.wsConnectionGen) {
      return { status: "switched", detail: null };
    }
    if (requestTournamentId && state.activeTournament?.id !== detail.tournament_id) {
      return { status: "switched", detail: null };
    }
    if (requestTournamentId && state.seenScopeTournamentId && state.seenScopeTournamentId !== detail.tournament_id) {
      return { status: "switched", detail: null };
    }

    const events = Array.isArray(detail.events) ? detail.events : [];
    const currentMatchGen = state.matchUpdateGenByMatchId.get(matchId) || 0;
    const hasNewerWsState = currentMatchGen !== startMatchGen;

    if (hasNewerWsState) {
      // Preserve newer WS match fields and append only unseen historical events.
      const existing = state.matchEventsByMatchId.get(matchId) || [];
      state.matchEventsByMatchId.set(matchId, mergeMatchEvents(events, existing));
      events.forEach((ev) => {
        if (ev?.id) recordSeenEvent(ev.id, matchId, detail.tournament_id);
      });
      return { status: "superseded_by_ws", detail: null };
    }

    // Reconcile persisted chronological events and mark their IDs as seen.
    state.matchEventsByMatchId.set(matchId, events.slice(-MAX_CACHED_EVENTS_PER_MATCH));
    events.forEach((ev) => {
      if (ev?.id) recordSeenEvent(ev.id, matchId, detail.tournament_id);
    });
    state.lastRestSyncByMatchId.set(matchId, fetchStartedAt);

    // Patch authoritative match fields into activeTournament without stale overwrite.
    const t = state.activeTournament;
    if (t && t.id === detail.tournament_id && Array.isArray(t.matches)) {
      const idx = t.matches.findIndex((m) => m.id === matchId);
      if (idx >= 0) {
        t.matches[idx] = {
          ...t.matches[idx],
          status: detail.status,
          winner_id: detail.winner_id,
          score_a: detail.score_a,
          score_b: detail.score_b,
          completed_at: detail.completed_at,
          vetoes: [...(detail.vetoes || t.matches[idx].vetoes || [])],
          events: [...events].slice(-MAX_CACHED_EVENTS_PER_MATCH),
        };
      }
      renderH2HStage(t);
      renderBroadcast();
      renderPocStudio();
    }
    return { status: "hydrated", detail };
  } catch {
    return { status: "error", detail: null };
  }
}

async function hydrateActiveMatch(matchId, expectedConnGen = null, expectedTournamentId = null) {
  const result = await hydrateActiveMatchDetailed(matchId, expectedConnGen, expectedTournamentId);
  return result.status === "hydrated" ? result.detail : null;
}

function isStaleWsEvent(payload) {
  if (!payload || !payload.match_id) return false;
  const t = state.activeTournament;
  const localMatch = t?.matches?.find((m) => m.id === payload.match_id) || null;
  // Never let an older non-correction event regress an already completed match locally.
  if (
    localMatch &&
    localMatch.status === "completed" &&
    ["score_update", "veto_update", "match_status_updated"].includes(payload.event_type)
  ) {
    return true;
  }
  if (payload.timestamp) {
    const evMs = new Date(payload.timestamp).getTime();
    const lastSyncMs = state.lastRestSyncByMatchId.get(payload.match_id) || 0;
    if (!Number.isNaN(evMs) && lastSyncMs > 0 && evMs + 500 < lastSyncMs) {
      return true;
    }
  }
  return false;
}

function connectTelemetryWs(targetType, targetId, { isReconnect = false } = {}) {
  if (!targetType || !targetId) return;
  const roomKey = `${targetType}:${targetId}`;
  if (!isReconnect && state.ws && state.wsRoomKey === roomKey && state.ws.readyState <= 1) {
    return;
  }

  closeActiveWebSocket();
  if (!isReconnect) {
    state.wsReconnectAttempts = 0;
  }

  const connGen = state.wsConnectionGen;
  state.wsClosingIntentionally = false;
  state.wsRoomType = targetType;
  state.wsTargetId = targetId;
  state.wsRoomKey = roomKey;
  if (targetType === "tournament") {
    state.wsTournamentId = targetId;
  }

  const loc = typeof location !== "undefined" ? location : { protocol: "http:", host: "localhost" };
  const proto = loc.protocol === "https:" ? "wss:" : "ws:";
  const path = targetType === "match" ? `/ws/matches/${targetId}` : `/ws/tournaments/${targetId}`;
  const socket = new WebSocket(`${proto}//${loc.host}${path}`);
  state.ws = socket;

  socket.onopen = async () => {
    if (connGen !== state.wsConnectionGen) return;
    const recoveredFromReconnect = isReconnect || state.wsReconnectAttempts > 0;
    state.wsReconnectAttempts = 0;
    setWsStatus("online");

    // REST remains source of truth: refresh tournament on reconnect, then hydrate active match.
    const openTournamentId = state.activeTournament?.id || null;
    const openSwitchGen = state.tournamentSwitchGen;
    if (recoveredFromReconnect && openTournamentId) {
      const refreshed = await selectTournament(openTournamentId, false, false);
      if (
        !refreshed ||
        connGen !== state.wsConnectionGen ||
        state.tournamentSwitchGen !== openSwitchGen
      ) {
        return;
      }
      await refreshAllDetails();
      if (connGen !== state.wsConnectionGen || state.tournamentSwitchGen !== openSwitchGen) {
        return;
      }
      renderFixtures();
      renderHighlights();
      renderStats();
    }
    if (targetType === "match") {
      await hydrateActiveMatchDetailed(targetId, connGen, state.activeTournament?.id || openTournamentId);
    }
  };

  socket.onmessage = async (event) => {
    if (connGen !== state.wsConnectionGen) return;
    let payload;
    try {
      payload = JSON.parse(event.data);
    } catch {
      return;
    }

    const msgTournamentId =
      payload?.tournament_id || (targetType === "tournament" ? targetId : state.activeTournament?.id || null);
    const startSelectGen = state.tournamentSelectGen;
    const startSwitchGen = state.tournamentSwitchGen;
    const evId = payload?.event_id || payload?.data?.event_id || null;
    const evKey = evId ? String(evId) : null;
    if (evKey && (isEventSeen(evKey, payload.match_id) || state.inFlightEventIds.has(evKey))) {
      return;
    }

    if (evKey) state.inFlightEventIds.add(evKey);
    try {
      if (isStaleWsEvent(payload)) {
        if (payload.match_id) {
          const res = await hydrateActiveMatchDetailed(payload.match_id, connGen, msgTournamentId);
          if (connGen !== state.wsConnectionGen || state.tournamentSelectGen !== startSelectGen) {
            return;
          }
          if (res.status === "hydrated" || res.status === "superseded_by_ws") {
            if (evId) recordSeenEvent(evId, payload.match_id, msgTournamentId);
          }
          return;
        }
        if (evId && connGen === state.wsConnectionGen && state.tournamentSelectGen === startSelectGen) {
          recordSeenEvent(evId, null, msgTournamentId);
        }
        return;
      }

      if (msgTournamentId && state.activeTournament?.id && state.activeTournament.id !== msgTournamentId) {
        return;
      }

      const deletedId = payload.tournament_id || (targetType === "tournament" ? targetId : state.activeTournament?.id);
      const knownTitle = state.tournaments.find((x) => x.id === deletedId)?.title || null;
      setTicker(formatTickerFromEvent(payload, knownTitle));

      if (payload.match_id) {
        if (payload.event_type === "score_update") {
          recordLiveMatchEvent(payload.match_id, payload.data);
        } else if (payload.event_type === "match_status_updated") {
          recordLiveMatchEvent(payload.match_id, {
            id: payload.event_id || payload.data?.event_id,
            game_number: 1,
            event_type: "status_change",
            payload: payload.data,
            created_at: payload.timestamp,
          });
        } else if (payload.event_type === "result_corrected") {
          recordLiveMatchEvent(payload.match_id, {
            id: payload.event_id || payload.data?.event_id,
            game_number: 1,
            event_type: "result_correction",
            payload: payload.data,
            created_at: payload.timestamp,
          });
        }
        applyWsMatchState(payload);
      }

      if (payload.event_type === "tournament_deleted") {
        if (connGen !== state.wsConnectionGen || state.tournamentSelectGen !== startSelectGen) return;
        if (evId) recordSeenEvent(evId, payload.match_id, msgTournamentId);
        state.tournaments = state.tournaments.filter((x) => x.id !== deletedId);
        state.detailsById.delete(deletedId);
        if (state.activeTournament?.id === deletedId) {
          closeActiveWebSocket();
          state.activeTournament = null;
          state.selectedMatchId = null;
          state.refereeMatchId = null;
        }
        await loadHub();
        return;
      }

      const activeTid = state.activeTournament?.id;
      let activeGenCheck = startSelectGen;
      if (activeTid && (!payload.tournament_id || payload.tournament_id === activeTid)) {
        const refreshed = await selectTournament(activeTid, false, false);
        activeGenCheck = state.tournamentSelectGen;
        if (
          !refreshed ||
          connGen !== state.wsConnectionGen ||
          state.tournamentSwitchGen !== startSwitchGen ||
          state.activeTournament?.id !== activeTid
        ) {
          return;
        }
        if (targetType === "match" && state.selectedMatchId === targetId) {
          await hydrateActiveMatchDetailed(targetId, connGen, activeTid);
          if (
            connGen !== state.wsConnectionGen ||
            state.tournamentSwitchGen !== startSwitchGen ||
            state.tournamentSelectGen !== activeGenCheck
          ) {
            return;
          }
        }
        await refreshAllDetails();
        if (
          connGen !== state.wsConnectionGen ||
          state.tournamentSwitchGen !== startSwitchGen ||
          state.tournamentSelectGen !== activeGenCheck
        ) {
          return;
        }
        renderFixtures();
        renderHighlights();
        renderStats();
      }

      // Mark processed only after state updates and reconciliation complete cleanly in the same scope.
      if (
        evId &&
        connGen === state.wsConnectionGen &&
        state.tournamentSwitchGen === startSwitchGen &&
        state.tournamentSelectGen === activeGenCheck &&
        (!msgTournamentId || !state.seenScopeTournamentId || state.seenScopeTournamentId === msgTournamentId)
      ) {
        recordSeenEvent(evId, payload.match_id, msgTournamentId);
      }
    } catch {
      // Leave evId unmarked if processing aborted unexpectedly so recovery/retry can succeed.
    } finally {
      if (evKey) state.inFlightEventIds.delete(evKey);
    }
  };

  socket.onclose = () => {
    if (connGen !== state.wsConnectionGen) return;
    if (state.wsClosingIntentionally) return;

    const stillRelevant =
      targetType === "match"
        ? state.selectedMatchId === targetId
        : state.activeTournament?.id === targetId;

    if (!stillRelevant) {
      setWsStatus("offline");
      return;
    }

    const delay = computeWsReconnectDelay(state.wsReconnectAttempts);
    state.wsReconnectAttempts += 1;
    setWsStatus("reconnecting");
    clearTimeout(state.wsReconnectTimer);
    state.wsReconnectTimer = setTimeout(() => {
      if (connGen === state.wsConnectionGen) {
        connectTelemetryWs(targetType, targetId, { isReconnect: true });
      }
    }, delay);
  };

  socket.onerror = () => {
    if (connGen !== state.wsConnectionGen) return;
    setWsStatus("offline");
  };
}

function connectTournamentWs(tournamentId) {
  connectTelemetryWs("tournament", tournamentId);
}

function syncTelemetrySubscription(tournament) {
  if (!tournament) return;
  if (tournament.format_type === "head_to_head" && state.selectedMatchId) {
    connectTelemetryWs("match", state.selectedMatchId);
  } else {
    connectTelemetryWs("tournament", tournament.id);
  }
}

/* =========================================================
   DATA LOADING & POLLING HYDRATION
   ========================================================= */
async function refreshAllDetails() {
  const results = await Promise.all(
    state.tournaments.map(async (t) => {
      try {
        const resp = await fetch(`/api/v1/tournaments/${t.id}`);
        if (!resp.ok) return null;
        const detail = await resp.json();
        state.detailsById.set(t.id, detail);
        return detail;
      } catch {
        return null;
      }
    }),
  );
  return results.filter(Boolean);
}

async function selectTournament(tournamentId, reconnectWs = true, resetTickerOnSwitch = true) {
  if (!tournamentId) return false;
  const prevTournament = state.activeTournament;
  const prevId = prevTournament?.id || null;
  const isBackgroundRefresh = !reconnectWs && prevId === tournamentId;

  if (isBackgroundRefresh && state.pendingTournamentId && state.pendingTournamentId !== tournamentId) {
    return false;
  }

  const requestSwitchGen = isBackgroundRefresh ? state.tournamentSwitchGen : ++state.tournamentSwitchGen;
  const requestSelectGen = ++state.tournamentSelectGen;
  if (!isBackgroundRefresh) {
    state.pendingTournamentId = tournamentId;
  }

  try {
    const matchGenAtStart = new Map(state.matchUpdateGenByMatchId);
    const resp = await fetch(`/api/v1/tournaments/${tournamentId}`);
    if (!resp.ok) return false;
    const detail = await resp.json();

    if (requestSwitchGen !== state.tournamentSwitchGen) return false;
    if (isBackgroundRefresh) {
      if (state.pendingTournamentId && state.pendingTournamentId !== tournamentId) return false;
      if (requestSelectGen !== state.tournamentSelectGen) return false;
    }

    // Preserve retained match event history and newer WS updates across same-tournament refreshes.
    if (prevTournament && prevTournament.id === detail.id && Array.isArray(detail.matches)) {
      const prevById = new Map((prevTournament.matches || []).map((m) => [m.id, m]));
      detail.matches = detail.matches.map((dm) => {
        const pm = prevById.get(dm.id);
        const cached = state.matchEventsByMatchId.get(dm.id) || [];
        const base = { ...dm };
        if (!Array.isArray(base.events) && (pm?.events?.length || cached.length)) {
          base.events = [...(pm?.events || cached)].slice(-MAX_CACHED_EVENTS_PER_MATCH);
        }
        if (pm && (state.matchUpdateGenByMatchId.get(dm.id) || 0) > (matchGenAtStart.get(dm.id) || 0)) {
          base.status = pm.status;
          base.score_a = pm.score_a;
          base.score_b = pm.score_b;
          base.winner_id = pm.winner_id;
          base.vetoes = [...(pm.vetoes || base.vetoes || [])];
        }
        return base;
      });
    }

    state.detailsById.set(detail.id, detail);
    state.activeTournament = detail;

    if (state.seenScopeTournamentId !== detail.id) {
      resetSeenEvents(detail.id);
    }

    if (resetTickerOnSwitch && prevId && prevId !== detail.id) {
      const meta = getGameMeta(detail.game_title);
      setTicker(`Now viewing ${detail.title} (${meta.shortName}) — ${(detail.status || "live").toUpperCase()}`, "LIVE");
    }

    if (detail.format_type === "head_to_head") {
      const matches = detail.matches || [];
      const currentValid = matches.some((m) => m.id === state.selectedMatchId);
      if (!currentValid) {
        const preferred =
          matches.find((m) => m.status === "live" || m.status === "in_progress") ||
          matches.find((m) => m.team_a_id && m.team_b_id && m.status !== "completed") ||
          matches[0];
        state.selectedMatchId = preferred ? preferred.id : null;
      }
    } else {
      state.selectedMatchId = null;
      state.refereeMatchId = null;
      const lobbies = detail.lobbies || [];
      const tabValid =
        state.activeLobbyTab === "overall" || lobbies.some((l) => l.id === state.activeLobbyTab);
      if (!tabValid) state.activeLobbyTab = "overall";
    }

    const slides = getHeroSlides();
    const slideIdx = slides.findIndex((s) => s.tournament?.id === detail.id);
    if (slideIdx >= 0) state.heroSlideIndex = slideIdx;

    renderHero();
    renderGamePosters();
    renderTournamentSwitcher();
    renderStage();
    renderBroadcast();
    renderPocStudio();

    if (reconnectWs) {
      syncTelemetrySubscription(detail);
    }
    return true;
  } catch {
    showToast("Failed to load tournament telemetry.", true);
    return false;
  } finally {
    if (!isBackgroundRefresh && requestSwitchGen === state.tournamentSwitchGen && state.pendingTournamentId === tournamentId) {
      state.pendingTournamentId = null;
    }
  }
}

async function loadHub() {
  const switchGenAtLoad = state.tournamentSwitchGen;
  try {
    const resp = await fetch("/api/v1/tournaments");
    if (!resp.ok) throw new Error("Failed to fetch tournaments");
    state.tournaments = await resp.json();
    await refreshAllDetails();
    if (state.tournamentSwitchGen !== switchGenAtLoad) return;

    if (state.tournaments.length === 0) {
      state.activeTournament = null;
      state.selectedMatchId = null;
      setWsStatus(false);
    } else {
      const preferredId =
        state.activeTournament && state.tournaments.some((t) => t.id === state.activeTournament.id)
          ? state.activeTournament.id
          : state.tournaments[0].id;
      await selectTournament(preferredId, true);
    }

    renderHero();
    renderGamePosters();
    renderTournamentSwitcher();
    renderStage();
    renderBroadcast();
    renderFixtures();
    renderHighlights();
    renderStats();
    renderPocStudio();
  } catch {
    showToast("Unable to connect to SideQuest SIG API.", true);
  }
}

/* =========================================================
   SECTION 2: HERO SHOWCASE CAROUSEL
   ========================================================= */
function getHeroSlides() {
  if (state.tournaments.length > 0) {
    return state.tournaments.map((t) => ({
      tournament: state.detailsById.get(t.id) || t,
      gameMeta: getGameMeta(t.game_title),
    }));
  }
  return GAME_ORDER.map((g) => ({
    tournament: null,
    gameMeta: getGameMeta(g),
  }));
}

function renderHero() {
  const slides = getHeroSlides();
  if (state.heroSlideIndex >= slides.length) state.heroSlideIndex = 0;
  const slide = slides[state.heroSlideIndex] || slides[0];
  const t = slide.tournament;
  const meta = slide.gameMeta;

  if (el.heroBackdropArt) {
    el.heroBackdropArt.style.backgroundImage = `url('${meta.asset}')`;
  }
  if (el.heroArtwork) {
    el.heroArtwork.dataset.gameKey = meta.key;
    el.heroArtwork.innerHTML = renderKeyArtImg(meta.key, meta.name);
  }
  if (el.heroGameKicker) {
    el.heroGameKicker.textContent = `${meta.name} • ${meta.kicker}`;
    el.heroGameKicker.style.color = meta.accent;
  }

  if (t) {
    const status = (t.status || "upcoming").toLowerCase();
    const pillClass =
      status === "completed" ? "is-completed" : status === "live" || status === "active" ? "is-live" : "is-upcoming";
    const statusText =
      status === "completed" ? "COMPLETED" : status === "live" || status === "active" ? "LIVE NOW" : "UPCOMING";

    el.heroStatusPill.className = `status-pill ${pillClass}`;
    el.heroStatusPill.textContent = `● ${statusText}`;
    el.heroTitle.textContent = t.title;

    const detail = state.detailsById.get(t.id);
    const teamCount = detail?.teams?.length ?? 0;
    const roundInfo =
      t.format_type === "head_to_head"
        ? `${(detail?.matches || []).length} bracket fixtures • ${t.veto_enabled ? "Server-enforced Map Veto" : "Direct Scoreline"}`
        : `${(detail?.lobbies || []).length} ${(detail?.lobbies || []).length === 1 ? "lobby" : "lobbies"} • Cumulative placement & kill leaderboard`;

    el.heroSubtitle.textContent = `${roundInfo} for SideQuest SIG at Scaler School of Technology.`;
    el.heroChips.innerHTML = `
      <span class="meta-chip"><strong>Format:</strong> ${escapeHtml(meta.formatLabel)}</span>
      <span class="meta-chip"><strong>Roster:</strong> ${teamCount} ${t.format_type === "ffa_lobby" ? "Players" : "Squads"}</span>
      <span class="meta-chip"><strong>Engine:</strong> ${t.veto_enabled ? "Veto + Bracket" : t.format_type === "head_to_head" ? "Elimination" : "Lobby Standings"}</span>
    `;
    el.heroTimeline.innerHTML = renderTimelineCardsHtml(t, detail);
    el.heroPrimaryCta.textContent = t.format_type === "head_to_head" ? "View Live Bracket" : "View Standings";
  } else {
    el.heroStatusPill.className = "status-pill is-upcoming";
    el.heroStatusPill.textContent = "ARENA READY";
    el.heroTitle.textContent = `SIDEQUEST SIG — ${meta.shortName}`;
    el.heroSubtitle.textContent =
      "Official collegiate esports telemetry hub for Scaler School of Technology. No active tournaments have been launched yet.";
    el.heroChips.innerHTML = `
      <span class="meta-chip"><strong>Title:</strong> ${escapeHtml(meta.name)}</span>
      <span class="meta-chip"><strong>Format:</strong> ${escapeHtml(meta.formatLabel)}</span>
    `;
    el.heroTimeline.innerHTML = "";
    el.heroPrimaryCta.textContent = "Explore Titles";
  }

  el.heroDots.innerHTML = slides
    .map(
      (_, idx) =>
        `<button type="button" class="carousel-dot ${idx === state.heroSlideIndex ? "is-active" : ""}" data-slide-idx="${idx}" aria-label="Slide ${idx + 1}"></button>`,
    )
    .join("");
}

/* =========================================================
   SECTION 3: 5 GAME POSTER CARDS & SWITCHER
   ========================================================= */
function renderGamePosters() {
  const cardsHtml = GAME_ORDER.map((gameKey) => {
    const meta = getGameMeta(gameKey);
    const matching = state.tournaments.filter((t) => t.game_title === gameKey);
    const activeEvent =
      matching.find((t) => t.id === state.activeTournament?.id) || matching[0] || null;
    const isSelected =
      state.filterGame === gameKey || state.activeTournament?.game_title === gameKey;

    let badgeText = "NO EVENT";
    let badgeClass = "";
    if (activeEvent) {
      const s = (activeEvent.status || "").toLowerCase();
      if (s === "completed") {
        badgeText = "COMPLETED";
        badgeClass = "is-completed";
      } else if (s === "live" || s === "active") {
        badgeText = "LIVE";
        badgeClass = "is-live";
      } else {
        badgeText = "UPCOMING";
        badgeClass = "is-upcoming";
      }
    }

    const detail = activeEvent ? state.detailsById.get(activeEvent.id) : null;
    const countLabel = activeEvent
      ? `${detail?.teams?.length ?? 0} Registered • ${activeEvent.title}`
      : "Awaiting schedule";

    return `
      <button type="button" class="poster-card ${isSelected ? "is-selected" : ""}" style="--card-accent:${meta.accent}" data-game-key="${gameKey}">
        <div class="poster-accent-line"></div>
        <div class="poster-media">${renderKeyArtImg(gameKey, meta.name)}</div>
        <div class="poster-scrim"></div>
        <div class="poster-top-bar">
          <span class="status-pill ${badgeClass}">${escapeHtml(badgeText)}</span>
          ${matching.length > 1 ? `<span class="status-pill">${matching.length} Events</span>` : ""}
        </div>
        <div class="poster-content">
          <div class="poster-format">${escapeHtml(meta.formatLabel)}</div>
          <h3 class="poster-title">${escapeHtml(meta.shortName)}</h3>
          <div class="poster-meta">${escapeHtml(countLabel)}</div>
        </div>
      </button>
    `;
  }).join("");

  el.posterGrid.innerHTML = cardsHtml;
}

function renderTournamentSwitcher() {
  const filtered =
    state.filterGame === "all"
      ? state.tournaments
      : state.tournaments.filter((t) => t.game_title === state.filterGame);

  if (filtered.length <= 1 && state.filterGame === "all") {
    el.tournamentSwitcherBar.classList.add("hidden");
    return;
  }

  if (filtered.length === 0) {
    el.tournamentSwitcherBar.classList.remove("hidden");
    el.tournamentSwitcherBar.innerHTML = `<span class="text-muted" style="font-size:0.82rem;color:var(--text-secondary);">No tournaments currently listed for <strong>${escapeHtml(getGameMeta(state.filterGame).name)}</strong>.</span>`;
    return;
  }

  el.tournamentSwitcherBar.classList.remove("hidden");
  el.tournamentSwitcherBar.innerHTML = filtered
    .map((t) => {
      const isActive = state.activeTournament?.id === t.id;
      return `<button type="button" class="switcher-pill ${isActive ? "is-active" : ""}" data-switch-tid="${t.id}">${escapeHtml(t.title)} (${escapeHtml(getGameMeta(t.game_title).shortName)})</button>`;
    })
    .join("");
}

/* =========================================================
   SECTION 5: STANDINGS & BRACKET STAGE
   ========================================================= */
function renderStage() {
  const t = state.activeTournament;
  if (!t) {
    el.stageEmptyState.classList.remove("hidden");
    el.stageContent.classList.add("hidden");
    return;
  }

  el.stageEmptyState.classList.add("hidden");
  el.stageContent.classList.remove("hidden");

  const meta = getGameMeta(t.game_title);
  el.stageGameBadge.textContent = meta.shortName.toUpperCase();
  el.stageGameBadge.style.borderColor = meta.accent;
  el.stageGameBadge.style.color = meta.accent;
  el.stageFormatBadge.textContent = meta.formatLabel.toUpperCase();

  const st = (t.status || "upcoming").toLowerCase();
  el.stageStatusBadge.className = `status-pill ${st === "completed" ? "is-completed" : st === "live" || st === "active" ? "is-live" : "is-upcoming"}`;
  el.stageStatusBadge.textContent = st === "completed" ? "COMPLETED" : st === "live" || st === "active" ? "LIVE" : "UPCOMING";

  el.stageTitle.textContent = t.title;
  el.stageRulesHint.textContent =
    t.format_type === "head_to_head"
      ? `${t.veto_enabled ? "Server-enforced Map Veto" : "Direct Scoreline"} • Single Elimination Bracket`
      : `Scoring: ${t.rules_config?.kill_points ?? 1} pt per kill + Official Placement Matrix`;

  el.stageTimeline.innerHTML = renderTimelineCardsHtml(t, t);

  if (t.format_type === "head_to_head") {
    el.h2hStage.classList.remove("hidden");
    el.lobbyStage.classList.add("hidden");
    renderH2HStage(t);
  } else {
    el.h2hStage.classList.add("hidden");
    el.lobbyStage.classList.remove("hidden");
    renderLobbyStage(t);
  }
}

function getTeamMap(t) {
  return new Map((t?.teams || []).map((tm) => [tm.id, tm]));
}

function roundLabel(roundNum, totalRounds) {
  if (roundNum === totalRounds) return "Grand Finals";
  if (roundNum === totalRounds - 1) return "Semifinals";
  if (roundNum === totalRounds - 2) return "Quarterfinals";
  return `Round ${roundNum}`;
}

function renderH2HStage(t) {
  const matches = t.matches || [];
  if (matches.length === 0) {
    el.bracketGrid.innerHTML = "";
    el.h2hAwaitingBracket.classList.remove("hidden");
    return;
  }
  el.h2hAwaitingBracket.classList.add("hidden");

  const teamMap = getTeamMap(t);
  const maxRound = Math.max(...matches.map((m) => m.round_number));
  let columnsHtml = "";

  for (let r = 1; r <= maxRound; r += 1) {
    const roundMatches = matches
      .filter((m) => m.round_number === r)
      .sort((a, b) => a.match_number - b.match_number);

    const cards = roundMatches
      .map((m) => {
        const teamA = m.team_a_id ? teamMap.get(m.team_a_id) : null;
        const teamB = m.team_b_id ? teamMap.get(m.team_b_id) : null;
        const isSelected = m.id === state.selectedMatchId;
        const winA = m.winner_id && m.winner_id === m.team_a_id;
        const winB = m.winner_id && m.winner_id === m.team_b_id;
        return `
          <button type="button" class="bracket-match-card ${isSelected ? "is-selected" : ""}" data-match-id="${m.id}">
            <div style="display:flex;justify-content:space-between;font-size:0.68rem;color:var(--text-muted);text-transform:uppercase;letter-spacing:0.08em;margin-bottom:0.4rem;">
              <span>Match #${m.match_number} • BO${m.best_of}</span>
              <span>${escapeHtml((m.status || "pending").toUpperCase())}</span>
            </div>
            <div class="bracket-team-row ${winA ? "is-winner" : ""}">
              <span style="display:flex;align-items:center;gap:0.45rem;">
                ${teamA ? getTeamCrestSvg(teamA.tag) : ""}
                <span>${escapeHtml(teamA ? teamA.name : "TBD")}</span>
              </span>
              <span class="font-mono-num">${m.score_a ?? 0}</span>
            </div>
            <div class="bracket-team-row ${winB ? "is-winner" : ""}">
              <span style="display:flex;align-items:center;gap:0.45rem;">
                ${teamB ? getTeamCrestSvg(teamB.tag) : ""}
                <span>${escapeHtml(teamB ? teamB.name : "TBD")}</span>
              </span>
              <span class="font-mono-num">${m.score_b ?? 0}</span>
            </div>
          </button>
        `;
      })
      .join("");

    columnsHtml += `
      <div class="bracket-round">
        <div class="bracket-round-label">${escapeHtml(roundLabel(r, maxRound))}</div>
        ${cards}
      </div>
    `;
  }

  el.bracketGrid.innerHTML = columnsHtml;
}

function renderPodiumStrip(rows, isSolo) {
  if (!rows || rows.length === 0) {
    el.podiumStrip.innerHTML = "";
    return;
  }
  const top3 = rows.slice(0, 3);
  const rankTitles = ["#1 GOLD", "#2 SILVER", "#3 BRONZE"];
  el.podiumStrip.innerHTML = top3
    .map((row, i) => {
      const hasWins = typeof row.wins === "number";
      const winsWord = row.wins === 1 ? (isSolo ? "Win" : "Win") : "Wins";
      return `
        <div class="podium-card rank-${i + 1}">
          <div style="display:flex;align-items:center;gap:0.75rem;min-width:0;">
            ${getTeamCrestSvg(row.team_tag)}
            <div style="min-width:0;">
              <div style="font-size:0.68rem;font-weight:800;letter-spacing:0.12em;color:var(--text-muted);">${rankTitles[i]}</div>
              <div style="font-weight:700;font-size:1rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(row.team_name)}</div>
              <div style="font-size:0.75rem;color:var(--text-secondary);">${row.kills} Kills${hasWins ? ` • ${row.wins} ${winsWord}` : ""}</div>
            </div>
          </div>
          <div style="text-align:right;flex-shrink:0;">
            <div class="font-display font-mono-num" style="font-size:1.75rem;font-weight:800;line-height:1;">${row.total_points}</div>
            <div style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase;letter-spacing:0.08em;">PTS</div>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderLobbyStage(t) {
  const lobbies = [...(t.lobbies || [])].sort((a, b) => a.lobby_number - b.lobby_number);
  const isSolo = t.format_type === "ffa_lobby";
  const winHeader = t.game_title === "bgmi" ? "WWCD" : t.game_title === "free_fire" ? "Booyah" : "Wins";

  const tabsHtml = [
    `<button type="button" class="tab-pill ${state.activeLobbyTab === "overall" ? "is-active" : ""}" data-lobby-tab="overall">Overall Standings</button>`,
    ...lobbies.map((l) => {
      const active = state.activeLobbyTab === l.id;
      const dot = l.status === "completed" ? "✓" : "•";
      return `<button type="button" class="tab-pill ${active ? "is-active" : ""}" data-lobby-tab="${l.id}">${dot} ${escapeHtml(l.name)}</button>`;
    }),
  ].join("");
  el.lobbyTabs.innerHTML = tabsHtml;

  const selectedLobby =
    state.activeLobbyTab === "overall"
      ? null
      : lobbies.find((l) => l.id === state.activeLobbyTab) || null;

  if (state.pocUnlocked && selectedLobby && selectedLobby.status === "completed") {
    el.lobbyTabActions.innerHTML = `<button type="button" class="btn btn-secondary btn-sm" id="edit-current-lobby-btn">Edit ${escapeHtml(selectedLobby.name)} Sheet</button>`;
    const editBtn = document.getElementById("edit-current-lobby-btn");
    if (editBtn) {
      editBtn.addEventListener("click", () => {
        state.editingLobbyId = selectedLobby.id;
        if (el.lobbySelect) el.lobbySelect.value = selectedLobby.id;
        populateRefereeSheet(t, selectedLobby);
        document.getElementById("poc-studio")?.scrollIntoView({ behavior: "smooth" });
      });
    }
  } else {
    el.lobbyTabActions.innerHTML = "";
  }

  if (state.activeLobbyTab === "overall") {
    const standings = t.standings || [];
    el.lobbyPendingEmpty.classList.add("hidden");
    el.lobbyTableWrap.classList.remove("hidden");
    renderPodiumStrip(standings, isSolo);

    el.standingsThead.innerHTML = `
      <tr>
        <th>Rank</th>
        <th>${isSolo ? "Player" : "Squad"}</th>
        <th>Matches</th>
        <th>${winHeader}</th>
        <th>Place Pts</th>
        <th>Kills</th>
        <th>Total Pts</th>
      </tr>
    `;

    const maxPts = standings[0]?.total_points || 1;
    el.standingsTbody.innerHTML =
      standings.length === 0
        ? `<tr><td colspan="7" style="text-align:center;color:var(--text-secondary);padding:2rem;">No completed lobbies yet. Standings appear live after Match 1 is scored.</td></tr>`
        : standings
          .map((row, idx) => {
            const pct = Math.max(4, Math.round((row.total_points / Math.max(1, maxPts)) * 100));
            return `
                <tr>
                  <td class="font-mono-num" style="font-weight:700;">#${idx + 1}</td>
                  <td>
                    <div style="display:flex;align-items:center;gap:0.65rem;">
                      ${getTeamCrestSvg(row.team_tag)}
                      <div>
                        <div style="font-weight:600;">${escapeHtml(row.team_name)}</div>
                        <div style="font-size:0.72rem;color:var(--text-muted);">${escapeHtml(row.team_tag)}</div>
                      </div>
                    </div>
                  </td>
                  <td class="font-mono-num">${row.matches_played}</td>
                  <td class="font-mono-num">${row.wins}</td>
                  <td class="font-mono-num">${row.placement_points}</td>
                  <td class="font-mono-num">${row.kills}</td>
                  <td>
                    <div class="font-mono-num" style="font-weight:700;color:var(--accent-lime);">${row.total_points}</div>
                    <div class="points-bar-track"><div class="points-bar-fill" style="width:${pct}%"></div></div>
                  </td>
                </tr>
              `;
          })
          .join("");
    return;
  }

  // Specific match lobby tab
  if (!selectedLobby || !selectedLobby.results || selectedLobby.results.length === 0) {
    el.podiumStrip.innerHTML = "";
    el.lobbyTableWrap.classList.add("hidden");
    el.lobbyPendingEmpty.classList.remove("hidden");
    return;
  }

  el.lobbyPendingEmpty.classList.add("hidden");
  el.lobbyTableWrap.classList.remove("hidden");
  const sortedResults = [...selectedLobby.results].sort((a, b) => a.placement - b.placement);
  renderPodiumStrip(sortedResults, isSolo);

  el.standingsThead.innerHTML = `
    <tr>
      <th>Finish</th>
      <th>${isSolo ? "Player" : "Squad"}</th>
      <th>Kills</th>
      <th>Place Pts</th>
      <th>Kill Pts</th>
      <th>Match Total</th>
    </tr>
  `;

  el.standingsTbody.innerHTML = sortedResults
    .map(
      (r) => `
      <tr>
        <td class="font-mono-num" style="font-weight:700;">#${r.placement}</td>
        <td>
          <div style="display:flex;align-items:center;gap:0.65rem;">
            ${getTeamCrestSvg(r.team_tag)}
            <div>
              <div style="font-weight:600;">${escapeHtml(r.team_name)}</div>
              <div style="font-size:0.72rem;color:var(--text-muted);">${escapeHtml(r.team_tag)}</div>
            </div>
          </div>
        </td>
        <td class="font-mono-num">${r.kills}</td>
        <td class="font-mono-num">${r.placement_points}</td>
        <td class="font-mono-num">${r.kill_points}</td>
        <td class="font-mono-num" style="font-weight:700;color:var(--accent-lime);">${r.total_points}</td>
      </tr>
    `,
    )
    .join("");
}

/* =========================================================
   SECTION 6: FEATURED MATCH / BROADCAST SPOTLIGHT
   ========================================================= */
function renderBroadcast() {
  const t = state.activeTournament;
  if (!t) {
    el.broadcastEmpty.classList.remove("hidden");
    el.broadcastH2h.classList.add("hidden");
    el.broadcastLobby.classList.add("hidden");
    return;
  }

  el.broadcastEmpty.classList.add("hidden");

  if (t.format_type === "head_to_head") {
    const matches = t.matches || [];
    const m = matches.find((x) => x.id === state.selectedMatchId) || matches[0];
    if (!m) {
      el.broadcastEmpty.classList.remove("hidden");
      el.broadcastH2h.classList.add("hidden");
      el.broadcastLobby.classList.add("hidden");
      return;
    }

    el.broadcastH2h.classList.remove("hidden");
    el.broadcastLobby.classList.add("hidden");

    const teamMap = getTeamMap(t);
    const teamA = m.team_a_id ? teamMap.get(m.team_a_id) : null;
    const teamB = m.team_b_id ? teamMap.get(m.team_b_id) : null;
    const maxRound = Math.max(...matches.map((x) => x.round_number));

    el.bcMatchLabel.textContent = `${roundLabel(m.round_number, maxRound)} • Match #${m.match_number}`;
    const matchBadgeClass =
      m.status === "completed"
        ? "is-completed"
        : m.status === "paused"
          ? "is-upcoming"
          : m.status === "cancelled"
            ? ""
            : "is-live";
    el.bcMatchStatus.className = `status-pill ${matchBadgeClass}`;
    el.bcMatchStatus.textContent = (m.status || "pending").toUpperCase();

    el.bcTeamATag.textContent = teamA ? teamA.tag : "TBD";
    el.bcTeamAName.textContent = teamA ? teamA.name : "Awaiting Winner";
    el.bcScoreA.textContent = m.score_a ?? 0;

    el.bcTeamBTag.textContent = teamB ? teamB.tag : "TBD";
    el.bcTeamBName.textContent = teamB ? teamB.name : "Awaiting Winner";
    el.bcScoreB.textContent = m.score_b ?? 0;

    const neededWins = Math.floor((m.best_of || 3) / 2) + 1;
    el.bcSeriesProgress.textContent = `Best of ${m.best_of} (First to ${neededWins} map wins)`;

    if (t.veto_enabled) {
      el.bcVetoSection.classList.remove("hidden");
      el.bcNoVetoBanner.classList.add("hidden");
      const vetoes = [...(m.vetoes || [])].sort((a, b) => a.step_order - b.step_order);
      el.bcVetoHint.textContent = vetoes.length >= 7 ? "Veto sequence complete" : `${vetoes.length} of 7 steps locked`;
      el.bcVetoPills.innerHTML =
        vetoes.length === 0
          ? `<span style="font-size:0.82rem;color:var(--text-muted);">No map vetoes recorded for this series yet.</span>`
          : vetoes
            .map((v) => {
              const actor = v.team_id ? teamMap.get(v.team_id)?.tag || "TEAM" : "AUTO";
              return `
                  <span class="veto-pill action-${escapeHtml(v.action)}">
                    <strong class="font-mono-num">#${v.step_order}</strong>
                    <span>${escapeHtml(v.action.toUpperCase())}</span>
                    <span>•</span>
                    <strong>${escapeHtml(v.map_name)}</strong>
                    <span style="opacity:0.75;">(${escapeHtml(actor)})</span>
                  </span>
                `;
            })
            .join("");
    } else {
      el.bcVetoSection.classList.add("hidden");
      el.bcNoVetoBanner.classList.remove("hidden");
    }

    const cachedEvents = state.matchEventsByMatchId.get(m.id) || [];
    const serverEvents = m.events || [];
    const mergedMap = new Map();
    [...serverEvents, ...cachedEvents].forEach((ev) => {
      const k = ev.id || ev.event_id || `${ev.game_number}-${JSON.stringify(ev.payload || {})}`;
      mergedMap.set(k, ev);
    });
    const events = [...mergedMap.values()].slice(-5).reverse();
    el.bcEventsList.innerHTML =
      events.length === 0
        ? `<span style="font-size:0.82rem;color:var(--text-muted);">Series ${m.score_a ?? 0} - ${m.score_b ?? 0} • Live round telemetry updates appear here as referees push scores.</span>`
        : events
          .map((ev) => {
            const p = ev.payload || {};
            if (ev.event_type === "status_change") {
              return `
                  <div style="display:flex;justify-content:space-between;align-items:center;padding:0.55rem 0.75rem;border-radius:6px;background:var(--bg-canvas);border:1px solid var(--border-subtle);font-size:0.8rem;">
                    <span><strong>Status</strong> • ${escapeHtml(String(p.previous_status || "").toUpperCase())} → ${escapeHtml(String(p.new_status || "").toUpperCase())}${p.reason ? ` (${escapeHtml(p.reason)})` : ""}</span>
                    <span class="font-mono-num" style="color:var(--text-muted);font-size:0.72rem;">${escapeHtml(p.actor_label || "Referee")}</span>
                  </div>
                `;
            }
            if (ev.event_type === "result_correction") {
              const after = p.after || {};
              return `
                  <div style="display:flex;justify-content:space-between;align-items:center;padding:0.55rem 0.75rem;border-radius:6px;background:var(--bg-canvas);border:1px solid var(--border-subtle);font-size:0.8rem;">
                    <span><strong>Correction</strong> • ${escapeHtml(p.reason || "Result updated")}</span>
                    <span class="font-mono-num" style="color:var(--accent-lime);font-weight:700;">${after.score_a ?? 0} - ${after.score_b ?? 0}</span>
                  </div>
                `;
            }
            return `
                <div style="display:flex;justify-content:space-between;align-items:center;padding:0.55rem 0.75rem;border-radius:6px;background:var(--bg-canvas);border:1px solid var(--border-subtle);font-size:0.8rem;">
                  <span><strong>Game ${ev.game_number}</strong> • ${escapeHtml(p.mode || ev.event_type)}</span>
                  <span class="font-mono-num" style="color:var(--accent-lime);font-weight:700;">${p.score_a ?? 0} - ${p.score_b ?? 0}</span>
                </div>
              `;
          })
          .join("");
    return;
  }

  // BR / FFA Broadcast Spotlight
  el.broadcastH2h.classList.add("hidden");
  el.broadcastLobby.classList.remove("hidden");

  const lobbies = [...(t.lobbies || [])].sort((a, b) => a.lobby_number - b.lobby_number);
  const scoredLobbies = lobbies.filter((l) => l.status === "completed" && (l.results || []).length > 0);
  const spotlight = scoredLobbies[scoredLobbies.length - 1] || lobbies[lobbies.length - 1] || null;

  if (!spotlight) {
    el.bcLobbyTitle.textContent = `${t.title} — Awaiting Match 1`;
    el.bcLobbyStatus.className = "status-pill is-upcoming";
    el.bcLobbyStatus.textContent = "PENDING";
    el.bcLobbyLeader.innerHTML = `<span style="color:var(--text-secondary);">No lobbies created yet. Once Match 1 begins, live lobby highlights appear here.</span>`;
  } else {
    const showMapSuffix =
      spotlight.map_name && !spotlight.name.toLowerCase().includes(spotlight.map_name.toLowerCase());
    el.bcLobbyTitle.textContent = showMapSuffix ? `${spotlight.name} (${spotlight.map_name})` : spotlight.name;
    el.bcLobbyStatus.className = `status-pill ${spotlight.status === "completed" ? "is-completed" : "is-live"}`;
    el.bcLobbyStatus.textContent = spotlight.status.toUpperCase();

    const winner = [...(spotlight.results || [])].sort((a, b) => a.placement - b.placement)[0];
    if (winner) {
      el.bcLobbyLeader.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:0.75rem;">
            ${getTeamCrestSvg(winner.team_tag)}
            <div>
              <div style="font-size:0.7rem;color:var(--accent-lime);font-weight:700;letter-spacing:0.1em;text-transform:uppercase;">Match Winner</div>
              <div style="font-size:1.1rem;font-weight:700;">${escapeHtml(winner.team_name)}</div>
            </div>
          </div>
          <div class="font-mono-num" style="font-size:0.95rem;font-weight:700;">${winner.kills} Kills • ${winner.total_points} Pts</div>
        </div>
      `;
    } else {
      el.bcLobbyLeader.innerHTML = `<span style="color:var(--text-secondary);">Lobby scheduled — awaiting official match result sheet.</span>`;
    }
    el.bcLobbyJumpBtn.dataset.jumpLobbyId = spotlight.id;
  }

  const placePts = t.rules_config?.placement_points || {};
  const topRules = Object.entries(placePts)
    .slice(0, 5)
    .map(([rank, pts]) => `#${rank}: ${pts}pt`)
    .join("  •  ");
  el.bcLobbyRules.textContent = `${t.rules_config?.kill_points ?? 1} pt per finish${topRules ? `  |  ${topRules}` : ""}`;
}

/* =========================================================
   SECTION 7, 8, 9: FIXTURES, HIGHLIGHTS & CLUB STATS
   ========================================================= */
function renderFixtures() {
  const rows = [];
  for (const t of state.tournaments) {
    const detail = state.detailsById.get(t.id) || t;
    const meta = getGameMeta(t.game_title);
    const info = computeTimelineInfo(t, detail);

    if (t.format_type === "head_to_head") {
      const teamMap = getTeamMap(detail);
      const pending = (detail.matches || []).filter((m) => m.status !== "completed");
      for (const m of pending.slice(0, 3)) {
        const aName = m.team_a_id ? teamMap.get(m.team_a_id)?.name || "TBD" : "TBD";
        const bName = m.team_b_id ? teamMap.get(m.team_b_id)?.name || "TBD" : "TBD";
        rows.push({
          tid: t.id,
          gameKey: meta.key,
          gameShort: meta.shortName,
          accent: meta.accent,
          title: `${aName} vs ${bName}`,
          sub: `${t.title} • Round ${m.round_number} (BO${m.best_of})`,
          timing: formatLocalDateTime(t.starts_at),
          badge: info.kickLabel,
        });
      }
    } else {
      const pendingLobbies = (detail.lobbies || []).filter((l) => l.status !== "completed");
      if (pendingLobbies.length > 0) {
        for (const l of pendingLobbies.slice(0, 2)) {
          rows.push({
            tid: t.id,
            gameKey: meta.key,
            gameShort: meta.shortName,
            accent: meta.accent,
            title: l.name,
            sub: `${t.title} • ${(detail.teams || []).length} Participants`,
            timing: formatLocalDateTime(t.starts_at),
            badge: info.kickLabel,
          });
        }
      } else if (t.status !== "completed") {
        rows.push({
          tid: t.id,
          gameKey: meta.key,
          gameShort: meta.shortName,
          accent: meta.accent,
          title: t.title,
          sub: `${meta.formatLabel} • ${(detail.teams || []).length} Registered`,
          timing: formatLocalDateTime(t.starts_at),
          badge: info.regLabel,
        });
      }
    }
  }

  if (rows.length === 0) {
    el.fixturesList.innerHTML = `<div class="muted-box">No pending fixtures scheduled right now. Select any completed tournament above to review match history.</div>`;
    return;
  }

  el.fixturesList.innerHTML = rows
    .map(
      (r) => `
      <div class="fixture-row">
        <div style="display:flex;align-items:center;gap:0.9rem;min-width:0;">
          <span class="status-pill" style="border-color:${r.accent};color:${r.accent};">${escapeHtml(r.gameShort)}</span>
          <div style="min-width:0;">
            <div style="font-weight:700;font-size:0.96rem;">${escapeHtml(r.title)}</div>
            <div style="font-size:0.78rem;color:var(--text-secondary);">${escapeHtml(r.sub)}</div>
          </div>
        </div>
        <div style="display:flex;align-items:center;gap:0.9rem;flex-wrap:wrap;">
          <div style="text-align:right;">
            <div class="font-mono-num" style="font-size:0.76rem;font-weight:600;">${escapeHtml(r.timing)}</div>
            <div style="font-size:0.7rem;color:var(--accent-lime);">${escapeHtml(r.badge)}</div>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" data-open-tid="${r.tid}">Open Stage</button>
        </div>
      </div>
    `,
    )
    .join("");
}

function renderHighlights() {
  const cards = [];

  for (const t of state.tournaments) {
    const detail = state.detailsById.get(t.id);
    if (!detail) continue;
    const meta = getGameMeta(t.game_title);

    if (detail.format_type === "head_to_head") {
      const finals = [...(detail.matches || [])].sort((a, b) => b.round_number - a.round_number)[0];
      if (finals && finals.winner_id) {
        const winner = getTeamMap(detail).get(finals.winner_id);
        if (winner) {
          cards.push({
            tag: `${meta.shortName} • Champion`,
            title: `${winner.name} Claims ${detail.title}`,
            body: `Finals concluded ${finals.score_a}-${finals.score_b}. Verified bracket history and veto telemetry remain archived live.`,
            actionLabel: "Inspect Bracket",
            tid: t.id,
          });
        }
      }
    } else if ((detail.standings || []).length > 0) {
      const leader = detail.standings[0];
      const lobbyWord = leader.matches_played === 1 ? "lobby" : "lobbies";
      const winWord = leader.wins === 1 ? "win" : "wins";
      cards.push({
        tag: `${meta.shortName} • Points Leader`,
        title: `${leader.team_name} Tops ${detail.title}`,
        body: `Currently pacing the table with ${leader.total_points} points, ${leader.kills} eliminations, and ${leader.wins} match ${winWord} across ${leader.matches_played} ${lobbyWord}.`,
        actionLabel: "View Leaderboard",
        tid: t.id,
      });
    }
    if (cards.length >= 2) break;
  }

  // Upcoming registration / schedule highlight from live API if space remains
  if (cards.length < 3) {
    const openReg = state.tournaments.find((t) => {
      const regMs = t.registration_closes_at ? new Date(t.registration_closes_at).getTime() : 0;
      return regMs > Date.now() && t.status !== "completed";
    });
    if (openReg) {
      const meta = getGameMeta(openReg.game_title);
      cards.push({
        tag: `${meta.shortName} • Registration Open`,
        title: `${openReg.title} Squad Check-In`,
        body: `Registration closes ${formatLocalDateTime(openReg.registration_closes_at)}. Kickoff begins ${formatLocalDateTime(openReg.starts_at)}.`,
        actionLabel: "Open Event",
        tid: openReg.id,
      });
    }
  }

  // Always show official SideQuest SIG community announcement if fewer than 3 cards
  if (cards.length < 3) {
    cards.push({
      tag: "SideQuest SIG • Community Dispatch",
      title: "Scaler School of Technology Esports Hub",
      body: "Follow @sidequests.sst on Instagram for LAN venue announcements, captain check-in rules, and campus tournament brackets.",
      href: "https://www.instagram.com/sidequests.sst",
      actionLabel: "Visit @sidequests.sst",
    });
  }

  if (cards.length < 3) {
    cards.push({
      tag: "Real-Time Telemetry",
      title: "Zero-Refresh WebSocket Broadcasts",
      body: "Every map veto, round score, and BR lobby result sheet updates spectators live across desktop and mobile devices.",
      actionLabel: "Jump to Stage",
      href: "#standings",
    });
  }

  el.highlightsGrid.innerHTML = cards
    .slice(0, 3)
    .map(
      (c) => `
      <article class="highlight-card">
        <div>
          <span class="highlight-tag">${escapeHtml(c.tag)}</span>
          <h3 class="highlight-title">${escapeHtml(c.title)}</h3>
          <p class="highlight-body">${escapeHtml(c.body)}</p>
        </div>
        <div>
          ${c.tid
          ? `<button type="button" class="btn btn-ghost btn-sm" data-open-tid="${c.tid}">${escapeHtml(c.actionLabel)}</button>`
          : `<a class="btn btn-ghost btn-sm" href="${escapeHtml(c.href)}" ${c.href.startsWith("http") ? 'target="_blank" rel="noopener noreferrer"' : ""}>${escapeHtml(c.actionLabel)}</a>`
        }
        </div>
      </article>
    `,
    )
    .join("");
}

function renderStats() {
  const activeTitles = new Set(state.tournaments.map((t) => t.game_title)).size || GAME_ORDER.length;
  let totalTeams = 0;
  for (const t of state.tournaments) {
    const detail = state.detailsById.get(t.id);
    totalTeams += detail?.teams?.length || 0;
  }

  if (el.statActiveGames) el.statActiveGames.textContent = String(activeTitles);
  if (el.statTotalEvents) el.statTotalEvents.textContent = String(state.tournaments.length);
  if (el.statTotalTeams) el.statTotalTeams.textContent = String(totalTeams);
}

/* =========================================================
   POC COMMAND STUDIO (SEPARATED ADMIN WORKSPACE)
   ========================================================= */
function renderPocStudio() {
  if (!state.pocUnlocked) return;
  const t = state.activeTournament;

  el.pocStudioTimelineBtn.disabled = !t;
  el.pocStudioDeleteBtn.disabled = !t;

  if (!t) {
    el.pocRosterCount.textContent = "0 Registered";
    el.pocRosterPills.innerHTML = `<span style="font-size:0.8rem;color:var(--text-muted);">Select or create a tournament to manage its roster and scores.</span>`;
    el.pocGenerateBracketWrap.classList.add("hidden");
    el.pocH2hControls.classList.add("hidden");
    el.pocLobbyControls.classList.add("hidden");
    return;
  }

  const teams = [...(t.teams || [])].sort((a, b) => a.seed - b.seed);
  el.pocRosterCount.textContent = `${teams.length} Registered`;
  el.pocTeamSeed.value = String((teams[teams.length - 1]?.seed || 0) + 1);
  el.pocRosterPills.innerHTML =
    teams.length === 0
      ? `<span style="font-size:0.8rem;color:var(--text-muted);">No teams/players registered yet.</span>`
      : teams
        .map(
          (tm) =>
            `<span class="meta-chip">#${tm.seed} <strong>${escapeHtml(tm.tag)}</strong> ${escapeHtml(tm.name)}</span>`,
        )
        .join("");

  const canGenerateBracket =
    t.format_type === "head_to_head" &&
    (t.matches || []).length === 0 &&
    [4, 8, 16].includes(teams.length);
  el.pocGenerateBracketWrap.classList.toggle("hidden", t.format_type !== "head_to_head" || (t.matches || []).length > 0);
  el.pocGenerateBracketBtn.disabled = !canGenerateBracket;

  if (t.format_type === "head_to_head") {
    el.pocH2hControls.classList.remove("hidden");
    el.pocLobbyControls.classList.add("hidden");
    renderMatchVetoControls(t);
  } else {
    el.pocH2hControls.classList.add("hidden");
    el.pocLobbyControls.classList.remove("hidden");
    renderLobbyRefereeControls(t);
  }
}

function renderMatchVetoControls(t) {
  const matches = t.matches || [];
  const m = matches.find((x) => x.id === state.selectedMatchId) || matches[0];
  if (!m) {
    el.pocH2hControls.classList.add("hidden");
    return;
  }

  const teamMap = getTeamMap(t);
  const teamA = m.team_a_id ? teamMap.get(m.team_a_id) : null;
  const teamB = m.team_b_id ? teamMap.get(m.team_b_id) : null;

  el.pocVetoPanel.classList.toggle("hidden", !t.veto_enabled);
  if (t.veto_enabled) {
    const opts = [];
    if (teamA) opts.push(`<option value="${teamA.id}">${escapeHtml(teamA.name)} (${escapeHtml(teamA.tag)})</option>`);
    if (teamB) opts.push(`<option value="${teamB.id}">${escapeHtml(teamB.name)} (${escapeHtml(teamB.tag)})</option>`);
    el.vetoTeamSelect.innerHTML = opts.join("");

    const steps = m.best_of === 1 ? BO1_STEPS : m.best_of === 5 ? BO5_STEPS : BO3_STEPS;
    const recorded = m.vetoes || [];
    const nextStep = steps[recorded.length] || null;
    if (nextStep && nextStep.slot) {
      el.vetoTeamSelect.value = nextStep.slot === "A" && teamA ? teamA.id : teamB ? teamB.id : "";
      el.vetoActionSelect.value = nextStep.action;
    }

    const usedMaps = new Set(recorded.map((v) => v.map_name));
    const availableMaps = (t.map_pool || []).filter((mp) => !usedMaps.has(mp));
    el.vetoMapSelect.innerHTML = availableMaps.map((mp) => `<option value="${escapeHtml(mp)}">${escapeHtml(mp)}</option>`).join("");
    el.submitVetoBtn.disabled = !teamA || !teamB || availableMaps.length === 0 || recorded.length >= 7;
  }

  if (state.refereeMatchId !== m.id) {
    state.refereeMatchId = m.id;
    el.h2hInputMode.value = t.game_title === "fifa" ? "Full Time" : "Hardpoint";
    el.h2hInputGame.value = "1";
    el.h2hInputMapA.value = "0";
    el.h2hInputMapB.value = "0";
    el.h2hInputSeriesA.value = String(m.score_a ?? 0);
    el.h2hInputSeriesB.value = String(m.score_b ?? 0);
  }

  el.h2hWinABtn.disabled = !teamA || m.status === "completed";
  el.h2hWinBBtn.disabled = !teamB || m.status === "completed";
  el.h2hWinABtn.textContent = teamA ? `Winner: ${teamA.tag}` : "Winner: Team A";
  el.h2hWinBBtn.textContent = teamB ? `Winner: ${teamB.tag}` : "Winner: Team B";
}

function renderLobbyRefereeControls(t) {
  const lobbies = [...(t.lobbies || [])].sort((a, b) => a.lobby_number - b.lobby_number);
  if (lobbies.length === 0) {
    el.lobbySelect.innerHTML = `<option value="">No lobbies yet — click + New Lobby</option>`;
    el.lobbySheetRows.innerHTML = "";
    el.submitLobbyResultsBtn.disabled = true;
    return;
  }

  el.lobbySelect.innerHTML = lobbies
    .map((l) => `<option value="${l.id}">${escapeHtml(l.name)} (${escapeHtml(l.status)})</option>`)
    .join("");

  const activeLobby =
    lobbies.find((l) => l.id === state.editingLobbyId) ||
    lobbies.find((l) => l.status !== "completed") ||
    lobbies[lobbies.length - 1];

  if (activeLobby) {
    el.lobbySelect.value = activeLobby.id;
    state.editingLobbyId = activeLobby.id;
  }
  populateRefereeSheet(t, activeLobby);
}

function populateRefereeSheet(t, lobby) {
  const teams = [...(t?.teams || [])].sort((a, b) => a.seed - b.seed);
  if (!lobby || teams.length === 0) {
    el.lobbySheetRows.innerHTML = `<div style="font-size:0.82rem;color:var(--text-muted);">Register participants and create a lobby to enter placements.</div>`;
    el.submitLobbyResultsBtn.disabled = true;
    return;
  }

  const existingByTeam = new Map((lobby.results || []).map((r) => [r.team_id, r]));
  const total = teams.length;

  el.lobbySheetRows.innerHTML = teams
    .map((tm, idx) => {
      const existing = existingByTeam.get(tm.id);
      const selectedRank = existing ? existing.placement : idx + 1;
      const kills = existing ? existing.kills : 0;
      const rankOptions = Array.from({ length: total }, (_, i) => {
        const rank = i + 1;
        return `<option value="${rank}" ${rank === selectedRank ? "selected" : ""}>#${rank}</option>`;
      }).join("");

      return `
        <div style="display:grid;grid-template-columns:1fr 110px 100px;gap:0.65rem;align-items:center;padding:0.45rem 0;border-bottom:1px solid rgba(255,255,255,0.05);">
          <div style="display:flex;align-items:center;gap:0.55rem;min-width:0;">
            ${getTeamCrestSvg(tm.tag)}
            <span style="font-size:0.85rem;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(tm.name)}</span>
          </div>
          <select class="form-control lobby-pos-select" data-team-id="${tm.id}" aria-label="Rank for ${escapeHtml(tm.name)}">${rankOptions}</select>
          <input type="number" min="0" class="form-control lobby-kills-input font-mono-num" data-team-id="${tm.id}" value="${kills}" aria-label="Kills for ${escapeHtml(tm.name)}" />
        </div>
      `;
    })
    .join("");

  validateLobbySheet();
}

function validateLobbySheet() {
  const selects = [...document.querySelectorAll(".lobby-pos-select")];
  const counts = new Map();
  selects.forEach((s) => {
    counts.set(s.value, (counts.get(s.value) || 0) + 1);
  });

  let hasDuplicate = false;
  selects.forEach((s) => {
    const dup = (counts.get(s.value) || 0) > 1;
    s.classList.toggle("is-duplicate", dup);
    if (dup) hasDuplicate = true;
  });

  el.lobbyDupWarning.classList.toggle("hidden", !hasDuplicate);
  el.submitLobbyResultsBtn.disabled = hasDuplicate || selects.length === 0;
}

function autoFillRemainingRanks() {
  const selects = [...document.querySelectorAll(".lobby-pos-select")];
  const used = new Set();
  const duplicateNodes = [];

  selects.forEach((s) => {
    if (!used.has(s.value)) {
      used.add(s.value);
    } else {
      duplicateNodes.push(s);
    }
  });

  let nextRank = 1;
  duplicateNodes.forEach((s) => {
    while (used.has(String(nextRank)) && nextRank <= selects.length) {
      nextRank += 1;
    }
    s.value = String(nextRank);
    used.add(String(nextRank));
  });

  validateLobbySheet();
}

/* =========================================================
   EVENT BINDINGS & BOOTSTRAP
   ========================================================= */
function bindEvents() {
  el.mobileMenuBtn?.addEventListener("click", () => {
    el.mobileNavDrawer?.classList.toggle("hidden");
  });
  el.mobileNavDrawer?.addEventListener("click", (e) => {
    if (e.target.closest("a")) el.mobileNavDrawer.classList.add("hidden");
  });

  el.heroPrevBtn?.addEventListener("click", () => {
    const slides = getHeroSlides();
    state.heroSlideIndex = (state.heroSlideIndex - 1 + slides.length) % slides.length;
    const s = slides[state.heroSlideIndex];
    if (s?.tournament) selectTournament(s.tournament.id);
    else renderHero();
  });

  el.heroNextBtn?.addEventListener("click", () => {
    const slides = getHeroSlides();
    state.heroSlideIndex = (state.heroSlideIndex + 1) % slides.length;
    const s = slides[state.heroSlideIndex];
    if (s?.tournament) selectTournament(s.tournament.id);
    else renderHero();
  });

  el.heroDots?.addEventListener("click", (e) => {
    const dot = e.target.closest("[data-slide-idx]");
    if (!dot) return;
    const idx = Number(dot.dataset.slideIdx);
    const slides = getHeroSlides();
    state.heroSlideIndex = idx;
    if (slides[idx]?.tournament) selectTournament(slides[idx].tournament.id);
    else renderHero();
  });

  el.showAllGamesBtn?.addEventListener("click", () => {
    state.filterGame = "all";
    renderGamePosters();
    renderTournamentSwitcher();
  });

  el.refreshBtn?.addEventListener("click", loadHub);

  el.posterGrid?.addEventListener("click", async (e) => {
    const card = e.target.closest("[data-game-key]");
    if (!card) return;
    const gameKey = card.dataset.gameKey;
    state.filterGame = gameKey;
    const matching = state.tournaments.filter((t) => t.game_title === gameKey);
    if (matching.length > 0) {
      await selectTournament(matching[0].id);
    } else {
      renderGamePosters();
      renderTournamentSwitcher();
      const slides = getHeroSlides();
      const idx = slides.findIndex((s) => s.gameMeta.key === gameKey);
      if (idx >= 0) {
        state.heroSlideIndex = idx;
        renderHero();
      }
    }
    document.getElementById("standings")?.scrollIntoView({ behavior: "smooth" });
  });

  el.tournamentSwitcherBar?.addEventListener("click", (e) => {
    const pill = e.target.closest("[data-switch-tid]");
    if (pill) selectTournament(pill.dataset.switchTid);
  });

  el.bracketGrid?.addEventListener("click", (e) => {
    const card = e.target.closest("[data-match-id]");
    if (!card) return;
    state.selectedMatchId = card.dataset.matchId;
    renderH2HStage(state.activeTournament);
    renderBroadcast();
    renderPocStudio();
    if (state.activeTournament) {
      syncTelemetrySubscription(state.activeTournament);
    }
  });

  el.lobbyTabs?.addEventListener("click", (e) => {
    const tab = e.target.closest("[data-lobby-tab]");
    if (!tab || !state.activeTournament) return;
    state.activeLobbyTab = tab.dataset.lobbyTab;
    renderLobbyStage(state.activeTournament);
  });

  el.bcLobbyJumpBtn?.addEventListener("click", () => {
    const lid = el.bcLobbyJumpBtn.dataset.jumpLobbyId;
    if (lid && state.activeTournament) {
      state.activeLobbyTab = lid;
      renderLobbyStage(state.activeTournament);
      document.getElementById("standings")?.scrollIntoView({ behavior: "smooth" });
    }
  });

  document.addEventListener("click", async (e) => {
    const opener = e.target.closest("[data-open-tid]");
    if (!opener) return;
    await selectTournament(opener.dataset.openTid);
    document.getElementById("standings")?.scrollIntoView({ behavior: "smooth" });
  });

  // POC Login Modal
  el.pocLoginBtn?.addEventListener("click", () => {
    el.pocModalError.classList.add("hidden");
    el.pocKeyInput.value = "";
    el.pocModal.classList.remove("hidden");
    el.pocKeyInput.focus();
  });
  el.pocCloseBtn?.addEventListener("click", () => el.pocModal.classList.add("hidden"));
  el.pocCancelBtn?.addEventListener("click", () => el.pocModal.classList.add("hidden"));
  el.pocLockBtn?.addEventListener("click", () => lockPocMode());
  el.pocStudioLockBtn?.addEventListener("click", () => lockPocMode());

  el.pocLoginForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const key = el.pocKeyInput.value.trim();
    const ok = await verifyAdminKey(key);
    if (!ok) {
      el.pocModalError.textContent = "Invalid Admin Key. Access denied.";
      el.pocModalError.classList.remove("hidden");
      return;
    }
    state.adminKey = key;
    state.pocUnlocked = true;
    sessionStorage.setItem(ADMIN_STORAGE_KEY, key);
    el.pocModal.classList.add("hidden");
    applyPocUiState();
    renderStage();
    renderPocStudio();
    showToast("POC Command Studio unlocked.");
  });

  // Create Tournament Modal
  const openCreateModal = () => {
    el.ctError.classList.add("hidden");
    el.ctGame.dispatchEvent(new Event("change"));
    el.createTournamentModal.classList.remove("hidden");
  };
  el.navCreateBtn?.addEventListener("click", openCreateModal);
  el.pocStudioCreateBtn?.addEventListener("click", openCreateModal);
  el.ctCloseBtn?.addEventListener("click", () => el.createTournamentModal.classList.add("hidden"));
  el.ctCancelBtn?.addEventListener("click", () => el.createTournamentModal.classList.add("hidden"));

  el.ctGame?.addEventListener("change", () => {
    const meta = getGameMeta(el.ctGame.value);
    el.ctFormat.value = meta.defaultFormat;
    el.ctBoWrap.classList.toggle("hidden", meta.defaultFormat !== "head_to_head");
  });

  el.ctFormat?.addEventListener("change", () => {
    el.ctBoWrap.classList.toggle("hidden", el.ctFormat.value !== "head_to_head");
  });

  el.createTournamentForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    el.ctError.classList.add("hidden");
    el.ctSubmitBtn.disabled = true;

    try {
      const gameTitle = el.ctGame.value;
      const formatType = el.ctFormat.value;
      const meta = getGameMeta(gameTitle);
      const rawTeams = el.ctTeams.value
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);

      if (formatType === "head_to_head" && rawTeams.length > 0 && ![4, 8, 16].includes(rawTeams.length)) {
        throw new Error("Head-to-Head brackets require 4, 8, or 16 teams (or leave blank to register teams incrementally).");
      }

      const payload = {
        title: el.ctTitle.value.trim(),
        game_title: gameTitle,
        format_type: formatType,
        veto_enabled: gameTitle === "codm",
        map_pool: meta.defaultMapPool,
        registration_closes_at: el.ctRegCloses.value ? new Date(el.ctRegCloses.value).toISOString() : null,
        starts_at: el.ctStartsAt.value ? new Date(el.ctStartsAt.value).toISOString() : null,
      };

      const resp = await adminFetch("/api/v1/tournaments", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || "Failed to create tournament.");
      }
      const tournament = await resp.json();

      for (let i = 0; i < rawTeams.length; i += 1) {
        const name = rawTeams[i];
        const tag = name.replace(/[^a-zA-Z0-9]/g, "").slice(0, 4).toUpperCase() || `T${i + 1}`;
        const pResp = await adminFetch(`/api/v1/tournaments/${tournament.id}/teams`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, tag, seed: i + 1 }),
        });
        if (!pResp.ok) {
          const err = await pResp.json().catch(() => ({}));
          throw new Error(err.detail || `Failed to register ${name}.`);
        }
      }

      if (formatType === "head_to_head" && [4, 8, 16].includes(rawTeams.length)) {
        const bResp = await adminFetch(`/api/v1/tournaments/${tournament.id}/generate-bracket`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ best_of: Number(el.ctBestOf.value) || 3 }),
        });
        if (!bResp.ok) throw new Error("Failed to generate bracket.");
      } else if (formatType !== "head_to_head" && rawTeams.length > 0) {
        await adminFetch(`/api/v1/tournaments/${tournament.id}/lobbies`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({}),
        });
      }

      el.createTournamentModal.classList.add("hidden");
      el.createTournamentForm.reset();
      state.filterGame = "all";
      state.activeTournament = tournament;
      state.activeLobbyTab = "overall";
      state.selectedMatchId = null;
      await loadHub();
      showToast(`Launched "${tournament.title}"!`);
    } catch (err) {
      el.ctError.textContent = err.message || "Error creating tournament.";
      el.ctError.classList.remove("hidden");
    } finally {
      el.ctSubmitBtn.disabled = false;
    }
  });

  // Incremental Team Registration & Bracket Generation in POC Studio
  el.pocRosterForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.activeTournament) return;
    const name = el.pocTeamName.value.trim();
    const tag = el.pocTeamTag.value.trim().toUpperCase();
    const seed = Number(el.pocTeamSeed.value) || 1;
    if (!name || !tag) return;

    const resp = await adminFetch(`/api/v1/tournaments/${state.activeTournament.id}/teams`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, tag, seed }),
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      return showToast(`Registration failed (${resp.status}): ${err.detail || "Error"}`, true);
    }
    el.pocTeamName.value = "";
    el.pocTeamTag.value = "";
    showToast(`Registered ${name} [${tag}] at seed #${seed}`);
    await selectTournament(state.activeTournament.id, false);
    await refreshAllDetails();
    renderStats();
  });

  el.pocGenerateBracketBtn?.addEventListener("click", async () => {
    if (!state.activeTournament) return;
    const bestOf = Number(el.pocBracketBo.value) || 3;
    const resp = await adminFetch(`/api/v1/tournaments/${state.activeTournament.id}/generate-bracket`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ best_of: bestOf }),
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      return showToast(`Bracket generation failed: ${err.detail || "Error"}`, true);
    }
    showToast(`Generated BO${bestOf} knockout bracket!`);
    await selectTournament(state.activeTournament.id, false);
  });

  // Seed Sample Events
  const runSeed = async () => {
    const resp = await adminFetch("/api/v1/demo/seed", { method: "POST" });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      return showToast(`Seed failed (${resp.status}): ${err.detail || "Error"}`, true);
    }
    const created = await resp.json();
    state.filterGame = "all";
    showToast(`Seeded ${created.length} SideQuest SIG sample events!`);
    await loadHub();
  };
  el.navSeedBtn?.addEventListener("click", runSeed);
  el.pocStudioSeedBtn?.addEventListener("click", runSeed);

  // H2H Veto & Score Submission
  el.submitVetoBtn?.addEventListener("click", async () => {
    if (!state.selectedMatchId) return;
    const resp = await adminFetch(`/api/v1/matches/${state.selectedMatchId}/veto`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        team_id: el.vetoTeamSelect.value,
        action: el.vetoActionSelect.value,
        map_name: el.vetoMapSelect.value,
      }),
    });
    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      return showToast(`Veto rejected (${resp.status}): ${data.detail || "Error"}`, true);
    }
    const data = await resp.json();
    showToast(`Veto recorded: ${data.recorded_steps.map((s) => `${s.action} ${s.map_name}`).join(" -> ")}`);
    await selectTournament(state.activeTournament.id, false);
  });

  el.submitH2hEventBtn?.addEventListener("click", async () => {
    if (!state.selectedMatchId) return;
    const resp = await adminFetch(`/api/v1/matches/${state.selectedMatchId}/events`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        game_number: Number(el.h2hInputGame.value) || 1,
        event_type: "score_update",
        payload: {
          mode: el.h2hInputMode.value,
          score_a: Number(el.h2hInputMapA.value) || 0,
          score_b: Number(el.h2hInputMapB.value) || 0,
        },
        series_score_a: Number(el.h2hInputSeriesA.value) || 0,
        series_score_b: Number(el.h2hInputSeriesB.value) || 0,
      }),
    });
    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      return showToast(`Score event failed (${resp.status}): ${data.detail || "Error"}`, true);
    }
    const createdEvent = await resp.json();
    recordLiveMatchEvent(state.selectedMatchId, createdEvent);
    showToast("Live score update published!");
    await selectTournament(state.activeTournament.id, false, false);
  });

  async function completeSelectedMatch(isTeamA) {
    const m = (state.activeTournament?.matches || []).find((x) => x.id === state.selectedMatchId);
    if (!m) return;
    const winnerId = isTeamA ? m.team_a_id : m.team_b_id;
    const resp = await adminFetch(`/api/v1/matches/${m.id}/complete`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        winner_id: winnerId,
        score_a: Number(el.h2hInputSeriesA.value) || 0,
        score_b: Number(el.h2hInputSeriesB.value) || 0,
      }),
    });
    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      return showToast(`Complete failed (${resp.status}): ${data.detail || "Error"}`, true);
    }
    const data = await resp.json();
    showToast(data.advanced_to_match_id ? "Match completed & winner advanced!" : "Grand Finals completed!");
    await selectTournament(state.activeTournament.id, false);
    await refreshAllDetails();
    renderHighlights();
    renderFixtures();
  }

  el.h2hWinABtn?.addEventListener("click", () => completeSelectedMatch(true));
  el.h2hWinBBtn?.addEventListener("click", () => completeSelectedMatch(false));

  // BR / FFA Lobbies
  el.createLobbyBtn?.addEventListener("click", async () => {
    if (!state.activeTournament) return;
    const customName = el.lobbyNewName?.value.trim();
    const resp = await adminFetch(`/api/v1/tournaments/${state.activeTournament.id}/lobbies`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(customName ? { name: customName } : {}),
    });
    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      return showToast(`Create lobby failed: ${data.detail || "Error"}`, true);
    }
    const data = await resp.json();
    if (el.lobbyNewName) el.lobbyNewName.value = "";
    state.editingLobbyId = data.id;
    showToast(`Created ${data.name}`);
    await selectTournament(state.activeTournament.id, false);
  });

  el.lobbySelect?.addEventListener("change", (e) => {
    state.editingLobbyId = e.target.value;
    const lobby = (state.activeTournament?.lobbies || []).find((l) => l.id === state.editingLobbyId) || null;
    populateRefereeSheet(state.activeTournament, lobby);
  });

  el.lobbySheetRows?.addEventListener("change", (e) => {
    if (e.target.classList.contains("lobby-pos-select")) validateLobbySheet();
  });

  el.autoFillRanksBtn?.addEventListener("click", autoFillRemainingRanks);

  el.submitLobbyResultsBtn?.addEventListener("click", async () => {
    const lobbyId = el.lobbySelect.value;
    if (!lobbyId) return;
    const selects = [...document.querySelectorAll(".lobby-pos-select")];
    const killInputs = [...document.querySelectorAll(".lobby-kills-input")];
    const killsByTeam = new Map(killInputs.map((i) => [i.dataset.teamId, Number(i.value) || 0]));
    const results = selects.map((s) => ({
      team_id: s.dataset.teamId,
      placement: Number(s.value),
      kills: killsByTeam.get(s.dataset.teamId) || 0,
    }));

    const resp = await adminFetch(`/api/v1/lobbies/${lobbyId}/results`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ results }),
    });
    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      return showToast(`Results failed (${resp.status}): ${data.detail || "Error"}`, true);
    }
    const data = await resp.json();
    showToast(`Scored ${data.lobby.name} & updated standings!`);
    state.editingLobbyId = null;
    await selectTournament(state.activeTournament.id, false);
    await refreshAllDetails();
    renderHighlights();
    renderFixtures();
  });

  // Edit Schedule Modal & Delete Event
  el.pocStudioTimelineBtn?.addEventListener("click", () => {
    const t = state.activeTournament;
    if (!t) return;
    el.esError.classList.add("hidden");
    el.esRegCloses.value = toDatetimeLocalValue(t.registration_closes_at);
    el.esStartsAt.value = toDatetimeLocalValue(t.starts_at);
    if (t.status === "completed") el.esStatus.value = "completed";
    else if (t.status === "active" || t.status === "live") el.esStatus.value = "live";
    else el.esStatus.value = "upcoming";
    el.editScheduleModal.classList.remove("hidden");
  });
  el.esCloseBtn?.addEventListener("click", () => el.editScheduleModal.classList.add("hidden"));
  el.esCancelBtn?.addEventListener("click", () => el.editScheduleModal.classList.add("hidden"));

  el.editScheduleForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const t = state.activeTournament;
    if (!t) return;
    el.esError.classList.add("hidden");
    el.esSubmitBtn.disabled = true;
    try {
      const resp = await adminFetch(`/api/v1/tournaments/${t.id}/schedule`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          registration_closes_at: el.esRegCloses.value ? new Date(el.esRegCloses.value).toISOString() : null,
          starts_at: el.esStartsAt.value ? new Date(el.esStartsAt.value).toISOString() : null,
          status: el.esStatus.value,
        }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || "Failed to update timeline.");
      }
      el.editScheduleModal.classList.add("hidden");
      showToast("Tournament timeline updated!");
      await loadHub();
    } catch (err) {
      el.esError.textContent = err.message || "Update failed.";
      el.esError.classList.remove("hidden");
    } finally {
      el.esSubmitBtn.disabled = false;
    }
  });

  el.pocStudioDeleteBtn?.addEventListener("click", async () => {
    const t = state.activeTournament;
    if (!t) return;
    const confirmed = window.confirm(
      `Delete '${t.title}' and all its matches/standings permanently?`,
    );
    if (!confirmed) return;

    el.pocStudioDeleteBtn.disabled = true;
    try {
      const resp = await adminFetch(`/api/v1/tournaments/${t.id}`, {
        method: "DELETE",
      });
      if (resp.status !== 204) {
        const err = await resp.json().catch(() => ({}));
        return showToast(`Delete failed (${resp.status}): ${err.detail || "Error"}`, true);
      }
      state.tournaments = state.tournaments.filter((x) => x.id !== t.id);
      state.detailsById.delete(t.id);
      state.activeTournament = null;
      state.selectedMatchId = null;
      state.activeLobbyTab = "overall";
      showToast(`Deleted "${t.title}".`);
      await loadHub();
    } finally {
      el.pocStudioDeleteBtn.disabled = false;
    }
  });
}

async function boot() {
  cacheElements();
  bindEvents();

  if (state.adminKey) {
    state.pocUnlocked = await verifyAdminKey(state.adminKey);
    if (!state.pocUnlocked) {
      sessionStorage.removeItem(ADMIN_STORAGE_KEY);
      state.adminKey = "";
    }
  }
  applyPocUiState();
  await loadHub();

  setInterval(() => {
    const slides = getHeroSlides();
    const heroT = slides[state.heroSlideIndex]?.tournament;
    if (heroT) {
      const heroDetail = state.detailsById.get(heroT.id) || heroT;
      el.heroTimeline.innerHTML = renderTimelineCardsHtml(heroT, heroDetail);
    }
    if (state.activeTournament) {
      el.stageTimeline.innerHTML = renderTimelineCardsHtml(state.activeTournament, state.activeTournament);
    }
  }, 1000);
}

if (typeof document !== "undefined") {
  document.addEventListener("DOMContentLoaded", boot);
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    state,
    el,
    resetSeenEvents,
    isEventSeen,
    recordSeenEvent,
    computeWsReconnectDelay,
    closeActiveWebSocket,
    hydrateActiveMatch,
    hydrateActiveMatchDetailed,
    isStaleWsEvent,
    applyWsMatchState,
    connectTelemetryWs,
    connectTournamentWs,
    syncTelemetrySubscription,
    selectTournament,
    formatTickerFromEvent,
    setWsStatus,
    cacheElements,
  };
}
