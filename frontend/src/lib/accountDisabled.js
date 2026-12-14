export const ACCOUNT_DISABLED_EVENT = "ssas:account-disabled";
export const ACCOUNT_DISABLED_MESSAGE = "此帳號已停用，請聯絡系統管理員。";

export function reportDisabledAccount(status, data) {
  if (status !== 403 || data?.detail?.code !== "account_disabled") return;
  window.dispatchEvent(new Event(ACCOUNT_DISABLED_EVENT));
  if (!["/login", "/register"].includes(window.location.pathname)) {
    window.location.replace("/login?reason=account_disabled");
  }
}
