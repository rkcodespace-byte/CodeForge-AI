# CODEFORGE AI

**An AI-powered software engineering assistant built with FastAPI and Google Gemini.**

CODEFORGE AI is a web-based platform that helps developers write, understand, debug, and analyze code using AI. It combines a FastAPI backend, SQLite database, JWT authentication, and a browser-based interface.

## Features

### Six AI Development Tools

| Tool | Description |
|---|---|
| AI Assistant | Get AI-powered help with programming and technical questions. |
| Code Generator | Generate code from written requirements. |
| Code Explainer | Understand code through AI-generated explanations. |
| AI Debugger | Get assistance identifying and fixing code errors. |
| Code Analyzer | Analyze submitted code using AI. |
| Bug Detector | Identify potential bugs in submitted code. |

### Platform Features

- User registration and login
- JWT-based authentication
- Token revocation on logout
- SQLite database integration
- AI integration with Google Gemini
- API health and version endpoints
- User activity history
- Browser-based frontend
- Docker containerization
- Persistent database storage through a Docker volume mount

## Technology Stack

| Category | Technology |
|---|---|
| Backend | Python, FastAPI |
| Frontend | HTML, CSS, JavaScript |
| Database | SQLite |
| Authentication | JWT, PyJWT |
| AI Provider | Google Gemini |
| API Server | Uvicorn |
| Data Validation | Pydantic |
| Containerization | Docker, Docker Compose |
| Testing | Pytest, HTTPX |

## Project Structure

```text
CODEFORGE-AI/
│
├── ai/
├── backend/
├── frontend/
│   └── index.html
│
├── main.py
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── .dockerignore
├── .gitignore
├── .env.example
├── codeforge.db
├── test_api.py
├── security_audit.py
└── docker_production_audit.py
```

The `.env` file and database are local runtime files and should not be committed to GitHub.

## Requirements

For local development:

- Python 3.12 or later
- pip
- Google Gemini API key

For Docker deployment:

- Docker Desktop or Docker Engine
- Docker Compose

## Installation and Setup

### 1. Clone the repository

```bash
git clone https://github.com/YOUR_USERNAME/CODEFORGE-AI.git
cd CODEFORGE-AI
```

Replace `YOUR_USERNAME` with your GitHub username.

### 2. Create a virtual environment

Windows PowerShell:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```powershell
python -m pip install -r requirements.txt
```

### 4. Configure environment variables

Copy the example configuration:

```powershell
Copy-Item .env.example .env
```

Edit `.env` and provide your own credentials and configuration values.
Generate a strong secret key and use a supported Gemini model.

Never commit `.env` or publish API credentials.

### 5. Start the application

```powershell
uvicorn main:app --reload
```

Open the application:

http://127.0.0.1:8000

## Docker Setup

Build and start the application:

```powershell
docker compose up --build -d
```

Check container status:

```powershell
docker compose ps
```

View application logs:

```powershell
docker compose logs -f api
```

Stop the application:

```powershell
docker compose down
```

The Docker Compose configuration maps the local `codeforge.db` file into the container to preserve database data across container recreation.

## API Endpoints

### Application

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/` | Application frontend |
| GET | `/api` | API information |
| GET | `/api/health` | Application health check |
| GET | `/api/version` | API version information |

### Authentication

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/auth/register` | Register a user |
| POST | `/api/auth/login` | Authenticate a user |
| POST | `/api/auth/logout` | Log out and revoke the token |
| GET | `/api/auth/me` | Retrieve authenticated user information |

### AI Services

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/ai/status` | Check AI provider status |
| POST | `/api/ai/assistant` | AI programming assistant |
| POST | `/api/ai/generate` | Generate code |
| POST | `/api/ai/explain` | Explain code |
| POST | `/api/ai/debug` | Debug code |

### Code Analysis

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/analyze` | Analyze code |
| POST | `/api/detect-bugs` | Detect potential bugs |
| GET | `/api/history` | Retrieve activity history |

## Testing

Run the automated test suite:

```powershell
python -m pytest -v
```

Run the production Docker audit:

```powershell
python docker_production_audit.py
```

Run the security audit:

```powershell
python security_audit.py
```

## Security

The project includes:

- JWT-based authentication
- Token revocation during logout
- Environment-based secret configuration
- Environment-based Gemini API credentials
- SQLite database integration
- Docker non-root application execution
- Git ignore rules for local secrets and database files

Do not commit credentials, API keys, database files, or local virtual environments.

## Future Improvements

- Production cloud deployment
- Additional programming language support
- Expanded automated testing
- Improved AI-assisted development workflows

## Author

**RK.CODESPACE**

GitHub: https://github.com/rkcodespace-byte

---

**CODEFORGE AI — Build, Understand, Debug, and Analyze Code with AI.**
