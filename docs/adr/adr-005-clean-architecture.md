# ADR-005: Clean Architecture Pattern

**Status:** Accepted
**Date:** 2026-07-16

## Context
Need an architecture pattern that ensures maintainability, testability, and clear separation of concerns.

## Decision
Follow Clean Architecture with these layers:
- Kernel (domain)
- Infrastructure
- Services
- Apps

## Rationale
- Dependencies point inward
- Easy to test domain logic
- Swap implementations without code changes
- Clear responsibility boundaries

## Alternatives Considered
- **Hexagonal Architecture**: Similar, but Clean is more explicit
- **Onion Architecture**: Similar patterns
- **DDD-only**: Needs infrastructure layer

## Consequences
- Domain has no external dependencies
- Interfaces in kernel, implementations in infrastructure
- Event-driven communication