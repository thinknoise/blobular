#!/usr/bin/env python3
"""Targeted packaging and private-file protections; no production credentials."""
import sys
sys.dont_write_bytecode = True
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('entitlement_package', ROOT/'scripts/prepare-entitlement-deployment.py')
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


class DeploymentProtections(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='blobular-review-deployment-')
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for name in package.RUNTIME_API_FILES:
            path = self.root/'public/api'/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('runtime fixture')
        for name in package.PRIVATE_TOOLS:
            path = self.root/'scripts'/name
            path.parent.mkdir(exist_ok=True)
            path.write_text('private fixture')
        path = self.root/'docs/ENTITLEMENT_ROLLOUT.md'
        path.parent.mkdir()
        path.write_text('deployment fixture')

    def test_only_explicit_runtime_files_are_packaged(self):
        (self.root/'public/api/config.old.php').write_text('PRIVATE_SENTINEL')
        (self.root/'public/api/untracked.php').write_text('UNTRACKED_SENTINEL')
        result = package.prepare(self.root,self.root/'output')
        with zipfile.ZipFile(result['artifact']) as archive:
            self.assertNotIn('api/config.old.php',archive.namelist())
            self.assertNotIn('api/untracked.php',archive.namelist())
            manifest=json.loads(archive.read('SHA256.json'))
            import hashlib
            for name,digest in manifest.items():
                self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(),digest)

    def test_symlink_input_is_rejected_before_reading(self):
        source=self.root/'public/api/_s3.php'
        source.unlink()
        source.symlink_to(self.root/'public/api/config.php')
        (self.root/'public/api/config.php').write_text('PRIVATE_SENTINEL')
        with self.assertRaises(ValueError): package.prepare(self.root,self.root/'output')
        self.assertFalse((self.root/'output/blobular-entitlements.zip').exists())

    def test_symlink_directory_is_rejected(self):
        source=self.root/'public/api/me'
        (source/'index.php').unlink(); source.rmdir()
        target=self.root/'outside'; target.mkdir(); (target/'index.php').write_text('private')
        source.symlink_to(target,target_is_directory=True)
        with self.assertRaises(ValueError): package.prepare(self.root,self.root/'output')

    def test_secret_write_aborts_before_content_when_chmod_fails(self):
        path=self.root/'protected'
        code='require $argv[1]; umask(0000); try { rolloutWriteProtectedFile($argv[2],"PRIVATE_SENTINEL"); exit(2); } catch (Throwable $e) { echo json_encode([filesize($argv[2]),fileperms($argv[2]) & 0777,umask()]); }'
        result=subprocess.run(['php','-d','disable_functions=chmod','-r',code,str(ROOT/'scripts/entitlement-files.php'),str(path)],capture_output=True,text=True,check=True)
        self.assertEqual(json.loads(result.stdout),[0,0o600,0])
        self.assertEqual(path.read_bytes(),b'')

    def test_metadata_mismatch_prevents_publication(self):
        path=self.root/'staged'; path.write_text('staged fixture')
        code='require $argv[1]; $s=stat($argv[2]); $s["gid"]=-1; try { rolloutPreserveMetadata($argv[2],$s); exit(2); } catch (Throwable $e) { echo "refused"; }'
        result=subprocess.run(['php','-r',code,str(ROOT/'scripts/entitlement-files.php'),str(path)],capture_output=True,text=True,check=True)
        self.assertEqual(result.stdout,'refused')


if __name__ == '__main__': unittest.main(verbosity=2)
