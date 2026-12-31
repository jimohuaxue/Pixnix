"""One-way SQLite snapshots. No provider config or credentials in the archive."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import BaseModel, Field, SecretStr

from .store import uid

BINARY = Path(__file__).resolve().parents[1] / ".tools/rclone"


class Destination(BaseModel):
    kind: Literal["local", "smb", "sftp", "webdav", "s3", "remote"]
    path: str = Field("", max_length=1600)
    host: str = ""
    port: int | None = Field(None, ge=1, le=65535)
    url: str = ""
    user: str = ""
    secret: SecretStr = SecretStr("")
    domain: str = ""
    vendor: Literal[
        "other",
        "nextcloud",
        "owncloud",
        "rclone",
        "sharepoint",
        "infinitescale",
        "fastmail",
    ] = "other"
    region: str = ""
    remote: str = ""
    allowHttp: bool = False


def snapshot(shelf, path):
    target = sqlite3.connect(path)
    try:
        with shelf.db() as db:
            db.backup(target)
        if target.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("快照完整性检查未通过，已取消发送。")
    finally:
        target.close()


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def program():
    return str(BINARY) if BINARY.is_file() else shutil.which("rclone")


def invoke(home, args, *, config=False, extra=None, stdin=b"", timeout=600):
    binary = program()
    if not binary:
        raise ValueError("未安装 rclone，请在项目目录执行 bash setup-backup.sh")
    conf = str(home / "rclone.conf") if config else os.devnull
    env = {
        k: os.environ[k]
        for k in ("HOME", "PATH", "TMPDIR", "LANG", "SSH_AUTH_SOCK", "SSL_CERT_FILE")
        if k in os.environ
    }
    env.update(extra or {})
    try:
        result = subprocess.run(
            [
                binary,
                "--config",
                conf,
                "--cache-dir",
                str(home / "rclone-cache"),
                "--retries",
                "1",
                "--low-level-retries",
                "2",
                "--contimeout",
                "12s",
                "--timeout",
                "60s",
                *args,
            ],
            env=env,
            input=stdin,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("备份传输超时或程序无法启动，请检查连接及 rclone。") from exc
    if result.returncode:
        # Never return provider logs, which can include signed links or credentials.
        error = result.stderr.lower()
        if b"knownhosts" in error or b"host key" in error:
            raise ValueError("SFTP 主机身份未验证，请先确认本机 known_hosts 记录。")
        if any(
            word in error
            for word in (b"401", b"403", b"denied", b"authenticate", b"logon_failure")
        ):
            raise ValueError("备份端拒绝访问，请检查账号和目标目录的读写权限。")
        raise ValueError(
            f"备份传输未完成（rclone {result.returncode}），请检查地址、路径及权限。"
        )
    return result.stdout


def remotes(home):
    if not (home / "rclone.conf").is_file() or not program():
        return []
    entries = json.loads(
        invoke(home, ["listremotes", "--json"], config=True, timeout=12)
    )
    return [
        {"name": r["name"], "type": r["type"]}
        for r in entries
        if re.fullmatch(r"[\w .-]+", r["name"]) and r["type"] != "local"
    ]


def remote_target(home, d):
    path = d.path.strip().rstrip("/")
    if (
        not path
        or "\\" in path
        or ":" in path
        or not path.isprintable()
        or any(p in ("", ".", "..") for p in path.lstrip("/").split("/"))
    ):
        raise ValueError("请填写有效的目标目录，SMB 以共享名开头，S3 以存储桶名开头。")
    if d.kind == "remote":
        if d.remote not in {r["name"] for r in remotes(home)}:
            raise ValueError("请先在 Pixnix 的 rclone.conf 中配置网盘。")
        return d.remote + ":" + path, {}
    if d.kind != "sftp":
        path = path.lstrip("/")
    secret = d.secret.get_secret_value()
    if any(ch in secret for ch in "\n\r\x00"):
        raise ValueError("凭据不能包含换行符或空字符。")
    options = {"TYPE": d.kind}
    if d.kind in ("webdav", "s3"):
        url = urlsplit(d.url)
        if (
            not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or (url.scheme != "https" and not (url.scheme == "http" and d.allowHttp))
        ):
            raise ValueError("请填写不含凭据的 HTTPS 服务地址，使用 HTTP 需确认风险。")
        if d.kind == "webdav":
            options.update(URL=d.url, VENDOR=d.vendor)
        else:
            if not d.user or not secret:
                raise ValueError("请填写 S3 Access Key 和 Secret Key。")
            options.update(
                PROVIDER="Other",
                ENDPOINT=d.url,
                REGION=d.region or "us-east-1",
                ACCESS_KEY_ID=d.user,
                SECRET_ACCESS_KEY=secret,
                NO_CHECK_BUCKET="true",
                FORCE_PATH_STYLE="true",
            )
    else:
        if not re.fullmatch(r"[a-zA-Z0-9._:-]+", d.host) or not d.user:
            raise ValueError("请填写主机名或 IP 和用户名。")
        options.update(
            HOST=d.host, PORT=str(d.port or (22 if d.kind == "sftp" else 445))
        )
        if d.kind == "sftp":
            known = home / "known_hosts"
            if not known.is_file():
                known = Path.home() / ".ssh/known_hosts"
            if not known.is_file() or not secret:
                raise ValueError(
                    "请先核实 SFTP 主机并准备 known_hosts，密钥登录可通过已配置的网盘连接。"
                )
            options.update(
                KNOWN_HOSTS_FILE=str(known), SHELL_TYPE="none", DISABLE_HASHCHECK="true"
            )
        else:
            options.update(DOMAIN=d.domain or "WORKGROUP")
    if d.kind != "s3":
        options["USER"] = d.user
        if secret:
            options["PASS"] = (
                invoke(home, ["obscure", "-"], stdin=secret.encode(), timeout=10)
                .decode()
                .strip()
            )
    return "pixdest:" + path, {
        "RCLONE_CONFIG_PIXDEST_" + k: v for k, v in options.items()
    }


def transfer(shelf, d):
    name = datetime.now(UTC).strftime("Pixnix-%Y%m%d-%H%M%SZ-") + uid() + ".sqlite3"
    if d.kind == "local":
        folder = Path(d.path).expanduser()
        if (
            not folder.is_absolute()
            or not folder.is_dir()
            or folder.resolve().is_relative_to(shelf.home.resolve())
            or folder.resolve().is_relative_to(shelf.profile.resolve())
        ):
            raise ValueError("请选择已存在的绝对目录，不能放在当前文献库数据目录中。")
    else:
        remote, env = remote_target(shelf.profile, d)
    with tempfile.TemporaryDirectory(dir=shelf.home) as tmp:
        source = Path(tmp) / name
        snapshot(shelf, source)
        expected = digest(source)
        if d.kind == "local":
            copy = folder / name
            with tempfile.NamedTemporaryFile(
                dir=folder, delete=False, prefix=".pixnix-"
            ) as f:
                partial = Path(f.name)
                try:
                    with source.open("rb") as stream:
                        shutil.copyfileobj(stream, f)
                    f.flush()
                    os.fsync(f.fileno())
                    f.close()
                    partial.rename(copy)
                finally:
                    partial.unlink(missing_ok=True)
        else:
            destination = remote + "/" + name
            # Some SMB servers reject a stat on a file that does not exist yet.
            # Upload one UUID-named file to its directory and verify it by name.
            upload = (
                ["copy", str(source), remote, "--no-check-dest"]
                if d.kind == "smb"
                else [
                    "copyto",
                    str(source),
                    destination,
                    "--immutable",
                    "--no-traverse",
                ]
            )
            invoke(
                shelf.profile,
                upload,
                config=d.kind == "remote",
                extra=env,
            )
            copy = Path(tmp) / "check.sqlite3"
            invoke(
                shelf.profile,
                ["copyto", destination, str(copy), "--no-traverse"],
                config=d.kind == "remote",
                extra=env,
            )
        if not copy.is_file() or expected != digest(copy):
            raise ValueError("备份回读校验失败，请勿依赖这份副本。")
        return {"name": name, "size": source.stat().st_size, "sha256": expected}


def routes(app, shelf):
    lock = threading.Lock()

    @app.get("/api/backups")
    def options():
        return {"available": bool(program()), "remotes": remotes(shelf.profile)}

    @app.post("/api/backups")
    def run(item: Destination):
        if not lock.acquire(blocking=False):
            raise HTTPException(409, "已有备份正在进行中。")
        try:
            return transfer(shelf, item)
        except (OSError, sqlite3.Error) as exc:
            raise ValueError("无法写入或校验备份，请检查目录权限和剩余空间。") from exc
        finally:
            lock.release()
