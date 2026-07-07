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
