<?php

namespace App\Services;

use App\Enums\NotificationType;
use App\Jobs\SendAbuseSuspensionAdminAlert;
use App\Models\LicensedAccount;
use App\Models\Notification as NotificationModel;
use App\Models\PlatformSetting;
use GeoIp2\Database\Reader;
use Illuminate\Support\Facades\Log;

/**
 * Suspends a licensed_account when its poll requests suddenly come from a
 * different country than its own recent history -- a leaked license key
 * used from another location is the primary threat model, not a legitimate
 * subscriber occasionally changing IP within the same country (e.g. mobile
 * carrier NAT), which this deliberately does NOT flag.
 *
 * Country resolution uses a local MaxMind GeoLite2 database (no external API
 * call per request, which matters at 500+ subscribers polling every 15-30s).
 * If the .mmdb file isn't present yet (see README), lookups are skipped
 * entirely rather than blocking EA requests.
 */
class GeoAbuseDetectionService
{
    public function evaluate(LicensedAccount $account, ?string $ip): void
    {
        if (! $ip) {
            return;
        }

        $countryCode = $this->resolveCountryCode($ip);

        if ($countryCode === null) {
            return;
        }

        $windowHours = (int) PlatformSetting::get('abuse_detection_window_hours', config('geoip.default_window_hours'));

        $isSuspiciousChange = $account->last_seen_country_code !== null
            && $account->last_seen_country_code !== $countryCode
            && $account->last_seen_at !== null
            && $account->last_seen_at->greaterThan(now()->subHours($windowHours));

        $account->forceFill([
            'last_seen_ip' => $ip,
            'last_seen_country_code' => $countryCode,
            'last_seen_at' => now(),
        ]);

        if ($isSuspiciousChange && $account->is_active) {
            $account->is_active = false;
            $account->save();

            $this->notifySuspension($account);

            return;
        }

        $account->save();
    }

    /**
     * Protected (not private) so tests can override country resolution
     * without needing a real GeoLite2 .mmdb file on disk.
     */
    protected function resolveCountryCode(string $ip): ?string
    {
        $path = config('geoip.database_path');

        if (! is_string($path) || ! is_file($path)) {
            return null;
        }

        try {
            return (new Reader($path))->country($ip)->country->isoCode;
        } catch (\Throwable $e) {
            // Private/reserved IPs (e.g. local dev, ::1) and lookup misses land
            // here -- fail open rather than blocking the EA request.
            Log::info('GeoIP country lookup skipped', ['ip' => $ip, 'reason' => $e->getMessage()]);

            return null;
        }
    }

    private function notifySuspension(LicensedAccount $account): void
    {
        NotificationModel::query()->create([
            'subscriber_id' => $account->subscriber_id,
            'type' => NotificationType::AccountSuspended,
            'title' => 'One of your MT5 accounts was temporarily suspended',
            'body' => "Account {$account->mt5_account_number} ({$account->broker_name}) was suspended after unusual "
                .'sign-in activity was detected (a different country than its recent pattern). This is a precaution, '
                .'not a permanent ban -- contact support if this looks wrong and we will reinstate it.',
        ]);

        SendAbuseSuspensionAdminAlert::dispatch($account->id);
    }
}
