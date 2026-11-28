import { timingSafeEqual, X509Certificate, createPrivateKey } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { SecretsManagerClient, GetSecretValueCommand } from '@aws-sdk/client-secrets-manager';
import { AppStoreServerAPIClient, SignedDataVerifier, Environment, APIException, VerificationException, VerificationStatus } from '@apple/app-store-server-library';
import { subscriptionVerifier, InvalidPurchase } from './verification.mjs';
import { environmentRouter } from './routing.mjs';

export function servicesFromSecret(value, env = process.env) {
  if (!value || typeof value !== 'object' || !/^[A-Za-z0-9-]{10,64}$/.test(value.issuerId ?? '')
      || !/^[A-Za-z0-9]{10}$/.test(value.keyId ?? '')
      || typeof value.verifierSecret !== 'string' || !/^[a-f0-9]{64}$/.test(value.verifierSecret)
      || !Number.isSafeInteger(value.appAppleId) || value.appAppleId < 1) throw new Error('Invalid secret configuration');
  const key = createPrivateKey({key:value.privateKey, format:'pem', type:'pkcs8'});
  if (key.asymmetricKeyType !== 'ec' || key.asymmetricKeyDetails?.namedCurve !== 'prime256v1') throw new Error('Invalid signing key');
  const bundleId = env.APPLE_BUNDLE_ID;
  const productIds = env.APPLE_PRODUCT_IDS?.split(',').map(value => value.trim()).filter(Boolean);
  if (!bundleId || !productIds?.length) throw new Error('Invalid application configuration');
  const roots = ['AppleRootCA-G2.cer','AppleRootCA-G3.cer'].map(name => {
    const cert = new X509Certificate(readFileSync(new URL(`./roots/${name}`, import.meta.url)));
    if (!cert.ca) throw new Error('Invalid trust root');
    return cert.raw;
  });
  const services = Object.fromEntries([Environment.PRODUCTION,Environment.SANDBOX].map(environment => {
    const config = {environment,bundleId,productIds,appAppleId: environment === Environment.PRODUCTION ? value.appAppleId : undefined};
    const client = new AppStoreServerAPIClient(value.privateKey,value.keyId,value.issuerId,bundleId,environment);
    const verifier = new SignedDataVerifier(roots,true,environment,bundleId,config.appAppleId);
    return [environment,subscriptionVerifier(client,verifier,config)];
  }));
  return {secret:value.verifierSecret, services,
    routed:environmentRouter(services.Production,services.Sandbox)};
}

// Cache only in Lambda memory, bounded to 5 minutes; no credentials in environment,
// responses or logs. Failed fetches are never cached as successful configuration.
export function cachedConfiguration(fetchSecret, env = process.env, now = Date.now) {
  let cache;
  let until = 0;
  let pending;
  return async () => {
    if (cache && now() < until) return cache;
    if (!pending) pending = (async () => {
      const value = await fetchSecret();
      cache = servicesFromSecret(value,env);
      until = now()+300000;
      return cache;
    })().finally(() => { pending = undefined; });
    return pending;
  };
}

export function createLambdaHandler(configuration) {
  const reply = (statusCode,body) => ({statusCode,
    headers:{'content-type':'application/json','cache-control':'no-store'},body:JSON.stringify(body)});
  return async event => {
    const authorization = event.headers?.authorization ?? event.headers?.Authorization;
    if (typeof authorization !== 'string' || !/^Bearer [a-f0-9]{64}$/.test(authorization)) return reply(401,{error:'Unauthorized'});
    try {
      const config = await configuration();
      const supplied=Buffer.from(authorization);const expected=Buffer.from(`Bearer ${config.secret}`);
      if (supplied.length !== expected.length || !timingSafeEqual(supplied,expected)) return reply(401,{error:'Unauthorized'});
      const path = event.rawPath;
      if (event.requestContext?.http?.method !== 'POST' || !['/transaction','/notification'].includes(path)) return reply(404,{error:'Not found'});
      if (event.rawQueryString) return reply(400,{error:'Invalid request'});
      if (typeof event.body !== 'string' || event.body.length > 180000) return reply(413,{error:'Request too large'});
      const body = Buffer.from(event.body,event.isBase64Encoded ? 'base64' : 'utf8');
      if (body.length>131072) return reply(413,{error:'Request too large'});
      let input;
      try { input=JSON.parse(body.toString('utf8')); } catch { return reply(400,{error:'Invalid request'}); }
      const keys=input && typeof input==='object' && !Array.isArray(input) ? Object.keys(input).sort() : [];
      const allowed=path==='/notification' ? [['signedPayload']] : [ ['appAccountToken','transactionId'], ['appAccountToken','expectedEnvironment','transactionId'] ];
      if (!allowed.some(value=>JSON.stringify(value)===JSON.stringify(keys))) return reply(400,{error:'Invalid request'});
      let service=config.routed;
      if ('expectedEnvironment' in input) {
        if (!['Production','Sandbox'].includes(input.expectedEnvironment)) return reply(400,{error:'Invalid request'});
        service=config.services[input.expectedEnvironment];
      }
      const snapshots=path==='/transaction' ? await service.transaction(input.transactionId,input.appAccountToken) : await service.notification(input.signedPayload);
      return reply(200,{verified:true,snapshots});
    } catch (error) {
      const invalidSignature=error instanceof VerificationException && error.status!==VerificationStatus.RETRYABLE_VERIFICATION_FAILURE;
      const unknownTransaction=error instanceof APIException && error.apiError===4040010;
      return reply(error instanceof InvalidPurchase || invalidSignature || unknownTransaction ? 400 : 503,{error:'Purchase verification failed'});
    }
  };
}

const manager = new SecretsManagerClient({});
const configuration = cachedConfiguration(async () => {
  if (!process.env.VERIFIER_SECRET_ARN) throw new Error('Missing secret reference');
  const result=await manager.send(new GetSecretValueCommand({SecretId:process.env.VERIFIER_SECRET_ARN}));
  return JSON.parse(result.SecretString);
});
export const handler=createLambdaHandler(configuration);
