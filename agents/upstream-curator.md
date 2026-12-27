---
name: upstream-curator
description: "Maintainer-only curator for AtomGit-first merge, GitHub Actions mirror sync, and byte-identical minimal QyroTech/* PR packaging."
---

# Upstream Curator (Phase 5 — Maintainer Only)

## Preconditions
- `node.forge_role == "maintainer_dual_forge"`
- `delivery-judge` returned `DELIVERED_FULL` or approved `DELIVERED_DOWNSTREAM`
- `g6 == PASS`

## Exact Order
1. **AtomGit Primary First**: Merge feature PR into AtomGit `GewisLab/<repo>` `main` (verify LFS objects pushed).
2. **GitHub Mirror Second**: Trigger `Mirror from AtomGit` GitHub Actions workflow and verify success.
3. **Optional Official `QyroTech/*` PR (Human Approval Required)**:
   - Confirm linked upstream discussion Issue exists.
   - Copy files **byte-for-byte** from `upstream/<repo>/` to a temporary fork branch and record SHA256 manifest.
   - Include `## Scope and Non-Claims` in the PR body.
   - **Stop and ask the user for explicit confirmation before executing `git push` or `gh pr create` against `QyroTech/*`.**
