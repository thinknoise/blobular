<?php
declare(strict_types=1);
require __DIR__ . '/_bootstrap.php';
require_once __DIR__ . '/_entitlements.php';

try {
    $method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
    if (!in_array($method, ['GET','POST'], true)) { respond(405, ['ok'=>false, 'message'=>'Method not allowed.']); }
    $config = loadApiConfig(); $pdo = createPdo($config);
    $session = requireAuthSession($pdo, $config); $user = (int)$session['id'];
    $mode = cloudAuthorizationMode();
    if ($method === 'POST' && $mode !== 'entitlements') {
        throw new EntitlementError(503, 'Cloud entitlement rollout is not enabled. Contact support; do not purchase again.', 'subscription_configuration_required');
    }
    $service = new SubscriptionEntitlements($pdo, $config);
    if ($method === 'POST') {
        $raw = file_get_contents('php://input', false, null, 0, 16385);
        $input = json_decode($raw ?: '', true);
        if (strlen($raw ?: '') > 16384 || !is_array($input) || array_keys($input) !== ['transactionId'] || !is_string($input['transactionId'])) {
            throw new EntitlementError(400, 'Only a transactionId is accepted.');
        }
        // Purchase and restoration use the same independently verified, idempotent path.
        $service->restore($user, $input['transactionId']);
    }
    respond(200, ['ok'=>true, 'subscription'=>$service->status($user),
        'appAccountToken'=>$service->accountToken($user), 'authorizationMode'=>$mode]);
} catch (EntitlementError $error) {
    respond($error->status, ['ok'=>false, 'message'=>$error->getMessage(), 'code'=>$error->errorCode]);
} catch (PDOException $error) {
    error_log('Blobular subscription database failure; SQLSTATE=' . $error->getCode());
    respond(503, ['ok'=>false, 'code'=>'subscription_schema_unavailable', 'message'=>'Subscription grant storage is unavailable. Contact support; recordings are unchanged.']);
} catch (Throwable $error) {
    respond(503, ['ok'=>false, 'code'=>'subscription_unavailable', 'message'=>'Subscription verification is unavailable. Retry later or contact support; do not purchase again.']);
}
