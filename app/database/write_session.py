from app.database.session import DATABASE_URL
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

write_engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_size=3,
    max_overflow=2,
)

WriteSessionLocal = sessionmaker(
    bind=write_engine,
    autoflush=False,
    autocommit=False,
)
