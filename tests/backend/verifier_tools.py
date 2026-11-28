#!/usr/bin/env python3
"""Credential installer tests: generated fixture key, private temp files, mocked AWS."""
import contextlib,io,json,os,pathlib,runpy,subprocess,sys,tempfile,unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[2]
class InstallerTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.directory=pathlib.Path(self.temp.name);self.directory.chmod(0o700)
  self.key=self.directory/'fixture.p8'
  self.key.write_text(subprocess.check_output(['node','-e',"console.log(require('node:crypto').generateKeyPairSync('ec',{namedCurve:'prime256v1'}).privateKey.export({type:'pkcs8',format:'pem'}))"],text=True));self.key.chmod(0o600)
  self.output=self.directory/'php-token';self.calls=[];self.payload=None
 def install(self,existing=None,fail=False):
  original=subprocess.run
  def run(args,**kw):
   if args[0]!='aws':return original(args,**kw)
   self.calls.append(args)
   if 'get-secret-value' in args:return subprocess.CompletedProcess(args,0,json.dumps({'SecretString':json.dumps(existing or {'configured':False})}), '')
   self.payload=json.loads(kw['input'])
   return subprocess.CompletedProcess(args,1 if fail else 0,'{}','fixture denied' if fail else '')
  text=io.StringIO()
  with patch.object(sys,'argv',['installer','--app-id','6828170853','--php-secret-file',str(self.output)]),patch('getpass.getpass',side_effect=['aa71b495-6dcb-423f-8916-0deef17542e9','ABCDEFGHIJ']),patch('builtins.input',side_effect=[str(self.key),'UPDATE']),patch('subprocess.run',side_effect=run),contextlib.redirect_stdout(text):
   runpy.run_path(str(ROOT/'scripts/install-apple-verifier-secret.py'),run_name='__main__')
  return text.getvalue()
 def test_install_uses_stdin_private_file_and_no_secret_output(self):
  text=self.install()
  self.assertEqual(self.payload['appAppleId'],6828170853)
  self.assertEqual(self.payload['privateKey'],self.key.read_text())
  self.assertEqual(self.output.stat().st_mode & 0o777,0o600)
  self.assertEqual(self.output.read_text().strip(),self.payload['verifierSecret'])
  self.assertNotIn(self.payload['verifierSecret'],text+str(self.calls))
  self.assertNotIn('BEGIN PRIVATE KEY',text+str(self.calls))
  self.assertIn('file:///dev/stdin',self.calls[-1])
 def test_update_preserves_php_bearer(self):
  self.install(existing={'verifierSecret':'f'*64})
  self.assertEqual(self.payload['verifierSecret'],'f'*64)
 def test_aws_failure_removes_new_local_token(self):
  with self.assertRaises(SystemExit):self.install(fail=True)
  self.assertFalse(self.output.exists())
 def test_existing_output_never_overwritten(self):
  self.output.write_text('keep')
  with self.assertRaises(SystemExit):self.install()
  self.assertEqual(self.output.read_text(),'keep');self.assertEqual(self.calls,[])
 def test_insecure_key_permissions_rejected(self):
  self.key.chmod(0o644)
  with self.assertRaises(SystemExit):self.install()
  self.assertEqual(self.calls,[]);self.assertFalse(self.output.exists())
 def test_unrecognized_secret_refused(self):
  with self.assertRaises(SystemExit):self.install(existing={'unrecognized':'data'})
  self.assertFalse(self.output.exists());self.assertEqual(len(self.calls),1)
if __name__=='__main__':unittest.main(verbosity=2)
