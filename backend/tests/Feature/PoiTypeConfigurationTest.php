<?php

use App\Models\AdminUser;
use App\Models\Pair;
use Database\Seeders\PlatformSettingsSeeder;
use Laravel\Sanctum\Sanctum;

beforeEach(function () {
    $this->seed(PlatformSettingsSeeder::class);
    config(['services.analyzer.token' => 'test-analyzer-token']);
});

test('internal config exposes the global POI defaults and per-pair overrides', function () {
    $pair = Pair::factory()->create([
        'enabled_daily_pois_override' => ['ocl', 'rbs'],
    ]);

    $response = $this->withToken('test-analyzer-token')->getJson('/api/internal/config');

    $response->assertSuccessful();

    expect(json_decode($response->json('settings.default_enabled_daily_pois'), true))
        ->toBe(['ocl', 'resistance_key_level', 'support_key_level', 'rbs', 'sbr', 'inverse_ocl']);
    expect(json_decode($response->json('settings.default_enabled_4h_pois'), true))
        ->toBe(['ocl', 'resistance_key_level', 'support_key_level', 'rbs', 'sbr', 'inverse_ocl']);

    $pairPayload = collect($response->json('pairs'))->firstWhere('symbol', $pair->symbol);

    expect($pairPayload['enabled_daily_pois_override'])->toBe(['ocl', 'rbs']);
    expect($pairPayload['enabled_4h_pois_override'])->toBeNull();
});

test('admin can set a per-pair POI override through the existing pairs update endpoint', function () {
    $admin = AdminUser::factory()->create();
    Sanctum::actingAs($admin, ['*'], 'admin');

    $pair = Pair::factory()->create();

    $response = $this->putJson("/api/admin/pairs/{$pair->id}", [
        'enabled_4h_pois_override' => ['sbr', 'inverse_ocl'],
    ]);

    $response->assertSuccessful();
    expect($response->json('data.enabled_4h_pois_override'))->toBe(['sbr', 'inverse_ocl']);
    expect($pair->fresh()->enabled_4h_pois_override)->toBe(['sbr', 'inverse_ocl']);
});

test('admin cannot set an invalid POI type via the pairs update endpoint', function () {
    $admin = AdminUser::factory()->create();
    Sanctum::actingAs($admin, ['*'], 'admin');

    $pair = Pair::factory()->create();

    $response = $this->putJson("/api/admin/pairs/{$pair->id}", [
        'enabled_daily_pois_override' => ['not_a_real_poi_type'],
    ]);

    $response->assertStatus(422);
});

test('admin can update the global POI default via the existing platform-settings endpoint', function () {
    $admin = AdminUser::factory()->create();
    Sanctum::actingAs($admin, ['*'], 'admin');

    $response = $this->putJson('/api/admin/platform-settings/default_enabled_daily_pois', [
        'key' => 'default_enabled_daily_pois',
        'value' => json_encode(['ocl', 'rbs']),
    ]);

    $response->assertSuccessful();
    expect(json_decode($response->json('data.value'), true))->toBe(['ocl', 'rbs']);
});

test('the platform-settings endpoint rejects an invalid POI type in a POI-list setting', function () {
    $admin = AdminUser::factory()->create();
    Sanctum::actingAs($admin, ['*'], 'admin');

    $response = $this->putJson('/api/admin/platform-settings/default_enabled_4h_pois', [
        'key' => 'default_enabled_4h_pois',
        'value' => json_encode(['not_a_real_poi_type']),
    ]);

    $response->assertStatus(422);
});

test('the platform-settings endpoint rejects malformed JSON in a POI-list setting', function () {
    $admin = AdminUser::factory()->create();
    Sanctum::actingAs($admin, ['*'], 'admin');

    $response = $this->putJson('/api/admin/platform-settings/default_enabled_daily_pois', [
        'key' => 'default_enabled_daily_pois',
        'value' => 'not valid json at all',
    ]);

    $response->assertStatus(422);
});

test('the platform-settings endpoint does not apply POI validation to unrelated keys', function () {
    $admin = AdminUser::factory()->create();
    Sanctum::actingAs($admin, ['*'], 'admin');

    $response = $this->putJson('/api/admin/platform-settings/default_sl_buffer_pct', [
        'key' => 'default_sl_buffer_pct',
        'value' => '0.08',
    ]);

    $response->assertSuccessful();
});

test('the tolerance-mode override validates against the atr/price_pct enum on the pairs update endpoint', function () {
    $admin = AdminUser::factory()->create();
    Sanctum::actingAs($admin, ['*'], 'admin');

    $pair = Pair::factory()->create();

    $rejected = $this->putJson("/api/admin/pairs/{$pair->id}", [
        'poi_tolerance_mode_override' => 'not_a_real_mode',
    ]);
    $rejected->assertStatus(422);

    $accepted = $this->putJson("/api/admin/pairs/{$pair->id}", [
        'poi_tolerance_mode_override' => 'price_pct',
        'poi_tolerance_price_pct_override' => 0.00013,
    ]);
    $accepted->assertSuccessful();
    expect($pair->fresh()->poi_tolerance_mode_override)->toBe('price_pct');
    expect((float) $pair->fresh()->poi_tolerance_price_pct_override)->toBe(0.00013);
});
