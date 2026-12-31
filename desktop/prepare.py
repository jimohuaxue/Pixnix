"""Assemble a standalone, platform-native interpreter and an explicit app payload."""
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEST = HERE / 'runtime'
BUILD = HERE / '.build'
CPYTHON = '3.12.16+20261215'
TARGETS = {
    ('linux', 'x86_64'): ('x86_64-unknown-linux-gnu', '482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad'),
    ('darwin', 'x86_64'): ('x86_64-apple-darwin', 'c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995'),
    ('darwin', 'arm64'): ('aarch64-apple-darwin', '608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255'),
    ('win32', 'amd64'): ('x86_64-pc-windows-msvc', '51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da'),
}
# Only runtime libraries; keep the web lock as the source of shared versions.
MODULES = {
    'annotated-doc', 'annotated-types', 'anyio', 'beautifulsoup4', 'bibtexparser', 'certifi',
    'citeproc-py', 'citeproc-py-styles', 'click', 'espeakng-loader', 'et-xmlfile', 'fastapi',
    'h11', 'httpcore', 'httpx', 'idna', 'lxml', 'openpyxl', 'opentelemetry-api', 'packaging',
    'pillow', 'pydantic', 'pydantic-core', 'pyparsing', 'python-docx', 'python-multipart',
    'rispy', 'soupsieve', 'starlette', 'typing-extensions', 'typing-inspection', 'uvicorn',
}


def clean_scripts(scripts):
    # is_file follows links: once a CLI target goes away its alias would be
    # left dangling, which makes macOS signing fail while walking the app.
    for f in scripts.iterdir():
        if not f.name.startswith('python') and (f.is_symlink() or f.is_file()):
            f.unlink()


def assemble():
    target, expected = TARGETS[sys.platform, platform.machine().lower()]
    BUILD.mkdir(exist_ok=True)
    archive = BUILD / f'{target}.tar.gz'
    url = ('https://github.com/astral-sh/python-build-standalone/releases/download/20261215/'
           f'cpython-{CPYTHON.replace("+", "%2B")}-{target}-install_only_stripped.tar.gz')
    if not archive.exists():
        subprocess.run(['curl', '-fsSL', '--retry', '3', '--max-time', '240', url, '-o', str(archive)], check=True)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        archive.unlink()
        raise ValueError('CPython archive checksum mismatch')
    if DEST.exists():
        if DEST.is_symlink() or (DEST / 'data').exists():
            raise ValueError('Unexpected runtime directory')
        shutil.rmtree(DEST)
    DEST.mkdir()
    with tarfile.open(archive) as tar:
        tar.extractall(DEST, filter='data')
    runtime = DEST / 'python'
    binary = runtime / ('python.exe' if os.name == 'nt' else 'bin/python3.12')
    if os.name != 'nt':
        binary.chmod(0o755)
        for folder in ('share/terminfo', 'include'):
            if (runtime / folder).is_dir():
                shutil.rmtree(runtime / folder)
    lock = dict(row.split('==') for row in (ROOT/'requirements.txt').read_text().splitlines() if '==' in row)
    deps = [f'{k}=={lock[k]}' for k in sorted(MODULES)]
    # Last PyMuPDF series providing native Intel Mac wheels; no layout/ONNX model.
    deps.append('pymupdf==1.28.2')
    if os.name == 'nt':
        deps.append('colorama==0.4.6')
    subprocess.run([str(binary), '-I', '-m', 'pip', 'install', '--no-input', '--disable-pip-version-check',
                    '--no-compile', '--only-binary=:all:', '--no-binary=bibtexparser', *deps], check=True)
    subprocess.run([str(binary), '-I', '-m', 'pip', 'check'], check=True)
    # Avoid a build-specific installation prefix in generated console scripts.
    scripts = runtime / ('Scripts' if os.name == 'nt' else 'bin')
    if scripts.exists():
        clean_scripts(scripts)
    for src in [ROOT/'pixnix', ROOT/'word', ROOT/'dist']:
        if not src.is_dir() or src.is_symlink():
            raise ValueError(f'Build the web UI first: {src.name}')
        for f in src.rglob('*'):
            if f.is_symlink():
                raise ValueError('Do not ship symlinks in app code')
            if not f.is_file() or '__pycache__' in f.parts:
                continue
            if src.name == 'pixnix' and f.suffix != '.py':
                raise ValueError('Unexpected backend file')
            if f.suffix in ('.sqlite3', '.pem', '.key', '.pdf', '.gguf', '.db') or f.name in ('provider.json','preferences.json','.env'):
                raise ValueError('Unexpected data in application payload')
            out = DEST / f.relative_to(ROOT)
            out.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(f, out)
    (DEST / 'desktop').mkdir()
    shutil.copyfile(HERE/'serve.py', DEST/'desktop/serve.py')
    shutil.copyfile(ROOT/'LICENSE', DEST/'LICENSE')
    shutil.copyfile(HERE/'icon.png', DEST/'icon.png')
    print('Runtime staged for', target)


if __name__ == '__main__':
    assemble()
