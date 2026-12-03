# ADR-003: PostgreSQL with pgvector

**Status:** Accepted
**Date:** 2026-07-16

## Context
Need a primary database that supports relational data, vector embeddings for semantic search, and long-term reliability.

## Decision
Use PostgreSQL with pgvector extension as the primary database.

## Rationale
- pgvector for semantic search
- Proven reliability
- Strong ACID compliance
- JSON support
- Mature ecosystem

## Alternatives Considered
- **MongoDB**: Less vector support
- **Pinecone**: External service, cost
- **Weaviate**: Additional infrastructure
- **Redis**: Good for cache, not primary storage

## Consequences
- Schema: memory, knowledge, auth, agents
- Use SQLAlchemy ORM
- Vector embeddings stored as JSONB