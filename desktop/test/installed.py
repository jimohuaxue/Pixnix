"""Install and launch a native package on a disposable GitHub-hosted runner."""
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

from runtime import smoke

OUT = Path(__file__).resolve().parents[1] / 'out'


def run(*args, **kwargs):
    subprocess.run([str(a) for a in args], check=True, timeout=240, **kwargs)


def validate():
    if os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('RUNNER_ENVIRONMENT') != 'github-hosted':
        raise SystemExit('Only install in disposable GitHub-hosted runners')
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if os.name == 'nt':
            install = folder / 'Pixnix'
            run(OUT / 'Pixnix-windows-x64.exe', '/S', '/D=' + str(install))
            runtime = install / 'resources/runtime'
            launch = [install / 'Pixnix.exe']
        elif sys.platform == 'darwin':
            arch = 'arm64' if platform.machine() == 'arm64' else 'x64'
            run('sudo', 'installer', '-pkg', OUT / f'Pixnix-mac-{arch}.pkg', '-target', '/')
            install = Path('/Applications/Pixnix.app')
            run('codesign', '--verify', '--deep', '--strict', install)
            runtime = install / 'Contents/Resources/runtime'
            launch = [install / 'Contents/MacOS/Pixnix']
        else:
            image = OUT / 'Pixnix-linux-x64.AppImage'
            image.chmod(0o755)
            run(image, '--appimage-extract', cwd=folder, stdout=subprocess.DEVNULL)
            install = folder / 'squashfs-root'
            runtime = install / 'resources/runtime'
            launch = ['xvfb-run', '-a', install/'AppRun']
        smoke(runtime)
        run(*launch, '--pixnix-smoke')
        print('Installed desktop window and manual update controls OK', flush=True)


if __name__ == '__main__':
    validate()
