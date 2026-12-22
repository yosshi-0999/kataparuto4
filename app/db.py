"""DB接続。環境変数 DATABASE_URL で切り替える（未設定なら手元のSQLiteファイル）。"""
import os

from sqlmodel import Session, SQLModel, create_engine

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./demo.db")
# Render/Heroku形式の postgres:// を SQLAlchemy が読める形に直す
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=_connect_args)


def init_db() -> None:
    from app import models  # noqa: F401  テーブル定義を読み込んでから作成する

    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session
