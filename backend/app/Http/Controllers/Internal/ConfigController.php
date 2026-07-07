<?php

namespace App\Http\Controllers\Internal;

use App\Http\Controllers\Controller;
use App\Models\Pair;
use App\Models\PlatformSetting;
use Illuminate\Http\JsonResponse;

class ConfigController extends Controller
{
    /**
     * Polled periodically by the Python analyzer so it can pick up
     * admin-configured pairs/settings changes without a redeploy.
     */
    public function index(): JsonResponse
    {
        $pairs = Pair::query()
            ->where('is_active', true)
            ->get()
            ->map(fn (Pair $pair) => [
                'symbol' => $pair->symbol,
                'broker_source' => $pair->broker_source->value,
                'entry_model_preference' => $pair->entry_model_preference->value,
                'is_active' => $pair->is_active,
                'poi_tolerance_pct_override' => $pair->poi_tolerance_pct_override !== null ? (float) $pair->poi_tolerance_pct_override : null,
                'sl_buffer_pct_override' => $pair->sl_buffer_pct_override !== null ? (float) $pair->sl_buffer_pct_override : null,
                'zone_width_atr_multiplier_override' => $pair->zone_width_atr_multiplier_override !== null ? (float) $pair->zone_width_atr_multiplier_override : null,
                'poi_lookback_candles_override' => $pair->poi_lookback_candles_override,
                'scob_stacking_risk_cap_pct_override' => $pair->scob_stacking_risk_cap_pct_override !== null ? (float) $pair->scob_stacking_risk_cap_pct_override : null,
                'enabled_daily_pois_override' => $pair->enabled_daily_pois_override,
                'enabled_4h_pois_override' => $pair->enabled_4h_pois_override,
            ]);

        $settings = PlatformSetting::query()
            ->whereNotIn('key', PlatformSetting::SENSITIVE_KEYS)
            ->pluck('value', 'key');

        return response()->json([
            'pairs' => $pairs,
            'settings' => $settings,
        ]);
    }
}
