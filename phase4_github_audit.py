import ast
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PASS_COUNT = 0
FAIL_COUNT = 0
CHECK_COUNT = 0


def run(command):
    return subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        errors="replace"
    )


def check(name, condition, detail=""):
    global PASS_COUNT, FAIL_COUNT, CHECK_COUNT
    CHECK_COUNT += 1

    if condition:
        PASS_COUNT += 1
        print(f"[PASS] {name}")
    else:
        FAIL_COUNT += 1
        print(f"[FAIL] {name}")
        if detail:
            print(f"       {detail}")


def read_text(path):
    try:
        return path.read_text(encoding="utf-8-sig")
    except Exception:
        return ""


def staged_files():
    result = run(["git", "diff", "--cached", "--name-only"])
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def is_placeholder(value):
    value = value.strip().lower()
    placeholders = (
        "", "none", "null", "false", "true",
        "your_", "your-", "replace_", "replace-",
        "change_me", "changeme", "placeholder",
        "example", "dummy", "insert_", "<", "${",
        "os.getenv", "environ.get"
    )
    return any(item in value for item in placeholders)


def contains_hardcoded_secret(source, filename):
    # Detect known credential formats.
    known_patterns = [
        r"\bAIza[0-9A-Za-z_-]{30,}\b",
        r"\bgh[pousr]_[A-Za-z0-9]{20,}\b",
        r"\bgithub_pat_[A-Za-z0-9_]{20,}\b",
        r"\bAKIA[0-9A-Z]{16}\b",
        r"\bsk-[A-Za-z0-9_-]{20,}\b",
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
    ]

    for pattern in known_patterns:
        if re.search(pattern, source):
            return True

    # Detect quoted literal values assigned to secret-like names.
    assignment_pattern = re.compile(
        r"""(?i)\b(api[_-]?key|secret(?:[_-]?key)?|password|passwd|access[_-]?token|auth[_-]?token)\b\s*[:=]\s*["']([^"' \r\n]+)["']"""
    )

    for match in assignment_pattern.finditer(source):
        value = match.group(2)
        if not is_placeholder(value):
            return True

    # Python AST inspection avoids flagging variable references such as
    # api_key=GEMINI_API_KEY.
    if filename.endswith(".py"):
        try:
            tree = ast.parse(source, filename=filename)
        except SyntaxError:
            return False

        secret_names = {
            "api_key", "apikey", "secret", "secret_key",
            "password", "passwd", "access_token", "auth_token"
        }

        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                value_node = node.value
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]

                names = set()
                for target in targets:
                    if isinstance(target, ast.Name):
                        names.add(target.id.lower())

                if names.intersection(secret_names):
                    if isinstance(value_node, ast.Constant) and isinstance(value_node.value, str):
                        if not is_placeholder(value_node.value):
                            return True

            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    if keyword.arg and keyword.arg.lower() in secret_names:
                        if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                            if not is_placeholder(keyword.value.value):
                                return True

    return False


print("\n========== CODEFORGE AI PHASE 4 AUDIT ==========\n")

# Git and repository checks
git_ok = run(["git", "--version"]).returncode == 0
check("Git is installed", git_ok)

branch_result = run(["git", "branch", "--show-current"])
check("Git branch is main", branch_result.stdout.strip() == "main")

name = run(["git", "config", "user.name"]).stdout.strip()
email = run(["git", "config", "user.email"]).stdout.strip()
check("Git username configured", bool(name))
check("Git email configured", bool(email))

remote_result = run(["git", "remote", "get-url", "origin"])
remote_url = remote_result.stdout.strip()
check("Origin remote configured", remote_result.returncode == 0 and bool(remote_url))
check(
    "Origin points to CODEFORGE AI GitHub repository",
    "rkcodespace-byte/CodeForge-AI" in remote_url.replace(".git", ""),
    "Check the origin URL if this fails."
)

remote_check = run(["git", "ls-remote", "--heads", "origin"])
check(
    "GitHub remote is reachable",
    remote_check.returncode == 0,
    "Check internet access and repository permissions."
)

files = staged_files()
check("Staged files exist", len(files) > 0)
check("At least 5 project files are staged", len(files) >= 5)
check("No .env file is staged", not any(Path(f).name == ".env" for f in files))
check("No SQLite database is staged", not any(f.lower().endswith((".db", ".sqlite", ".sqlite3")) for f in files))
check("Phase 4 audit script is not staged", "phase4_github_audit.py" not in files)
check(
    "No suspicious runtime filename is staged",
    not any("e are local runtime files" in f for f in files)
)

# Environment and Git ignore checks
gitignore = read_text(ROOT / ".gitignore")
dockerignore = read_text(ROOT / ".dockerignore")
env_example = ROOT / ".env.example"
env_file = ROOT / ".env"
database_file = ROOT / "codeforge.db"

check(".gitignore exists", (ROOT / ".gitignore").is_file())
check(".env ignore rule exists", ".env" in gitignore)
check(".env.example exception exists", "! .env.example" in gitignore or "!.env.example" in gitignore)
check(".env.example exists", env_example.is_file())
check("Local .env exists", env_file.is_file())
check("Local .env is ignored by Git", run(["git", "check-ignore", ".env"]).returncode == 0)
check("Local database is ignored by Git", run(["git", "check-ignore", "codeforge.db"]).returncode == 0)
check(".dockerignore exists", (ROOT / ".dockerignore").is_file())
check("Docker ignore excludes .env", ".env" in dockerignore)
check("Docker ignore excludes virtual environments", "venv" in dockerignore)
check("Docker ignore excludes Git metadata", ".git" in dockerignore)

# README and project structure
readme = read_text(ROOT / "README.md")
check("README.md exists", (ROOT / "README.md").is_file())
check("README has project description", bool(re.search(r"(?i)CODEFORGE AI", readme)))
check("README documents installation", bool(re.search(r"(?i)install|installation|setup", readme)))
check("README documents features", bool(re.search(r"(?i)features", readme)))
check("README documents API or endpoints", bool(re.search(r"(?i)API|endpoint", readme)))
check("README documents Docker", bool(re.search(r"(?i)Docker", readme)))
check("README documents environment configuration", ".env.example" in readme)
check("AI directory exists", (ROOT / "ai").is_dir())
check("Backend directory exists", (ROOT / "backend").is_dir())
check("Frontend directory exists", (ROOT / "frontend").is_dir())
check("Frontend index exists", (ROOT / "frontend" / "index.html").is_file())
check("Main application exists", (ROOT / "main.py").is_file())
check("Requirements file exists", (ROOT / "requirements.txt").is_file())
check("API test file exists", (ROOT / "test_api.py").is_file())

# Secret scan of staged content
secret_found = False
secret_file = ""

for filename in files:
    path = ROOT / filename
    if not path.is_file():
        continue

    try:
        content = run(["git", "show", f":{filename}"])
        if content.returncode != 0:
            continue
        source = content.stdout

        if contains_hardcoded_secret(source, filename):
            secret_found = True
            secret_file = filename
            break
    except Exception:
        continue

check(
    "Staged files contain no detected hardcoded secrets",
    not secret_found,
    f"Potential hardcoded credential detected in {secret_file}. Value was not displayed."
)

# Python syntax checks
python_files = [
    "main.py",
    "test_api.py",
    "security_audit.py",
    "docker_production_audit.py"
]

syntax_ok = True
syntax_error = ""

for filename in python_files:
    path = ROOT / filename
    if not path.is_file():
        continue
    try:
        ast.parse(read_text(path), filename=filename)
    except SyntaxError as exc:
        syntax_ok = False
        syntax_error = f"{filename}, line {exc.lineno}"
        break

check("Python source syntax validation", syntax_ok, syntax_error or "Python syntax error found.")

# Dockerfile checks; utf-8-sig removes a possible UTF-8 BOM.
dockerfile = read_text(ROOT / "Dockerfile")
compose = read_text(ROOT / "docker-compose.yml")

check("Dockerfile exists", (ROOT / "Dockerfile").is_file())
check("Docker base image is Python slim", bool(re.search(r"(?im)^\s*FROM\s+python:\d+(?:\.\d+)*-slim", dockerfile)))
check("Docker uses a non-root runtime user", bool(re.search(r"(?im)^\s*USER\s+\w+", dockerfile)))
check("Docker starts Uvicorn", "uvicorn" in dockerfile.lower())
check("Docker exposes port 8000", bool(re.search(r"(?im)^\s*EXPOSE\s+8000\b", dockerfile)))
check("Docker health check is configured", "HEALTHCHECK" in dockerfile.upper() or "healthcheck:" in compose.lower())
check("Docker Compose file exists", (ROOT / "docker-compose.yml").is_file())
check("Compose defines API service", bool(re.search(r"(?im)^\s{2}api\s*:", compose)))
check("Compose has restart policy", "restart:" in compose.lower())
check("Compose maps port 8000", "8000:8000" in compose)
check("Compose loads environment file", "env_file:" in compose)
check(
    "Compose persists SQLite database",
    "codeforge.db" in compose and ("volumes:" in compose)
)

print("\n========== AUDIT SUMMARY ==========")
print(f"Total checks : {CHECK_COUNT}")
print(f"Passed       : {PASS_COUNT}")
print(f"Failed       : {FAIL_COUNT}")

if FAIL_COUNT == 0:
    print("\nRESULT: ALL CHECKS PASSED")
else:
    print("\nRESULT: REVIEW FAILED CHECKS BEFORE COMMITTING")

print("\nNo Git commit or push was performed.")
