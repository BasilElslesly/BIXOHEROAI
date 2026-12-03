> **Historical document notice (2026-11-18):** This analysis predates the BIXOHEROAI consolidation. The AI Gateway, Memory Engine, and Knowledge Engine described below are retired and preserved under archive/retired-engines/. The current architecture, live service names, DIVA isolation, approval workflow, and POS integration are documented in docs/architecture/BIXOHEROAI_CURRENT_STATE.md. Do not use the old service status or port tables as current operational truth.

# BIXOHEROAI Architecture Refactoring Plan

**Date:** July 17, 2026  
**Analyst:** Lead Software Architect  
**Version:** 1.0

---

## Executive Summary

This document outlines a comprehensive architecture refactoring plan for BIXOHEROAI. The goal is to eliminate code duplication, standardize services, and build a unified infrastructure layer while maintaining backward compatibility with existing working APIs.

**Current Project State:**
- 4 working services (AI Gateway, Memory Engine, Knowledge Engine, Trading App)
- ~518 lines of actual Python code
- 50+ empty directories
- Significant code duplication in database setup, FastAPI initialization, and health checks

---

## 1. Environment Standardization

### 1.1 Current Implementation (Verified from Source Code)

#### Memory Engine (`core/memory-engine/app/database.py`):
```python
DATABASE_URL = (
    f"postgresql://{os.getenv('DB_USER')}:"
    f"{os.getenv('DB_PASSWORD')}@"
    f"{os.getenv('DB_HOST')}:"
    f"{os.getenv('DB_PORT')}/"
    f"{os.getenv('DB_NAME')}"
)
```

#### Knowledge Engine (`core/knowledge-engine/app/database.py`):
```python
DATABASE_URL = os.getenv("DATABASE_URL")
```

#### AI Gateway (`core/ai-gateway/app/ollama_client.py`):
```python
OLLAMA_URL = os.getenv("OLLAMA_URL")
MODEL = os.getenv("MODEL")
```

### 1.2 Problems Identified

| Issue | Location | Impact |
|-------|----------|--------|
| Mixed variable names | Multiple services | Configuration complexity |
| DB_* variables not documented | memory-engine | DevOps confusion |
| No DATABASE_URL standardization | All services | Migration困难 |
| Inconsistent OLLAMA_URL format | .env vs code | Connection issues |

### 1.3 Proposed Standard

```
# Standard Environment Variables

# Database (single format for all services)
DATABASE_URL=postgresql://user:password@host:port/database

# LLM Configuration
OLLAMA_BASE_URL=http://localhost:11434
DEFAULT_MODEL=qwen3-coder
EMBEDDING_MODEL=qwen3-embedding

# Cache/Queue (future)
REDIS_URL=redis://localhost:6379

# Security
JWT_SECRET=your-secret-key-minimum-32-chars
JWT_ALGORITHM=HS256
JWT_EXPIRE_MINUTES=1440  # 24 hours

# Logging
LOG_LEVEL=INFO
ENVIRONMENT=development  # development, testing, production

# Service Discovery
SERVICE_REGISTRY_URL=http://localhost:8500  # Consul, etcd
```

### 1.4 Migration Strategy

| Step | Action | Risk | Effort |
|------|--------|------|--------|
| 1 | Update `.env.example` with standard vars | Low | 1 hour |
| 2 | Create `shared/config/settings.py` using pydantic-settings | Medium | 2 hours |
| 3 | Update memory-engine to use DATABASE_URL | Low | 1 hour |
| 4 | Update knowledge-engine to use DATABASE_URL | Low | 1 hour |
| 5 | Update AI Gateway to use standard vars | Low | 1 hour |
| 6 | Update all .env files | Low | 1 hour |

### 1.5 Files Affected

- `core/memory-engine/app/database.py`
- `core/knowledge-engine/app/database.py`
- `core/ai-gateway/app/ollama_client.py`
- `.env`
- `.env.example`

### 1.6 Backward Compatibility Impact

**HIGH** - All services need environment variable updates. However, the API endpoints remain unchanged, so existing clients are not affected.

---

## 2. Database Standardization

### 2.1 Current Implementation (Verified from Source Code)

#### Pattern 1: Memory Engine - Circular Import Issue
```python
# database.py line 25-26
Base = declarative_base()
from app.models import Base  # CIRCULAR IMPORT!
```

#### Pattern 2: Knowledge Engine - Different Base
```python
# database.py line 22
Base = declarative_base()

# models.py line 10
from app.database import Base
```

#### Pattern 3: Trading App - Direct SQLite
```python
# main.py line 20
conn = sqlite3.connect("data/trading.db")
```

### 2.2 Problems Identified

| Issue | Location | Impact |
|-------|----------|--------|
| Circular import | memory-engine/database.py:26 | Runtime failure |
| Duplicate Base definition | database.py (2 files) | Code duplication |
| Inconsistent ORM patterns | All services | Maintenance burden |
| No shared session factory | All services | Duplicated code |
| Mixed DB types | PostgreSQL + SQLite | Architecture complexity |

### 2.3 Proposed Architecture

```
shared/
└── database/
    ├── __init__.py           # Re-exports
    ├── base.py               # SQLAlchemy Base (single source)
    ├── connection.py         # Engine creation
    ├── session.py            # Session factory
    ├── repositories/         # Generic repositories
    │   ├── __init__.py
    │   ├── base.py          # BaseRepository
    │   └── read.py          # ReadRepository
    ├── migrations/          # Alembic config
    └── exceptions.py        # DB-specific exceptions
```

### 2.4 Shared Package Design

```python
# shared/database/base.py
from sqlalchemy.orm import DeclarativeBase

class Base(DeclarativeBase):
    pass

# shared/database/connection.py
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

def create_engine(url: str, **kwargs):
    return create_engine(url, poolclass=NullPool, **kwargs)

# shared/database/session.py  
from sqlalchemy.orm import sessionmaker, Session

def get_session_factory(engine):
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)

async def get_db(session_factory):
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
```

### 2.5 Migration Strategy

| Step | Action | Risk | Effort |
|------|--------|------|--------|
| 1 | Create `shared/database/base.py` | Low | 1 hour |
| 2 | Create `shared/database/connection.py` | Low | 1 hour |
| 3 | Create `shared/database/session.py` | Low | 1 hour |
| 4 | Update memory-engine imports | Medium | 2 hours |
| 5 | Update knowledge-engine imports | Medium | 2 hours |
| 6 | Add deprecation warnings to old DB files | Low | 1 hour |

### 2.6 Files Affected

- `core/memory-engine/app/database.py`
- `core/memory-engine/app/models.py`
- `core/knowledge-engine/app/database.py`
- `core/knowledge-engine/app/models.py`
- `apps/trading/app/main.py` (consider migration to PostgreSQL or keep SQLite for trading)
- **NEW**: `shared/database/` package

### 2.7 Backward Compatibility Impact

**MEDIUM** - Import paths change but functionality remains. Existing models need to inherit from new Base.

---

## 3. FastAPI Standardization

### 3.1 Current Implementation (Verified from Source Code)

#### AI Gateway (`core/ai-gateway/app/main.py`):
```python
app = FastAPI(title="BIXOHEROAI Gateway")

@app.get("/")
def root():
    return {
        "service": "ai-gateway",
        "status": "running"
    }
```

#### Memory Engine (`core/memory-engine/app/main.py`):
```python
app = FastAPI(title="BIXOHEROAI Memory Engine")

@app.get("/")
def root():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "running", "database": "connected", "service": "memory-engine"}
    except Exception as e:
        return {"status": "error", "database": str(e)}
```

#### Knowledge Engine (`core/knowledge-engine/app/main.py`):
```python
app = FastAPI(title="Knowledge Engine")

@app.get("/")
def root():
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"service": "knowledge-engine", "status": "running", "database": "connected"}
```

### 3.2 Problems Identified

| Issue | Location | Impact |
|-------|----------|--------|
| Different app titles | All services | Inconsistent branding |
| Duplicate health endpoint logic | All services | Code duplication |
| No middleware standardization | All services | Missing CORS, compression |
| No error handling middleware | All services | Poor error responses |
| No request ID tracking | All services | Debugging difficulty |
| No standardized logging | All services | Poor observability |

### 3.3 Proposed Architecture

```python
# shared/fastapi/
├── __init__.py
├── app.py              # Application factory
├── middleware.py       # CORS, compression, request ID
├── exceptions.py       # Exception handlers
├── logging.py          # Logging configuration
├── health.py           # Standardized health checks
└── responses.py        # Standard response models
```

### 3.4 Application Factory Design

```python
# shared/fastapi/app.py
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from .middleware import add_middlewares
from .exceptions import register_exception_handlers
from .health import create_health_endpoint
from .responses import StandardResponse

def create_app(
    title: str,
    version: str = "1.0.0",
    description: str = None,
    tags_metadata = None
) -> FastAPI:
    
    app = FastAPI(
        title=title,
        version=version,
        description=description,
        docs_url="/docs",
        redoc_url="/redoc",
        tags_metadata=tags_metadata
    )
    
    # Add standardized middlewares
    add_middlewares(app)
    
    # Register exception handlers
    register_exception_handlers(app)
    
    # Add health endpoint
    app.add_api_route("/health", create_health_endpoint(app))
    
    return app

# Usage in services:
from shared.fastapi import create_app

app = create_app(
    title="BIXOHEROAI Gateway",
    version="1.0.0",
    description="AI Gateway service for BIXOHEROAI"
)
```

### 3.5 Standard Response Format

```python
# shared/fastapi/responses.py
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Generic, TypeVar, Optional
import uuid

T = TypeVar("T")

class StandardResponse(BaseModel, Generic[T]):
    success: bool = True
    data: Optional[T] = None
    message: Optional[str] = None
    errors: list[str] = Field(default_factory=list)
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat())
    request_id: Optional[str] = None
    
    class Config:
        json_schema_extra = {
            "example": {
                "success": True,
                "data": {"id": 1, "name": "test"},
                "message": "Operation successful",
                "errors": [],
                "timestamp": "2026-07-17T12:00:00",
                "request_id": "abc-123"
            }
        }
```

### 3.6 Migration Strategy

| Step | Action | Risk | Effort |
|------|--------|------|--------|
| 1 | Create `shared/fastapi/app.py` | Low | 2 hours |
| 2 | Create `shared/fastapi/responses.py` | Low | 1 hour |
| 3 | Create `shared/fastapi/exceptions.py` | Low | 1 hour |
| 4 | Create `shared/fastapi/middleware.py` | Low | 1 hour |
| 5 | Update AI Gateway to use factory | Medium | 2 hours |
| 6 | Update Memory Engine to use factory | Medium | 2 hours |
| 7 | Update Knowledge Engine to use factory | Medium | 2 hours |

### 3.7 Files Affected

- `core/ai-gateway/app/main.py`
- `core/memory-engine/app/main.py`
- `core/knowledge-engine/app/main.py`
- `apps/trading/app/main.py`
- **NEW**: `shared/fastapi/` package

### 3.8 Backward Compatibility Impact

**LOW** - API endpoints remain the same. Only internal implementation changes.

---

## 4. Error Handling Standardization

### 4.1 Current Implementation

**Verified from source code**: No centralized error handling exists. Each endpoint returns different error formats.

### 4.2 Problems Identified

| Issue | Location | Impact |
|-------|----------|--------|
| No try/catch in endpoints | All services | Unhandled exceptions leak |
| Different error formats | All services | Client complexity |
| No HTTP status code standardization | All services | Inconsistent APIs |
| No error logging | All services | Debugging difficulty |

### 4.3 Proposed Architecture

```python
# shared/exceptions/
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

class BaseException(Exception):
    """Base exception for all BIXOHEROAI exceptions"""
    def __init__(self, message: str, code: str = "ERR_INTERNAL"):
        self.message = message
        self.code = code
        super().__init__(message)

class ValidationException(BaseException):
    def __init__(self, message: str):
        super().__init__(message, "ERR_VALIDATION")

class BusinessException(BaseException):
    def __init__(self, message: str, code: str = "ERR_BUSINESS"):
        super().__init__(message, code)

class DatabaseException(BaseException):
    def __init__(self, message: str):
        super().__init__(message, "ERR_DATABASE")

class AuthenticationException(BaseException):
    def __init__(self, message: str = "Authentication required"):
        super().__init__(message, "ERR_AUTH")

class NotFoundException(BaseException):
    def __init__(self, resource: str, identifier: any):
        super().__init__(f"{resource} not found: {identifier}", "ERR_NOT_FOUND")
```

### 4.4 Exception Handlers

```python
# shared/fastapi/exceptions.py
from fastapi import Request, HTTPException
from fastapi.responses import JSONResponse
from shared.exceptions import *

def register_exception_handlers(app: FastAPI):
    
    @app.exception_handler(ValidationException)
    async def validation_exception(request: Request, exc: ValidationException):
        return JSONResponse(
            status_code=400,
            content=StandardResponse(
                success=False,
                message=exc.message,
                errors=[exc.code]
            ).model_dump()
        )
    
    @app.exception_handler(NotFoundException)
    async def not_found_exception(request: Request, exc: NotFoundException):
        return JSONResponse(
            status_code=404,
            content=StandardResponse(
                success=False,
                message=exc.message,
                errors=[exc.code]
            ).model_dump()
        )
    
    @app.exception_handler(DatabaseException)
    async def database_exception(request: Request, exc: DatabaseException):
        return JSONResponse(
            status_code=500,
            content=StandardResponse(
                success=False,
                message="Database error occurred",
                errors=[exc.code]
            ).model_dump()
        )
    
    @app.exception_handler(Exception)
    async def global_exception(request: Request, exc: Exception):
        return JSONResponse(
            status_code=500,
            content=StandardResponse(
                success=False,
                message="Internal server error",
                errors=["ERR_INTERNAL"]
            ).model_dump()
        )
```

### 4.5 Migration Strategy

| Step | Action | Risk | Effort |
|------|--------|------|--------|
| 1 | Create `shared/exceptions/` package | Low | 1 hour |
| 2 | Update exception handlers in app factory | Low | 1 hour |
| 3 | Migrate services to use new exceptions | Medium | 2 hours |

### 4.6 Backward Compatibility Impact

**LOW** - Error messages become more consistent. Existing clients may need updates to handle new error format.

---

## 5. Logging Standardization

### 5.1 Current Implementation

**Verified from source code**: No logging configuration exists. Services use no logging or print statements.

### 5.2 Problems Identified

| Issue | Location | Impact |
|-------|----------|--------|
| No logging | All services | Debugging impossible |
| No request tracking | All services | No traceability |
| No structured logs | All services | Poor observability |
| No service identification | All services | Difficult to identify source |

### 5.3 Proposed Architecture

```python
# shared/logging/
import logging
import json
from datetime import datetime
from typing import Any
from fastapi import Request

class JsonFormatter(logging.Formatter):
    """JSON log formatter for structured logging"""
    
    def format(self, record: logging.LogRecord) -> str:
        log_data = {
            "timestamp": datetime.utcnow().isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "service": getattr(record, "service", "unknown"),
        }
        
        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)
            
        if hasattr(record, "request_id"):
            log_data["request_id"] = record.request_id
            
        return json.dumps(log_data)

def setup_logging(service_name: str, log_level: str = "INFO"):
    """Configure logging for a service"""
    
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    
    logger = logging.getLogger()
    logger.setLevel(getattr(logging, log_level.upper()))
    logger.addHandler(handler)
    
    # Add service name to all records
    old_factory = logging.getLogRecordFactory()
    
    def record_factory(*args, **kwargs):
        record = old_factory(*args, **kwargs)
        record.service = service_name
        return record
        
    logging.setLogRecordFactory(record_factory)
    
    return logger
```

### 5.4 Migration Strategy

| Step | Action | Risk | Effort |
|------|--------|------|--------|
| 1 | Create `shared/logging/` package | Low | 1 hour |
| 2 | Update app factory to include logging | Low | 1 hour |
| 3 | Add logging to all services | Medium | 2 hours |

### 5.5 Backward Compatibility Impact

**NONE** - Logging is internal only.

---

## 6. Configuration Management

### 6.1 Current Implementation

**Verified from source code**: Each service loads environment variables independently with `load_dotenv()`.

### 6.2 Problems Identified

| Issue | Location | Impact |
|-------|----------|--------|
| Duplicate load_dotenv() | All services | Inefficient |
| No type validation | All services | Runtime errors |
| No default values | All services | Missing config crashes |
| No environment validation | All services | Wrong env not detected |

### 6.3 Proposed Architecture

```python
# shared/config/
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DB_")
    
    url: str = Field(default="postgresql://localhost:5432/basil_ai")
    pool_size: int = 5
    max_overflow: int = 10

class OllamaSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OLLAMA_")
    
    base_url: str = Field(default="http://localhost:11434")
    default_model: str = "qwen3-coder"
    embedding_model: str = "qwen3-embedding"
    timeout: int = 120

class SecuritySettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JWT_")
    
    secret_key: str
    algorithm: str = "HS256"
    expire_minutes: int = 1440

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False
    )
    
    project_name: str = "BIXOHEROAI"
    environment: str = "development"
    log_level: str = "INFO"
    
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    security: SecuritySettings = Field(default_factory=SecuritySettings)

# Usage:
from shared.config import get_settings
settings = get_settings()

# In FastAPI:
@app.get("/")
def root(settings: Settings = Depends(get_settings)):
    return {"project": settings.project_name, "env": settings.environment}
```

### 6.4 Migration Strategy

| Step | Action | Risk | Effort |
|------|--------|------|--------|
| 1 | Create `shared/config/settings.py` | Low | 2 hours |
| 2 | Update services to use settings | Medium | 2 hours |
| 3 | Validate all configs load correctly | Low | 1 hour |

### 6.5 Backward Compatibility Impact

**MEDIUM** - Environment variable names change. Update .env files accordingly.

---

## 7. Authentication

### 7.1 Current Implementation

**Verified from source code**: No authentication exists. All endpoints are publicly accessible.

### 7.2 Problems Identified

| Issue | Location | Impact |
|-------|----------|--------|
| No authentication | All services | Security risk |
| No authorization | All services | No access control |
| No JWT implementation | All services | Cannot secure |
| No token validation | All services | Cannot verify users |

### 7.3 Proposed Architecture

```python
# shared/auth/
import jwt
from datetime import datetime, timedelta
from typing import Optional
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

security = HTTPBearer()

class AuthService:
    def __init__(self, secret_key: str, algorithm: str = "HS256"):
        self.secret_key = secret_key
        self.algorithm = algorithm
    
    def create_token(self, user_id: int, expires_delta: timedelta = None) -> str:
        if expires_delta:
            expire = datetime.utcnow() + expires_delta
        else:
            expire = datetime.utcnow() + timedelta(hours=24)
            
        to_encode = {"sub": str(user_id), "exp": expire}
        return jwt.encode(to_encode, self.secret_key, algorithm=self.algorithm)
    
    def verify_token(self, token: str) -> dict:
        try:
            payload = jwt.decode(token, self.secret_key, algorithms=[self.algorithm])
            return payload
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=401, detail="Token expired")
        except jwt.InvalidTokenError:
            raise HTTPException(status_code=401, detail="Invalid token")

# Dependency for protected endpoints
async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    auth_service: AuthService = Depends(get_auth_service)
):
    token = credentials.credentials
    payload = auth_service.verify_token(token)
    return payload
```

### 7.4 Migration Strategy

| Step | Action | Risk | Effort |
|------|--------|------|--------|
| 1 | Create `shared/auth/` package | Medium | 3 hours |
| 2 | Add /auth endpoints to API Gateway | Medium | 2 hours |
| 3 | Add authentication middleware | Medium | 2 hours |
| 4 | Update services with auth dependencies | High | 3 hours |

### 7.5 Backward Compatibility Impact

**HIGH** - Adding authentication to existing endpoints requires client updates. Consider making it opt-in initially.

---

## 8. API Gateway / Service Discovery

### 8.1 Current Implementation (Verified from Source Code)

```python
# core/ai-gateway/app/router.py line 3
MEMORY_URL = "http://127.0.0.1:8010"
```

### 8.2 Problems Identified

| Issue | Location | Impact |
|-------|----------|--------|
| Hardcoded service URLs | router.py:3 | No flexibility |
| No service discovery | All services | Manual config |
| No load balancing | All services | No HA |
| No retry logic | All services | Fragile |

### 8.3 Proposed Architecture

```python
# shared/service_discovery/
from typing import Optional
import httpx

class ServiceRegistry:
    def __init__(self, registry_url: Optional[str] = None):
        self.registry_url = registry_url
        self._cache = {}
    
    async def get_service_url(self, service_name: str) -> str:
        """Get service URL from registry or cache"""
        if service_name in self._cache:
            return self._cache[service_name]
        
        # Fallback to environment-based URLs
        service_urls = {
            "memory-engine": os.getenv("MEMORY_ENGINE_URL", "http://localhost:8010"),
            "knowledge-engine": os.getenv("KNOWLEDGE_ENGINE_URL", "http://localhost:8002"),
            "ai-gateway": os.getenv("AI_GATEWAY_URL", "http://localhost:8001"),
        }
        
        url = service_urls.get(service_name)
        if url:
            self._cache[service_name] = url
        return url

# Service client factory
class ServiceClient:
    def __init__(self, service_name: str, registry: ServiceRegistry):
        self.service_name = service_name
        self.registry = registry
        self._client = httpx.AsyncClient(timeout=30)
    
    async def request(self, method: str, path: str, **kwargs):
        base_url = await self.registry.get_service_url(self.service_name)
        url = f"{base_url}{path}"
        return await self._client.request(method, url, **kwargs)
```

### 8.4 Migration Strategy

| Step | Action | Risk | Effort |
|------|--------|------|--------|
| 1 | Create `shared/service_discovery/` package | Low | 2 hours |
| 2 | Update router.py to use service discovery | Medium | 1 hour |
| 3 | Add environment variable fallbacks | Low | 1 hour |

### 8.5 Files Affected

- `core/ai-gateway/app/router.py`
- **NEW**: `shared/service_discovery/` package

### 8.6 Backward Compatibility Impact

**LOW** - URL format changes but endpoints remain the same.

---

## 9. Code Duplication Analysis

### 9.1 Duplicated Code Blocks Found

#### 9.1.1 SQLAlchemy Engine Creation

**File 1:** `core/memory-engine/app/database.py` (lines 9-17)
```python
DATABASE_URL = (
    f"postgresql://{os.getenv('DB_USER')}:"
    f"{os.getenv('DB_PASSWORD')}@"
    f"{os.getenv('DB_HOST')}:"
    f"{os.getenv('DB_PORT')}/"
    f"{os.getenv('DB_NAME')}"
)
engine = create_engine(DATABASE_URL)
```

**File 2:** `core/knowledge-engine/app/database.py` (lines 12-14)
```python
DATABASE_URL = os.getenv("DATABASE_URL")
engine = create_engine(DATABASE_URL)
```

**Replacement:** `shared/database/connection.py`

#### 9.1.2 Session Factory Creation

**File 1:** `core/memory-engine/app/database.py` (lines 19-23)
```python
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)
```

**File 2:** `core/knowledge-engine/app/database.py` (lines 16-20)
```python
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)
```

**Replacement:** `shared/database/session.py`

#### 9.1.3 get_db Dependency

**File 1:** `core/memory-engine/app/database.py` (lines 29-37)
```python
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```

**File 2:** `core/knowledge-engine/app/database.py` (lines 25-32)
```python
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```

**Replacement:** `shared/database/session.py`

#### 9.1.4 Health Check Endpoint

**File 1:** `core/memory-engine/app/main.py` (lines 13-29)
**File 2:** `core/knowledge-engine/app/main.py` (lines 27-37)

**Replacement:** `shared/fastapi/health.py`

#### 9.1.5 FastAPI App Initialization

**All 4 services** have similar initialization patterns.

**Replacement:** `shared/fastapi/app.py`

---

## 10. Dependency Graph

### 10.1 Current Dependencies

```
apps/trading/app/main.py
├── fastapi (HTML, Static, Jinja2)
├── sqlite3
├── json
└── datetime

core/ai-gateway/app/main.py
├── fastapi
├── pydantic
├── app.router
└── app.ollama_client

core/memory-engine/app/main.py
├── fastapi
├── sqlalchemy
├── app.database
└── app.models

core/knowledge-engine/app/main.py
├── fastapi
├── sqlalchemy
├── app.database
├── app.models
└── app.document_loader
```

### 10.2 Proposed Dependencies

```
Services
    ↓
shared/fastapi (app factory, responses, exceptions, middleware)
    ↓
shared/config (settings)
shared/logging (logging)
shared/exceptions (custom exceptions)
    ↓
shared/database (connection, session, repositories)
    ↓
shared/auth (authentication)
shared/service_discovery (service discovery)
    ↓
Kernel (future: domain entities, events, interfaces)
    ↓
Infrastructure (database, cache, queue)
```

### 10.3 Circular Dependency Prevention

**Current Issue:** `core/memory-engine/app/database.py` line 26
```python
from app.models import Base  # CIRCULAR!
```

**Solution:** Move Base to `shared/database/base.py` - single source of truth.

### 10.4 Layer Boundaries

| Layer | Can Import | Cannot Import |
|-------|-----------|---------------|
| apps/ | services/, shared/ | kernel/ |
| core/ | services/, shared/ | kernel/ |
| services/ | shared/ | kernel/ |
| kernel/ | (nothing external) | infrastructure/ |
| infrastructure/ | kernel/ | - |
| shared/ | kernel/, infrastructure/ | - |

---

## 11. Directory Structure Improvements

### 11.1 Current Issues

| Issue | Location | Recommendation |
|-------|----------|----------------|
| Duplicate `config/` and `configs/` | Root | Remove `config/`, keep `configs/` |
| Empty `scripts/` | Root | Remove or add scripts |
| Empty `models/` | Root | Remove or add model files |
| Empty `logs/` | Root | Remove (logging elsewhere) |
| `docs/` with ADRs | Root | Move ADRs to `.project/memory/decisions/` |

### 11.2 Proposed Structure

```
BIXOHEROAI/
├── apps/                      # Application modules
├── core/                      # AI services (working)
├── services/                  # Shared services (future)
├── shared/                    # SHARED CODE (NEW: unify here)
│   ├── __init__.py
│   ├── config/               # Configuration management
│   ├── database/              # SQLAlchemy utilities
│   ├── fastapi/               # FastAPI factory & utilities
│   ├── auth/                  # Authentication
│   ├── service_discovery/     # Service discovery
│   ├── logging/               # Logging
│   ├── exceptions/            # Custom exceptions
│   └── utils/                 # General utilities
├── kernel/                    # Domain layer (future)
├── infrastructure/            # Infrastructure (future)
├── plugins/                   # Plugin system (future)
├── configs/                   # Environment configs
│   ├── development/
│   ├── testing/
│   └── production/
├── tests/                     # Test structure
├── .project/                  # Project memory
│   └── memory/
└── docs/                      # Documentation only
    ├── architecture/
    ├── api/
    └── deployment/
```

### 11.3 Files to Remove

| File/Directory | Reason |
|----------------|--------|
| `config/` | Duplicate of `configs/` |
| `scripts/` | Empty, no automation |
| `models/` | Empty, models in services |
| `logs/` | Logging elsewhere |

---

## 12. Summary: Migration Roadmap

### Phase 1: Foundation (Week 1)

| Task | Effort | Risk | Dependencies |
|------|--------|------|---------------|
| Create `shared/database/` package | 3 hours | Low | None |
| Fix circular import in memory-engine | 1 hour | Medium | shared/database |
| Update memory-engine to use shared DB | 2 hours | Medium | shared/database |
| Update knowledge-engine to use shared DB | 2 hours | Medium | shared/database |
| Create `shared/config/settings.py` | 2 hours | Low | None |

**Expected Benefit:** Eliminate database duplication, fix critical bug

### Phase 2: FastAPI Standardization (Week 2)

| Task | Effort | Risk | Dependencies |
|------|--------|------|---------------|
| Create `shared/fastapi/` package | 4 hours | Low | None |
| Create response standardization | 1 hour | Low | None |
| Update AI Gateway | 2 hours | Medium | shared/fastapi |
| Update Memory Engine | 2 hours | Medium | shared/fastapi |
| Update Knowledge Engine | 2 hours | Medium | shared/fastapi |

**Expected Benefit:** Consistent API patterns, better error handling

### Phase 3: Infrastructure (Week 3)

| Task | Effort | Risk | Dependencies |
|------|--------|------|---------------|
| Create `shared/logging/` package | 2 hours | Low | None |
| Create `shared/exceptions/` package | 2 hours | Low | None |
| Create service discovery | 2 hours | Low | None |
| Update all services with logging | 3 hours | Medium | shared/logging |
| Remove hardcoded URLs (router.py) | 1 hour | Low | service discovery |

**Expected Benefit:** Better observability, flexible service communication

### Phase 4: Security (Week 4)

| Task | Effort | Risk | Dependencies |
|------|--------|------|---------------|
| Create `shared/auth/` package | 3 hours | Medium | shared/exceptions |
| Add auth to API Gateway | 2 hours | High | shared/auth |
| Add auth middleware | 2 hours | High | shared/auth |
| Document auth flow | 1 hour | Low | None |

**Expected Benefit:** Secure system, proper authentication

### Phase 5: Polish (Week 5)

| Task | Effort | Risk | Dependencies |
|------|--------|------|---------------|
| Clean up duplicate directories | 1 hour | Low | None |
| Update .env.example | 1 hour | Low | None |
| Create migration guide | 2 hours | Low | None |
| Update documentation | 3 hours | Low | None |
| Run integration tests | 2 hours | Medium | None |

**Expected Benefit:** Clean repository, proper documentation

---

## 13. Risk Assessment

| Risk | Level | Mitigation |
|------|-------|------------|
| Breaking existing APIs | Medium | Maintain backward compatibility, test thoroughly |
| Circular dependencies | High | Enforce layer boundaries in PR review |
| Configuration confusion | Medium | Clear migration guide, .env examples |
| Service disruption | Medium | Blue-green deployment, rollback plan |
| Performance regression | Low | Benchmark before/after |

---

## 14. Success Metrics

- [ ] Zero code duplication in database setup
- [ ] All services use shared/fastapi factory
- [ ] Standardized response format across all endpoints
- [ ] All services use shared/config settings
- [ ] Centralized error handling
- [ ] Structured logging in all services
- [ ] No hardcoded service URLs
- [ ] JWT authentication working
- [ ] Clean directory structure

---

## 15. Files Created vs Modified Summary

### New Files to Create

```
shared/
├── __init__.py
├── config/
│   ├── __init__.py
│   └── settings.py
├── database/
│   ├── __init__.py
│   ├── base.py
│   ├── connection.py
│   ├── session.py
│   └── exceptions.py
├── fastapi/
│   ├── __init__.py
│   ├── app.py
│   ├── responses.py
│   ├── exceptions.py
│   ├── middleware.py
│   └── health.py
├── auth/
│   ├── __init__.py
│   ├── service.py
│   └── dependencies.py
├── service_discovery/
│   ├── __init__.py
│   └── registry.py
├── logging/
│   ├── __init__.py
│   └── config.py
└── exceptions/
    ├── __init__.py
    └── base.py
```

### Files to Modify

```
core/ai-gateway/app/
├── main.py
├── router.py
└── ollama_client.py

core/memory-engine/app/
├── database.py
├── models.py
└── main.py

core/knowledge-engine/app/
├── database.py
├── models.py
└── main.py

.env
.env.example
```

### Files to Remove

```
config/              # Duplicate of configs/
scripts/             # Empty
models/              # Empty
logs/                # Empty
```

---

*End of Refactoring Plan*

**Total Estimated Effort:** ~40 hours across 5 weeks

**Next Steps:**
1. Review and approve this plan
2. Begin Phase 1 implementation
3. Test each phase before proceeding to next
4. Update documentation after each phase