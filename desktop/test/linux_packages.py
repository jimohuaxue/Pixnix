"""Check the actual native archives in ephemeral roots; never install onto the host."""
import json
import os
import subprocess
import tempfile
from pathlib import Path

from runtime import smoke

HERE = Path(__file__).resolve().parents[1]
OUT = HERE / 'out'
VERSION = json.loads((HERE / 'package.json').read_text())['version'] + '-1'


def run(*args):
    return subprocess.check_output(args, text=True, timeout=180).strip()


def validate(fmt):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        if fmt == 'arch':
            package = OUT / 'Pixnix-linux-x64.pkg.tar.zst'
            assert run('pacman', '-Qp', package) == f'pixnix {VERSION}'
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
        desktop = root / 'usr/share/applications/pixnix.desktop'
        run('desktop-file-validate', desktop)
        assert 'Exec=pixnix\n' in desktop.read_text()
        assert (root / 'usr/share/icons/hicolor/1024x1024/apps/pixnix.png').read_bytes() == (HERE / 'icon.png').read_bytes()
        assert (root / 'usr/share/licenses/pixnix/LICENSE').is_file()
        exe = root / 'usr/bin/pixnix'
        assert exe.resolve() == root / 'opt/pixnix/pixnix' and os.access(exe, os.X_OK)
        resources = exe.resolve().parent / 'resources'
        assert (resources / 'linux-format').read_text().strip() == fmt
        assert (resources / 'app.asar').read_bytes() == (OUT / 'linux-unpacked/resources/app.asar').read_bytes()
        smoke(resources / 'runtime')
        result = run('xvfb-run', '-a', exe, '--pixnix-smoke')
        assert f'PIXNIX_DESKTOP_OK {VERSION[:-2]} linux x64 {fmt}' in result, result
        print(fmt, VERSION, 'metadata, desktop entry, runtime, sandboxed window and update format OK')


if __name__ == '__main__':
    for kind in ('deb', 'arch'):
        validate(kind)
