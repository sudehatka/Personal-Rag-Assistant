"""Proje otomasyon görevleri (Invoke: `inv test`, `inv lint`, `inv backend`, `inv frontend`, `inv eval`)."""

from __future__ import annotations

import os
from pathlib import Path

from invoke import task

ROOT = Path(__file__).resolve().parent
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "frontend"
VENV_PYTHON = (
    BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
    if os.name == "nt"
    else BACKEND_DIR / ".venv" / "bin" / "python"
)


def _py() -> str:
    return str(VENV_PYTHON) if VENV_PYTHON.exists() else "python"


@task
def backend(ctx, port: int = 8010, reload: bool = True):
    """FastAPI backend sunucusunu başlatır."""
    flag = " --reload" if reload else ""
    with ctx.cd(str(BACKEND_DIR)):
        ctx.run(f'"{_py()}" -m uvicorn rag_assistant.main:app --host 127.0.0.1 --port {port}{flag}')


@task
def frontend(ctx):
    """Next.js frontend geliştirme sunucusunu başlatır."""
    with ctx.cd(str(FRONTEND_DIR)):
        ctx.run("npm run dev")


@task
def lint(ctx):
    """Backend Ruff + Frontend ESLint ve TypeScript kontrollerini çalıştırır."""
    with ctx.cd(str(BACKEND_DIR)):
        ctx.run(f'"{_py()}" -m ruff check src tests evaluation')
    with ctx.cd(str(FRONTEND_DIR)):
        ctx.run("npx tsc --noEmit")
        ctx.run("npm run lint")


@task
def format(ctx):
    """Backend Python dosyalarını Ruff ile biçimlendirir."""
    with ctx.cd(str(BACKEND_DIR)):
        ctx.run(f'"{_py()}" -m ruff check --fix src tests evaluation')
        ctx.run(f'"{_py()}" -m ruff format src tests evaluation')


@task
def test(ctx):
    """Backend pytest test paketini çalıştırır."""
    with ctx.cd(str(BACKEND_DIR)):
        ctx.run(f'"{_py()}" -m pytest')


@task
def eval(ctx, answers: bool = False):
    """RAG değerlendirme setini çalıştırır."""
    flag = " --answers" if answers else ""
    with ctx.cd(str(BACKEND_DIR)):
        ctx.run(f'"{_py()}" evaluation/run_eval.py')
        ctx.run(f'"{_py()}" evaluation/rag_eval.py{flag}')


@task
def docker_up(ctx):
    """Docker Compose ile tüm servisleri başlatır."""
    with ctx.cd(str(ROOT)):
        ctx.run("docker compose up --build")


@task
def docs(ctx, port: int = 8008):
    """MkDocs dokümantasyonunu yerel olarak sunar."""
    with ctx.cd(str(ROOT)):
        ctx.run(f'"{_py()}" -m mkdocs serve -a 127.0.0.1:{port}')
