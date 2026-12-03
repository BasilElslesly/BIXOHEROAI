# ADR-006: Microservices over Monolith

**Status:** Accepted
**Date:** 2026-07-16

## Context
Need to decide between monolithic or microservices architecture for scalability and team autonomy.

## Decision
Use microservices architecture with:
- Separate services for AI Gateway, Memory Engine, Knowledge Engine
- Shared kernel for domain logic
- API Gateway for unified entry

## Rationale
- Independent scaling
- Team autonomy
- Technology flexibility
- Fault isolation

## Alternatives Considered
- **Monolith**: Simpler deployment, harder to scale
- **Serverless**: Less control over infrastructure

## Consequences
- Each service has its own repo potential
- Service discovery needed
- Inter-service communication via REST/events