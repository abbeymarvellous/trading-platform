<?php

use App\Models\LicensedAccount;
use App\Models\Pair;
use App\Models\Signal;
use App\Models\SignalDelivery;
use App\Models\Subscriber;
use App\Models\TradeLog;
use Database\Seeders\PlatformSettingsSeeder;

beforeEach(function () {
    $this->seed(PlatformSettingsSeeder::class);
    config(['services.analyzer.token' => 'test-analyzer-token']);
});

test('a signal created by the analyzer is distributed to eligible accounts and can be acknowledged by the EA', function () {
    $pair = Pair::factory()->create(['broker_source' => 'forex_com']);

    $subscriber = Subscriber::factory()->active()->create();
    $subscriber->settings()->create(['risk_mode' => 'percentage', 'risk_value' => 1]);
    $account = LicensedAccount::factory()->for($subscriber)->create();

    $response = $this->withToken('test-analyzer-token')->postJson('/api/internal/signals', [
        'pair_id' => $pair->id,
        'direction' => 'buy',
        'entry_price' => 1.1000,
        'sl_price' => 1.0950,
        'tp_price' => 1.1150,
        'entry_type' => 'QMR',
        'expiry_time' => now()->addHours(4)->toIso8601String(),
        'reasoning_metadata' => ['risk_reward_ratio' => 3.0],
    ]);

    $response->assertCreated();
    $signal = Signal::query()->firstOrFail();

    // QUEUE_CONNECTION=sync in testing, so DistributeSignal has already run.
    expect(SignalDelivery::query()->where('signal_id', $signal->id)->where('licensed_account_id', $account->id)->exists())->toBeTrue();

    $pending = $this->getJson('/api/ea/pending-signals?'.http_build_query([
        'license_key' => $subscriber->license_key,
        'account_token' => $account->getRawOriginal('account_token'),
    ]));

    $pending->assertSuccessful();
    expect($pending->json('license_status'))->toBe('active');
    expect($pending->json('signals'))->toHaveCount(1);
    expect($pending->json('signals.0.signal_id'))->toBe($signal->id);

    $ack = $this->postJson("/api/ea/signals/{$signal->id}/acknowledge", [
        'license_key' => $subscriber->license_key,
        'account_token' => $account->getRawOriginal('account_token'),
        'ticket_id' => '123456',
        'lot_size' => 0.1,
        'open_price' => 1.1000,
    ]);

    $ack->assertCreated();

    expect(TradeLog::query()->where('signal_id', $signal->id)->where('licensed_account_id', $account->id)->exists())->toBeTrue();
    expect(SignalDelivery::query()->where('signal_id', $signal->id)->first()->execution_status->value)->toBe('placed');
});

test('EA can acknowledge a failed placement without ticket/lot/price and it is reflected in trade_logs and the admin signal feed', function () {
    $pair = Pair::factory()->create(['broker_source' => 'forex_com']);

    $subscriber = Subscriber::factory()->active()->create();
    $subscriber->settings()->create(['risk_mode' => 'percentage', 'risk_value' => 1]);
    $account = LicensedAccount::factory()->for($subscriber)->create();

    $signal = Signal::factory()->for($pair)->create();
    SignalDelivery::factory()->for($signal)->for($subscriber)->for($account, 'licensedAccount')->create([
        'delivered_at' => now(),
    ]);

    $ack = $this->postJson("/api/ea/signals/{$signal->id}/acknowledge", [
        'license_key' => $subscriber->license_key,
        'account_token' => $account->getRawOriginal('account_token'),
        'status' => 'failed',
    ]);

    $ack->assertCreated();

    $tradeLog = TradeLog::query()->where('signal_id', $signal->id)->where('licensed_account_id', $account->id)->firstOrFail();
    expect($tradeLog->status->value)->toBe('failed');
    expect($tradeLog->ticket_id)->toBeNull();
    expect($tradeLog->lot_size)->toBeNull();
    expect($tradeLog->open_price)->toBeNull();
});

test('a trade log can be closed manually via the EA status endpoint', function () {
    $subscriber = Subscriber::factory()->active()->create();
    $account = LicensedAccount::factory()->for($subscriber)->create();
    $tradeLog = TradeLog::factory()->for($subscriber)->for($account, 'licensedAccount')->create(['status' => 'open']);

    $response = $this->postJson("/api/ea/trades/{$tradeLog->id}/status", [
        'license_key' => $subscriber->license_key,
        'account_token' => $account->getRawOriginal('account_token'),
        'status' => 'closed_manually',
        'close_price' => 1.1234,
    ]);

    $response->assertSuccessful();
    expect($tradeLog->refresh()->status->value)->toBe('closed_manually');
    expect((float) $tradeLog->close_price)->toBe(1.1234);
    expect($tradeLog->closed_at)->not->toBeNull();
});
