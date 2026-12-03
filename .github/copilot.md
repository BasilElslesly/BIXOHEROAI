# GitHub Copilot Instructions for BIXOHEROAI

This file provides GitHub Copilot-specific instructions. For general project guidelines, always reference [AGENTS.md](../AGENTS.md) first.

## Project Context

BIXOHEROAI is an Enterprise AI Operating System built with Python 3.14+, FastAPI, PostgreSQL, and Ollama. The system follows Clean Architecture, DDD, and Hexagonal Architecture patterns.

## Key Patterns

### Clean Architecture Layers
- **Kernel**: Core domain (entities, value objects, interfaces)
- **Infrastructure**: Database, cache, queue, external services
- **Services**: Application services (gateway, auth, scheduler)
- **Apps**: Domain-specific applications

### Service Locations
- `core/ai-gateway/` - AI chat gateway
- `core/memory-engine/` - Persistent memory storage
- `core/knowledge-engine/` - Document management & RAG
- `apps/trading/` - Trading application
- Other apps in `apps/` are placeholders

## Important Rules

1. **DO NOT** create duplicate services - check `core/` first
2. **USE** shared utilities from `shared/` or `kernel/`
3. **ALWAYS** create an ADR for architectural changes
4. **NEVER** commit secrets or keys

## Code Patterns

### FastAPI Service Template
```python
from fastapi import FastAPI

app = FastAPI(title="Service Name")

@app.get("/")
def root():
    return {"service": "name", "status": "running"}
```

### SQLAlchemy Model Template
```python
from sqlalchemy import Column, Integer, String
from sqlalchemy.orm import DeclarativeBase

class Base(DeclarativeBase):
    pass

class Entity(Base):
    __tablename__ = "entities"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
```

## Getting Help

- Main guide: `AGENTS.md`
- Memory Index: `.project/memory/MEMORY_INDEX.md`
- Current State: `.project/memory/current-state/CURRENT_STATE.md`
- Architecture: `.project/memory/architecture/ARCHITECTURE_SUMMARY.md`