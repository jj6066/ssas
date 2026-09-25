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
    send(data) {
      return request("/api/chat", { method: "POST", body: jsonBody(data) });
    },
  },
  entities: {
    Site: entity("/api/sites"),
    DemoVideo: entity("/api/demo-videos"),
  },
  request,
};

export { ApiError };
