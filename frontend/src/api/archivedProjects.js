import { api } from "./client";

// Backend completion confirmed; user authorized activation on 2026-12-15.
export const ARCHIVED_PROJECTS_API_ENABLED = true;

function requireEnabled() {
  if (!ARCHIVED_PROJECTS_API_ENABLED) throw new Error("封存資料管理尚未啟用");
}

export async function listArchivedProjects({ page, pageSize, signal }) {
  requireEnabled();
  const query = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  return api.request(`/api/admin/archived-projects?${query}`, { cache: "no-store", signal });
}

export async function deleteArchivedProject(projectId) {
  requireEnabled();
  return api.request(`/api/admin/archived-projects/${encodeURIComponent(projectId)}`, { method: "DELETE" });
}
