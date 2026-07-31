<?php

use App\Models\LicensedAccount;
use App\Models\Notification;
use App\Models\Subscriber;
use App\Services\GeoAbuseDetectionService;
use Database\Seeders\PlatformSettingsSeeder;

beforeEach(function () {
    $this->seed(PlatformSettingsSeeder::class); // abuse_detection_window_hours = 24
});

/**
 * A real GeoLite2 .mmdb file isn't available in CI/local test runs (it's a
 * manual download -- see README), so country resolution is overridden here
 * rather than testing against the real MaxMind database.
 */
function fakeGeoService(array $countrySequence): GeoAbuseDetectionService
{
    return new class($countrySequence) extends GeoAbuseDetectionService
    {
        private int $i = 0;

        public function __construct(private array $sequence) {}

        protected function resolveCountryCode(string $ip): ?string
        {
            return $this->sequence[$this->i++] ?? end($this->sequence);
        }
    };
}

test('a country change within the rolling window suspends the licensed account', function () {
    $subscriber = Subscriber::factory()->active()->create();
    $subscriber->settings()->create(['risk_mode' => 'percentage', 'risk_value' => 1]);
    $account = LicensedAccount::factory()->for($subscriber)->create();

    app()->instance(GeoAbuseDetectionService::class, fakeGeoService(['NG']));

    $this->getJson('/api/ea/pending-signals?'.http_build_query([
        'license_key' => $subscriber->license_key,
        'account_token' => $account->getRawOriginal('account_token'),
    ]))->assertSuccessful();

    expect($account->fresh()->is_active)->toBeTrue();

    app()->instance(GeoAbuseDetectionService::class, fakeGeoService(['US']));

    $this->getJson('/api/ea/pending-signals?'.http_build_query([
        'license_key' => $subscriber->license_key,
        'account_token' => $account->getRawOriginal('account_token'),
    ]))->assertSuccessful();

    expect($account->fresh()->is_active)->toBeFalse();
    expect(Notification::query()->where('subscriber_id', $subscriber->id)->where('type', 'account_suspended')->exists())->toBeTrue();
});

test('polling from the same country never triggers a suspension', function () {
    $subscriber = Subscriber::factory()->active()->create();
    $subscriber->settings()->create(['risk_mode' => 'percentage', 'risk_value' => 1]);
    $account = LicensedAccount::factory()->for($subscriber)->create();

    app()->instance(GeoAbuseDetectionService::class, fakeGeoService(['NG', 'NG', 'NG']));

    foreach (range(1, 3) as $_) {
        $this->getJson('/api/ea/pending-signals?'.http_build_query([
            'license_key' => $subscriber->license_key,
            'account_token' => $account->getRawOriginal('account_token'),
        ]))->assertSuccessful();
    }

    expect($account->fresh()->is_active)->toBeTrue();
});
