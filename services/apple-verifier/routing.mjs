import { APIException, VerificationException, VerificationStatus } from '@apple/app-store-server-library';

// Never route from unverified client JSON/JWS. Apple's API/SDK alone decides
// whether the independently configured Sandbox verifier may be attempted.
export function environmentRouter(production, sandbox) {
  return {
    async transaction(id, accountToken) {
      try { return await production.transaction(id, accountToken); }
      catch (error) {
        if (!(error instanceof APIException) || error.httpStatusCode !== 404 || error.apiError !== 4040010) throw error;
        return sandbox.transaction(id, accountToken);
      }
    },
    async notification(signedPayload) {
      try { return await production.notification(signedPayload); }
      catch (error) {
        if (!(error instanceof VerificationException) || ![VerificationStatus.INVALID_ENVIRONMENT,VerificationStatus.INVALID_APP_IDENTIFIER].includes(error.status)) throw error;
        return sandbox.notification(signedPayload);
      }
    },
  };
}

