from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from io import BytesIO
from pathlib import Path
from typing import Annotated, Iterator
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from PIL import Image, UnidentifiedImageError

from app.recommender import FashionRecommender, ModelUnavailable

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", DATA_DIR / "fashion.db"))
SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_urlsafe(48)
TOKEN_TTL_SECONDS = 60 * 60 * 24
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
STATIC_DIR = BASE_DIR / "static"
CATALOG_DIR = DATA_DIR / "catalog"

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)
security = HTTPBearer(auto_error=False)
recommender = FashionRecommender(BASE_DIR / "women-fashion.zip", DATA_DIR)


@contextmanager
def database() -> Iterator[sqlite3.Connection]:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    with database() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)
    return f"pbkdf2_sha256$600000${_b64encode(salt)}${_b64encode(digest)}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, rounds, salt, expected = stored_hash.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), _b64decode(salt), int(rounds)
        )
        return hmac.compare_digest(_b64encode(digest), expected)
    except (ValueError, TypeError):
        return False


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_access_token(user_id: int) -> str:
    payload = _b64encode(
        json.dumps(
            {"sub": user_id, "exp": int(time.time()) + TOKEN_TTL_SECONDS},
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signature = hmac.new(SECRET_KEY.encode("utf-8"), payload.encode(), hashlib.sha256)
    return f"{payload}.{_b64encode(signature.digest())}"


def read_access_token(token: str) -> int | None:
    try:
        payload, signature = token.split(".", 1)
        expected = hmac.new(
            SECRET_KEY.encode("utf-8"), payload.encode(), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(_b64decode(signature), expected):
            return None
        claims = json.loads(_b64decode(payload))
        if int(claims["exp"]) <= int(time.time()):
            return None
        return int(claims["sub"])
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)


class UserResponse(BaseModel):
    id: int
    email: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
) -> UserResponse:
    user_id = read_access_token(credentials.credentials) if credentials else None
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="لطفاً دوباره وارد حساب کاربری خود شوید.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    with database() as connection:
        row = connection.execute(
            "SELECT id, email FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="حساب کاربری پیدا نشد.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return UserResponse(id=row["id"], email=row["email"])


def issue_auth_response(user_id: int, email: str) -> AuthResponse:
    return AuthResponse(
        access_token=create_access_token(user_id),
        user=UserResponse(id=user_id, email=email),
    )


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    names = recommender.prepare_catalog()
    logger.info("Fashion catalog ready with %s images", len(names))
    if not os.getenv("SECRET_KEY"):
        logger.warning("SECRET_KEY is not set; access tokens will not survive restarts.")
    yield


app = FastAPI(
    title="نُوا | استایل هوشمند",
    description="پیشنهاد استایل بر پایه ویژگی‌های تصویری VGG16",
    version="1.0.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
CATALOG_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/catalog", StaticFiles(directory=CATALOG_DIR), name="catalog")


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "catalog_size": len(recommender.catalog_names()),
        "model_loaded": recommender.model_loaded,
    }


@app.post("/api/auth/register", response_model=AuthResponse, status_code=201)
def register(credentials: Credentials) -> AuthResponse:
    email = credentials.email.strip().lower()
    if not EMAIL_PATTERN.fullmatch(email):
        raise HTTPException(status_code=422, detail="ایمیل واردشده معتبر نیست.")
    password_hash = hash_password(credentials.password)
    try:
        with database() as connection:
            cursor = connection.execute(
                "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                (email, password_hash),
            )
            user_id = cursor.lastrowid
    except sqlite3.IntegrityError as error:
        raise HTTPException(
            status_code=409, detail="با این ایمیل قبلاً حساب ساخته شده است."
        ) from error
    return issue_auth_response(user_id, email)


@app.post("/api/auth/login", response_model=AuthResponse)
def login(credentials: Credentials) -> AuthResponse:
    email = credentials.email.strip().lower()
    with database() as connection:
        row = connection.execute(
            "SELECT id, email, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
    if row is None or not verify_password(credentials.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="ایمیل یا رمز عبور اشتباه است.")
    return issue_auth_response(row["id"], row["email"])


@app.get("/api/me", response_model=UserResponse)
def me(user: Annotated[UserResponse, Depends(get_current_user)]) -> UserResponse:
    return user


@app.post("/api/recommendations")
async def recommendations(
    user: Annotated[UserResponse, Depends(get_current_user)],
    image: Annotated[UploadFile, File()],
    limit: int = 5,
) -> dict[str, object]:
    del user
    if limit < 1 or limit > 12:
        raise HTTPException(status_code=422, detail="تعداد پیشنهادها باید بین ۱ تا ۱۲ باشد.")
    if image.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(status_code=415, detail="فرمت تصویر باید JPG، PNG یا WebP باشد.")

    content = await image.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="حجم تصویر باید کمتر از ۸ مگابایت باشد.")
    try:
        with Image.open(BytesIO(content)) as uploaded:
            uploaded.verify()
        with Image.open(BytesIO(content)) as uploaded:
            image_rgb = uploaded.convert("RGB")
            image_rgb.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise HTTPException(status_code=422, detail="فایل بارگذاری‌شده تصویر معتبری نیست.") from error

    try:
        matches = recommender.recommend(image_rgb, limit)
    except ModelUnavailable as error:
        logger.error("Recommendation model unavailable: %s", error)
        raise HTTPException(status_code=503, detail=str(error)) from error
    except OSError as error:
        logger.exception("Could not load the fashion image catalog.")
        raise HTTPException(status_code=503, detail="بارگذاری مجموعه تصاویر ممکن نشد.") from error

    return {
        "matches": [
            {
                **match,
                "url": f"/catalog/{quote(match['filename'], safe='')}",
            }
            for match in matches
        ]
    }
