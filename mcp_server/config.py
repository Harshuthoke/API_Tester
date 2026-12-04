"""
Configuration loader for the MCP server and generator.
Loads app.yaml and resolves environment variables from .env.
"""

import os
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

ROOT = Path(__file__).parent.parent


def load_env_file(env_path: Optional[Path] = None) -> Dict[str, str]:
    """Load .env file into a dict."""
    env = {}
    if env_path is None:
        env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip()
    return env


def load_app_config(app_name: str) -> Dict[str, Any]:
    """Load and resolve configuration for an app."""
    app_dir = ROOT / "apps" / app_name
    config_path = app_dir / "app.yaml"

    if not config_path.exists():
        raise FileNotFoundError(f"App config not found: {config_path}")

    with config_path.open() as f:
        config = yaml.safe_load(f)

    # Resolve environment variable references in db config
    env = load_env_file()
    db_cfg = config.get("db", {})

    # Create a resolved_db dict with actual values (for internal use)
    resolved_db = {}
    for key in ("host", "port", "database", "user", "password"):
        env_var = db_cfg.get(f"{key}_env")
        if env_var and env_var in env:
            resolved_db[key] = env[env_var]
        elif key in db_cfg:
            resolved_db[key] = db_cfg[key]
        else:
            defaults = config.get("db_defaults", {})
            resolved_db[key] = defaults.get(key)

    config["resolved_db"] = resolved_db
    return config


def get_app_names() -> list[str]:
    """Get list of all app names (subdirectories under apps/)."""
    apps_dir = ROOT / "apps"
    if not apps_dir.exists():
        return []
    return [d.name for d in apps_dir.iterdir() if d.is_dir()]


def get_db_connection_params(app_name: str) -> Dict[str, Any]:
    """Get resolved database connection parameters for an app."""
    config = load_app_config(app_name)
    return config["resolved_db"]