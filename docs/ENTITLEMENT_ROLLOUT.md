# Cloud entitlement repair deployment

Prepared December 3, 2026. No production deployment, configuration change, migration,
grant, purchase or S3 operation was performed by preparing this release.

## What this release changes

Native authorizes using PHP before/independently of StoreKit product lookup. A
missing product or failed old purchase retry cannot revoke a freshly confirmed
complimentary grant. Apple purchases still require server verification and account
binding before `Transaction.finish()`. Localized pricing, explicit restore and native
management remain StoreKit-owned. Existing saved files and owned Cloud reads never
require a current subscription.

PHP resolves complimentary grants independently of Apple environment/verifier
configuration. Paid status still requires a valid Apple environment and fresh,
unrevoked, unexpired verification. Structured error codes distinguish an unfinished
rollout, unavailable subscription tables, Apple verification, and S3 outages.
Neither unknown configuration nor a failed verifier grants paid privileges.

The existing restricted `test-accounts` mode is preserved as the default until an
operator explicitly enables `entitlements`. A valid grant alone does not switch
that mode. This release provides the missing controlled configuration step.

## Prepare locally — no production changes

From the backend fix worktree:

```sh
python3 scripts/prepare-entitlement-deployment.py \
  --output /tmp/blobular-cloud-entitlements-release
unzip -l /tmp/blobular-cloud-entitlements-release/blobular-entitlements.zip
```

The archive includes all coherent PHP API runtime files, `.htaccess`, SHA-256 hashes,
this runbook, and private operator tools. It excludes host `config.php`, backups,
credentials, Node dependencies, migrations, and Web/recording UI assets. The actual
hosting configuration remains authoritative. The SHA256 manifest identifies every
release file. Keep `private-tools/` outside **all** document roots.

## Approved PHP deployment and mode activation

Execute these steps only after the owner approves production deployment. The
commands use SSH/SFTP; if hosting provides only a file manager, perform the same
copies and private CLI operations there. Do not use plaintext FTP for configuration
or credentials. Set these values to the existing host paths, not new directories:

```sh
# On the trusted deployment Mac:
export BLOBULAR_HOST='existing-ssh-host-or-alias'
export BLOBULAR_DOCUMENT_ROOT='/actual/hosting/document/root'
export BLOBULAR_API_DIR='/actual/hosting/document/root/blobular/api'
export BLOBULAR_PRIVATE_DIR='/actual/private/directory/outside/all/document/roots'
export BLOBULAR_RELEASE="$(mktemp -d /tmp/blobular-entitlements-unpack.XXXXXX)"
unzip /tmp/blobular-cloud-entitlements-release/blobular-entitlements.zip \
  -d "$BLOBULAR_RELEASE"
```

1. Take the existing secure database and API-file backups. Run the supplied
   `private-tools/verify-launch-entitlements.sql` read-only in phpMyAdmin. Account 5
   must match `dirtytuba@gmail.com`, with an active permanent grant and matching
   audit. Account 6 must retain its actual existing state. Migration 003 and grant
   scripts were previously reported applied: **do not rerun them**. If the query
   fails, inspect schema/permissions; if a grant is absent/revoked/unaudited, stop
   and review it. No deployment script creates or resets grants.
2. Upload **only** the archive's `api/` contents over the existing API, without
   deleting files or replacing `config.php`. Upload the private tools separately:

   ```sh
   rsync -av --checksum --exclude='config.php*' --exclude='.config.php*' \
     "$BLOBULAR_RELEASE/api/" "$BLOBULAR_HOST:$BLOBULAR_API_DIR/"
   rsync -av --checksum "$BLOBULAR_RELEASE/private-tools/" \
     "$BLOBULAR_HOST:$BLOBULAR_PRIVATE_DIR/entitlement-tools/"
   ```

   The existing manual GitHub workflow remains available for a reviewed whole-Web
   release; it is not invoked by this repair. Never upload the whole archive under
   `/blobular/`. PHP/API deployment itself does not change the authorization mode.
3. On the PHP host, as the existing `config.php` owner, preview configuration. Set
   the same three path variables on that host first (shell exports above are local):

   ```sh
   php "$BLOBULAR_PRIVATE_DIR/entitlement-tools/configure-entitlements.php" \
     --api-dir="$BLOBULAR_API_DIR"
   ```

   Require `dirtyTubaComplimentary`, `schemaPresent`, and
   `storageConfigurationPresent` all true. This only checks configuration presence,
   schema/read access and the existing ID/email/grant/audit; it makes no database,
   S3 or Apple write. It prints changed field names, never secret values. Dynamic
   PHP configs are refused: edit only `cloud_authorization_mode` privately in that
   case, preserving their executable configuration semantics.
4. After reviewing the preview, activate the database-backed entitlement gate:

   ```sh
   php "$BLOBULAR_PRIVATE_DIR/entitlement-tools/configure-entitlements.php" \
     --api-dir="$BLOBULAR_API_DIR" --apply \
     --document-root="$BLOBULAR_DOCUMENT_ROOT" \
     --backup-file="$BLOBULAR_PRIVATE_DIR/config-before-entitlements-$(date +%Y%m%d-%H%M%S).php"
   ```

   The tool checks private token paths against both their requested and resolved locations, rejects embedded token CR/LF, and preserves UID/GID/mode before publishing. Backups and staging files require verified owner-only permissions before any credentials are written.

   The tool changes only `cloud_authorization_mode` unless explicit Apple options
   are supplied. It locks/checks the existing file, creates a mode-600 private
   backup, and publishes atomically with the existing permissions/owner. Existing
   database/session/S3 settings, test-account list, and every grant remain intact.
   Repeating it when the mode already matches does not rewrite configuration.
5. Install a native build containing the separate native subscription fix (see
   below). Log in as Dirty Tuba, refresh subscription status, save locally and
   explicitly upload a disposable recording. Expect `Complimentary subscriber`,
   no purchase requirement, and a completed Cloud entry. Retain the original Local
   recording. A genuine authenticated GET of `subscription.php` must return
   `authorizationMode: entitlements`, active true and source `complimentary`.
   Never put bearer tokens or passwords in commands, logs or screenshots.

If an account is confirmed to need a **new** approved grant, the existing audited
CLI now also accepts the deployed API directory. This is a separate data change,
not an automatic repair step. Preview first; append `--apply` only after explicit
approval of the actual missing/revoked grant:

```sh
php "$BLOBULAR_PRIVATE_DIR/entitlement-tools/manage-entitlements.php" \
  --api-dir="$BLOBULAR_API_DIR" --action=grant --user-id=5 \
  --expected-email=dirtytuba@gmail.com --actor='actual-operator' \
  --reason='Owner-approved permanent complimentary access'
```

## Paid Apple access — preserve the existing verifier

Complimentary activation does **not** depend on Apple product availability or
verifier credential installation. Paid access does. The existing Lambda stack is
`blobular-apple-verifier`, region `us-west-2`, endpoint
`https://u4ib6eajtb.execute-api.us-west-2.amazonaws.com`. Do not recreate it or rotate
working credentials merely to enable a complimentary account.

If its secret is still the documented unconfigured placeholder, install the real
Apple credentials using the existing private installer from the backend checkout:

```sh
python3 scripts/install-apple-verifier-secret.py \
  --region us-west-2 --secret-id blobular/apple-verifier \
  --app-id 6828170853 \
  --php-secret-file "$HOME/.config/blobular/apple-verifier-token"
```

This prompts privately for the existing Apple key metadata/path. Never supply a
`.p8` or bearer value in chat, arguments or public files. If already configured,
reuse the current private bearer file; do not rerun the installer or overwrite it.
Transfer only that bearer file through SFTP/FTPS to a private readable path on the
PHP host. Then preview with these explicit extra options, and repeat the same
approved apply command with a fresh backup name:

```sh
php "$BLOBULAR_PRIVATE_DIR/entitlement-tools/configure-entitlements.php" \
  --api-dir="$BLOBULAR_API_DIR" \
  --document-root="$BLOBULAR_DOCUMENT_ROOT" \
  --apple-secret-file="$BLOBULAR_PRIVATE_DIR/apple-verifier-token" \
  --apple-verifier-url='https://u4ib6eajtb.execute-api.us-west-2.amazonaws.com'
```

The corresponding approved apply command is:

```sh
php "$BLOBULAR_PRIVATE_DIR/entitlement-tools/configure-entitlements.php" \
  --api-dir="$BLOBULAR_API_DIR" --apply \
  --document-root="$BLOBULAR_DOCUMENT_ROOT" \
  --backup-file="$BLOBULAR_PRIVATE_DIR/config-before-apple-$(date +%Y%m%d-%H%M%S).php" \
  --apple-secret-file="$BLOBULAR_PRIVATE_DIR/apple-verifier-token" \
  --apple-verifier-url='https://u4ib6eajtb.execute-api.us-west-2.amazonaws.com'
```

These options configure the confirmed product, independently verified
`Production,Sandbox` router, URL and private bearer-file path. No Apple or S3
credentials are generated by this tool. Configure Notifications V2 for Production
and Sandbox at `https://modelglue.com/blobular/api/app-store-notifications.php`.
Verify the existing App Store Connect product/bundle association, price/localizations,
agreements/tax/banking and review availability. Native uses Apple's displayed price;
there is no invented fallback. Real purchase/restore, renewal, refund, expiry and
notification delivery require genuine Sandbox/TestFlight checks after approval;
local fixtures cannot establish the state of privately held Apple credentials.

## Native integration while retaining recording work

The native fix is isolated in `/tmp/blobular-native-cloud-entitlements`, branch
`fix/cloud-entitlements`. The recording-performance checkout, branch and dirty
changes were left untouched. Review its separate commit/patch and apply that commit
to the intended native release branch. The files changed by the fix are the Cloud
client, subscription access/manager/paywall, subscription tests and SUBSCRIPTIONS.md;
no recording, transport, audio-engine, signing or Xcode project file is changed.
Build the combined recording branch only after integrating the reviewed fix. Do
not replace it with the older main-based instrument UI from this isolated worktree.

## Rollback and error codes

Restore the private `config.php` backup atomically as its existing owner if the
mode activation must be rolled back. Restore the previous API files together when
rolling back code. Keep all subscription tables, audits, account tokens, grants and
recordings. No DROP, TRUNCATE, DELETE, account recreation or token reset is needed.

- `subscription_configuration_required`: server still uses the legacy mode, has an
  invalid rollout mode, or Native cannot find the subscription endpoint. Finish the
  approved API/configuration rollout; buying again cannot help.
- `subscription_schema_unavailable`: check deployed migration 003 and runtime DB
  SELECT/INSERT/UPDATE permissions. Inspect existing tables before any migration.
- `apple_configuration_required` / `apple_verification_unavailable`: check private
  verifier, accepted environments, credentials and connectivity. Retained purchases
  can retry. Independent complimentary grants continue to authorize saves.
- `storage_unavailable`: inspect existing S3 credentials, permissions and connectivity;
  retry the pending operation. Existing Local files are unchanged.

Unknown failures remain fail-closed and never become a fake expiry or entitlement.

## Single focused validation pass

- PHP syntax: all six changed runtime/operator PHP files passed.
- Backend: 54 SQLite entitlement checks and 10 authenticated HTTP/operator tests
  passed. These exercise actual PHP status/upload/completion/read paths with a
  disposable database and fake S3 store, including paid/complimentary/expired paths,
  malformed Apple configuration, missing schema codes, and preview/apply preserving
  existing settings, grants and accounts. No production service was called.
- Native: app/test targets compiled. 47 of 48 focused test functions passed
  (52 passed parameterized executions, one failed). The StoreKit local-catalog
  smoke could not obtain its configured product before purchase handling; its
  initial `available` assertion failed. The catalog contains the confirmed ID,
  but the cause of local StoreKit publication failure was not established. No
  simulator rerun or UI test-fix cycle was performed. All mocked subscription,
  complimentary-with-blocked-product, retry, persistence and Cloud checks passed.
- Native result: `/tmp/blobular-cloud-entitlements-validation.xcresult`.
  Build/test log: `/tmp/blobular-cloud-entitlements-validation.log`.
- Genuine Apple purchase/restore and the production Dirty Tuba upload remain
  operator/device checks after the approved configuration rollout. They are not
  represented as passed by these local fixtures.

Copilot review corrections require rebuilding the earlier archive. Extract every release into a fresh empty directory and use checksum-based transfers; deterministic archive timestamps cannot safely drive rsync change detection. Packaging uses a fixed runtime-file allowlist and rejects symlink inputs before reading or hashing.

## Copilot correction validation — December 3, 2026

The single targeted correction pass passed: four changed PHP files linted,
54 SQLite entitlement checks, 13 authenticated HTTP/operator tests and five
release-packaging/file-protection tests. Native SubscriptionTests and
SubscriptionPersistenceTests passed (31 tests across two suites), including
retention of finalized microphone takes during recoverable backend failures.
Result: `/tmp/blobular-subscription-review-validation.xcresult`; log:
`/tmp/blobular-subscription-review-validation.log`. The HTTP fixture initially
could not bind localhost in the sandbox; it ran successfully with that access.
The previously documented StoreKit catalog smoke was not repeated.

The release now uses an explicit runtime allowlist and rejects symlink inputs.
Extract into a fresh directory and use checksum comparison for both transfers.
Secret and backup paths must remain private through canonical ancestors; token
CR/LF, failed permission changes and metadata mismatches abort publication.
