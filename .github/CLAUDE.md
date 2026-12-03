# Coding Instructions for Claude Code

This file provides Claude Code-specific instructions. For general project guidelines, always reference [AGENTS.md](../AGENTS.md) first.

## Prerequisites

Before writing any code, you MUST:

1. Read the main project guide: `AGENTS.md`
2. Check the Memory Index: `.project/memory/MEMORY_INDEX.md`
3. Review the Current State: `.project/memory/current-state/CURRENT_STATE.md`

## Quick Start

```bash
# View project status
cat .project/memory/current-state/CURRENT_STATE.md

# Check architecture
cat .project/memory/architecture/ARCHITECTURE_SUMMARY.md

# Check for existing implementations before creating new modules
```

## Important Rules

- **ALWAYS** check `.project/memory/current-state/CURRENT_STATE.md` before modifying existing code
- **ALWAYS** create an ADR for architectural decisions: `docs/adr/`
- **NEVER** commit secrets or keys
- **DO NOT** duplicate existing functionality - check `core/` and `shared/` first
- **USE** shared utilities from `shared/` or `kernel/` when available

## Common Tasks

| Task | Command |
|------|---------|
| Run development | `make dev` |
| Run tests | `make test` |
| Run linting | `make lint` |
| Format code | `make format` |

## Documentation

All project documentation is in `.project/memory/`. Key files:
- `MEMORY_INDEX.md` - Master index of all documentation
- `CURRENT_STATE.md` - Current project status
- `ARCHITECTURE_SUMMARY.md` - System architecture overview

For detailed instructions, see [AGENTS.md](../AGENTS.md).