<?php

use App\Models\LicensedAccount;
use App\Models\Subscriber;
use Laravel\Sanctum\Sanctum;

test('a subscriber cannot register more MT5 accounts than they are licensed for', function () {
    $subscriber = Subscriber::factory()->active()->create(['num_licensed_accounts' => 1]);
    LicensedAccount::factory()->for($subscriber)->create();

    Sanctum::actingAs($subscriber, ['*'], 'subscriber');

    $response = $this->postJson('/api/subscriber/accounts', [
        'mt5_account_number' => '999999',
        'broker_name' => 'Deriv',
    ]);

    $response->assertStatus(422);
    expect($subscriber->licensedAccounts()->count())->toBe(1);
});

test('a subscriber can register an MT5 account while under their slot cap', function () {
    $subscriber = Subscriber::factory()->active()->create(['num_licensed_accounts' => 2]);
    LicensedAccount::factory()->for($subscriber)->create();

    Sanctum::actingAs($subscriber, ['*'], 'subscriber');

    $response = $this->postJson('/api/subscriber/accounts', [
        'mt5_account_number' => '999999',
        'broker_name' => 'Deriv',
    ]);

    $response->assertCreated();
    expect($subscriber->licensedAccounts()->count())->toBe(2);
});
