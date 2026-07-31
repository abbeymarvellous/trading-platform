<?php

namespace Database\Seeders;

use App\Models\PlatformSetting;
use Illuminate\Database\Seeder;

class PlatformSettingsSeeder extends Seeder
{
    public function run(): void
    {
        $defaults = [
            'trial_days' => '14',
            'price_per_account_slot' => '50',
            'default_poi_tolerance_mode' => 'atr',
            'default_poi_tolerance_pct' => '0.1',
            // 0.0125% -- the midpoint of the real-chart-verified dividing
            // line between confirmed-valid (0.0065%-0.0103%) and
            // confirmed-invalid (0.0254%-0.0391%) key-level formations
            // from the July 2026 tolerance calibration investigation.
            'default_poi_tolerance_price_pct' => '0.000125',
            'default_sl_buffer_pct' => '0.05',
            'default_zone_width_atr_multiplier' => '1.5',
            'default_poi_lookback_candles' => '50',
            'default_scob_stacking_risk_cap_pct' => '2',
            // Pre-existing gap fixed alongside the tolerance-mode feature:
            // analyzer/config.py::_resolve_pair has always read these two
            // keys (falling back to them whenever a pair's own
            // enabled_daily_pois_override/enabled_4h_pois_override is
            // unset), but they were never actually seeded -- any real
            // pair without an explicit per-pair override would have hit a
            // KeyError the moment the analyzer polled this endpoint.
            'default_enabled_daily_pois' => '["ocl","resistance_key_level","support_key_level","rbs","sbr","inverse_ocl"]',
            'default_enabled_4h_pois' => '["ocl","resistance_key_level","support_key_level","rbs","sbr","inverse_ocl"]',
            'deriv_analyzer_enabled' => '1',
            'deriv_distribution_enabled' => '1',
            'forex_analyzer_enabled' => '1',
            'forex_distribution_enabled' => '1',
            // Not in the original spec list -- backs the admin-configurable
            // rolling window used by GeoAbuseDetectionService.
            'abuse_detection_window_hours' => '24',
        ];

        foreach ($defaults as $key => $value) {
            PlatformSetting::query()->firstOrCreate(['key' => $key], ['value' => $value]);
        }
    }
}
