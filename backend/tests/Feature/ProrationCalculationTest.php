<?php

use App\Models\Subscriber;
use App\Services\ProrationService;
use Database\Seeders\PlatformSettingsSeeder;
use Illuminate\Support\Carbon;

beforeEach(function () {
    $this->seed(PlatformSettingsSeeder::class); // price_per_account_slot = 50
});

test('adding a slot right after renewal charges close to the full price', function () {
    Carbon::setTestNow('2026-01-01 00:00:00');

    $subscriber = Subscriber::factory()->active()->create([
        'subscription_ends_at' => Carbon::parse('2026-01-30'), // ~29 days remaining of a ~30 day cycle
    ]);

    $amount = app(ProrationService::class)->calculateAddSlotCharge($subscriber, 1);

    expect($amount)->toBeGreaterThan(40.0)->toBeLessThanOrEqual(50.0);

    Carbon::setTestNow();
});

test('adding a slot near the end of the cycle charges only a small fraction of the price', function () {
    Carbon::setTestNow('2026-01-29 00:00:00');

    $subscriber = Subscriber::factory()->active()->create([
        'subscription_ends_at' => Carbon::parse('2026-01-30'), // 1 day remaining
    ]);

    $amount = app(ProrationService::class)->calculateAddSlotCharge($subscriber, 1);

    expect($amount)->toBeGreaterThan(0.0)->toBeLessThan(10.0);

    Carbon::setTestNow();
});

test('proration scales linearly with the number of additional slots', function () {
    Carbon::setTestNow('2026-01-15 00:00:00');

    $subscriber = Subscriber::factory()->active()->create([
        'subscription_ends_at' => Carbon::parse('2026-01-30'),
    ]);

    $service = app(ProrationService::class);

    $oneSlot = $service->calculateAddSlotCharge($subscriber, 1);
    $threeSlots = $service->calculateAddSlotCharge($subscriber, 3);

    // Each call rounds to 2dp independently, so allow a 1-cent tolerance
    // rather than asserting exact equality against float rounding order.
    expect(abs($threeSlots - ($oneSlot * 3)))->toBeLessThanOrEqual(0.01);

    Carbon::setTestNow();
});
