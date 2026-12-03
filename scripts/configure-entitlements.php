<?php
// Private operator CLI. Never publish scripts/ or this tool under a document root.
declare(strict_types=1);
if (PHP_SAPI !== 'cli') { http_response_code(404); exit; }
$options = getopt('', ['api-dir:', 'apply', 'backup-file:', 'document-root:', 'apple-secret-file:', 'apple-verifier-url:']);
try {
    $api = realpath($options['api-dir'] ?? '');
    if ($api === false || !is_dir($api) || !is_file($api . '/_entitlements.php')) {
        throw new RuntimeException('Use --api-dir with the deployed API directory.');
    }
    $path = $api . '/config.php';
    if (!is_file($path) || is_link($path)) { throw new RuntimeException('An existing regular host-managed config.php is required.'); }
    $original = file_get_contents($path);
    if ($original === false) { throw new RuntimeException('The host configuration cannot be read.'); }
    // Re-serialization is safe only for literal configuration arrays. Dynamic
    // configuration must be edited privately by its operator instead.
    foreach (token_get_all($original) as $token) {
        if (!is_array($token)) { continue; }
        if (in_array($token[0], [T_OPEN_TAG,T_CLOSE_TAG,T_DECLARE,T_RETURN,T_ARRAY,T_WHITESPACE,T_COMMENT,T_DOC_COMMENT,T_LNUMBER,T_DNUMBER,T_CONSTANT_ENCAPSED_STRING,T_DOUBLE_ARROW], true)) { continue; }
        if ($token[0] === T_STRING && in_array(strtolower($token[1]), ['strict_types','true','false','null'], true)) { continue; }
        throw new RuntimeException('Dynamic config.php detected. Preserve its code and manually set only cloud_authorization_mode to entitlements.');
    }
    $values = require $path;
    if (!is_array($values)) { throw new RuntimeException('Host configuration must return an array.'); }
    require $api . '/_bootstrap.php';
    require_once $api . '/_entitlements.php';
    register_shutdown_function(static function (): void { if (http_response_code() >= 400) { exit(1); } });
    $config = loadApiConfig(); $pdo = createPdo($config); $users = $config['users_table'];
    $columns = [
        'billing'=>'user_id,app_account_token,created_at',
        'comp'=>'user_id,granted_at,revoked_at',
        'subs'=>'environment,original_id,user_id,transaction_id,product_id,expires_at,revoked_at,will_renew,status,signed_at,verified_until,snapshot_hash',
        'iap_log'=>'event_hash,environment,transaction_id,original_id,user_id,processed_at',
        'ent_log'=>'user_id,action,actor,reason,recorded_at',
    ];
    foreach ($columns as $suffix=>$fields) { $pdo->query("SELECT $fields FROM `{$users}_{$suffix}` WHERE 1=0"); }
    $query = $pdo->prepare("SELECT username FROM `$users` WHERE id=5"); $query->execute();
    if ($query->fetchColumn() !== 'dirtytuba@gmail.com') { throw new RuntimeException('Dirty Tuba ID/email identity mismatch. No settings or grants changed.'); }
    $query = $pdo->prepare("SELECT granted_at FROM `{$users}_comp` WHERE user_id=5 AND revoked_at IS NULL"); $query->execute();
    $granted = $query->fetchColumn();
    if ($granted === false) { throw new RuntimeException('Dirty Tuba has no active complimentary grant. Review existing grant/audit rows; use the audited grant tool only after approval.'); }
    $query = $pdo->prepare("SELECT COUNT(*) FROM `{$users}_ent_log` WHERE user_id=5 AND action='grant-complimentary' AND recorded_at=:time AND LENGTH(TRIM(actor))>0 AND LENGTH(TRIM(reason))>0");
    $query->execute([':time'=>$granted]);
    if ((int)$query->fetchColumn() < 1) { throw new RuntimeException('Dirty Tuba grant has no matching audit. Review the existing audit; this tool never rewrites grants.'); }
    // Syntax/presence only: no S3 request, Apple request, migration or DB write.
    cloudStorageConfig();
    $updated = $values;
    $updated['cloud_authorization_mode'] = 'entitlements';
    if (isset($options['apple-secret-file']) || isset($options['apple-verifier-url'])) {
        $secret = $options['apple-secret-file'] ?? '';
        $url = $options['apple-verifier-url'] ?? '';
        $parts = parse_url($url);
        if (!is_string($secret) || !str_starts_with($secret, '/') || !is_file($secret) || !is_readable($secret)
            || strlen(trim((string)file_get_contents($secret, false, null, 0, 513))) < 32
            || !$parts || ($parts['scheme'] ?? '') !== 'https' || empty($parts['host'])
            || isset($parts['user']) || isset($parts['pass']) || isset($parts['query']) || isset($parts['fragment'])) {
            throw new RuntimeException('Supply both a readable private --apple-secret-file and a valid HTTPS --apple-verifier-url.');
        }
        $updated['apple_verifier_secret_file'] = $secret;
        $updated['apple_verifier_url'] = rtrim($url, '/');
        $updated['apple_environments'] = 'Production,Sandbox';
        $updated['apple_product_ids'] = 'com.thinknoise.blobular.cloud.monthly';
    }
    $changed = [];
    foreach ($updated as $key=>$value) { if (!array_key_exists($key, $values) || $values[$key] !== $value) { $changed[] = $key; } }
    // Report field names only: never print DB, S3, bearer or Apple credentials.
    $report = ['dryRun'=>!isset($options['apply']), 'dirtyTubaComplimentary'=>true,
        'schemaPresent'=>true, 'storageConfigurationPresent'=>true, 'changedKeys'=>$changed,
        'targetAuthorizationMode'=>'entitlements'];
    if (!isset($options['apply'])) { echo json_encode($report), "\n"; exit; }
    if (count($changed) === 0) { $report['applied']=false; echo json_encode($report), "\n"; exit; }
    $backup = $options['backup-file'] ?? '';
    $backupParent = is_string($backup) ? realpath(dirname($backup)) : false;
    $documentRoot = realpath($options['document-root'] ?? '');
    if ($documentRoot === false || !str_starts_with($api . '/', $documentRoot . '/')) {
        throw new RuntimeException('Supply --document-root with the actual hosting document root containing the API.');
    }
    $publicParent = $documentRoot . '/';
    if ($backupParent === false || !str_starts_with($backup, '/') || file_exists($backup)
        || str_starts_with($backupParent . '/', $publicParent)) {
        throw new RuntimeException('Use a new --backup-file in an existing private directory outside the public site.');
    }
    if (function_exists('posix_geteuid') && fileowner($path) !== posix_geteuid()) {
        throw new RuntimeException('Run as the existing config.php owner to preserve ownership.');
    }
    $lock = fopen($path, 'r');
    if ($lock === false || !flock($lock, LOCK_EX)) { throw new RuntimeException('Cannot lock host configuration.'); }
    $temporary = $api . '/.config.php.rollout-' . bin2hex(random_bytes(8));
    try {
        if (file_get_contents($path) !== $original) { throw new RuntimeException('Configuration changed during preflight. Run the preview again.'); }
        $handle = fopen($backup, 'x');
        if ($handle === false) { throw new RuntimeException('Cannot create private backup.'); }
        chmod($backup, 0600);
        $written = fwrite($handle, $original); fclose($handle);
        if ($written !== strlen($original)) { throw new RuntimeException('Private backup was incomplete; host configuration unchanged.'); }
        $contents = "<?php\ndeclare(strict_types=1);\nreturn " . var_export($updated, true) . ";\n";
        $staging = fopen($temporary, 'x');
        if ($staging === false) { throw new RuntimeException('Cannot stage configuration.'); }
        chmod($temporary, 0600);
        $written = fwrite($staging, $contents); fclose($staging);
        if ($written !== strlen($contents)) { throw new RuntimeException('Cannot stage configuration.'); }
        chmod($temporary, fileperms($path) & 0777);
        if (!rename($temporary, $path)) { throw new RuntimeException('Cannot publish configuration.'); }
    } finally {
        if (is_file($temporary)) { unlink($temporary); }
        flock($lock, LOCK_UN); fclose($lock);
    }
    $report['applied']=true; echo json_encode($report), "\n";
} catch (PDOException $error) {
    fwrite(STDERR, "Subscription schema/read access unavailable. Inspect migration 003 and DB permissions; do not blindly rerun migration or grants. No configuration change was made.\n"); exit(1);
} catch (ObjectStoreFailure $error) {
    fwrite(STDERR, "S3 configuration is unavailable. Preserve existing storage credentials and check host configuration. No settings changed.\n"); exit(1);
} catch (Throwable $error) {
    fwrite(STDERR, $error->getMessage() . "\n"); exit(1);
}
