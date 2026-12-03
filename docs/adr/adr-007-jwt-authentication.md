# ADR-007: JWT for Authentication

**Status**: Proposed
**Date**: 2026-07-16

## Context
Need an authentication mechanism that is stateless, scalable, and integrates with future SSO requirements.

## Decision
Use JWT (JSON Web Tokens) for authentication with refresh token rotation.

## Rationale
- Stateless, scales horizontally
- Standard claims format (sub, exp, iat)
- SSO ready with OIDC extension
- Works well with microservices
- Industry standard

## Alternatives Considered
- **Session-based**: Stateful, harder to scale, requires sticky sessions
- **API Keys**: Good for service-to-service, not for user auth
- **OAuth2**: Good for external auth, overkill for internal

## Consequences
- Need SECRET_KEY in environment (minimum 32 characters)
- Token expiration management (access: 15min, refresh: 7 days)
- Refresh token rotation required
- Rate limiting per user
- Blacklisting for logout required