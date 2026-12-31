"""Check native archives in ephemeral roots, or at the package path on hosted CI."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from runtime import smoke

HERE = Path(__file__).resolve().parents[1]
OUT = HERE / 'out'
VERSION = json.loads((HERE / 'package.json').read_text())['version'] + '-1'


def run(*args):
    return subprocess.check_output(args, text=True, timeout=180).strip()


def validate(fmt, installed=False):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        if fmt == 'arch':
            package = OUT / 'Pixnix-linux-x64.pkg.tar.zst'
            # Even -Qp initializes libalpm. Ubuntu runners have no writable system database.
            db = root / 'pacman-db'
            db.mkdir()
            assert run('pacman', '--dbpath', db, '-Qp', package) == f'pixnix {VERSION}'
            run('zstd', '-tq', package)
            meta = run('bsdtar', '-xOf', package, '.PKGINFO')
            assert 'arch = x86_64' in meta and 'depend = gtk3' in meta
            run('bsdtar', '-xf', package, '-C', root)
            assert (root / '.MTREE').is_file()
        else:
            package = OUT / 'Pixnix-linux-x64.deb'
            for field, expected in [('Package', 'pixnix'), ('Architecture', 'amd64'), ('Version', VERSION)]:
                assert run('dpkg-deb', '-f', package, field) == expected
            assert 'libgtk-3' in run('dpkg-deb', '-f', package, 'Depends')
            run('dpkg-deb', '-x', package, root)
            run('dpkg-deb', '-e', package, root / 'DEBIAN')
            for hook in ('postinst', 'prerm'):
                assert os.access(root / 'DEBIAN' / hook, os.X_OK), hook
                run('sh', '-n', root / 'DEBIAN' / hook)
        desktop = root / 'usr/share/applications/pixnix.desktop'
        run('desktop-file-validate', desktop)
        assert 'Exec=pixnix\n' in desktop.read_text()
        assert (root / 'usr/share/icons/hicolor/1024x1024/apps/pixnix.png').read_bytes() == (HERE / 'icon.png').read_bytes()
        assert (root / 'usr/share/licenses/pixnix/LICENSE').is_file()
        exe = root / 'usr/bin/pixnix'
        assert exe.resolve() == root / 'opt/pixnix/pixnix' and os.access(exe, os.X_OK)
        resources = exe.resolve().parent / 'resources'
        policy = resources / 'pixnix.apparmor'
        if fmt == 'deb':
            assert policy.read_bytes() == (HERE / 'linux/pixnix.apparmor').read_bytes()
        else:
            assert not policy.exists()
        assert (resources / 'linux-format').read_text().strip() == fmt
        assert (resources / 'app.asar').read_bytes() == (OUT / 'linux-unpacked/resources/app.asar').read_bytes()
        if installed:
            # AppArmor matches the installed path, not a temporary extraction.
            exe = Path('/usr/bin/pixnix')
            assert exe.resolve() == Path('/opt/pixnix/pixnix')
            run('diff', '-qr', root / 'opt/pixnix', '/opt/pixnix')
        smoke(exe.resolve().parent / 'resources/runtime')
        result = run('xvfb-run', '-a', exe, '--enable-logging=stderr', '--pixnix-smoke')
        assert f'PIXNIX_DESKTOP_OK {VERSION[:-2]} linux x64 {fmt}' in result, result
        print(fmt, VERSION, 'metadata, desktop entry, runtime, sandboxed window and update format OK')


if __name__ == '__main__':
    if len(sys.argv) == 1:
        for kind in ('deb', 'arch'):
            validate(kind)
    elif sys.argv[1:] in (['--installed', 'deb'], ['--installed', 'arch']):
        validate(sys.argv[2], installed=True)
    else:
        raise SystemExit('usage: linux_packages.py [--installed deb|arch]')
