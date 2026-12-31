import hashlib
import sqlite3

import pytest
from fastapi.testclient import TestClient

from pixnix.app import create_app


@pytest.fixture
def library(tmp_path):
    with TestClient(
        create_app(tmp_path / "library"),
        base_url="http://localhost:7331",
        headers={"X-Pixnix": "1"},
    ) as c:
        p = c.post(
            "/api/files",
            files={"file": ("study.txt", b"An experiment")},
            data={"collection": "Research/Chips", "tags": "tag"},
        ).json()
        c.post(
            "/api/docs/" + p["docs"][0]["id"] + "/notes",
            json={"block": "b-1", "text": "To reproduce"},
        ).raise_for_status()
        c.post("/api/collections", json={"path": "空分类"}).raise_for_status()
        yield c


def test_local_backup_verified_and_recoverable(library, tmp_path):
    c = library
    folder = tmp_path / "同步盘"
    folder.mkdir()
    target = {"kind": "local", "path": str(folder)}
    for _ in range(2):
        result = c.post("/api/backups", json=target).raise_for_status().json()
        saved = folder / result["name"]
        assert result["sha256"] == hashlib.sha256(saved.read_bytes()).hexdigest()
        assert result["size"] == saved.stat().st_size
        with sqlite3.connect(saved) as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert db.execute("SELECT count(*) FROM notes").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM collections").fetchone()[0] == 3
            assert db.execute("SELECT raw FROM docs").fetchone()[0] == b"An experiment"
    assert len(list(folder.glob("*.sqlite3"))) == 2
    assert c.post("/api/backups", json={**target, "path": "relative"}).is_error
    assert c.post(
        "/api/backups", json={**target, "path": str(tmp_path / "library")}
    ).is_error
    assert c.post(
        "/api/backups", json={"kind": "remote", "remote": ":local", "path": "/tmp"}
    ).is_error


def test_remote_destinations_protect_credentials_and_paths(library):
    invalid = [
        {
            "kind": "sftp",
            "host": "example.org",
            "user": "example",
            "secret": "dummy",
            "path": "backup",
        },
        {
            "kind": "smb",
            "host": "example.org",
            "user": "example",
            "secret": "dummy",
            "path": "../profile",
        },
        {"kind": "webdav", "url": "https://user:***@host.invalid", "path": "test"},
        {"kind": "remote", "remote": "remote,config=x", "path": "test"},
        {"kind": "s3", "url": "https://example.org", "path": "", "secret": "dummy"},
    ]
    for obj in invalid:
        r = library.post("/api/backups", json=obj)
        assert r.status_code in (400, 422) and "dummy" not in r.text
    assert "dummy" not in library.get("/api/backups").text


@pytest.mark.parametrize("protocol", ["webdav", "sftp", "s3", "remote"])
def test_loopback_backup(library, tmp_path, protocol):
    import os
    import secrets
    import shutil
    import socket
    import subprocess
    import time

    from pixnix.backups import program

    binary = program()
    if not binary:
        pytest.skip("install rclone first")
    root = tmp_path / "storage"
    root.mkdir()
    (root / "papers").mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    addr = f"127.0.0.1:{port}"
    home = tmp_path / "library"
    kind = "webdav" if protocol == "remote" else protocol
    args = [
        binary,
        "--config",
        os.devnull,
        "--cache-dir",
        str(tmp_path / "cache"),
        "serve",
        kind,
        str(root),
        "--addr",
        addr,
    ]
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    target = {"kind": protocol, "path": "papers/中文备份"}
    if protocol == "sftp":
        if not shutil.which("ssh-keygen"):
            pytest.skip("needs ssh-keygen")
        server_key = tmp_path / "test-host"
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(server_key)],
            check=True,
        )
        public = server_key.with_suffix(".pub").read_text().split()[:2]
        (home / "known_hosts").write_text(
            f"[127.0.0.1]:{port} " + " ".join(public) + "\n"
        )
        args += ["--key", str(server_key), "--user", "test"]
        env["RCLONE_PASS"] = secrets.token_hex(16)
        target.update(
            host="127.0.0.1", port=port, user="test", secret=env["RCLONE_PASS"]
        )
    elif protocol == "remote":
        (home / "rclone.conf").write_text(
            f"[Demo]\ntype = webdav\nurl = http://{addr}/\nvendor = other\n"
        )
        target["remote"] = "Demo"
        assert library.get("/api/backups").json()["remotes"] == [
            {"name": "Demo", "type": "webdav"}
        ]
    else:
        target.update(url="http://" + addr, allowHttp=True)
        if kind == "s3":
            token = secrets.token_hex(14)
            env["RCLONE_AUTH_KEY"] = f'"example,{token}"'
            target.update(user="example", secret=token)
    server = subprocess.Popen(
        args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
    )
    try:
        for _ in range(100):
            if server.poll() is not None:
                pytest.fail("local storage did not start")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                    break
            except OSError:
                time.sleep(0.05)
        response = library.post("/api/backups", json=target)
        assert response.status_code == 200, response.text
        result = response.json()
        copy = root / "papers" / "中文备份" / result["name"]
        assert hashlib.sha256(copy.read_bytes()).hexdigest() == result["sha256"]
        with sqlite3.connect(copy) as db:
            assert db.execute("SELECT count(*) FROM collections").fetchone()[0] == 3
    finally:
        server.terminate()
        server.wait(timeout=8)
