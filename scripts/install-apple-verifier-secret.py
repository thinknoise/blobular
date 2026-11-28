#!/usr/bin/env python3
"""Interactive credential installation: no secrets in argv, logs, or temporary files."""
import argparse,getpass,json,os,pathlib,re,secrets,subprocess
p=argparse.ArgumentParser();p.add_argument('--region',default='us-west-2');p.add_argument('--secret-id',default='blobular/apple-verifier');p.add_argument('--app-id',required=True);p.add_argument('--php-secret-file',required=True,help='NEW private file outside all web/document roots; copy privately to PHP host');args=p.parse_args()
output=pathlib.Path(args.php_secret_file).expanduser().resolve()
if pathlib.Path(__file__).resolve().parents[1] in output.parents or not output.parent.is_dir() or output.parent.stat().st_mode & 0o077 or output.exists():raise SystemExit('Use a new file in an existing private directory outside all web roots.')
issuer=getpass.getpass('Apple Issuer ID (hidden): ').strip();key=getpass.getpass('Apple Key ID (hidden): ').strip()
app=args.app_id;source=pathlib.Path(input('Absolute local .p8 path (not the key text): ').strip()).expanduser()
if not re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}',issuer) or not re.fullmatch(r'[A-Za-z0-9]{10}',key) or not re.fullmatch(r'[1-9][0-9]*',app) or int(app)>9007199254740991:raise SystemExit('Invalid Apple identifiers.')
if not source.is_file() or source.stat().st_mode & 0o077:raise SystemExit('The .p8 file must be private (chmod 600) and readable by you.')
private=source.read_text()
validation="const {createPrivateKey}=require('node:crypto');let x='';process.stdin.on('data',b=>x+=b);process.stdin.on('end',()=>{try{let k=createPrivateKey({key:x,format:'pem',type:'pkcs8'});if(k.asymmetricKeyType!=='ec'||k.asymmetricKeyDetails?.namedCurve!=='prime256v1')process.exit(1)}catch{process.exit(1)}})"
if subprocess.run(['node','-e',validation],input=private,text=True,capture_output=True).returncode:raise SystemExit('Invalid Apple P-256 signing key.')
base=['aws','secretsmanager']
previous=subprocess.run([*base,'get-secret-value','--region',args.region,'--secret-id',args.secret_id,'--output','json'],text=True,capture_output=True)
if previous.returncode:raise SystemExit('Unable to read the target secret; verify AWS authorization and deployment first.')
try:existing=json.loads(json.loads(previous.stdout)['SecretString'])
except (KeyError,ValueError):raise SystemExit('Existing secret is not valid JSON; refusing to overwrite it.')
if existing.get('configured') is False:
 token=secrets.token_hex(32)
elif re.fullmatch(r'[a-f0-9]{64}',str(existing.get('verifierSecret',''))):
 if input('Replace Apple credentials while preserving the existing PHP token? Type UPDATE: ')!='UPDATE':raise SystemExit('No changes made.')
 token=existing['verifierSecret']
else:raise SystemExit('Unexpected existing secret; refusing to overwrite it.')
payload={'issuerId':issuer,'keyId':key,'appAppleId':int(app),'privateKey':private,'verifierSecret':token}
# Create the private PHP token file first so a failed local write cannot lose it.
fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as file:file.write(token+'\n')
r=subprocess.run([*base,'put-secret-value','--region',args.region,'--secret-id',args.secret_id,'--secret-string','file:///dev/stdin','--output','json'],input=json.dumps(payload),text=True,capture_output=True)
if r.returncode:
 output.unlink();raise SystemExit('Secret installation failed; local token removed. Check AWS authorization privately.')
print('Credentials installed in Secrets Manager. Private PHP bearer file written with mode 600. No secret values printed.')
print('Copy that file over the existing authenticated private hosting channel, outside every document root. Do not upload it into /blobular/ or source control.')
