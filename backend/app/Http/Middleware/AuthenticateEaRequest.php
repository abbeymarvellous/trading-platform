<?php

namespace App\Http\Middleware;

use App\Models\LicensedAccount;
use App\Models\Subscriber;
use App\Services\GeoAbuseDetectionService;
use Closure;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;

/**
 * EA requests authenticate with a (license_key, account_token) pair instead of
 * a Sanctum token -- the license key alone is not enough to prevent a leaked
 * key from being usable, since it must match the specific registered account.
 *
 * On success, the resolved Subscriber and LicensedAccount are attached to the
 * request so controllers don't need to re-query them, and this is also the
 * single choke point every EA request passes through, so the rolling-window
 * abuse detection check runs here rather than being duplicated per-endpoint.
 */
class AuthenticateEaRequest
{
    public function __construct(private readonly GeoAbuseDetectionService $abuseDetection) {}

    public function handle(Request $request, Closure $next): Response
    {
        $licenseKey = (string) $request->input('license_key');
        $accountToken = (string) $request->input('account_token');

        if ($licenseKey === '' || $accountToken === '') {
            return response()->json(['message' => 'license_key and account_token are required.'], 401);
        }

        $subscriber = Subscriber::query()->where('license_key', $licenseKey)->first();
        $licensedAccount = $subscriber
            ? LicensedAccount::query()
                ->where('subscriber_id', $subscriber->id)
                ->where('account_token', $accountToken)
                ->first()
            : null;

        if (! $subscriber || ! $licensedAccount) {
            return response()->json(['message' => 'Invalid license_key or account_token.'], 401);
        }

        $this->abuseDetection->evaluate($licensedAccount, $request->ip());

        $request->attributes->set('subscriber', $subscriber);
        $request->attributes->set('licensedAccount', $licensedAccount->fresh());

        return $next($request);
    }
}
