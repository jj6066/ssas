# AI-SSAS server environment inventory

Inventory date: 2026-09-01; deployment correction updated 2026-09-10
(Asia/Taipei).

This is a dated hardware and platform snapshot of host `wenzao1`. It originally
predated the local deployment decision. The current application is now the
single local SSAS stack under `/var/www/ssas`; this document is not the source
of truth for live service status. Use `docs/CODEX_HANDOFF.md` for that.

## Observed environment

| Area | Observed value | Current implication |
|---|---|---|
| Host | `wenzao1` | Hosts the current local SSAS deployment. |
| OS | Ubuntu 24.04.4 LTS, x86_64 | Local systemd/Nginx/PostgreSQL deployment baseline. |
| Kernel | `7.0.0-30-generic` | Recheck after kernel upgrades when diagnosing drivers. |
| CPU | Intel Core Ultra 9 285K, 24 logical CPUs | Supports CPU analysis; concurrent video jobs still require capacity testing. |
| RAM | 62 GiB total, 8 GiB swap | Worker memory limits and queue concurrency must remain measured. |
| Primary storage | 1 TB NVMe, ext4; about 663 GiB available at inventory time | Capacity is a dated observation; PostgreSQL, case artifacts, and backups require ongoing monitoring. |
| GPU hardware | NVIDIA adapter at PCI `02:00.0`, device ID `2b85` | Exact model/VRAM were not verified in the original snapshot. |
| NVIDIA runtime | `nvidia-smi` could not communicate with the driver | Do not claim GPU availability until a fresh driver and one-frame inference check passes. |
| CUDA toolkit | CUDA 13.2 / `nvcc` 13.2.86 | Toolkit presence alone does not prove PyTorch inference works. |
| Docker | `docker` command was unavailable | Containers are not part of the current local production path. |
| Network/TLS | Not established by the original inventory | Current ingress/tunnel/TLS state must be read from deployment config and handoff. |

## Current local service layout

- Nginx on port 80 serves `frontend/dist` and proxies `/api/` to FastAPI.
- `ssas-api.service` listens on `127.0.0.1:8000`.
- `ssas-analysis-worker.service` claims durable `core.analysis_job` rows.
- PostgreSQL database `ssas` is the authoritative relational store.
- Case data lives under database-configured `/home/eric/data/trans/<casename>/`.
- HLS lives under `/var/lib/nginx/hls/<casename>/<run_id>/` and is served on port 8088.

## Revalidation checklist

1. Record fresh OS, kernel, disk-free, PostgreSQL, Nginx, API and Worker status.
2. Require `nvidia-smi` plus a one-frame PyTorch/Ultralytics CUDA inference test before enabling GPU assumptions.
3. Verify PostgreSQL and `/home/eric/data/trans` off-machine backups and a joint restore exercise.
4. Measure CPU, RAM, disk and analysis duration before raising Worker concurrency above the deployed policy.
5. Record current firewall, DNS/tunnel and TLS termination; HTTPS frontend builds must set a reachable `VITE_STREAM_ORIGIN`.
6. Monitor Job queue/lease age, API errors, disk growth, Artifact existence/checksums and backup success.

The earlier container/object-storage layout was a proposal and was not adopted
as the current runtime. Any future topology change requires a separate design,
migration and rollback plan.
