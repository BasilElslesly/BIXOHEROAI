# ADR-008: Unified API Gateway

**Status**: Proposed
**Date**: 2026-07-16

## Context
Currently have multiple entry points (AI Gateway:8001, Memory Engine:8010, Knowledge Engine:8002, Trading App:8000). Need single entry for authentication, rate limiting, and routing.

## Decision
Create unified API Gateway in `services/gateway/` that serves as single entry point for all services.

## Rationale
- Single authentication point
- Rate limiting across all services
- Request routing and load balancing
- Centralized monitoring
- Simplified client integration
- SSL termination

## Alternatives Considered
- **Kong/Traefik**: Additional infrastructure, vendor lock-in
- **Cloud API Gateway**: Vendor lock-in, cost
- **Direct service access**: No unified control, security risks

## Consequences
- All external traffic through gateway
- Service discovery required (consul, etcd, or DNS)
- Add auth middleware to all services
- Gateway becomes single point of failure (need HA)
- Additional latency (minimal, ~1-2ms)