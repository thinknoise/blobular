#!/usr/bin/env python3
"""Prepare an API-only deployment; never reads config.php or contacts a server."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import zipfile

RUNTIME_API_FILES = (
    '.htaccess', '_account_deletion.php', '_bootstrap.php', '_entitlements.php',
    '_s3.php', '_sessions.php', '_sounds.php', 'account-deletion.php',
    'app-store-notifications.php', 'create-user.php', 'login-user.php',
    'logout.php', 'logout/index.php', 'me.php', 'me/index.php',
    'reset-password.php', 'sound.php', 'sounds.php', 'subscription.php',
)
PRIVATE_TOOLS = (
    'configure-entitlements.php', 'entitlement-files.php',
    'manage-entitlements.php', 'verify-launch-entitlements.sql',
)


def regular_bytes(root, path):
    """Only allow regular files; reject symlink components before any read."""
    current = root
    for component in path.relative_to(root).parts:
        current = current / component
        if current.is_symlink():
            raise ValueError('Symlinks are not allowed in deployment inputs')
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError('Deployment input must be a regular file')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError('Deployment input must be a regular file')
        return source.read()


def prepare(root, output):
    root = root.resolve()
    files = {f'api/{name}': root / 'public/api' / name for name in RUNTIME_API_FILES}
    files.update({f'private-tools/{name}': root / 'scripts' / name for name in PRIVATE_TOOLS})
    files['DEPLOYMENT.md'] = root / 'docs/ENTITLEMENT_ROLLOUT.md'
    payloads = {name: regular_bytes(root, path) for name, path in sorted(files.items())}
    manifest = {name: hashlib.sha256(data).hexdigest() for name, data in payloads.items()}
    output.mkdir(parents=True, exist_ok=True)
    artifact = output / 'blobular-entitlements.zip'
    with zipfile.ZipFile(artifact, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in payloads.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 3, 0, 0, 0))
            info.external_attr = (0o644 if name.startswith('api/') else 0o600) << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr('SHA256.json', json.dumps(manifest, indent=2) + '\n')
    (output / 'SHA256.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return {'artifact': str(artifact), 'sha256': hashlib.sha256(artifact.read_bytes()).hexdigest(), 'files': len(files)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(Path(__file__).resolve().parents[1], args.output)))
