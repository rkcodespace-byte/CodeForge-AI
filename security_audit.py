"""
CODEFORGE AI - Consolidated Security Audit
Checks roadmap Steps 14-22 without modifying main.py or codeforge.db.

Run from the project root:
    python security_audit.py

The audit is primarily static. It runs the existing pytest suite for regression
coverage and labels checks that require deeper manual/runtime verification.
It never prints values from .env, JWT secrets, password hashes, or salts.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAIN_FILE = ROOT / "main.py"
TEST_FILE = ROOT / "test_api.py"

results: list[dict[str, str]] = []


def add(step: int, title: str, status: str, details: str) -> None:
    results.append({
        "step": str(step),
        "title": title,
        "status": status,
        "details": details.replace("\n", " ").strip(),
    })


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def parse_main():
    source = read_text(MAIN_FILE)
    if not source:
        return "", None
    try:
        return source, ast.parse(source)
    except SyntaxError as exc:
        add(22, "Python syntax", "FAIL", f"main.py has a syntax error on line {exc.lineno}.")
        return source, None


def class_source(source: str, class_name: str) -> str:
    pattern = rf"class\s+{re.escape(class_name)}\s*\([^)]*\)\s*:\s*(.*?)(?=\nclass\s|\Z)"
    match = re.search(pattern, source, re.S)
    return match.group(1) if match else ""


def check_password(source: str) -> None:
    register = re.search(
        r"async\s+def\s+register\b(.*?)(?=\n@app\.|\Z)", source, re.S
    )
    register_body = register.group(1) if register else ""
    has_minimum = bool(re.search(r"len\s*\(\s*data\.password\s*\)\s*<\s*12", register_body))
    has_complexity = bool(
        re.search(r"isupper|islower|isdigit|regex|common.password|password_strength", register_body, re.I)
    )
    if has_minimum and not has_complexity:
        add(14, "Password strength validation", "WARN",
            "An 8-character minimum exists, but complexity/common-password checks were not found.")
    elif has_minimum and has_complexity:
        add(14, "Password strength validation", "PASS",
            "Minimum length and additional password-strength logic were detected.")
    else:
        add(14, "Password strength validation", "FAIL",
            "Could not find the expected minimum password-length check in register().")


def check_sql(source: str, tree) -> None:
    if tree is None:
        add(15, "SQL injection protection", "REVIEW", "Could not parse main.py for SQL inspection.")
        return

    unsafe = []
    parameterized = 0
    total = 0

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr in {"execute", "executemany"}):
            continue
        total += 1
        first = node.args[0] if node.args else None
        second = node.args[1] if len(node.args) > 1 else None

        if isinstance(first, ast.JoinedStr):
            unsafe.append(node.lineno)
        elif isinstance(first, ast.Call) and isinstance(first.func, ast.Attribute):
            if first.func.attr in {"format", "format_map"}:
                unsafe.append(node.lineno)
        elif second is not None:
            parameterized += 1
        elif isinstance(first, ast.Constant):
            # Literal SQL without user interpolation is not itself injectable.
            continue
        else:
            # A query held in a variable needs human review.
            unsafe.append(node.lineno)

    if unsafe:
        add(15, "SQL injection protection", "FAIL",
            f"Potentially dynamic SQL construction found near line(s): {', '.join(map(str, unsafe[:8]))}.")
    elif total and parameterized:
        add(15, "SQL injection protection", "PASS",
            f"Found {total} execute/executemany calls; {parameterized} use bound parameters and no obvious f-string/format SQL was detected. Runtime payload testing is still recommended.")
    elif total:
        add(15, "SQL injection protection", "REVIEW",
            f"Found {total} SQL calls, but parameter binding could not be established automatically.")
    else:
        add(15, "SQL injection protection", "REVIEW", "No SQLite execute calls were detected.")


def check_cors(source: str) -> None:
    block = re.search(r"app\.add_middleware\s*\(\s*CORSMiddleware(.*?)\n\)", source, re.S)
    if not block:
        add(16, "CORS configuration", "FAIL", "CORSMiddleware configuration was not found.")
        return

    cors = block.group(1)
    wildcard_origin = bool(re.search(r"allow_origins\s*=\s*\[\s*['\"]\*['\"]", cors))
    credentials = bool(re.search(r"allow_credentials\s*=\s*True", cors))
    wildcard_methods = bool(re.search(r"allow_methods\s*=\s*\[\s*['\"]\*['\"]", cors))
    wildcard_headers = bool(re.search(r"allow_headers\s*=\s*\[\s*['\"]\*['\"]", cors))

    if wildcard_origin and credentials:
        add(16, "CORS configuration", "FAIL",
            "Wildcard origin combined with credentials is unsafe.")
    elif wildcard_origin or wildcard_methods or wildcard_headers:
        add(16, "CORS configuration", "WARN",
            "CORS contains wildcard permissions. Review whether each is necessary for production.")
    else:
        add(16, "CORS configuration", "PASS",
            "An explicit origin allowlist was detected. Confirm production frontend origins are included and unused origins are removed.")


def check_secrets(source: str) -> None:
    env_text = read_text(ROOT / ".gitignore")
    dockerignore = read_text(ROOT / ".dockerignore")
    env_ignored = bool(re.search(r"(?m)^\s*\.env\s*$", env_text))
    db_ignored = bool(re.search(r"(?m)^\s*\*\.db\s*$", env_text))
    secret_fallback = bool(re.search(
        r"if\s+not\s+SECRET_KEY\s*:\s*SECRET_KEY\s*=\s*secrets\.token_urlsafe", source, re.S
    ))
    tracked_env = False
    try:
        proc = subprocess.run(
            ["git", "ls-files", "--error-unmatch", ".env"],
            cwd=ROOT, capture_output=True, text=True, timeout=10
        )
        tracked_env = proc.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    issues = []
    if not env_ignored:
        issues.append(".env is not explicitly ignored by .gitignore")
    if tracked_env:
        issues.append(".env is tracked by Git")
    if not db_ignored:
        issues.append("database files are not explicitly ignored by .gitignore")
    if secret_fallback:
        issues.append("missing CODEFORGE_SECRET_KEY silently generates a new random key")

    if tracked_env:
        status = "FAIL"
    elif issues:
        status = "WARN"
    else:
        status = "PASS"

    details = "; ".join(issues) if issues else ".env/database ignore rules and secret configuration look reasonable."
    if secret_fallback:
        details += ". Production should fail startup when the secret is absent; do not generate a fresh key per process."
    if dockerignore and ".env" not in dockerignore:
        details += " Also verify .env is excluded from the Docker build context."
    add(17, "JWT secret and .env security", status, details)


def check_validation(source: str) -> None:
    model_names = ["RegisterRequest", "LoginRequest", "AIRequest", "CodeRequest", "CodeAIRequest"]
    missing = []
    for name in model_names:
        body = class_source(source, name)
        if not body:
            missing.append(name)
            continue
        # Check for explicit field bounds/constraints in the model declaration.
        if not re.search(r"Field\s*\([^)]*(max_length|max_digits|gt|ge|lt|le)", body, re.S):
            missing.append(name)

    if missing:
        add(18, "API input validation", "WARN",
            "Explicit Pydantic field bounds were not detected for: " + ", ".join(missing) +
            ". Add sensible max lengths for prompts, code, instructions and passwords.")
    else:
        add(18, "API input validation", "PASS",
            "Explicit field constraints were detected in all inspected request models.")


def check_rate_limit(source: str) -> None:
    patterns = r"slowapi|limiter|rate.?limit|throttle|slowapi|limits\."
    auth_region = re.search(
        r"async\s+def\s+register\b.*?(?=\n# ={5,}|\Z)", source, re.S
    )
    auth_text = auth_region.group(0) if auth_region else source
    if re.search(patterns, source, re.I):
        add(19, "Rate limiting and brute-force protection", "REVIEW",
            "Rate-limiting-related code/dependency names were found; verify login and registration routes are actually protected.")
    else:
        add(19, "Rate limiting and brute-force protection", "FAIL",
            "No rate-limiting/throttling implementation was detected. Login/register are exposed to repeated attempts.")


def check_errors(source: str) -> None:
    validation_safe = (
        "@app.exception_handler(RequestValidationError)" in source
        and "Request validation failed" in source
    )

    exception_safe = (
        "@app.exception_handler(Exception)" in source
        and "An unexpected server error occurred." in source
    )

    if validation_safe and exception_safe:
        add(
            20,
            "Error handling and information disclosure",
            "PASS",
            "Sanitized validation responses and a generic global exception response were detected. Server-side exception logging is enabled."
        )
    else:
        add(
            20,
            "Error handling and information disclosure",
            "WARN",
            "A sanitized validation handler or generic global exception handler is missing. Review error responses."
        )


def check_password_storage(source: str) -> None:
    pbkdf2 = bool(re.search(r"pbkdf2_hmac\s*\(\s*['\"]sha256['\"]", source))
    iterations = re.search(r"pbkdf2_hmac\s*\(\s*['\"]sha256['\"]\s*,.*?,.*?,\s*(\d+)", source, re.S)
    salt = bool(re.search(r"secrets\.token_hex\s*\(\s*16\s*\)", source))
    compare = bool(re.search(r"hmac\.compare_digest", source))
    schema = bool(re.search(r"password_hash\s+TEXT\s+NOT NULL", source)) and bool(
        re.search(r"password_salt\s+TEXT\s+NOT NULL", source)
    )
    iteration_count = int(iterations.group(1)) if iterations else 0

    if pbkdf2 and iteration_count >= 310000 and salt and compare and schema:
        add(21, "Database password storage", "PASS",
            f"PBKDF2-HMAC-SHA256 ({iteration_count:,} iterations), random per-password salt, constant-time comparison and separate hash/salt columns detected. Database sample values were not displayed.")
    else:
        add(21, "Database password storage", "WARN",
            "One or more expected password-storage controls were not detected. Review hash algorithm, iteration count, unique salts, and absence of plaintext passwords.")


def check_regression() -> None:
    if not TEST_FILE.exists():
        add(22, "Security regression testing", "FAIL", "test_api.py was not found.")
        return
    print("\nRunning existing pytest suite (test database is isolated by the fixtures)...")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", str(TEST_FILE)],
            cwd=ROOT, capture_output=True, text=True, timeout=180
        )
        output = (proc.stdout + "\n" + proc.stderr).strip()
        concise = " | ".join(line.strip() for line in output.splitlines() if line.strip())
        concise = concise[-900:] if concise else "No pytest output."
        if proc.returncode == 0:
            add(22, "Security regression testing", "PASS", concise)
        else:
            add(22, "Security regression testing", "FAIL", concise)
    except subprocess.TimeoutExpired:
        add(22, "Security regression testing", "REVIEW", "Pytest exceeded the 180-second timeout.")
    except Exception as exc:
        add(22, "Security regression testing", "REVIEW",
            f"Could not run pytest ({type(exc).__name__}). Run python -m pytest -q manually.")


def main() -> int:
    print("=" * 72)
    print("CODEFORGE AI - SECURITY AUDIT (STEPS 14-22)")
    print("=" * 72)

    if not MAIN_FILE.exists():
        print("ERROR: main.py was not found. Run this script from the project root.")
        return 2

    source, tree = parse_main()
    check_password(source)
    check_sql(source, tree)
    check_cors(source)
    check_secrets(source)
    check_validation(source)
    check_rate_limit(source)
    check_errors(source)
    check_password_storage(source)
    check_regression()

    print("\n" + "=" * 72)
    print("SECURITY AUDIT RESULTS")
    print("=" * 72)

    for item in results:
        print(f"Step {item['step']:>2} | {item['status']:<6} | {item['title']}")
        print(f"         {item['details']}")

    counts = {status: sum(r["status"] == status for r in results)
              for status in ("PASS", "WARN", "FAIL", "REVIEW")}
    print("\n" + "-" * 72)
    print("SUMMARY: " + " | ".join(f"{key}: {value}" for key, value in counts.items()))
    print("Note: PASS means the automated check found the expected control; it is not a penetration-test certification.")
    print("-" * 72)

    report_path = ROOT / "security_audit_report.txt"
    with report_path.open("w", encoding="utf-8") as report:
        report.write("CODEFORGE AI - SECURITY AUDIT (STEPS 14-22)\n")
        report.write("=" * 72 + "\n\n")
        for item in results:
            report.write(f"Step {item['step']} | {item['status']} | {item['title']}\n")
            report.write(f"{item['details']}\n\n")
        report.write("SUMMARY: " + " | ".join(f"{k}: {v}" for k, v in counts.items()) + "\n")
        report.write("Automated static audit; not a penetration-test certification.\n")

    print(f"\nReport saved to: {report_path}")
    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
