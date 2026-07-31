<?php

use App\Models\LicensedAccount;
use App\Models\Subscriber;
use Database\Seeders\PlatformSettingsSeeder;

beforeEach(function () {
    $this->seed(PlatformSettingsSeeder::class);
});

test('pending-signals reports an explicit expired status for a subscriber past their trial with no signals', function () {
    $subscriber = Subscriber::factory()->trialExpired()->create();
    $subscriber->settings()->create(['risk_mode' => 'percentage', 'risk_value' => 1]);
    $account = LicensedAccount::factory()->for($subscriber)->create();

    $response = $this->getJson('/api/ea/pending-signals?'.http_build_query([
        'license_key' => $subscriber->license_key,
        'account_token' => $account->getRawOriginal('account_token'),
    ]));

    $response->assertSuccessful();
    expect($response->json('license_status'))->toBe('expired');
    expect($response->json('account_suspended'))->toBeFalse();
    expect($response->json('signals'))->toBe([]);
});

test('pending-signals reports account_suspended for a deactivated licensed account even with an active license', function () {
    $subscriber = Subscriber::factory()->active()->create();
    $subscriber->settings()->create(['risk_mode' => 'percentage', 'risk_value' => 1]);
    $account = LicensedAccount::factory()->for($subscriber)->create(['is_active' => false]);

    $response = $this->getJson('/api/ea/pending-signals?'.http_build_query([
        'license_key' => $subscriber->license_key,
        'account_token' => $account->getRawOriginal('account_token'),
    ]));

    $response->assertSuccessful();
    expect($response->json('license_status'))->toBe('active');
    expect($response->json('account_suspended'))->toBeTrue();
    expect($response->json('signals'))->toBe([]);
});

test('an invalid license_key/account_token pair is rejected', function () {
    $response = $this->getJson('/api/ea/pending-signals?'.http_build_query([
        'license_key' => 'does-not-exist',
        'account_token' => 'also-does-not-exist',
    ]));

    $response->assertUnauthorized();
});
