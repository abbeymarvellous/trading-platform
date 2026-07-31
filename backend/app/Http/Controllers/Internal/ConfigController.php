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
                // 'id' and the two enabled_*_pois_override fields below were
                // missing entirely until this fix -- analyzer/config.py's
                // PairConfig-resolution has always required 'id' (a plain
                // dict[] access, so a real KeyError) and reads the other two
                // via .get() with a fallback to the (also previously
                // unseeded) default_enabled_*_pois settings. Neither gap was
                // related to the tolerance-mode feature this fix shipped
                // alongside; found while wiring that feature through this
                // exact array.
                'id' => $pair->id,
                'symbol' => $pair->symbol,
                'broker_source' => $pair->broker_source->value,
                'entry_model_preference' => $pair->entry_model_preference->value,
                'is_active' => $pair->is_active,
                'poi_tolerance_mode_override' => $pair->poi_tolerance_mode_override,
                'poi_tolerance_pct_override' => $pair->poi_tolerance_pct_override !== null ? (float) $pair->poi_tolerance_pct_override : null,
                'poi_tolerance_price_pct_override' => $pair->poi_tolerance_price_pct_override !== null ? (float) $pair->poi_tolerance_price_pct_override : null,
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
