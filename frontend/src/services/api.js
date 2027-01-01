// API client.
//
// Sessions live in httpOnly cookies set by the API, so no token is ever stored
// where page scripts can read it. Requests that change data send the CSRF token
// (from the readable dsp_csrf cookie) in the X-CSRF-Token header. When the
// 15-minute access token expires, the client refreshes the session once and
// retries; if that fails, onSessionExpired() sends the user back to sign in.
//
// Errors throw ApiError, whose message is safe to show to the user.

const BASE = (import.meta.env.VITE_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

let csrfFallback = "";
let sessionExpiredHandler = () => {};
let refreshing = null;

export const onSessionExpired = fn => { sessionExpiredHandler = fn; };

export class ApiError extends Error {
  constructor(status, detail) {
    super(messageFrom(detail, status));
    this.status = status;
    this.detail = detail;
    // Password rule failures come back as a list, so the form can show each one.
    this.problems = detail && typeof detail === "object" && Array.isArray(detail.problems) ? detail.problems : null;
  }
}

function messageFrom(detail, status) {
  if (typeof detail === "string") return detail;
  if (detail?.problems?.length) return detail.problems.join(" ");
  if (Array.isArray(detail) && detail[0]?.msg) {
    // FastAPI validation errors: [{loc: [..., "field"], msg: "..."}]
    const d = detail[0];
    const field = d.loc?.[d.loc.length - 1];
    return `${field ? field.replace(/_/g, " ") + ": " : ""}${d.msg.replace(/^Value error, /, "")}`;
  }
  if (status === 0) return "Can't reach the server. Check your connection.";
  return status >= 500 ? "Something went wrong. Please try again." : "Request failed.";
}

function readCookie(name) {
  const hit = document.cookie.split("; ").find(c => c.startsWith(name + "="));
  return hit ? decodeURIComponent(hit.slice(name.length + 1)) : "";
}

async function send(path, opts) {
  const method = (opts.method || "GET").toUpperCase();
  const headers = { ...(opts.headers || {}) };
  if (opts.body && !(opts.body instanceof URLSearchParams) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  if (UNSAFE.has(method)) headers["X-CSRF-Token"] = readCookie("dsp_csrf") || csrfFallback;
  try {
    return await fetch(`${BASE}${path}`, { ...opts, method, headers, credentials: "include" });
  } catch {
    throw new ApiError(0, null);
  }
}

async function refreshSession() {
  // One refresh at a time, even if several requests expire together.
  if (!refreshing) {
    refreshing = send("/auth/refresh", { method: "POST" })
      .then(async r => {
        if (!r.ok) return false;
        const data = await r.json();
        if (data?.csrf_token) csrfFallback = data.csrf_token;
        return true;
      })
      .catch(() => false)
      .finally(() => { setTimeout(() => { refreshing = null; }, 0); });
  }
  return refreshing;
}

const NO_REFRESH = ["/auth/login", "/auth/register", "/auth/guest", "/auth/refresh", "/auth/logout"];

const req = async (path, opts = {}, { retry = true } = {}) => {
  let r = await send(path, opts);
  if (r.status === 401 && retry && !NO_REFRESH.some(p => path.startsWith(p))) {
    if (await refreshSession()) {
      r = await send(path, opts);
    }
    if (r.status === 401) sessionExpiredHandler();
  }
  const isJson = (r.headers.get("content-type") || "").includes("application/json");
  const data = isJson ? await r.json().catch(() => null) : null;
  if (!r.ok) throw new ApiError(r.status, data?.detail);
  if (data?.csrf_token) csrfFallback = data.csrf_token;
  return data;
};

export const api = {
  me: () => req("/auth/me"),
  guestProfiles: () => req("/auth/guest/profiles"),
  guestLogin: profile => req(`/auth/guest?profile=${encodeURIComponent(profile)}`, { method: "POST" }),
  passwordRules: () => req("/auth/password-rules"),
  logout: () => req("/auth/logout", { method: "POST" }).catch(() => null),
  logoutAll: () => req("/auth/logout-all", { method: "POST" }),
  changePassword: (current_password, new_password) =>
    req("/auth/change-password", { method: "POST", body: JSON.stringify({ current_password, new_password }) }),
  dataSource: () => req("/live/test"),
  agentStatus: () => req("/agent/status"),
  agentChat: d => req("/agent/chat", { method: "POST", body: JSON.stringify(d) }),
  agentConfirm: id => req(`/agent/proposals/${id}/confirm`, { method: "POST" }),
  agentCancel: id => req(`/agent/proposals/${id}/cancel`, { method: "POST" }),
  getLimits: () => req("/account/limits"),
  setLimits: d => req("/account/limits", { method: "PUT", body: JSON.stringify(d) }),
  register: d => req("/auth/register", { method: "POST", body: JSON.stringify(d) }),
  login: (u, p) => req("/auth/login", { method: "POST", body: new URLSearchParams({ username: u, password: p }) }),
  getStocks: (p = {}) => req(`/stocks/?${new URLSearchParams(p)}`),
  getStock: t => req(`/stocks/${t}`),
  screener: p => req(`/stocks/screener?${new URLSearchParams(p)}`),
  getPortfolio: id => req(`/portfolio/${id}`),
  executeTrade: (id, d) => req(`/portfolio/${id}/trade`, { method: "POST", body: JSON.stringify(d) }),
  getTrades: id => req(`/portfolio/${id}/trades`),
  connectionDemoCount: (id, run) => req(`/portfolio/${id}/connection-demo/${run}`),
  getPnl: id => req(`/portfolio/${id}/pnl`),
  createSip: (id, d) => req(`/portfolio/${id}/sip`, { method: "POST", body: JSON.stringify(d) }),
  getSips: id => req(`/portfolio/${id}/sip`),
  updateSip: (id, sipId, isActive) =>
    req(`/portfolio/${id}/sip/${sipId}`, { method: "PATCH", body: JSON.stringify({ is_active: isActive }) }),
  chargesPreview: p => req(`/portfolio/charges/preview?${new URLSearchParams(p)}`),
  returns: id => req(`/portfolio/${id}/returns`),
  sipVsLumpSum: (ticker, amount, years) =>
    req(`/analytics/sip-vs-lumpsum?${new URLSearchParams({ ticker, amount, years })}`),
  // A plain link: the browser sends the session cookie and saves the file.
  taxCsvUrl: (id, fy) => `${BASE}/portfolio/${id}/tax-report.csv${fy ? "?fy=" + encodeURIComponent(fy) : ""}`,
  getWatchlist: () => req("/watchlist/"),
  addWatchlist: d => req("/watchlist/", { method: "POST", body: JSON.stringify(d) }),
  removeWatchlist: id => req(`/watchlist/${id}`, { method: "DELETE" }),
  getAlerts: () => req("/alerts/"),
  createAlert: d => req("/alerts/", { method: "POST", body: JSON.stringify(d) }),
  deleteAlert: id => req(`/alerts/${id}`, { method: "DELETE" }),
  leaderboard: () => req("/analytics/leaderboard"),
  sectorBreakdown: id => req(`/analytics/sector-breakdown/${id}`),
  benchmark: id => req(`/analytics/benchmark/${id}`),
  dividends: uid => req(`/analytics/dividends/${uid}`),
  marketOverview: () => req("/analytics/market-overview"),
  getIpos: s => req(`/ipo/${s ? "?status=" + s : ""}`),
  getUpcomingIpos: () => req("/ipo/upcoming"),
  getMFs: cat => req(`/mf/${cat ? "?category=" + cat : ""}`),
  getMFHoldings: id => req(`/mf/holdings/${id}`),
  livePrice: t => req(`/live/${t}`),
  aiPrediction: ticker =>
  req(`/prediction/ai/${encodeURIComponent(ticker)}`),
  stockHistory: (ticker, period = "6mo") =>
  req(`/live/${encodeURIComponent(ticker)}/history?period=${period}`),
  aiScreenerTop: (p = {}) => req(`/screener/top?${new URLSearchParams(p)}`),
  unusualVolume: () => req("/screener/unusual-volume"),
  marketBreadth: () => req("/analytics/breadth"),
  sectorPerformance: () => req("/analytics/sectors"),
  stockNews: (ticker, refresh = false) =>
  req(`/news/${encodeURIComponent(ticker)}${refresh ? "?refresh=true" : ""}`),
  stockSentiment: ticker => req(`/sentiment/${encodeURIComponent(ticker)}`),
  stockFundamentals: (ticker, refresh = false) =>
  req(`/fundamentals/${encodeURIComponent(ticker)}${refresh ? "?refresh=true" : ""}`),
  marketRegime: () => req("/analytics/regime"),
  dataHealth: () => req("/admin/data-health/"),
  researchAsk: (q, portfolioId) =>
  req(`/research/ask?q=${encodeURIComponent(q)}${portfolioId ? "&portfolio_id=" + portfolioId : ""}`),
};
