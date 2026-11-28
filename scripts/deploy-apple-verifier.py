#!/usr/bin/env python3
"""Deploy only the isolated verifier. Never reads Apple/PHP/database credentials."""
import argparse,hashlib,json,pathlib,subprocess,tempfile,zipfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--region',default='us-west-2');p.add_argument('--stack',default='blobular-apple-verifier');p.add_argument('--prepare-only',action='store_true');args=p.parse_args()
def aws(*arguments):
 r=subprocess.run(['aws',*arguments,'--region',args.region,'--output','json'],capture_output=True,text=True)
 if r.returncode: raise RuntimeError(r.stderr.strip())
 return json.loads(r.stdout) if r.stdout.strip() else None
service=ROOT/'services/apple-verifier'
subprocess.run(['npm','ci','--omit=dev','--ignore-scripts','--no-audit','--no-fund'],cwd=service,check=True)
with tempfile.TemporaryDirectory(prefix='blobular-verifier-') as temp:
 artifact=pathlib.Path(temp)/'verifier.zip'
 with zipfile.ZipFile(artifact,'w',zipfile.ZIP_DEFLATED) as z:
  files=[service/x for x in ['lambda.mjs','verification.mjs','routing.mjs','package.json','package-lock.json']]
  files+=list((service/'roots').glob('*.cer'))
  files+=[x for x in (service/'node_modules').rglob('*') if x.is_file()]
  for file in sorted(files):
   if file.suffix.lower() in ['.p8','.pem'] and 'node_modules' not in file.parts:raise RuntimeError('Private material must never be packaged')
   entry=zipfile.ZipInfo(str(file.relative_to(service)),date_time=(2026,1,1,0,0,0));entry.compress_type=zipfile.ZIP_DEFLATED;entry.external_attr=0o644<<16
   z.writestr(entry,file.read_bytes())
 digest=hashlib.sha256(artifact.read_bytes()).hexdigest()
 print('Artifact SHA256:',digest,flush=True)
 if args.prepare_only:print('Package validated; no AWS resources changed.');raise SystemExit()
 account=aws('sts','get-caller-identity')['Account']
 bucket=f'blobular-apple-verifier-artifacts-{account}-{args.region}'
 owned=aws('s3api','list-buckets')['Buckets']
 if bucket not in [x['Name'] for x in owned]:
  command=['s3api','create-bucket','--bucket',bucket]
  if args.region!='us-east-1':command+=['--create-bucket-configuration',f'LocationConstraint={args.region}']
  aws(*command)
  aws('s3api','put-bucket-tagging','--bucket',bucket,'--tagging',json.dumps({'TagSet':[{'Key':'ManagedBy','Value':'BlobularAppleVerifier'}]}))
 else:
  tags=aws('s3api','get-bucket-tagging','--bucket',bucket)['TagSet']
  if {'Key':'ManagedBy','Value':'BlobularAppleVerifier'} not in tags:raise RuntimeError('Refusing to modify an unowned artifact bucket')
 aws('s3api','put-public-access-block','--bucket',bucket,'--public-access-block-configuration','BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true')
 aws('s3api','put-bucket-encryption','--bucket',bucket,'--server-side-encryption-configuration',json.dumps({'Rules':[{'ApplyServerSideEncryptionByDefault':{'SSEAlgorithm':'AES256'}}]}))
 key=f'verifier/{digest}.zip'
 aws('s3api','put-object','--bucket',bucket,'--key',key,'--body',str(artifact))
 existing_secret=''
 # A failed first deployment may retain its empty secret. Reuse it; never delete
 # credentials to repair a CloudFormation rollback.
 try:
  stack=aws('cloudformation','describe-stacks','--stack-name',args.stack)['Stacks'][0]
 except RuntimeError as error:
  if 'does not exist' not in str(error):raise
  stack=None
 if stack and stack.get('Description')!='Isolated Blobular Apple subscription verification; no audio/database permissions':
  raise RuntimeError('Refusing to modify a stack not owned by this verifier deployment')
 if stack and stack['StackStatus']=='ROLLBACK_COMPLETE':
  existing_secret=aws('secretsmanager','describe-secret','--secret-id','blobular/apple-verifier')['ARN']
  aws('cloudformation','delete-stack','--stack-name',args.stack)
  subprocess.run(['aws','cloudformation','wait','stack-delete-complete','--stack-name',args.stack,'--region',args.region],check=True)
 elif stack:
  existing_secret=next((x['ParameterValue'] for x in stack.get('Parameters',[]) if x['ParameterKey']=='ExistingSecretArn'),'')
 else:
  try:existing_secret=aws('secretsmanager','describe-secret','--secret-id','blobular/apple-verifier')['ARN']
  except RuntimeError as error:
   if 'ResourceNotFoundException' not in str(error):raise
 subprocess.run(['aws','cloudformation','deploy','--region',args.region,'--stack-name',args.stack,'--template-file',str(ROOT/'infra/apple-verifier/template.yaml'),'--parameter-overrides',f'CodeBucket={bucket}',f'CodeKey={key}',f'ExistingSecretArn={existing_secret}','--capabilities','CAPABILITY_IAM','--no-fail-on-empty-changeset'],check=True)
 outputs=aws('cloudformation','describe-stacks','--stack-name',args.stack)['Stacks'][0]['Outputs']
 print(json.dumps({x['OutputKey']:x['OutputValue'] for x in outputs},indent=2))
