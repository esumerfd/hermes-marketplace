---
name: resolve-demo
description: Resolver proof skill — depends on drive-skill via frontmatter projection
metadata:
  hermes.dev/requires-skills: "drive-skill>=0.2.0,<1.0"
---
# Resolve demo

A minimal hub-shaped fixture for proving the W4 resolver end to end against
the live marketplace: no `skill.json`, the dependency is declared through
`metadata.hermes.dev/requires-skills` frontmatter, and resolution expands
transitively to `drive-skill` with provenance.

Safe to delete once resolver proofs no longer need a real multi-skill
closure. Declares no secrets of its own; the `GOOGLE_DRIVE_TOKEN` name in
resolve output comes from `drive-skill`'s manifest (names only, never
values).