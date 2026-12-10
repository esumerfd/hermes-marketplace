# hermes-marketplace

Skill marketplace for Hermes agents: skill definitions, a discovery index, and
named bundles. GitHub is the primary store for skill definitions; Google Drive
holds artifacts only (see `design-google-drive-artifact-store.md`).

```
hermes-marketplace/
├── marketplace-index.yaml   # discovery index: name, version, tags, deps,
│                            #   secret-requirements (names only), hash
├── bundles/                 # named root sets (one YAML per bundle)
└── skills/
    └── <skill-name>/        # SKILL.md, skill.json, pyproject.toml, src/
```

Install a skill with `hermes-skill-cli` (source: `wk-mac-studio`):

```
hermes-skill install drive-skill
```

Install flow: fetch index → resolve name to version/hash → shallow clone →
verify hash → parse `skill.json` → per-skill venv → register in
`~/.hermes/skills/installed.json` → report required secret *names* (never
values).

Design: `design-dynamic-agents.md` §3–§4 and `design-hermes-agent-runtime.md`
§3 in the wk-mac-studio work repo.