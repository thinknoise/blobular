import { test } from 'node:test';
import assert from 'node:assert/strict';
import { generateKeyPairSync, createHash, X509Certificate } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { APIException, VerificationException, VerificationStatus } from '@apple/app-store-server-library';
import { environmentRouter } from './routing.mjs';
import { createLambdaHandler, cachedConfiguration, servicesFromSecret } from './lambda.mjs';
import { InvalidPurchase } from './verification.mjs';
const token='a'.repeat(64), receipt=[{environment:'Sandbox'}];
function event(input={transactionId:'101',appAccountToken:'fixture'},path='/transaction') {
 return {version:'2.0',headers:{authorization:`Bearer ${token}`},rawPath:path,rawQueryString:'',requestContext:{http:{method:'POST'}},body:JSON.stringify(input)};
}
test('transaction fallback only on official Apple transaction-not-found',async()=>{
 let attempts=0;const prod={transaction:async()=>{throw new APIException(404,4040010);}};
 const route=environmentRouter(prod,{transaction:async()=>{attempts++;return receipt;}});
 assert.equal(await route.transaction('101','fixture'),receipt);assert.equal(attempts,1);
 for(const error of [new APIException(401),new APIException(503),new APIException(404,4040005),new InvalidPurchase(),new Error(),{httpStatusCode:404,apiError:4040010}]) {
  prod.transaction=async()=>{throw error;};await assert.rejects(route.transaction('101','fixture'));assert.equal(attempts,1);
 }
 prod.transaction=async()=>[{environment:'Production'}];assert.equal((await route.transaction('101','fixture'))[0].environment,'Production');assert.equal(attempts,1);
});
test('Sandbox notifications require independent verification, including absent Sandbox app ID',async()=>{
 let attempts=0;const prod={notification:async()=>{throw new VerificationException(VerificationStatus.INVALID_ENVIRONMENT);}};
 const route=environmentRouter(prod,{notification:async()=>{attempts++;return receipt;}});
 assert.equal(await route.notification('signed'),receipt);
 prod.notification=async()=>{throw new VerificationException(VerificationStatus.INVALID_APP_IDENTIFIER);};
 assert.equal(await route.notification('signed'),receipt);assert.equal(attempts,2);
 for(const status of [VerificationStatus.VERIFICATION_FAILURE,VerificationStatus.RETRYABLE_VERIFICATION_FAILURE]) {
  prod.notification=async()=>{throw new VerificationException(status);};await assert.rejects(route.notification('forged'));assert.equal(attempts,2);
 }
 prod.notification=async()=>{throw new VerificationException(VerificationStatus.INVALID_ENVIRONMENT);};
 const reject=environmentRouter(prod,{notification:async()=>{throw new InvalidPurchase();}});await assert.rejects(reject.notification('bad-sandbox'));
});
test('Lambda authentication fails closed before verification and never exposes configuration errors',async()=>{
 let loads=0,calls=0;
 const handler=createLambdaHandler(async()=>{loads++;return {secret:token,routed:{transaction:async()=>{calls++;return receipt;}}};});
 const missing=event();delete missing.headers.authorization;
 assert.equal((await handler(missing)).statusCode,401);assert.equal(loads,0);
 const wrong=event();wrong.headers.authorization='Bearer '+'b'.repeat(64);
 assert.equal((await handler(wrong)).statusCode,401);assert.equal(calls,0);
 const response=await handler(event());assert.equal(response.statusCode,200);assert.equal(calls,1);assert.equal(response.headers['cache-control'],'no-store');
 const unavailable=createLambdaHandler(async()=>{throw new Error('secret-p8-must-not-leak');});
 const failure=await unavailable(event());assert.equal(failure.statusCode,503);assert.ok(!failure.body.includes('secret-p8'));
});
test('Lambda validates payloads, base64, body size and server-only environment pins',async()=>{
 let prod=0,sandbox=0,routed=0;
 const config={secret:token,routed:{transaction:async()=>{routed++;return receipt;}},services:{Production:{transaction:async()=>{prod++;return [];}},Sandbox:{transaction:async()=>{sandbox++;return receipt;}}}};
 const handler=createLambdaHandler(async()=>config);
 for(const input of [null,[],{isSubscriber:true},{transactionId:'1',appAccountToken:'t',environment:'Sandbox'},{transactionId:'1',appAccountToken:'t',expectedEnvironment:'LocalTesting'}]) assert.equal((await handler(event(input))).statusCode,400);
 let request=event();request.body='x'.repeat(180001);assert.equal((await handler(request)).statusCode,413);
 request=event();request.body=Buffer.from(request.body).toString('base64');request.isBase64Encoded=true;assert.equal((await handler(request)).statusCode,200);
 request=event();request.rawQueryString='environment=Sandbox';assert.equal((await handler(request)).statusCode,400);
 assert.equal((await handler(event({transactionId:'1',appAccountToken:'t',expectedEnvironment:'Sandbox'}))).statusCode,200);
 assert.equal(sandbox,1);assert.equal(prod,0);assert.equal(routed,1);
});
test('invalid purchases are 400; outages are retriable 503',async()=>{
 for(const [error,code] of [[new InvalidPurchase(),400],[new APIException(404,4040010),400],[new APIException(503),503],[new VerificationException(VerificationStatus.RETRYABLE_VERIFICATION_FAILURE),503]]) {
  const handler=createLambdaHandler(async()=>({secret:token,routed:{transaction:async()=>{throw error;}}}));assert.equal((await handler(event())).statusCode,code);
 }
});
const fixtureKey=generateKeyPairSync('ec',{namedCurve:'prime256v1'}).privateKey.export({type:'pkcs8',format:'pem'});
const fixture={issuerId:'aa71b495-6dcb-423f-8916-0deef17542e9',keyId:'ABCDEFGHIJ',appAppleId:123,privateKey:fixtureKey,verifierSecret:token};
const env={APPLE_BUNDLE_ID:'com.example.fixture',APPLE_PRODUCT_IDS:'com.thinknoise.blobular.cloud.monthly'};
test('secret cache refreshes, retries failures and rejects placeholder configuration',async()=>{
 let reads=0,now=0;const load=cachedConfiguration(async()=>{reads++;return fixture;},env,()=>now);
 const [a,b]=await Promise.all([load(),load()]);assert.equal(a,b);assert.equal(reads,1);
 now=300001;await load();assert.equal(reads,2);
 let failed=0;const retry=cachedConfiguration(async()=>{if(failed++===0)throw new Error();return fixture;},env);
 await assert.rejects(retry());await retry();assert.equal(failed,2);
 for(const change of [{keyId:''},{appAppleId:0},{verifierSecret:'short'},{privateKey:'not-a-key'}])assert.throws(()=>servicesFromSecret({...fixture,...change},env));
 assert.throws(()=>servicesFromSecret({configured:false},env));
});
test('trust roots match public Apple PKI certificates',()=>{
 const hashes={'AppleRootCA-G2.cer':'c2b9b042dd57830e7d117dac55ac8ae19407d38e41d88f3215bc3a890444a050','AppleRootCA-G3.cer':'63343abfb89a6a03ebb57e9b3f5fa7be7c4f5c756f3017b3a8c488c3653e9179'};
 for(const [name,hash] of Object.entries(hashes)) {const bytes=readFileSync(new URL(`./roots/${name}`,import.meta.url));assert.equal(createHash('sha256').update(bytes).digest('hex'),hash);assert.ok(new X509Certificate(bytes).ca);}
});
