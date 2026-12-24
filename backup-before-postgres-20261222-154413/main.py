import ast
import hashlib
import hmac
import logging
import math
import os
import secrets
import sqlite3
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

import jwt
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from google import genai
from pydantic import BaseModel, EmailStr, Field
from starlette.concurrency import run_in_threadpool


# =========================================================
# CONFIGURATION
# =========================================================

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR / "frontend"
INDEX_FILE = FRONTEND_DIR / "index.html"

load_dotenv(BASE_DIR / ".env")

DATABASE_PATH = BASE_DIR / "codeforge.db"

SECRET_KEY = os.getenv("CODEFORGE_SECRET_KEY", "").strip()

if not SECRET_KEY:
    raise RuntimeError(
        "CODEFORGE_SECRET_KEY is missing. Set a persistent secret in your .env file."
    )

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-2.5-flash"
).strip()

ai_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None


# =========================================================
# DATABASE
# =========================================================

def get_connection():
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db():
    with get_connection() as connection:

        connection.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                password_salt TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS analysis_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                feature TEXT NOT NULL,
                summary TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS revoked_tokens (
                jti TEXT PRIMARY KEY,
                expires_at INTEGER NOT NULL,
                revoked_at TEXT NOT NULL
            )
        """)

        connection.commit()


# =========================================================
# FASTAPI APPLICATION
# =========================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()

    # Reset in-memory rate limits on application startup.
    with RATE_LIMIT_LOCK:
        RATE_LIMIT_BUCKETS.clear()

    yield

    if ai_client and hasattr(ai_client, "close"):
        try:
            ai_client.close()
        except Exception:
            pass


app = FastAPI(
    title="CODEFORGE AI",
    description="AI-powered software engineering platform by RK.CODESPACE",
    version="3.3.0",
    lifespan=lifespan
)


# =========================================================
# AUTHENTICATION RATE LIMITING
# =========================================================

RATE_LIMITS = {
    "/api/auth/login": (5, 60),
    "/api/auth/register": (5, 60),
}

RATE_LIMIT_BUCKETS = {}
RATE_LIMIT_LOCK = Lock()


@app.middleware("http")
async def auth_rate_limit_middleware(request, call_next):

    path = request.url.path

    if request.method != "POST" or path not in RATE_LIMITS:
        return await call_next(request)

    limit, window_seconds = RATE_LIMITS[path]

    # Use the direct network peer address.
    client_ip = (
        request.client.host
        if request.client
        else "unknown"
    )

    key = (client_ip, path)
    now = time.monotonic()

    with RATE_LIMIT_LOCK:

        bucket = RATE_LIMIT_BUCKETS.setdefault(
            key,
            deque()
        )

        # Remove expired requests.
        while bucket and now - bucket[0] >= window_seconds:
            bucket.popleft()

        if len(bucket) >= limit:

            retry_after = max(
                1,
                math.ceil(window_seconds - (now - bucket[0]))
            )

            return JSONResponse(
                status_code=429,
                content={
                    "detail": (
                        "Too many requests. "
                        "Please try again later."
                    )
                },
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0"
                }
            )

        bucket.append(now)
        remaining = limit - len(bucket)

    response = await call_next(request)

    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(remaining)

    return response


# =========================================================
# CORS CONFIGURATION
# =========================================================

ALLOWED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]

if not ALLOWED_ORIGINS or "*" in ALLOWED_ORIGINS:
    raise RuntimeError(
        "ALLOWED_ORIGINS must contain explicit trusted frontend origins."
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    max_age=600
)


# =========================================================
# ERROR HANDLING
# =========================================================

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    return JSONResponse(
        status_code=422,
        content={
            "detail": "Request validation failed. Check the submitted fields."
        }
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request, exc):
    logging.getLogger("codeforge").exception(
        "Unhandled application exception"
    )

    return JSONResponse(
        status_code=500,
        content={
            "detail": "An unexpected server error occurred."
        }
    )


# =========================================================
# REQUEST MODELS
# =========================================================

class RegisterRequest(BaseModel):
    email: EmailStr = Field(max_length=254)
    password: str = Field(min_length=12, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)


class AIRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=12000)


class CodeRequest(BaseModel):
    code: str = Field(min_length=1, max_length=50000)
    language: str = Field(default="python", min_length=1, max_length=40)


class CodeAIRequest(BaseModel):
    code: str = Field(min_length=1, max_length=50000)
    language: str = Field(default="python", min_length=1, max_length=40)
    instructions: str = Field(default="", max_length=4000)


# =========================================================
# PASSWORD SECURITY
# =========================================================

def hash_password(password: str, salt: str = None):

    if salt is None:
        salt = secrets.token_hex(16)

    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        310000
    ).hex()

    return password_hash, salt


def verify_password(password: str, stored_hash: str, salt: str):

    calculated_hash, _ = hash_password(password, salt)

    return hmac.compare_digest(
        calculated_hash,
        stored_hash
    )


# =========================================================
# JWT AUTHENTICATION
# =========================================================

def create_access_token(user_id: int):

    now = datetime.now(timezone.utc)

    expires_at = now + timedelta(
        minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )

    payload = {
        "sub": str(user_id),
        "jti": secrets.token_urlsafe(24),
        "iat": now,
        "exp": expires_at
    }

    return jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM
    )


def get_current_user(
    authorization: str | None = Header(default=None)
):

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Authentication required"
        )

    token = authorization.split(" ", 1)[1]

    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )

        user_id = int(payload["sub"])
        jti = payload.get("jti")

        if not jti:
            raise HTTPException(
                status_code=401,
                detail="Invalid authentication token"
            )

    except HTTPException:
        raise

    except (
        jwt.InvalidTokenError,
        KeyError,
        ValueError,
        TypeError
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token"
        )

    with get_connection() as connection:

        revoked = connection.execute(
            """
            SELECT jti
            FROM revoked_tokens
            WHERE jti = ?
            """,
            (jti,)
        ).fetchone()

        if revoked:
            raise HTTPException(
                status_code=401,
                detail="Session has been logged out"
            )

        user = connection.execute(
            """
            SELECT id, email, created_at
            FROM users
            WHERE id = ?
            """,
            (user_id,)
        ).fetchone()

    if not user:
        raise HTTPException(
            status_code=401,
            detail="User not found"
        )

    return dict(user)


# =========================================================
# AI FUNCTIONS
# =========================================================

def generate_ai_response(prompt: str):

    if not ai_client:
        raise HTTPException(
            status_code=503,
            detail="Gemini API is not configured. Check your .env file."
        )

    try:
        response = ai_client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt
        )

        result = response.text

        if not result:
            raise HTTPException(
                status_code=502,
                detail="The AI returned an empty response."
            )

        return result

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Gemini API request failed. Please try again."
        )


async def run_ai_task(prompt: str):

    return await run_in_threadpool(
        generate_ai_response,
        prompt
    )


# =========================================================
# HISTORY
# =========================================================

def save_history(user_id: int, feature: str, summary: str):

    created_at = datetime.now(timezone.utc).isoformat()

    with get_connection() as connection:

        connection.execute(
            """
            INSERT INTO analysis_history
            (user_id, feature, summary, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, feature, summary[:500], created_at)
        )

        connection.commit()


# =========================================================
# MAIN FRONTEND
# =========================================================

@app.get("/", response_class=HTMLResponse)
async def home():

    if not INDEX_FILE.exists():
        return HTMLResponse(
            "<h1>CODEFORGE AI</h1>"
            "<p>frontend/index.html was not found.</p>",
            status_code=404
        )

    return HTMLResponse(
        INDEX_FILE.read_text(encoding="utf-8")
    )


# =========================================================
# HEALTH AND API INFORMATION
# =========================================================

@app.get("/api/health")
async def health():

    try:
        with get_connection() as connection:
            connection.execute("SELECT 1")

        database_status = "connected"

    except Exception:
        database_status = "error"

    return {
        "success": True,
        "application": "CODEFORGE AI",
        "status": "operational",
        "database": database_status,
        "version": app.version
    }


@app.get("/api")
async def api_information():

    return {
        "success": True,
        "application": "CODEFORGE AI",
        "version": app.version,
        "modules": [
            "AI Assistant",
            "Code Generator",
            "Code Explainer",
            "AI Debugger",
            "Code Analyzer",
            "Bug Detector",
            "User Authentication",
            "Analysis History"
        ]
    }


# =========================================================
# AUTHENTICATION ROUTES
# =========================================================

@app.post("/api/auth/register", status_code=201)
async def register(data: RegisterRequest):

    email = str(data.email).lower().strip()

    if len(data.password) < 12:
        raise HTTPException(
            status_code=400,
            detail="Password must contain at least 12 characters."
        )

    if not any(character.isupper() for character in data.password) or not any(
        character.islower() for character in data.password
    ) or not any(character.isdigit() for character in data.password):

        raise HTTPException(
            status_code=400,
            detail="Password must include uppercase, lowercase, and numeric characters."
        )

    password_hash, password_salt = hash_password(
        data.password
    )

    created_at = datetime.now(timezone.utc).isoformat()

    try:
        with get_connection() as connection:

            cursor = connection.execute(
                """
                INSERT INTO users
                (email, password_hash, password_salt, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    email,
                    password_hash,
                    password_salt,
                    created_at
                )
            )

            user_id = cursor.lastrowid
            connection.commit()

    except sqlite3.IntegrityError:

        raise HTTPException(
            status_code=409,
            detail="An account with this email already exists."
        )

    return {
        "success": True,
        "message": "Account created successfully.",
        "user": {
            "id": user_id,
            "email": email,
            "created_at": created_at
        }
    }


@app.post("/api/auth/login")
async def login(data: LoginRequest):

    email = str(data.email).lower().strip()

    with get_connection() as connection:

        user = connection.execute(
            "SELECT * FROM users WHERE email = ?",
            (email,)
        ).fetchone()

    if not user or not verify_password(
        data.password,
        user["password_hash"],
        user["password_salt"]
    ):

        raise HTTPException(
            status_code=401,
            detail="Incorrect email or password."
        )

    token = create_access_token(user["id"])

    return {
        "success": True,
        "message": "Login successful.",
        "access_token": token,
        "token_type": "bearer",
        "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "user": {
            "id": user["id"],
            "email": user["email"]
        }
    }


# =========================================================
# LOGOUT - JWT TOKEN REVOCATION
# =========================================================

@app.post("/api/auth/logout")
async def logout(
    authorization: str | None = Header(default=None),
    user: dict = Depends(get_current_user)
):

    token = authorization.split(" ", 1)[1]

    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )

        jti = payload["jti"]
        expires_at = int(payload["exp"])

    except (
        jwt.InvalidTokenError,
        KeyError,
        ValueError,
        TypeError
    ):

        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token"
        )

    now = int(datetime.now(timezone.utc).timestamp())

    with get_connection() as connection:

        connection.execute(
            """
            DELETE FROM revoked_tokens
            WHERE expires_at <= ?
            """,
            (now,)
        )

        connection.execute(
            """
            INSERT OR IGNORE INTO revoked_tokens
            (jti, expires_at, revoked_at)
            VALUES (?, ?, ?)
            """,
            (
                jti,
                expires_at,
                datetime.now(timezone.utc).isoformat()
            )
        )

        connection.commit()

    return {
        "success": True,
        "message": "Logged out successfully."
    }


@app.get("/api/auth/me")
async def get_profile(
    user: dict = Depends(get_current_user)
):

    return {
        "success": True,
        "user": user
    }


# =========================================================
# AI STATUS
# =========================================================

@app.get("/api/ai/status")
async def ai_status():

    return {
        "success": True,
        "application": "CODEFORGE AI",
        "provider": "Google Gemini",
        "configured": ai_client is not None,
        "model": GEMINI_MODEL
    }


# =========================================================
# AI ASSISTANT
# =========================================================

@app.post("/api/ai/assistant")
async def ai_assistant(
    data: AIRequest,
    user: dict = Depends(get_current_user)
):

    if not data.prompt.strip():
        raise HTTPException(
            status_code=400,
            detail="Please enter a prompt."
        )

    prompt = f"""
You are CODEFORGE AI, an expert software engineering assistant.

Help the user with programming, software engineering,
debugging, databases, APIs, Python, and technology.

Give clear, accurate and practical answers.

User request:
{data.prompt}
"""

    result = await run_ai_task(prompt)

    save_history(
        user["id"],
        "AI Assistant",
        data.prompt
    )

    return {
        "success": True,
        "application": "CODEFORGE AI",
        "model": GEMINI_MODEL,
        "response": result
    }


# =========================================================
# CODE GENERATOR
# =========================================================

@app.post("/api/ai/generate")
async def generate_code(
    data: AIRequest,
    user: dict = Depends(get_current_user)
):

    if not data.prompt.strip():
        raise HTTPException(
            status_code=400,
            detail="Please describe the code you want."
        )

    prompt = f"""
You are an expert software developer working inside CODEFORGE AI.

Generate complete, working code for the following request:

{data.prompt}

Requirements:
- Use clean and readable code.
- Include necessary imports.
- Follow programming best practices.
- Include comments where useful.
- Return the complete solution.
"""

    result = await run_ai_task(prompt)

    save_history(
        user["id"],
        "Code Generator",
        data.prompt
    )

    return {
        "success": True,
        "application": "CODEFORGE AI",
        "model": GEMINI_MODEL,
        "response": result
    }


# =========================================================
# CODE EXPLAINER
# =========================================================

@app.post("/api/ai/explain")
async def explain_code(
    data: CodeAIRequest,
    user: dict = Depends(get_current_user)
):

    if not data.code.strip():
        raise HTTPException(
            status_code=400,
            detail="Please provide code to explain."
        )

    prompt = f"""
Explain the following {data.language} code.

Explain:
1. What the code does.
2. How it works step by step.
3. Important functions and variables.
4. Programming concepts used.
5. Possible improvements.

Additional instructions:
{data.instructions or "Explain for a beginner."}

Code:
{data.code}
"""

    result = await run_ai_task(prompt)

    save_history(
        user["id"],
        "Code Explainer",
        f"Explained {data.language} code"
    )

    return {
        "success": True,
        "application": "CODEFORGE AI",
        "model": GEMINI_MODEL,
        "response": result
    }


# =========================================================
# AI DEBUGGER
# =========================================================

@app.post("/api/ai/debug")
async def debug_code(
    data: CodeAIRequest,
    user: dict = Depends(get_current_user)
):

    if not data.code.strip():
        raise HTTPException(
            status_code=400,
            detail="Please provide code to debug."
        )

    prompt = f"""
You are a senior software debugging engineer.

Analyze this {data.language} code.

Identify:
1. Syntax errors.
2. Runtime errors.
3. Logical errors.
4. Security problems.
5. Performance issues.

Then provide:
- The reason for each problem.
- The corrected complete code.
- An explanation of the corrections.

Additional instructions:
{data.instructions}

Code:
{data.code}
"""

    result = await run_ai_task(prompt)

    save_history(
        user["id"],
        "AI Debugger",
        f"Debugged {data.language} code"
    )

    return {
        "success": True,
        "application": "CODEFORGE AI",
        "model": GEMINI_MODEL,
        "response": result
    }


# =========================================================
# CODE ANALYZER
# =========================================================

@app.post("/api/analyze")
async def analyze_code(
    data: CodeRequest,
    user: dict = Depends(get_current_user)
):

    code = data.code

    if not code.strip():
        raise HTTPException(
            status_code=400,
            detail="Please provide code to analyze."
        )

    if data.language.lower() != "python":

        result = {
            "success": True,
            "language": data.language,
            "syntax_valid": None,
            "functions": [],
            "classes": [],
            "imports": [],
            "lines": len(code.splitlines()),
            "message": (
                "Detailed AST analysis is currently available "
                "for Python code."
            )
        }

        save_history(
            user["id"],
            "Code Analyzer",
            f"Analyzed {data.language} code"
        )

        return result

    try:
        tree = ast.parse(code)

        functions = [
            node.name
            for node in ast.walk(tree)
            if isinstance(
                node,
                (ast.FunctionDef, ast.AsyncFunctionDef)
            )
        ]

        classes = [
            node.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef)
        ]

        imports = []

        for node in ast.walk(tree):

            if isinstance(node, ast.Import):
                imports.extend(
                    alias.name for alias in node.names
                )

            elif isinstance(node, ast.ImportFrom):
                imports.append(node.module or "")

        result = {
            "success": True,
            "language": "python",
            "syntax_valid": True,
            "functions": functions,
            "classes": classes,
            "imports": imports,
            "lines": len(code.splitlines()),
            "message": "Code analysis completed successfully."
        }

    except SyntaxError as error:

        result = {
            "success": True,
            "language": "python",
            "syntax_valid": False,
            "functions": [],
            "classes": [],
            "imports": [],
            "lines": len(code.splitlines()),
            "message": "Python syntax error detected.",
            "error": error.msg,
            "line": error.lineno,
            "column": error.offset
        }

    save_history(
        user["id"],
        "Code Analyzer",
        f"Analyzed Python code ({len(code.splitlines())} lines)"
    )

    return result


# =========================================================
# BUG DETECTOR
# =========================================================

@app.post("/api/detect-bugs")
async def detect_bugs(
    data: CodeRequest,
    user: dict = Depends(get_current_user)
):

    if not data.code.strip():
        raise HTTPException(
            status_code=400,
            detail="Please provide code to inspect."
        )

    issues = []

    if data.language.lower() == "python":

        try:
            tree = ast.parse(data.code)

            # Detect mutable default arguments.
            for node in ast.walk(tree):

                if isinstance(
                    node,
                    (ast.FunctionDef, ast.AsyncFunctionDef)
                ):

                    defaults = (
                        list(node.args.defaults)
                        + [
                            value
                            for value in node.args.kw_defaults
                            if value is not None
                        ]
                    )

                    for default in defaults:

                        if isinstance(
                            default,
                            (ast.List, ast.Dict, ast.Set)
                        ):

                            issues.append({
                                "line": default.lineno,
                                "severity": "Medium",
                                "message": (
                                    f"Mutable default argument in function "
                                    f"'{node.name}'. Consider using None instead."
                                )
                            })

        except SyntaxError as error:

            issues.append({
                "line": error.lineno or 1,
                "severity": "High",
                "message": f"Syntax error: {error.msg}"
            })

        lines = data.code.splitlines()

        for number, line in enumerate(lines, start=1):

            stripped = line.strip()

            if (
                stripped.startswith("print(")
                and "password" in stripped.lower()
            ):

                issues.append({
                    "line": number,
                    "severity": "High",
                    "message": (
                        "Possible sensitive information printed to output."
                    )
                })

            if "eval(" in stripped or "exec(" in stripped:

                issues.append({
                    "line": number,
                    "severity": "High",
                    "message": (
                        "Use of eval() or exec() can execute unsafe code."
                    )
                })

            if stripped == "except:":

                issues.append({
                    "line": number,
                    "severity": "Medium",
                    "message": (
                        "Bare except clause may hide unexpected errors."
                    )
                })

            if "TODO" in stripped or "FIXME" in stripped:

                issues.append({
                    "line": number,
                    "severity": "Low",
                    "message": "Unfinished TODO/FIXME comment found."
                })

    save_history(
        user["id"],
        "Bug Detector",
        f"Detected {len(issues)} possible issues"
    )

    return {
        "success": True,
        "issue_count": len(issues),
        "issues": issues
    }


# =========================================================
# USER HISTORY
# =========================================================

@app.get("/api/history")
async def get_history(
    user: dict = Depends(get_current_user)
):

    with get_connection() as connection:

        records = connection.execute(
            """
            SELECT feature, summary, created_at
            FROM analysis_history
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 100
            """,
            (user["id"],)
        ).fetchall()

    return {
        "success": True,
        "history": [
            dict(record) for record in records
        ]
    }


# =========================================================
# VERSION
# =========================================================

@app.get("/api/version")
async def version():

    return {
        "success": True,
        "application": "CODEFORGE AI",
        "version": app.version,
        "provider": "Google Gemini",
        "model": GEMINI_MODEL
    }