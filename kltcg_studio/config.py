"""Persistent settings (engineer / operator passwords, barcode format, folders)."""

import os
import json
import hashlib
import secrets
import tempfile


CONFIG_PATH = os.environ.get("KLTCG_CONFIG_PATH") or os.path.join(
    os.path.expanduser("~"), ".kltcg_studio.json")
# FIX: logs/ and XMLFiles/ used to be created in whatever folder the app was
# started from (a shortcut, VS Code, ...). They now live next to this file.
DATA_DIR = os.environ.get("KLTCG_DATA_DIR") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PASSWORD = "admin"           # engineer
DEFAULT_OPERATOR_PASSWORD = "1234"
# the line's shared result folder and controller address
DEFAULT_XML_DIR = r"\\srint131\F\CISCO_FATP_TORQUE DATA\XMLBarcode"
DEFAULT_HOST = "192.168.0.7"
DEFAULT_TCP_PORT = "23"           # the LAN module port the vendor's program uses


def _hash_pw(pw: str, salt: str) -> str:
    return hashlib.sha256((salt + pw).encode("utf-8")).hexdigest()


def load_config():
    """Config lives in the user profile so it survives reinstalls."""
    cfg = {"salt": "", "pw_hash": "", "barcode_len": "11", "barcode_prefix": "FIC",
           "barcode_enforce": True, "barcode_upper": True,
           "xml_dir": DEFAULT_XML_DIR, "xml_enabled": True, "conn_host": DEFAULT_HOST,
           "conn_tcpport": DEFAULT_TCP_PORT,
           "xml_unassigned": True, "xml_hide_ng": True, "barcode_required": True}
    try:
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            saved = json.load(fh)
            if isinstance(saved, dict):
                cfg.update(saved)
    except (OSError, ValueError):
        pass
    # Dec 2026 defaults: Hide NG on, the line's XML share and controller address. A settings
    # file saved before then gets them once; a folder or address someone chose is kept
    if int(cfg.get("defaults_rev") or 0) < 1:
        cfg["xml_hide_ng"] = True
        if not str(cfg.get("xml_dir") or "").strip() or cfg["xml_dir"] == os.path.join(DATA_DIR, "XMLFiles"):
            cfg["xml_dir"] = DEFAULT_XML_DIR
        if not str(cfg.get("conn_host") or "").strip():
            cfg["conn_host"] = DEFAULT_HOST
        cfg["defaults_rev"] = 1
    # the line controller answers commands on port 23 only; on another port its results can
    # still arrive while acks, screw resets and reads are ignored
    if int(cfg.get("defaults_rev") or 0) < 2:
        if not str(cfg.get("conn_tcpport") or "").strip() or str(cfg.get("conn_host") or "").strip() == DEFAULT_HOST:
            cfg["conn_tcpport"] = DEFAULT_TCP_PORT
        cfg["defaults_rev"] = 2
    if not cfg.get("salt") or not cfg.get("pw_hash"):
        cfg["salt"] = secrets.token_hex(8)
        cfg["pw_hash"] = _hash_pw(DEFAULT_PASSWORD, cfg["salt"])
    if not cfg.get("op_salt") or not cfg.get("op_hash"):
        cfg["op_salt"] = secrets.token_hex(8)
        cfg["op_hash"] = _hash_pw(DEFAULT_OPERATOR_PASSWORD, cfg["op_salt"])
    return cfg


def save_config(cfg):
    path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                                         dir=os.path.dirname(os.path.abspath(CONFIG_PATH))) as fh:
            path = fh.name
            json.dump(cfg, fh, indent=2)
        os.replace(path, CONFIG_PATH)
        return True, CONFIG_PATH
    except OSError as exc:
        return False, str(exc)
    finally:
        if path and os.path.exists(path):
            os.unlink(path)
