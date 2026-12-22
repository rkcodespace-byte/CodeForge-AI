import re
import subprocess
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = []

def check(name, passed, detail):
    status = "PASS" if passed else "FAIL"
    RESULTS.append((name, passed, detail))
    print(f"[{status}] {name}: {detail}")

def read_file(name):
    path = ROOT / name
    return path.read_text(encoding="utf-8") if path.exists() else ""

def run_command(command, timeout=600):
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout
        )
        return result.returncode, result.stdout, result.stderr
    except Exception as exc:
        return 1, "", str(exc)

def main():
    print("=" * 72)
    print("CODEFORGE AI - PHASE 3 DOCKER PRODUCTION AUDIT")
    print("Steps 23-29 | Consolidated Audit")
    print("=" * 72)

    dockerfile = read_file("Dockerfile")
    compose = read_file("docker-compose.yml")
    ignore = read_file(".dockerignore")
    requirements = read_file("requirements.txt")
    app = read_file("main.py")
    env_file = read_file(".env")

    # STEP 23 - Dockerfile
    print("\nSTEP 23 - DOCKERFILE REVIEW")

    check("Dockerfile exists", bool(dockerfile), "Dockerfile found")
    check(
        "Python base image",
        bool(re.search(r"(?im)^\s*FROM\s+python(?::|@)", dockerfile.lstrip("\ufeff"))),
        "Python base image configured"
    )
    check(
        "Slim image",
        "slim" in dockerfile.lower(),
        "Slim image configuration"
    )
    check(
        "Working directory",
        bool(re.search(r"^WORKDIR\s+", dockerfile, re.M)),
        "Working directory configured"
    )
    check(
        "Dependencies",
        "requirements.txt" in dockerfile and "pip install" in dockerfile,
        "Requirements installation"
    )
    check(
        "Application files",
        "main.py" in dockerfile and "frontend" in dockerfile,
        "Backend and frontend copied"
    )
    check(
        "Port exposure",
        bool(re.search(r"^EXPOSE\s+8000", dockerfile, re.M)),
        "Port 8000 exposed"
    )
    check(
        "Non-root user",
        bool(re.search(r"^USER\s+", dockerfile, re.M)),
        "Non-root user configuration"
    )

    # STEP 24 - Docker Compose
    print("\nSTEP 24 - DOCKER COMPOSE REVIEW")

    check(
        "Compose file exists",
        bool(compose),
        "docker-compose.yml found"
    )
    check(
        "API service",
        bool(re.search(r"^\s{2}api:", compose, re.M)),
        "API service configured"
    )
    check(
        "Port mapping",
        "8000:8000" in compose,
        "Port mapping configured"
    )
    check(
        "Restart policy",
        "restart:" in compose and "unless-stopped" in compose,
        "Container restart policy"
    )
    check(
        "Environment file",
        ".env" in compose,
        "Environment file referenced"
    )

    # STEP 25 - Environment configuration
    print("\nSTEP 25 - ENVIRONMENT CONFIGURATION")

    env_exists = (ROOT / ".env").exists()
    ignore_env = bool(
        re.search(r"(?m)^\.env\s*$", ignore)
    )
    env_keys = {
        line.split("=", 1)[0].strip()
        for line in env_file.splitlines()
        if "=" in line and not line.strip().startswith("#")
    }

    referenced_keys = set(re.findall(
        r"""(?:os\.getenv|os\.environ\.get)\(\s*["']([A-Z][A-Z0-9_]*)["']""",
        app
    ))

    check(
        ".env exists",
        env_exists,
        ".env file available"
    )
    check(
        ".env excluded from image",
        ignore_env,
        ".env listed in .dockerignore"
    )
    check(
        "Compose environment loading",
        "env_file:" in compose,
        "Compose env_file configured"
    )
    check(
        "Environment variable coverage",
        bool(referenced_keys) and referenced_keys.issubset(env_keys),
        f"{len(referenced_keys)} referenced variables; "
        f"{len(referenced_keys & env_keys)} found in .env"
    )

    # STEP 26 - SQLite persistence
    print("\nSTEP 26 - SQLITE VOLUME PERSISTENCE")

    db_mount = bool(re.search(
        r"""(?:\./codeforge\.db|codeforge\.db):/app/codeforge\.db""",
        compose
    ))

    named_volume = bool(re.search(
        r"volumes:",
        compose
    )) and bool(re.search(
        r"""- ["']?[a-zA-Z0-9_-]+:/app/codeforge\.db""",
        compose
    ))

    check(
        "SQLite mount",
        db_mount or named_volume,
        "SQLite host bind mount or named volume detected"
    )
    check(
        "Host database",
        (ROOT / "codeforge.db").exists(),
        "codeforge.db exists on host"
    )
    check(
        "Database excluded from image",
        bool(re.search(r"(?m)^\*\.db\s*$", ignore)),
        "*.db excluded by .dockerignore"
    )

    # STEP 27 - Production server
    print("\nSTEP 27 - PRODUCTION SERVER CONFIGURATION")

    cmd_match = re.search(
        r"^CMD\s+(.+)$",
        dockerfile,
        re.M
    )
    entrypoint_match = re.search(
        r"^ENTRYPOINT\s+(.+)$",
        dockerfile,
        re.M
    )

    startup = (
        (cmd_match.group(1) if cmd_match else "") +
        (entrypoint_match.group(1) if entrypoint_match else "")
    )

    check(
        "Uvicorn startup",
        "uvicorn" in startup.lower(),
        "Uvicorn startup command detected"
    )
    check(
        "Production worker configuration",
        bool(re.search(r"--workers.{0,16}\d+", startup)),
        "Explicit Uvicorn worker count"
    )
    check(
        "Production dependency",
        "uvicorn" in requirements.lower(),
        "Uvicorn listed in requirements"
    )

    # STEP 28 - Health checks
    print("\nSTEP 28 - DOCKER HEALTH CHECKS")

    docker_health = bool(re.search(
        r"^HEALTHCHECK\b",
        dockerfile,
        re.M | re.I
    ))
    compose_health = bool(re.search(
        r"^\s+healthcheck:",
        compose,
        re.M
    ))

    check(
        "Docker health check",
        docker_health or compose_health,
        "Dockerfile or Compose health check configured"
    )
    check(
        "Application health endpoint",
        "/api/health" in app,
        "/api/health endpoint reference found in main.py"
    )

    # STEP 29 - Docker rebuild and testing
    print("\nSTEP 29 - DOCKER BUILD AND TESTING")

    docker_code, docker_out, docker_err = run_command(
        ["docker", "--version"]
    )

    check(
        "Docker CLI",
        docker_code == 0,
        docker_out.strip() if docker_code == 0 else docker_err.strip()
    )

    if docker_code != 0:
        print("Docker checks skipped.")
    else:
        compose_code, compose_out, compose_err = run_command(
            ["docker", "compose", "config", "-q"]
        )

        check(
            "Compose validation",
            compose_code == 0,
            "Compose configuration valid"
            if compose_code == 0 else compose_err.strip()[-500:]
        )

        if compose_code == 0:
            build_code, build_out, build_err = run_command(
                ["docker", "compose", "build"],
                timeout=900
            )

            check(
                "Docker production build",
                build_code == 0,
                "Docker image built successfully"
                if build_code == 0 else build_err.strip()[-1000:]
            )

            if build_code == 0:
                answer = input(
                    "\nStart/recreate CODEFORGE AI container "
                    "and test /api/health? (yes/no): "
                ).strip().lower()

                if answer in ("yes", "y"):
                    up_code, up_out, up_err = run_command(
                        ["docker", "compose", "up", "-d"],
                        timeout=300
                    )

                    check(
                        "Container startup",
                        up_code == 0,
                        "Compose container started"
                        if up_code == 0 else up_err.strip()[-700:]
                    )

                    if up_code == 0:
                        healthy = False
                        response_text = ""

                        for attempt in range(15):
                            try:
                                request = urllib.request.Request(
                                    "http://127.0.0.1:8000/api/health"
                                )
                                with urllib.request.urlopen(
                                    request, timeout=5
                                ) as response:
                                    response_text = response.read().decode()
                                    healthy = (
                                        response.status == 200
                                    )
                                    break
                            except Exception:
                                time.sleep(2)

                        check(
                            "API health endpoint",
                            healthy,
                            response_text[:300] if healthy
                            else "API did not return HTTP 200"
                        )
                else:
                    print("Runtime test skipped by user.")
        else:
            print("Build skipped because Compose validation failed.")

    # FINAL REPORT
    print("\n" + "=" * 72)
    print("PHASE 3 - FINAL AUDIT REPORT")
    print("=" * 72)

    passed = sum(1 for _, status, _ in RESULTS if status)
    failed = len(RESULTS) - passed

    for name, status, detail in RESULTS:
        print(f"[{'PASS' if status else 'FAIL'}] {name}")

    print("-" * 72)
    print(f"TOTAL CHECKS : {len(RESULTS)}")
    print(f"PASSED       : {passed}")
    print(f"FAILED       : {failed}")
    print("-" * 72)

    if failed == 0:
        print("ALL EXECUTED CHECKS PASSED")
    else:
        print("ISSUES FOUND - REVIEW FAILED CHECKS")

    print("=" * 72)

if __name__ == "__main__":
    main()
