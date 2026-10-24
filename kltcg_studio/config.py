"""Persistent settings (engineer / operator passwords, barcode format, folders)."""

import os
import json
import hashlib
import secrets


CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".kltcg_studio.json")
# FIX: logs/ and XMLFiles/ used to be created in whatever folder the app was
# started from (a shortcut, VS Code, ...). They now live next to this file.
DATA_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PASSWORD = "admin"           # engineer
DEFAULT_OPERATOR_PASSWORD = "1234"


def _hash_pw(pw: str, salt: str) -> str:
    return hashlib.sha256((salt + pw).encode("utf-8")).hexdigest()


def load_config():
    """Config lives in the user profile so it survives reinstalls."""
    cfg = {"salt": "", "pw_hash": "", "barcode_len": "11", "barcode_prefix": "FIC",
           "barcode_enforce": True, "barcode_upper": True,
           "xml_dir": os.path.join(DATA_DIR, "XMLFiles"), "xml_enabled": True,
           "xml_unassigned": True}
    try:
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            cfg.update(json.load(fh))
    except (OSError, ValueError):
        pass
    if not cfg.get("salt") or not cfg.get("pw_hash"):
        cfg["salt"] = secrets.token_hex(8)
        cfg["pw_hash"] = _hash_pw(DEFAULT_PASSWORD, cfg["salt"])
    if not cfg.get("op_salt") or not cfg.get("op_hash"):
        cfg["op_salt"] = secrets.token_hex(8)
        cfg["op_hash"] = _hash_pw(DEFAULT_OPERATOR_PASSWORD, cfg["op_salt"])
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)
        return True, CONFIG_PATH
    except OSError as exc:
        return False, str(exc)
