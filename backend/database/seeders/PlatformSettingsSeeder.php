<?php

namespace Database\Seeders;

use App\Enums\PoiType;
use App\Models\PlatformSetting;
use Illuminate\Database\Seeder;

class PlatformSettingsSeeder extends Seeder
{
    public function run(): void
    {
        $allPoiTypes = json_encode(PoiType::values());

        $defaults = [
            'trial_days' => '14',
            'price_per_account_slot' => '50',
            'default_poi_tolerance_pct' => '0.1',
            'default_sl_buffer_pct' => '0.05',
            'default_zone_width_atr_multiplier' => '1.5',
            'default_poi_lookback_candles' => '50',
            'default_scob_stacking_risk_cap_pct' => '2',
            // Which POI types the analyzer considers at each timeframe, admin-
            // configurable with the same global-default + per-pair-override
            // pattern as the numeric tunables above (see pairs.enabled_*_pois_override).
            'default_enabled_daily_pois' => $allPoiTypes,
            'default_enabled_4h_pois' => $allPoiTypes,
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
