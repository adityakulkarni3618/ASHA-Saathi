"""Automated database backup & restore integrity verification for ASHA Saathi.

Usage:
    python -m app.backup create --out ./backups
    python -m app.backup verify ./backups/asha-backup-...manifest.json
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.orm import sessionmaker

from . import __version__, audit
from .config import get_settings
from .db import utcnow
from .models import AuditLog, Woman


def _fernet_for_backup(secret_key: str) -> Fernet:
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"asha-saathi-backup-salt-v1",
        info=b"asha-saathi-backup-encryption",
    )
    key = base64.urlsafe_b64encode(hkdf.derive(secret_key.encode("utf-8")))
    return Fernet(key)


def _sqlite_path_from_url(url: str) -> str:
    if not url.startswith("sqlite:///"):
        raise ValueError("Not a SQLite database URL")
    raw = url[len("sqlite:///"):]
    return os.path.abspath(raw)


def create_backup(out_dir: str | Path, encrypt_archive: bool = True, db_url: str | None = None) -> dict:
    s = get_settings()
    url = (db_url or s.sqlalchemy_database_url).strip()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ts = utcnow().strftime("%Y%m%dT%H%M%SZ")
    fd, tmp_raw = tempfile.mkstemp(prefix="asha_bak_")
    os.close(fd)

    try:
        if url.startswith("sqlite"):
            dialect = "sqlite"
            src_path = _sqlite_path_from_url(url)
            if not os.path.exists(src_path):
                raise FileNotFoundError(f"SQLite database not found: {src_path}")
            src = sqlite3.connect(src_path)
            dst = sqlite3.connect(tmp_raw)
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            ext = "sqlite"
        elif url.startswith("postgresql"):
            dialect = "postgresql"
            if not shutil.which("pg_dump"):
                raise RuntimeError("pg_dump binary is required for PostgreSQL backups")
            subprocess.run(
                ["pg_dump", "--format=custom", f"--file={tmp_raw}", url],
                check=True,
                capture_output=True,
                text=True,
            )
            ext = "pgdump"
        else:
            raise ValueError(f"Unsupported database dialect: {url}")

        raw_bytes = Path(tmp_raw).read_bytes()
        raw_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        payload = _fernet_for_backup(s.secret_key).encrypt(raw_bytes) if encrypt_archive else raw_bytes
        artifact_sha256 = hashlib.sha256(payload).hexdigest()

        suffix = f"{ext}.enc" if encrypt_archive else ext
        archive_name = f"asha-backup-{ts}.{suffix}"
        archive_path = out / archive_name
        archive_path.write_bytes(payload)

        manifest = {
            "version": __version__,
            "created_at": ts,
            "dialect": dialect,
            "encrypted": encrypt_archive,
            "file": archive_name,
            "bytes": len(payload),
            "raw_sha256": raw_sha256,
            "artifact_sha256": artifact_sha256,
        }
        manifest_path = out / f"asha-backup-{ts}.manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return {**manifest, "archive_path": str(archive_path), "manifest_path": str(manifest_path)}
    finally:
        if os.path.exists(tmp_raw):
            os.remove(tmp_raw)


def verify_backup(target: str | Path) -> dict:
    p = Path(target)
    if str(p).endswith(".manifest.json"):
        manifest_path = p
    else:
        stem = p.name.split(".")[0]
        manifest_path = p.parent / f"{stem}.manifest.json"
    if not manifest_path.exists():
        return {"ok": False, "error": f"Manifest not found: {manifest_path}"}

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    archive_path = manifest_path.parent / manifest["file"]
    if not archive_path.exists():
        return {"ok": False, "error": f"Archive missing: {archive_path}"}

    artifact_bytes = archive_path.read_bytes()
    if hashlib.sha256(artifact_bytes).hexdigest() != manifest["artifact_sha256"]:
        return {"ok": False, "sha256_ok": False, "error": "Artifact checksum mismatch"}

    s = get_settings()
    if manifest.get("encrypted"):
        try:
            raw_bytes = _fernet_for_backup(s.secret_key).decrypt(artifact_bytes)
        except InvalidToken:
            return {"ok": False, "sha256_ok": True, "decrypted": False, "error": "Decryption failed (wrong SECRET_KEY?)"}
    else:
        raw_bytes = artifact_bytes

    if hashlib.sha256(raw_bytes).hexdigest() != manifest["raw_sha256"]:
        return {"ok": False, "sha256_ok": False, "error": "Inner archive checksum mismatch"}

    res: dict[str, object] = {
        "ok": True,
        "dialect": manifest["dialect"],
        "encrypted": bool(manifest.get("encrypted")),
        "sha256_ok": True,
    }

    if manifest["dialect"] == "sqlite":
        fd, tmp_db = tempfile.mkstemp(prefix="asha_verify_", suffix=".db")
        os.close(fd)
        try:
            Path(tmp_db).write_bytes(raw_bytes)
            eng = create_engine(f"sqlite:///{tmp_db}", connect_args={"check_same_thread": False})
            try:
                tables = set(inspect(eng).get_table_names())
                res["tables_present"] = len(tables) >= 9
                SessionTmp = sessionmaker(bind=eng)
                with SessionTmp() as db:
                    chain = audit.verify_chain(db)
                    res["audit_chain_ok"] = chain["ok"]
                    res["audit_entries"] = chain["checked"]
                    if "women" in tables:
                        res["women_count"] = db.execute(select(func.count(Woman.id))).scalar_one()
                    if "audit_log" in tables and not chain["ok"]:
                        res["ok"] = False
                if not res["tables_present"]:
                    res["ok"] = False
            finally:
                eng.dispose()
        finally:
            if os.path.exists(tmp_db):
                os.remove(tmp_db)
    elif manifest["dialect"] == "postgresql":
        has_magic = raw_bytes.startswith(b"PGDMP")
        res["pgdmp_magic_ok"] = has_magic
        if not has_magic:
            res["ok"] = False
    return res


def main():
    parser = argparse.ArgumentParser(description="ASHA Saathi encrypted backup and restore verification")
    sub = parser.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("create", help="Create a verified (optionally encrypted) backup")
    c.add_argument("--out", default="./backups", help="Output directory for backup & manifest")
    c.add_argument("--no-encrypt", action="store_true", help="Skip Fernet encryption")

    v = sub.add_parser("verify", help="Verify checksum, decrypt, and test-restore a backup")
    v.add_argument("target", help="Path to .manifest.json or backup archive")

    args = parser.parse_args()
    if args.cmd == "create":
        info = create_backup(args.out, encrypt_archive=not args.no_encrypt)
        print(json.dumps(info, indent=2))
    else:
        res = verify_backup(args.target)
        print(json.dumps(res, indent=2))
        sys.exit(0 if res.get("ok") else 1)


if __name__ == "__main__":
    main()
