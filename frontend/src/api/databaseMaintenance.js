import { api } from "./client";

const endpoint = "/api/admin/database-maintenance";
export const isMaintenanceActive = (job) => ["queued", "running"].includes(job?.status);
export const databaseMaintenance = {
  async get(jobId, signal) {
    const job = await api.request(`${endpoint}${jobId ? `?job_id=${encodeURIComponent(jobId)}` : ""}`, { signal, cache: "no-store" });
    if (!job || !["idle", "queued", "running", "succeeded", "failed"].includes(job.status) || (job.status !== "idle" && !job.job_id)) {
      throw new Error("無法讀取重整狀態，請重新讀取。");
    }
    return job;
  },
  async create(operation) {
    const job = await api.request(endpoint, { method: "POST", body: JSON.stringify({ operation }) });
    if (!job?.job_id || job.status !== "queued") throw new Error("無法確認任務是否受理，請重新讀取狀態，勿直接重送。");
    return job;
  },
};
