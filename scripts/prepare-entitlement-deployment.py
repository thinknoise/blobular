#!/usr/bin/env python3
"""Prepare an API-only deployment; never reads config.php or contacts a server."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
files = {f'api/{p.relative_to(root / "public/api")}': p
         for p in (root / 'public/api').rglob('*.php')
         if p.name != 'config.example.php' and not p.name.lower().startswith(('config.php', '.config.php'))}
files['api/.htaccess'] = root / 'public/api/.htaccess'
for name in ['configure-entitlements.php', 'manage-entitlements.php', 'verify-launch-entitlements.sql']:
    files[f'private-tools/{name}'] = root / 'scripts' / name
files['DEPLOYMENT.md'] = root / 'docs/ENTITLEMENT_ROLLOUT.md'
manifest = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in sorted(files.items())}
artifact = args.output / 'blobular-entitlements.zip'
with zipfile.ZipFile(artifact, 'w', zipfile.ZIP_DEFLATED) as archive:
    for name, path in sorted(files.items()):
        info = zipfile.ZipInfo(name, date_time=(2026, 12, 3, 0, 0, 0))
        info.external_attr = (0o644 if name.startswith('api/') else 0o600) << 16
        archive.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    archive.writestr('SHA256.json', json.dumps(manifest, indent=2) + '\n')
(args.output / 'SHA256.json').write_text(json.dumps(manifest, indent=2) + '\n')
print(json.dumps({'artifact': str(artifact), 'sha256': hashlib.sha256(artifact.read_bytes()).hexdigest(), 'files': len(files)}))
