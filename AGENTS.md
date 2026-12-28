# AGENTS.md — Hermes skill SDLC rule

**Never edit a skill in an installed location.** An installed location is
anything under `~/.hermes/skills/` — including `~/.hermes/skills/marketplace/`
and category directories such as `~/.hermes/skills/productivity/`. Those are
copies that `hermes-skill-cli install` produces from a published version. An
edit made there is overwritten by the next install and silently desynchronizes
the copy from the version it claims to be.

This rule covers every file a skill ships: code (`.py`), `SKILL.md`,
`references/`, and any other documentation a skill includes — READMEs, manifests, examples. There is no "docs are fine to patch in place"
exception.

## Make changes in the canonical locations, then flow them forward

Installed copies are read-only at runtime. Every change starts in a
git-tracked location and moves through the publish pipeline:

```
source (work monorepo)  ->  marketplace repo  ->  published version  ->  install
```

1. **Source** — the skill's source package in the work monorepo
   (`wk-mac-studio/<skill>/`, e.g. `wk-mac-studio/drive_skill/`). Development
   and tests happen here. Exception: `drive-skill` has no package there any
   more (archived 2026-12); develop it in this repo under `skills/drive-skill/`,
   with its tests in `tests/drive-skill/` (outside the published tree).
2. **Marketplace repo** — `esumerfd/hermes-marketplace` (clone
   `wk-hermes-marketplace`). The published tree lives at `skills/<name>/`;
   `marketplace-index.yaml` carries the version and the `dir_hash` of the tree.
3. **Published version** — commit, push, and merge the marketplace repo so
   `main` carries the new version and its index entry (version + hash).
4. **Install** — `hermes-skill-cli install <name>` copies the published tree
   into `~/.hermes/skills/marketplace/<name>` and records it in
   `installed.json`. Installing is the only supported way content reaches an
   installed location.

Do not hand-copy files into `~/.hermes/skills/`, and do not treat an installed
copy as the place to "just fix one line." Fix the source, republish, reinstall.

## The Hermes curator edits installed skills in place

The Hermes curator patches installed skills under `~/.hermes/skills/` directly.
That is how the 2026-12-10 drive-skill drift happened: curator edits (a
`SKILL.md` token_path reword and a new `references/raw-api-access.md`) landed
only in the installed `productivity/drive` copy and never reached source or the
marketplace, so the published version and the running copy diverged.

When you find curator edits in an installed location, **backport them to the
source** byte-exact, republish a new marketplace version, and reinstall — do
not leave the edits only in the installed copy. Retire the divergent installed
copy once the published version carries its content, so exactly one entry
remains.

Pausing or reconfiguring the curator is a separate decision owned by Ed. Do not
change curator settings, and do not assume curator edits are authoritative
until they are backported and republished.