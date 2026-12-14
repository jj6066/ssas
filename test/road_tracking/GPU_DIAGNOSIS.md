# GPU execution-context diagnosis — 2026-12-13

Status: blocked, not repaired. User requires sandbox execution and GPU access.
No driver, Torch package, service, launcher permission, or sandbox rule changed.

## Local evidence

- The same earth Python reports Torch 2.13.0+cu130 and TorchVision 0.28.0+cu130.
- Some earlier diagnostic commands saw host NVIDIA devices and CUDA initialized.
  This does not establish GPU availability in the tracking script's context.
- Both direct GPU script checks reported `cuda_available=false` and no NVIDIA
  device nodes. The most recent preserved result is
  `test/results/road-engine-gpu-check-20261213-after-fix/gpu-check.json`.
- Installed command-line binary: `/home/eric/.local/bin/codex`, resolving to
  `/home/eric/.codex/packages/standalone/releases/0.177.4-x86_64-unknown-linux-musl/bin/codex`.
  `--version` returned `codex-cli 0.177.4`. This identifies the installed CLI;
  it is not proof of the version of every process serving this conversation.
- Local user/project config searches found no GPU/sandbox/permission entries.
  The conversation's active permission profile is supplied by the execution
  environment; empty local search results do not mean no policy is in force.
- A sandbox CLI help attempt failed before help with `app-server socket directory
  must be a user-owned directory with mode 0700`; no socket permissions were changed.

## Source corroboration and limits

The [0.177.4 sandbox source](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/linux-sandbox/src/bwrap.rs)
constructs a minimal `/dev` for restricted execution. The upstream
[device-access issue](https://github.com/openai/codex/issues/19676) remains open.
The issue discusses explicit device access and describes why ordinary writable
directory grants are not equivalent to usable GPU device mounts. Its proposed
patch is not an installed or verified fix on this machine.

The immediate failure is missing device access in the script execution context.
There is no evidence that reinstalling CUDA, changing tracking parameters, or
moving the script to another output directory would fix this failure. Restarting
only helps if the launcher actually applies a corrected execution configuration;
it is not a demonstrated standalone remedy.

## Next action

The user clarified that no sandbox repair was performed: they ran the tracking
command in their own terminal. That run completed, but does not establish GPU
access inside the Codex sandbox. No question about a prior repair remains pending.
The current tools provide no supported narrow GPU-device permission adjustment.
Do not patch/disable the running agent's sandbox, route execution through another
host tool, or treat a host-visible diagnostic as sandbox validation.

Acceptance requires the direct `test/check_road_engine_gpu.py` invocation to pass
CUDA tensor arithmetic, CUDA torchvision NMS, YOLO and OSNet CUDA inference in the
intended execution context, followed by the authorized 180-second video run using
`test/minsheng_road_engine.gpu.json`. Keep prior failed evidence intact and use a
new output directory for any future check after an actual environment change.
