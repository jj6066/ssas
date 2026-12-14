import { reportDisabledAccount } from "../lib/accountDisabled.js";

class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.data = data;
  }
}

async function request(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.body && !(options.body instanceof FormData)) headers.set("Content-Type", "application/json");

  const response = await fetch(path, { ...options, headers, credentials: "same-origin" });
  const contentType = response.headers.get("content-type") || "";
  const data = response.status === 204 || response.status === 205
    ? null
    : contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    reportDisabledAccount(response.status, data);
    const detail = data?.detail;
    const message = typeof detail === "string"
      ? detail
      : detail?.message
        || (Array.isArray(detail) ? detail.map((item) => item?.msg).filter(Boolean).join("；") : "")
        || data?.message
        || `API request failed (${response.status})`;
    throw new ApiError(message, response.status, data);
  }
  return data;
}

const jsonBody = (data) => JSON.stringify(data);

function aiChatUrl() {
  return "https://carboom.tw/ssasai-line/ssasai/api/chat";
}

async function requestAiChat(data) {
  const response = await fetch(aiChatUrl(), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: jsonBody(data),
  });
  const contentType = response.headers.get("content-type") || "";
  const result = contentType.includes("application/json")
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    const message = typeof result === "object" && result
      ? result.error || result.detail || result.message
      : result;
    throw new ApiError(message || `AI request failed (${response.status})`, response.status, result);
  }
  if (typeof result !== "object" || !result) {
    throw new ApiError("AI service returned an invalid response", response.status, result);
  }
  return result;
}

const auth = {
  providers() {
    return request("/api/auth/providers");
  },
  async loginViaEmailPassword(email, password) {
    return request("/api/auth/login", { method: "POST", body: jsonBody({ email, password }) });
  },
  register(data) {
    return request("/api/auth/register", { method: "POST", body: jsonBody(data) });
  },
  async verifyOtp(data) {
    return request("/api/auth/verify-otp", { method: "POST", body: jsonBody(data) });
  },
  resendOtp(email) {
    return request("/api/auth/resend-otp", { method: "POST", body: jsonBody({ email }) });
  },
  resetPasswordRequest(email) {
    return request("/api/auth/forgot-password", { method: "POST", body: jsonBody({ email }) });
  },
  resetPassword({ resetToken, newPassword }) {
    return request("/api/auth/reset-password", { method: "POST", body: jsonBody({ token: resetToken, new_password: newPassword }) });
  },
  me() {
    return request("/api/auth/me");
  },
  async isAuthenticated() {
    try {
      await this.me();
      return true;
    } catch {
      return false;
    }
  },
  setToken() {},
  async logout() {
    try {
      await request("/api/auth/logout", { method: "POST" });
    } finally {
      window.location.assign("/login");
    }
  },
  loginWithProvider(provider, returnTo = "/") {
    const safeProvider = provider === "github" ? "github" : "google";
    window.location.assign(`/api/auth/oauth/${safeProvider}?return_to=${encodeURIComponent(returnTo)}`);
  },
  redirectToLogin(returnTo = window.location.pathname) {
    window.location.assign(`/login?returnTo=${encodeURIComponent(returnTo)}`);
  },
};

function entity(path) {
  return {
    async list(sort = "-updated_date", limit = 200) {
      const descending = sort.startsWith("-");
      const params = new URLSearchParams({
        sort: descending ? sort.slice(1) : sort,
        order: descending ? "desc" : "asc",
        limit: String(limit),
      });
      const result = await request(`${path}?${params}`);
      return Array.isArray(result) ? result : result.items || result.entities || [];
    },
    get(id) {
      return request(`${path}/${encodeURIComponent(id)}`);
    },
    create(data) {
      return request(path, { method: "POST", body: jsonBody(data) });
    },
    update(id, data) {
      return request(`${path}/${encodeURIComponent(id)}`, { method: "PATCH", body: jsonBody(data) });
    },
    delete(id) {
      return request(`${path}/${encodeURIComponent(id)}`, { method: "DELETE" });
    },
  };
}

export const api = {
  auth,
  chat: {
    async transcribe(audio, signal) {
      const endpoint = new URL(aiChatUrl(), window.location.origin);
      endpoint.pathname = endpoint.pathname.replace(/\/chat\/?$/, "/transcribe");
      const response = await fetch(endpoint.toString(), {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": audio.type || "audio/webm" },
        body: audio,
        signal,
      });
      const result = await response.json().catch(() => null);
      if (!response.ok || typeof result?.text !== "string" || !result.text.trim()) {
        throw new ApiError(result?.error || "語音辨識服務無法回傳文字，請稍後再試。", response.status, result);
      }
      return result.text.trim();
    },
    send(data) {
      return requestAiChat(data);
    },
  },
  entities: {
    Site: entity("/api/sites"),
    DemoVideo: entity("/api/demo-videos"),
  },
  request,
};

export { ApiError };
