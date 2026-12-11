"""Lecture des secrets : fichier dans $SECRETS_DIR (défaut /run/secrets, ex. Docker secrets
ou un sidecar), sinon variable d'environnement du même nom."""
import os
from pathlib import Path

_SECRETS_DIR = Path(os.getenv("SECRETS_DIR", "/run/secrets"))

def load_secret(name: str, *, fallback_env: bool = True, default=None) -> str:
    f = _SECRETS_DIR / name
    if f.exists():
        return f.read_text().rstrip("\n")
    if fallback_env and name in os.environ:
        return os.environ[name]
    if default is not None:
        return default
    raise RuntimeError(f"Secret {name!r} not found in /run/secrets/ or env")
