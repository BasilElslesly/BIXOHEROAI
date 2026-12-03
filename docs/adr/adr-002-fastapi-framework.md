# ADR-002: FastAPI as Web Framework

**Status:** Accepted
**Date:** 2026-07-16

## Context
Need a web framework that supports async operations, provides OpenAPI documentation, and integrates well with Python type hints.

## Decision
Use FastAPI as the web framework for all services.

## Rationale
- Native async support
- Automatic OpenAPI documentation
- Pydantic integration
- Type-safe
- High performance

## Alternatives Considered
- **Flask**: Not async-native, older patterns
- **Django**: Too heavy, synchronous by default
- **Aiohttp**: Less developer-friendly

## Consequences
- All APIs use FastAPI
- Use Pydantic for request/response models
- Follow FastAPI best practices