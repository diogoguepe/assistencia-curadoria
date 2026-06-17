import logging
import contextvars
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from backend.app.config import settings

logger = logging.getLogger("backend")

# Global request and correlation ID context variables for observability
request_id_var = contextvars.ContextVar("request_id", default="N/A")
correlation_id_var = contextvars.ContextVar("correlation_id", default="N/A")

# Create database engine
# pool_pre_ping=True checks connection status and reconnects if stale
try:
    engine = create_engine(
        settings.DATABASE_URL,
        pool_size=10,
        max_overflow=20,
        pool_recycle=1800,
        pool_pre_ping=True
    )
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
except Exception as e:
    logger.critical(f"Failed to create database engine: {e}")
    raise e

Base = declarative_base()

# Dependency to get db session in FastAPI routes
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
