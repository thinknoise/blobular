# Apple subscription verifier on AWS Lambda

## Architecture and preserved boundaries

`services/apple-verifier/lambda.mjs` adapts the existing pinned official Apple SDK
and fragment-independent subscription verification to API Gateway HTTP API payload
v2.0. It shares `verification.mjs` with the standalone Node server. There is no
client receipt decoding, entitlement boolean, database access or audio-storage
permission in Lambda. The existing PHP service remains the account/entitlement
and upload-policy authority.

- Two SDK clients/verifiers independently target Production and Sandbox, with
  certificate/signature, bundle, product, ownership, account-token and renewal checks.
- Initial transaction lookup tries Production, falling back **only** on Apple's
  `4040010` transaction-not-found response. Authentication failures, outages and
  invalid purchases do not trigger fallback.
- Notifications are verified first with the Production SDK, then independently with
  Sandbox only on SDK environment/app-identifier mismatch. Sandbox notification
  app IDs may be absent, so Production's app-ID check can fail before its environment
  check. No unverified JWS field chooses a trusted result. Both SDKs keep online
  certificate checks enabled. Current status is still fetched from Apple.
- PHP refreshes pin the environment already stored by the server. The optional
  `expectedEnvironment` field exists only in PHP-to-verifier traffic, not the public
  purchase API. Cross-environment refresh results are rejected, and `(environment,
  original_id)` ownership binding remains intact.
- PHP's `apple_environments` allowlist explicitly controls accepted signed results;
  the existing `apple_environment` setting remains the backward-compatible fallback.
  Neither this allowlist nor AWS deployment changes `cloud_authorization_mode`,
  `cloud_test_account_ids`, complimentary grants, database schema or audio storage.

## Infrastructure and deployment

Stack: `blobular-apple-verifier`, region `us-west-2` (the existing CLI region).
`infra/apple-verifier/template.yaml` provisions a Node.js 24 arm64 Lambda, scoped
execution role, HTTP API, explicit POST routes and 14-day function log group.
Request/header/body access logging is disabled; responses and failures are generic.
API Gateway throttles requests. Reserved concurrency is intentionally absent because
this account's quota cannot reserve capacity while retaining its required unreserved
minimum. The Lambda role reads only the one verifier secret and writes its own logs.

A **separate**, public-blocked, encrypted artifact bucket contains deployment zips.
Existing `blobular-audio` and other buckets are never referenced or modified. AWS
Secrets Manager retains Apple credentials and the generated PHP bearer token; Lambda
environment variables hold only the secret ARN and non-secret bundle/product values.
The secret initially contains only `{"configured":false}` and fails closed.

From the Web repository (AWS CLI credentials must authorize the dedicated resources):

```sh
npm --prefix services/apple-verifier ci --ignore-scripts
npm --prefix services/apple-verifier test
python3 scripts/deploy-apple-verifier.py --region us-west-2
```

The deploy command prints only artifact SHA and non-secret stack outputs. It stages
an explicit allowlist of verifier code/dependencies/public Apple trust roots, never
`.p8`, PHP config or environment files. A failed first stack may retain its secret;
the command reuses it without deleting or replacing credential values. Successful
stack updates preserve whether that secret is stack-owned or retained externally.
`--prepare-only` builds/validates the package without modifying AWS resources.

## Secure credential installation — operator step

App Store app ID: **6828170853**. Bundle: **com.modelglue.Blobular**.
Product: **com.thinknoise.blobular.cloud.monthly**.

Keep the Apple `.p8` outside the repository. Do not paste it into chat, GitHub,
shell arguments, a public PHP file or a deployment workflow. On your trusted Mac:

```sh
install -d -m 700 "$HOME/.config/blobular"
# Set the real existing .p8 file's permissions privately in Finder or with chmod 600.
python3 scripts/install-apple-verifier-secret.py \
  --region us-west-2 --secret-id blobular/apple-verifier \
  --app-id 6828170853 \
  --php-secret-file "$HOME/.config/blobular/apple-verifier-token"
```

The command prompts for hidden Issuer/Key IDs and the local `.p8` path, checks a
P-256 key, and sends JSON to AWS CLI through stdin (`file:///dev/stdin`). No secret
is included in argv or an intermediate JSON file. It generates a 256-bit random
bearer token, stores it alongside the Apple credentials in Secrets Manager, and
writes only that token to the new mode-600 local file. Output never includes values.
For credential replacement, the command requires `UPDATE` and preserves the token.
It refuses an existing output file; choose a new private filename for that operation.
Cache refresh is bounded to five minutes. A failed local token write prevents an
AWS update; failed AWS installation removes the newly written token file.

## PHP integration — preserve all unrelated settings

Transfer **only the bearer-token file** to a private directory outside every PHP
hosting document root, using SFTP/FTPS or the host's authenticated HTTPS file manager.
Do not send it by plain FTP/email or copy the Apple `.p8` to the PHP host. Set the
file to be readable only by the hosting PHP account. No password/DB/S3 value needs
changing. After deploying this PR's PHP implementation, edit the existing protected,
host-managed `api/config.php` through the established private hosting mechanism:

```php
'apple_verifier_url' => 'https://u4ib6eajtb.execute-api.us-west-2.amazonaws.com',
'apple_verifier_secret_file' => '/ACTUAL/PRIVATE/PHP-HOST/PATH/apple-verifier-token',
'apple_environments' => 'Production,Sandbox',
'apple_product_ids' => 'com.thinknoise.blobular.cloud.monthly',
```

Replace only that absolute private token path with the host's actual path. It is not
a Web URL. The private file takes priority over the legacy inline secret. Preserve
all database, S3, session, complimentary, `cloud_authorization_mode` and allowlist
settings exactly. This task does not switch the upload gate to `entitlements`.
The repository cannot safely guess a private host path or install your Apple keys.
No client-supplied environment is accepted by `subscription.php`.

In App Store Connect, configure **Notifications V2**, for both Production and Sandbox,
to the existing PHP receiver (not the bearer-protected Lambda URL):
`https://modelglue.com/blobular/api/app-store-notifications.php`.
PHP authenticates to Lambda, which verifies the Apple notification. Unknown purchases
still cannot claim an account through notifications.

## Verification and rollback

Before credentials, a POST without Authorization must return 401; no valid purchase
can be verified. After installation, check wrong bearer → 401; malformed signed data
→ 400 with a valid bearer, without logging that header. Then perform genuine Sandbox
purchase/restore/renewal/expiry/refund and notification delivery, preserving existing
audio reads and complimentary access. Fixture tests establish rejection/routing, not
live Apple credentials or billing. Keep any signed payloads and test account data private.

Rollback Lambda by redeploying an explicitly reviewed earlier artifact/template;
keep Secrets Manager credentials and the dedicated artifact bucket. PHP can retain
its prior single-environment settings if needed. Never alter grants or audio to
work around a verification outage. Keep the upload gate unchanged throughout.

References: [Apple environment routing](https://developer.apple.com/documentation/appstoreserverapi),
[Apple PKI](https://www.apple.com/certificateauthority/),
[AWS HTTP API Lambda events](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-lambda.html).

## Deployment record — November 28, 2026

Stack creation completed in us-west-2. Endpoint:
`https://u4ib6eajtb.execute-api.us-west-2.amazonaws.com`.
Secret name: `blobular/apple-verifier`. The secret remains an unconfigured placeholder;
no Apple key or bearer credential has been installed by the agent. Initial creation
hit the account's concurrency minimum; retry removed the reservation and reused the
retained empty secret. Existing audio storage/database/grants were not modified.

Validation: 13 Node/Apple/Lambda tests; 52 SQLite entitlement checks; 56 entitlement
checks plus the existing 75 auth/audio and nine request checks on each MySQL 8.0/8.4;
six credential-installer tests; six subscription HTTP tests; eight deployment checks;
production Web build, PHP/Python syntax and diff checks passed. Live AWS smoke checks
confirmed both routes reject unauthenticated calls (401) and placeholder configuration
returns 503 without an entitlement. Genuine Apple verification remains untested until
the operator installs credentials and connects the private PHP bearer file.
