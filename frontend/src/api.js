const API_BASE = "/api";

let _sessionToken = sessionStorage.getItem("bp_session_token") || "";

export function setSessionToken(token) {
  _sessionToken = token || "";
  if (_sessionToken) {
    sessionStorage.setItem("bp_session_token", _sessionToken);
  } else {
    sessionStorage.removeItem("bp_session_token");
  }
}

export function getSessionToken() {
  return _sessionToken;
}

async function request(path, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(_sessionToken ? { Authorization: `Bearer ${_sessionToken}` } : {}),
    ...(options.headers || {}),
  };
  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      msg = err.detail || msg;
    } catch {
      // ignore
    }
    const e = new Error(msg);
    e.status = res.status;
    if (res.status === 401 && path !== "/auth/login") {
      setSessionToken("");
      sessionStorage.removeItem("bp_auth_data");
      window.dispatchEvent(new CustomEvent("bp:session-expired"));
    }
    throw e;
  }
  return res.json();
}

export const api = {
  health: () => request("/health"),
  login: (hospital_id, coordinator_code) =>
    request("/auth/login", {
      method: "POST",
      body: JSON.stringify({ hospital_id, coordinator_code }),
    }),
  getRequisition: (reqId) => request(`/requisitions/${reqId}`),
  updateRequisition: (reqId, payload) =>
    request(`/requisitions/${reqId}`, { method: "PATCH", body: JSON.stringify(payload) }),
  createLiveKitToken: (payload) =>
    request("/livekit/token", { method: "POST", body: JSON.stringify(payload) }),
  getPublicJoinInfo: (reqId) => request(`/join/${reqId}`),
  startPublicDonorJoin: (reqId, language) =>
    request(`/join/${reqId}/start?language=${encodeURIComponent(language)}`, { method: "POST" }),
  submitCallAnswer: (reqId, callId, payload) =>
    request(`/calls/${reqId}/${callId}/answer`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  unmaskDonor: (donorId, requisition_id) =>
    request(`/donors/${donorId}/unmask`, {
      method: "POST",
      body: JSON.stringify({ requisition_id }),
    }),
  resetDemo: () => request("/demo/reset", { method: "POST" }),
  downloadCsv: async (reqId, reqNumber) => {
    const res = await fetch(`${API_BASE}/requisitions/${reqId}/export.csv`, {
      headers: _sessionToken ? { Authorization: `Bearer ${_sessionToken}` } : {},
    });
    if (!res.ok) throw new Error("CSV export failed");
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${reqNumber}_readiness.csv`;
    a.click();
    URL.revokeObjectURL(url);
  },
};
