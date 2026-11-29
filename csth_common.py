"""Shared Jira credential loading for the CSTH consolidation scripts.

Credentials are read from environment variables:

    JIRA_DOMAIN   e.g. https://consolidations-tevethellas.atlassian.net
    JIRA_EMAIL    Jira account email
    API_TOKEN     Jira API token
    PROJECT_KEY   e.g. CSTH

A ``.env`` file next to this module (gitignored — see ``.env.example``) is
loaded automatically when ``python-dotenv`` is installed; otherwise a minimal
built-in parser is used as a fallback.
"""

import os
from pathlib import Path

REQUIRED_VARS = ("JIRA_DOMAIN", "JIRA_EMAIL", "API_TOKEN", "PROJECT_KEY")


def _load_env_file():
    """Load .env from the repo root into os.environ (without overriding)."""
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(dotenv_path=env_path)
        return
    except ImportError:
        pass
    # Fallback parser: KEY=VALUE lines, optional quotes, '#' comments.
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def load_credentials():
    """Return a dict with JIRA_DOMAIN, JIRA_EMAIL, API_TOKEN, PROJECT_KEY.

    Raises RuntimeError listing any missing variables.
    """
    _load_env_file()
    creds = {key: os.environ.get(key) for key in REQUIRED_VARS}
    missing = [key for key, value in creds.items() if not value]
    if missing:
        raise RuntimeError(
            "Missing Jira credentials: "
            + ", ".join(missing)
            + ". Set them as environment variables or in a .env file "
            "(copy .env.example to .env and fill in the values)."
        )
    return creds
