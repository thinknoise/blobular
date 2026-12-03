#!/usr/bin/env python3
"""Authenticated subscription/save HTTP contracts, only disposable fixture data."""
import sys
sys.dont_write_bytecode = True
import sqlite3
import subprocess
import json
from pathlib import Path
import unittest
from sounds_http import SoundHTTPTests

class EntitlementHTTPTests(SoundHTTPTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with sqlite3.connect(cls.database) as db:
            db.executescript('''
            CREATE TABLE fixture_users_billing (user_id INTEGER PRIMARY KEY,app_account_token TEXT UNIQUE,created_at INTEGER);
            CREATE TABLE fixture_users_comp (user_id INTEGER PRIMARY KEY,granted_at INTEGER,revoked_at INTEGER);
            CREATE TABLE fixture_users_subs (environment TEXT,original_id TEXT,user_id INTEGER,transaction_id TEXT,product_id TEXT,expires_at INTEGER,revoked_at INTEGER,will_renew INTEGER,status TEXT,signed_at INTEGER,verified_until INTEGER,snapshot_hash TEXT,PRIMARY KEY(environment,original_id));
            CREATE TABLE fixture_users_iap_log (event_hash TEXT PRIMARY KEY,environment TEXT,transaction_id TEXT,original_id TEXT,user_id INTEGER,processed_at INTEGER);
            CREATE TABLE fixture_users_ent_log (id INTEGER PRIMARY KEY,user_id INTEGER,action TEXT,actor TEXT,reason TEXT,recorded_at INTEGER);
            ''')
    def setUp(self):
        super().setUp()
        with sqlite3.connect(self.database) as db:
            for suffix in ('comp','subs','billing','iap_log','ent_log'):
                db.execute('DELETE FROM fixture_users_'+suffix)
        config=self.base_config.replace('return [', "return ['cloud_authorization_mode'=>'entitlements',",1)
        (self.api/'config.php').write_text(config)
    def grant(self):
        with sqlite3.connect(self.database) as db:
            db.execute('INSERT INTO fixture_users_comp VALUES (1,1,NULL)')
    def revoke(self):
        with sqlite3.connect(self.database) as db:
            db.execute('UPDATE fixture_users_comp SET revoked_at=1')
    def test_subscription_requires_auth_and_does_not_trust_flags(self):
        for method,data in [('GET',None),('POST',{'transactionId':'101'})]:
            self.assertEqual(self.request('subscription.php',method,data)[0],401)
        token=self.login()['sessionToken']
        status,body,headers=self.request('subscription.php',token=token)
        self.assertEqual(status,200); self.assertFalse(body['subscription']['active'])
        self.assertEqual(headers['Cache-Control'],'no-store')
        account_token=body['appAccountToken']
        self.assertEqual(self.request('subscription.php',token=token)[1]['appAccountToken'],account_token)
        for data in ({'isSubscriber':True},{'transactionId':'101','active':True},{'transactionId':'not-an-id'}):
            self.assertEqual(self.request('subscription.php','POST',data,token)[0],400)
        self.assertEqual(self.request('subscription.php','POST',{'transactionId':'101'},token)[0],503)
        self.assertFalse(self.request('subscription.php',token=token)[1]['subscription']['active'])
    def test_free_denied_comp_allowed_revoked_cannot_finalize(self):
        token=self.login()['sessionToken']
        self.assertEqual(self.request('sounds.php','POST',self.input,token)[0],403)
        self.grant()
        self.assertTrue(self.request('subscription.php',token=token)[1]['subscription']['active'])
        record=self.begin_upload(token); self.put_fixture(record); self.revoke()
        self.assertEqual(self.request('sound.php?id='+record,'POST',{},token)[0],403)
        self.assertEqual(self.request('sounds.php',token=token)[1]['sounds'],[])
    def test_expired_subscriber_keeps_recordings(self):
        token=self.login()['sessionToken']; self.grant(); record=self.complete_upload(token); self.revoke()
        self.assertEqual(len(self.request('sounds.php',token=token)[1]['sounds']),1)
        self.assertEqual(self.request('sound.php?id='+record,token=token)[0],200)
        self.assertEqual(self.request('sound.php?id='+record,'DELETE',token=token)[0],200)
        self.assertEqual(self.request('sounds.php',token=token)[1]['sounds'],[])
    def test_private_cli_is_dry_run_by_default_and_audits_only_matching_account(self):
        source=(Path(__file__).resolve().parents[2]/'scripts/manage-entitlements.php').read_text()
        script=self.directory/'manage-entitlements.php'
        script.write_text(source.replace("dirname(__DIR__) . '/public/api'", "__DIR__ . '/api'"))
        # The copied bootstrap connects only to this suite's disposable SQLite DB.
        import os
        environment={**os.environ,'BLOBULAR_TEST_DATABASE':str(self.database)}
        arguments=['php',str(script),'--action=grant','--user-id=1','--expected-email=one@example.com','--actor=fixture','--reason=fixture grant']
        preview=subprocess.run(arguments,env=environment,capture_output=True,text=True,check=True)
        self.assertTrue(json.loads(preview.stdout)['dryRun'])
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM fixture_users_comp').fetchone()[0],0)
        applied=subprocess.run([*arguments,'--apply'],env=environment,capture_output=True,text=True,check=True)
        self.assertTrue(json.loads(applied.stdout)['applied'])
        wrong=[arg if arg!='--expected-email=one@example.com' else '--expected-email=wrong@example.com' for arg in arguments]
        self.assertEqual(subprocess.run([*wrong,'--apply'],env=environment,capture_output=True).returncode,1)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute('SELECT user_id,actor,reason FROM fixture_users_ent_log').fetchall(),[(1,'fixture','fixture grant')])
            self.assertEqual(db.execute('SELECT user_id,revoked_at FROM fixture_users_comp').fetchall(),[(1,None)])
    def test_launch_grants_verify_both_existing_accounts_before_writing(self):
        source=(Path(__file__).resolve().parents[2]/'scripts/manage-entitlements.php').read_text()
        script=self.directory/'manage-launch.php'
        script.write_text(source.replace("dirname(__DIR__) . '/public/api'", "__DIR__ . '/api'"))
        import os
        environment={**os.environ,'BLOBULAR_TEST_DATABASE':str(self.database)}
        arguments=['php',str(script),'--action=grant','--launch-accounts','--actor=fixture','--reason=owner-approved launch']
        with sqlite3.connect(self.database) as db:
            # Disposable existing-account fixtures, not a production registration.
            db.execute('INSERT INTO fixture_users (id,username,password_hash) VALUES (5,?,?)',('dirtytuba@gmail.com','unused fixture hash'))
            db.execute('INSERT INTO fixture_users (id,username,password_hash) VALUES (6,?,?)',('wrong@example.invalid','unused fixture hash'))
        try:
            failed=subprocess.run([*arguments,'--apply'],env=environment,capture_output=True,text=True)
            self.assertEqual(failed.returncode,1)
            with sqlite3.connect(self.database) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM fixture_users_comp').fetchone()[0],0)
                self.assertEqual(db.execute('SELECT COUNT(*) FROM fixture_users_ent_log').fetchone()[0],0)
                db.execute('UPDATE fixture_users SET username=? WHERE id=6',('blobular-api-test-2b7f0ec7d7ff@example.com',))
            preview=subprocess.run(arguments,env=environment,capture_output=True,text=True,check=True)
            self.assertEqual([a['id'] for a in json.loads(preview.stdout)['accounts']],[5,6])
            with sqlite3.connect(self.database) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM fixture_users_comp').fetchone()[0],0)
            for _ in range(2):
                subprocess.run([*arguments,'--apply'],env=environment,capture_output=True,text=True,check=True)
            with sqlite3.connect(self.database) as db:
                self.assertEqual(db.execute('SELECT user_id,revoked_at FROM fixture_users_comp ORDER BY user_id').fetchall(),[(5,None),(6,None)])
                self.assertEqual(db.execute('SELECT COUNT(*) FROM fixture_users_ent_log').fetchone()[0],4)
                self.assertEqual(db.execute('SELECT COUNT(*) FROM fixture_users').fetchone()[0],4)
        finally:
            with sqlite3.connect(self.database) as db:
                for suffix in ('comp','ent_log'):db.execute('DELETE FROM fixture_users_'+suffix+' WHERE user_id IN (5,6)')
                db.execute('DELETE FROM fixture_users WHERE id IN (5,6)')
    def test_comp_status_and_upload_ignore_broken_apple_configuration(self):
        self.grant()
        config=(self.api/'config.php').read_text().replace('return [', "return ['apple_environments'=>['broken fixture type'],'apple_verifier_url'=>'',", 1)
        (self.api/'config.php').write_text(config)
        token=self.login()['sessionToken']
        status,body,_=self.request('subscription.php',token=token)
        self.assertEqual(status,200)
        self.assertEqual(body['subscription']['sources'],['complimentary'])
        record=self.complete_upload(token)
        self.assertEqual(self.request('sound.php?id='+record,token=token)[0],200)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM fixture_users_subs').fetchone()[0],0)

    def test_paid_subscription_upload_and_expired_owned_reads(self):
        import time
        token=self.login()['sessionToken']
        self.request('subscription.php',token=token)
        now=int(time.time())
        with sqlite3.connect(self.database) as db:
            db.execute('INSERT INTO fixture_users_subs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                ('Production','paid-1',1,'101','com.thinknoise.blobular.cloud.monthly',now+3600,None,1,'active',now*1000,now+300,'fixture hash'))
        self.assertEqual(self.request('subscription.php',token=token)[1]['subscription']['sources'],['apple'])
        record=self.complete_upload(token)
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE fixture_users_subs SET expires_at=?,status='expired'",(now-1,))
        self.assertFalse(self.request('subscription.php',token=token)[1]['subscription']['active'])
        self.assertEqual(self.request('sounds.php','POST',self.input,token)[0],403)
        self.assertEqual(self.request('sound.php?id='+record,token=token)[0],200)
        self.assertEqual(self.request('sound.php?id='+record,'DELETE',token=token)[0],200)

    def test_missing_subscription_schema_has_a_safe_actionable_code(self):
        token=self.login()['sessionToken']
        with sqlite3.connect(self.database) as db:
            db.execute('ALTER TABLE fixture_users_billing RENAME TO fixture_users_billing_saved')
        try:
            status,body,_=self.request('subscription.php',token=token)
            self.assertEqual(status,503)
            self.assertEqual(body['code'],'subscription_schema_unavailable')
            self.assertNotIn('SQLSTATE',body['message'])
        finally:
            with sqlite3.connect(self.database) as db:
                db.execute('ALTER TABLE fixture_users_billing_saved RENAME TO fixture_users_billing')

    def test_rollout_preview_and_apply_preserve_settings_grants_and_accounts(self):
        import os
        self.grant()
        with sqlite3.connect(self.database) as db:
            db.execute('INSERT INTO fixture_users (id,username,password_hash) VALUES (5,?,?)',('dirtytuba@gmail.com','fixture hash'))
            db.execute('INSERT INTO fixture_users_comp VALUES (5,123,NULL)')
            db.execute("INSERT INTO fixture_users_ent_log VALUES (1,5,'grant-complimentary','fixture','existing approved grant',123)")
        script=Path(__file__).resolve().parents[2]/'scripts/configure-entitlements.php'
        config=self.api/'config.php'
        original=config.read_text().replace("'cloud_authorization_mode'=>'entitlements'", "'cloud_authorization_mode'=>'test-accounts'")
        original=original.replace("return [", "return ['s3_access_key_id'=>'fixture','s3_secret_access_key'=>'fixture','s3_session_token'=>'',", 1)
        config.write_text(original)
        env={**os.environ,'BLOBULAR_TEST_DATABASE':str(self.database)}
        args=['php',str(script),'--api-dir='+str(self.api)]
        try:
            preview=subprocess.run(args,env=env,capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(preview.stdout)['changedKeys'],['cloud_authorization_mode'])
            self.assertEqual(config.read_text(),original)
            import tempfile
            private_directory=tempfile.TemporaryDirectory(prefix='blobular-private-rollout-')
            self.addCleanup(private_directory.cleanup)
            private=Path(private_directory.name)
            public_backup=self.directory/'not-private.php'
            rejected=subprocess.run([*args,'--apply','--document-root='+str(self.directory),'--backup-file='+str(public_backup)],env=env,capture_output=True,text=True)
            self.assertNotEqual(rejected.returncode,0)
            self.assertFalse(public_backup.exists())
            self.assertEqual(config.read_text(),original)
            private_token=private/'token'
            private_token.write_text('fixture-token-'*4)
            public_token=self.directory/'public-token'
            public_token.write_text('fixture-token-'*4)
            public_alias=self.directory/'alias-token'
            public_alias.symlink_to(private_token)
            public_directory_alias=self.directory/'alias-directory'
            public_directory_alias.symlink_to(private,target_is_directory=True)
            private_alias=private/'alias-token'
            private_alias.symlink_to(public_token)
            bad_token=private/'multiline-token'
            bad_token.write_text('a'*32+'\nb'*16)
            for token_file in (public_token,public_alias,public_directory_alias/'token',private_alias,bad_token):
                result=subprocess.run([*args,'--document-root='+str(self.directory),'--apple-secret-file='+str(token_file),'--apple-verifier-url=https://fixture.invalid'],env=env,capture_output=True,text=True)
                self.assertNotEqual(result.returncode,0,str(token_file))
                self.assertEqual(config.read_text(),original)
            valid=subprocess.run([*args,'--document-root='+str(self.directory),'--apple-secret-file='+str(private_token),'--apple-verifier-url=https://fixture.invalid'],env=env,capture_output=True,text=True,check=True)
            self.assertTrue(json.loads(valid.stdout)['dryRun'])
            self.assertEqual(config.read_text(),original)
            config.chmod(0o640)
            original_stat=config.stat()
            backup=private/'private-backup.php'
            applied=subprocess.run([*args,'--apply','--document-root='+str(self.directory),'--backup-file='+str(backup)],env=env,capture_output=True,text=True,check=True)
            self.assertTrue(json.loads(applied.stdout)['applied'])
            self.assertEqual(backup.read_text(),original)
            self.assertEqual(backup.stat().st_mode & 0o777,0o600)
            final_stat=config.stat()
            self.assertEqual((final_stat.st_uid,final_stat.st_gid,final_stat.st_mode & 0o777),
                             (original_stat.st_uid,original_stat.st_gid,original_stat.st_mode & 0o777))
            value=subprocess.run(['php','-r','echo json_encode(require $argv[1]);',str(config)],capture_output=True,text=True,check=True)
            actual=json.loads(value.stdout)
            self.assertEqual(actual['cloud_authorization_mode'],'entitlements')
            # All unrelated settings, including dummy storage credentials, survive.
            previous=subprocess.run(['php','-r','echo json_encode(require $argv[1]);',str(backup)],capture_output=True,text=True,check=True)
            before=json.loads(previous.stdout)
            self.assertEqual({k:v for k,v in actual.items() if k!='cloud_authorization_mode'},
                             {k:v for k,v in before.items() if k!='cloud_authorization_mode'})
            with sqlite3.connect(self.database) as db:
                self.assertEqual(db.execute('SELECT user_id,revoked_at FROM fixture_users_comp ORDER BY user_id').fetchall(),[(1,None),(5,None)])
                self.assertEqual(db.execute('SELECT COUNT(*) FROM fixture_users_ent_log').fetchone()[0],1)
        finally:
            config.write_text(original)
            with sqlite3.connect(self.database) as db:
                db.execute('DELETE FROM fixture_users_comp WHERE user_id=5')
                db.execute('DELETE FROM fixture_users_ent_log WHERE user_id=5')
                db.execute('DELETE FROM fixture_users WHERE id=5')

    def test_invalid_rollout_type_is_not_reported_as_storage_failure(self):
        token=self.login()['sessionToken']
        config=(self.api/'config.php').read_text().replace("'cloud_authorization_mode'=>'entitlements'", "'cloud_authorization_mode'=>['invalid']")
        (self.api/'config.php').write_text(config)
        for path,method,data in [('subscription.php','GET',None),('sounds.php','POST',self.input)]:
            status,body,_=self.request(path,method,data,token)
            self.assertEqual(status,503)
            self.assertEqual(body['code'],'subscription_configuration_required')

    def test_invalid_apple_setting_types_have_apple_configuration_codes(self):
        base=(self.api/'config.php').read_text()
        for key in ('apple_verifier_url','apple_verifier_secret_file','apple_verifier_secret','apple_product_ids'):
            (self.api/'config.php').write_text(base.replace('return [', "return ['"+key+"'=>['invalid'],",1))
            code='require $argv[1]."/_entitlements.php"; try { appleSetting("UNUSED",$argv[2]); exit(2); } catch (EntitlementError $e) { echo json_encode([$e->status,$e->errorCode]); }'
            result=subprocess.run(['php','-r',code,str(self.api),key],capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(result.stdout),[503,'apple_configuration_required'])
        (self.api/'config.php').write_text(base)

    def test_client_errors_have_non_outage_codes(self):
        token=self.login()['sessionToken']
        status,body,_=self.request('subscription.php','POST',{'active':True},token)
        self.assertEqual((status,body['code']),(400,'invalid_request'))
        status,body,_=self.request('sounds.php','POST',self.input,token)
        self.assertEqual((status,body['code']),(403,'subscription_required'))
        result=subprocess.run(['php','-r','require $argv[1]."/_entitlements.php"; echo (new EntitlementError(409,"fixture conflict"))->errorCode;',str(self.api)],capture_output=True,text=True,check=True)
        self.assertEqual(result.stdout,'subscription_conflict')

    def test_public_notifications_cannot_assert_entitlements(self):
        self.assertEqual(self.request('app-store-notifications.php','GET')[0],405)
        self.assertEqual(self.request('app-store-notifications.php','POST',{'active':True})[0],400)
        self.assertEqual(self.request('app-store-notifications.php','POST',{'signedPayload':'not-a-real-signed-notification'})[0],503)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM fixture_users_subs').fetchone()[0],0)

if __name__=='__main__':
    suite=unittest.TestSuite(EntitlementHTTPTests(name) for name in EntitlementHTTPTests.__dict__ if name.startswith('test_'))
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
