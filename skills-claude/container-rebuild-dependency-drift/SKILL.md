---
name: container-rebuild-dependency-drift
description: |
  Ship the container image you tested, not a rebuild of it. Use when: (1) a
  fix passed in a separately tagged test image but fails after `docker compose
  up --build` or a CI rebuild with an error the test never showed, such as
  ModuleNotFoundError, a removed submodule, or torch.load "Cannot use
  weights_only=True with a checkpoint that is not in the zipfile format";
  (2) you are about to deploy a Python image whose requirements are unpinned
  ranges or bare names; (3) a deploy "succeeded" but the running container
  still behaves like the old build.
author: Claude Code
version: 1.0.0
date: 2026-12-23
source: https://github.com/voitta-ai/skillz
source_file: skills/container-rebuild-dependency-drift/SKILL.md
---

# Container rebuild dependency drift

> **Canonical source.** This skill lives at
> https://github.com/voitta-ai/skillz (`skills/container-rebuild-dependency-drift/SKILL.md`).

## Problem

A Dockerfile with unpinned dependencies (`pip install torch`, `pkg>=1.0`)
re-resolves them on every build that misses the layer cache. Testing image A
and deploying a rebuild B means deploying something nobody tested. The gap
can be hours: upstream releases land in between.

Observed in one deploy of a Python RAG service that runs a PDF parser in a
side venv: three consecutive deploy failures, none of them in the tested
image.

| Rebuild pulled | Symptom | Why the test missed it |
|---|---|---|
| A new major of an MCP library | `No module named '<lib>.tools.tool'` at startup | Test image predated the major |
| A date library release that dropped `six` | `No module named 'six'` on the first OCR call | The parser imports `six` without declaring it; it had arrived transitively |
| torch one minor newer | every PDF fails: `Cannot use weights_only=True with a checkpoint that is not in the zipfile format` | New torch refuses the model's legacy (pre-1.6, pickle-header `\x80\x02`) checkpoints under `weights_only=True`; the older minor loaded them |

## Solution

1. **Deploy the tested artifact.** Tag the image you verified and point the
   deploy at that tag (`image:` in compose, or push by digest), instead of
   letting the deploy `build:` again. If the deploy must build, it is a new
   artifact: test it again.
2. **Otherwise pin what the test resolved.** Read the versions out of the
   tested image (`docker run --rm --entrypoint <venv>/bin/pip IMAGE freeze`)
   and pin them, at least for heavy, fast-moving packages (torch, ML
   frameworks, the libraries whose APIs you import from submodules). A lock
   file (pip-tools, uv) does all of them.
3. **Make build-time import checks reach lazy imports.** `import pkg` at the
   top level proves little when the failing import sits in a submodule loaded
   on first use. Import the submodule the runtime path needs (for example the
   OCR model module, not just the CLI entry point).
4. **Verify the deploy really happened.** `docker compose up -d` without
   `--build` keeps the running container ("Running", not "Recreated"). After
   deploying, check the container was recreated and probe the changed thing
   inside it: `docker exec <ctr> <venv>/bin/python -c 'import torch;
   print(torch.__version__)'`.

## Diagnosing a failure that only the deployed image has

- Diff resolved versions between the tested and the deployed image:
  `pip list` in both, side by side. The drifted package is usually obvious.
- Reproduce the failing call in both images against the same inputs (mount
  shared data or model caches read-only). Same input, different result,
  isolates the version.
- Check the data before blaming it: a "corrupt checkpoint" error may be a
  valid legacy-format file (`head -c 2 file | od -c` shows `\200 002`, a
  pickle header, instead of `PK`, a zip header).

## Verification

- The deployed container's `pip list` matches the tested image for pinned
  packages.
- The end-to-end operation that the test exercised succeeds in the deployed
  container, not only in the test one.

## Notes

- Build caches hide drift locally and expose it elsewhere: a cache prune
  (for example after a "No space left on device" build failure) re-resolves
  everything on the next build.
- Pinning trades drift for staleness; revisit pins deliberately, with a
  test of the new versions, rather than letting a rebuild do it.
- Related: `deployed-venv-false-pass` (probing a deployed venv without the
  source tree shadowing it).

## References

- PyTorch 2.6 changed the `torch.load` default to `weights_only=True`:
  https://pytorch.org/docs/stable/generated/torch.load.html
- Docker Compose `up --build` and `image:`:
  https://docs.docker.com/reference/cli/docker/compose/up/
