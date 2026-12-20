"""Create the permanent Android signing key and store it as GitHub secrets. Run this yourself, once.

The key and password are never printed. A backup is kept on this PC: without it, a lost secret means
every phone has to uninstall the app and pair again.
"""

import argparse
import base64
import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

REPOSITORY = 'Krussedull86/TaldrisServerStudio'
ALIAS = 'serverlab'
SECRETS = ('ANDROID_KEYSTORE_BASE64', 'ANDROID_KEYSTORE_PASSWORD')
STUDIO_KEYTOOL = Path(os.getenv('ProgramFiles', 'C:/Program Files')) / 'Android/Android Studio/jbr/bin/keytool.exe'


def keytool():
    found = shutil.which('keytool') or (str(STUDIO_KEYTOOL) if STUDIO_KEYTOOL.exists() else '')
    if not found:
        raise SystemExit('keytool was not found. Install Android Studio or Java first.')
    return found


def create(folder):
    """Create a key in an empty folder and return the keystore, the password and the certificate SHA-256."""
    folder = Path(folder)
    keystore, note = folder / 'serverlab-release.p12', folder / 'password.txt'
    folder.mkdir(parents=True, exist_ok=True)
    if keystore.exists() or note.exists():
        raise SystemExit(f'A key already exists in {folder}. Nothing was changed.')
    password = secrets.token_urlsafe(32)
    note.write_text(password + '\n', encoding='utf-8')
    env = {**os.environ, 'SERVERLAB_KEY_PASSWORD': password}
    store = ['-keystore', str(keystore), '-storetype', 'PKCS12', '-storepass:env', 'SERVERLAB_KEY_PASSWORD']
    subprocess.run(
        [keytool(), '-genkeypair', '-noprompt', *store, '-alias', ALIAS, '-keyalg', 'RSA', '-keysize', '4096']
        + ['-validity', '20000', '-dname', 'CN=ServerLab'],
        env=env,
        check=True,
        capture_output=True,
    )
    listing = subprocess.run(
        [keytool(), '-J-Duser.language=en', '-list', '-v', *store, '-alias', ALIAS],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    digest = re.search(r'SHA256:\s*([0-9A-F:]+)', listing)[1].replace(':', '').lower()
    return keystore, password, digest


def existing(repository):
    """Names of the signing secrets GitHub already has. Values can never be read back."""
    listed = subprocess.run(
        ['gh', 'secret', 'list', '--repo', repository, '--json', 'name', '--jq', '.[].name'],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    return [name for name in SECRETS if name in listed]


def upload(repository, keystore, password):
    values = (base64.b64encode(Path(keystore).read_bytes()).decode(), password)
    for name, value in zip(SECRETS, values):
        # Passed on standard input, so the value never appears in a process list.
        subprocess.run(['gh', 'secret', 'set', name, '--repo', repository], input=value, text=True, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', default=REPOSITORY)
    parser.add_argument('--folder', type=Path, default=Path.home() / 'Documents/ServerLab Android key')
    parser.add_argument('--upload-backup', action='store_true', help='send the key already in the folder to GitHub')
    args = parser.parse_args()
    if not shutil.which('gh'):
        raise SystemExit('GitHub CLI (gh) was not found.')
    if args.upload_backup:
        keystore, note = args.folder / 'serverlab-release.p12', args.folder / 'password.txt'
        if not keystore.exists() or not note.exists():
            raise SystemExit(f'No complete key backup in {args.folder}.')
        upload(args.repo, keystore, note.read_text('utf-8').strip())
        print('The key from the backup is now stored in GitHub.')
        return
    present = existing(args.repo)
    if present:
        raise SystemExit('GitHub already has: ' + ', '.join(present) + '. Nothing was changed, so phones keep working.')
    keystore, password, digest = create(args.folder)
    print('Key created. Backup folder:', args.folder)
    try:
        upload(args.repo, keystore, password)
    except subprocess.CalledProcessError:
        raise SystemExit('GitHub did not accept the key. Try again with: --upload-backup')
    print('Stored in GitHub. Copy the backup folder to a safe place outside this PC, and never share it.')
    print('Certificate SHA-256 (not secret):', digest)


if __name__ == '__main__':
    sys.exit(main())
