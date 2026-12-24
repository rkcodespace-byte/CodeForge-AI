from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parent
MAIN = ROOT / "main.py"

print("=" * 70)
print("CODEFORGE AI - PHASE 5 DEPLOYMENT AUDIT")
print("Steps 39-44 | Consolidated Inspection")
print("=" * 70)

def check(name, condition, detail=""):
    print(f"[{'PASS' if condition else 'FAIL'}] {name} {detail}")

# 1. Required files
print("\n========== 1. PROJECT FILES ==========")
for name in [
    "main.py", "Dockerfile", "docker-compose.yml",
    ".env.example", ".gitignore", "requirements.txt",
    "frontend/index.html", "README.md"
]:
    check(name, (ROOT / name).exists())

source = MAIN.read_text(encoding="utf-8")
lines = source.splitlines()

# 2. Database schema
print("\n========== 2. DATABASE SCHEMA ==========")
for table in ["users", "analysis_history", "revoked_tokens"]:
    match = re.search(
        rf"CREATE TABLE IF NOT EXISTS {table}\s*\((.*?)\)\s*",
        source,
        re.I | re.S
    )
    check(f"Table: {table}", bool(match))
    if match:
        print(match.group(1).strip())

# 3. All SQL statements
print("\n========== 3. SQL OPERATIONS ==========")
for number, line in enumerate(lines, 1):
    if re.search(
        r"SELECT|INSERT|UPDATE|DELETE|CREATE TABLE|AUTOINCREMENT|INSERT OR IGNORE",
        line,
        re.I
    ):
        print(f"{number}: {line.strip()}")

# 4. Database connection and initialization
print("\n========== 4. DATABASE FUNCTIONS ==========")
for number, line in enumerate(lines, 1):
    if re.search(
        r"def get_connection|def init_db|DATABASE_PATH|sqlite3.connect|lastrowid|row_factory",
        line,
        re.I
    ):
        start = max(0, number - 2)
        end = min(len(lines), number + 7)
        print(f"\n--- Lines {start+1}-{end} ---")
        for i in range(start, end):
            print(f"{i+1}: {lines[i]}")

# 5. Environment variable names only
print("\n========== 5. ENVIRONMENT CONFIGURATION ==========")
for filename in [".env.example"]:
    path = ROOT / filename
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                print(f"{key.strip()}: {'CONFIGURED' if value.strip() else 'EMPTY'}")

# 6. Production server
print("\n========== 6. DOCKER CONFIGURATION ==========")
for filename in ["Dockerfile", "docker-compose.yml"]:
    path = ROOT / filename
    print(f"\n--- {filename} ---")
    if path.exists():
        print(path.read_text())

# 7. Dependencies
print("\n========== 7. DEPENDENCIES ==========")
requirements = (ROOT / "requirements.txt").read_text()
for package in [
    "fastapi", "uvicorn", "google-genai",
    "PyJWT", "python-dotenv", "psycopg"
]:
    check(package, package.lower() in requirements.lower())

# 8. Application routes
print("\n========== 8. API ENDPOINTS ==========")
for line in lines:
    if re.search(r"@app\.(get|post|put|delete|patch)\(", line):
        print(line.strip())

# 9. Environment loading and AI configuration
print("\n========== 9. GEMINI AND SECURITY ==========")
for pattern in [
    "load_dotenv", "GEMINI_API_KEY", "GEMINI_MODEL",
    "CODEFORGE_SECRET_KEY", "ALLOWED_ORIGINS",
    "CORSMiddleware", "/api/health"
]:
    check(pattern, pattern.lower() in source.lower())

# 10. Git verification
print("\n========== 10. GIT STATUS ==========")
for command in [
    ["git", "branch", "--show-current"],
    ["git", "log", "-1", "--oneline"],
    ["git", "status", "--short"],
    ["git", "remote", "-v"]
]:
    result = subprocess.run(
        command, cwd=ROOT,
        capture_output=True, text=True
    )
    print("$", " ".join(command))
    print(result.stdout.strip() or result.stderr.strip() or "No output")

# 11. Python syntax
print("\n========== 11. PYTHON SYNTAX ==========")
result = subprocess.run(
    ["python", "-m", "py_compile", "main.py"],
    cwd=ROOT, capture_output=True, text=True
)
check("main.py syntax", result.returncode == 0)
if result.stderr:
    print(result.stderr)

print("\n========== INSPECTION FINISHED ==========")
print("No project configuration was modified.")
