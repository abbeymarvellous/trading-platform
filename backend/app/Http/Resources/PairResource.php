<?php

namespace App\Http\Resources;

use App\Models\Pair;
use Illuminate\Http\Request;
use Illuminate\Http\Resources\Json\JsonResource;

/** @mixin Pair */
class PairResource extends JsonResource
{
    public function toArray(Request $request): array
    {
        return [
            'id' => $this->id,
            'symbol' => $this->symbol,
            'broker_source' => $this->broker_source->value,
            'entry_model_preference' => $this->entry_model_preference->value,
            'is_active' => $this->is_active,
            'poi_tolerance_mode_override' => $this->poi_tolerance_mode_override,
            'poi_tolerance_pct_override' => $this->poi_tolerance_pct_override !== null ? (float) $this->poi_tolerance_pct_override : null,
            'poi_tolerance_price_pct_override' => $this->poi_tolerance_price_pct_override !== null ? (float) $this->poi_tolerance_price_pct_override : null,
            'sl_buffer_pct_override' => $this->sl_buffer_pct_override !== null ? (float) $this->sl_buffer_pct_override : null,
            'zone_width_atr_multiplier_override' => $this->zone_width_atr_multiplier_override !== null ? (float) $this->zone_width_atr_multiplier_override : null,
            'poi_lookback_candles_override' => $this->poi_lookback_candles_override,
            'scob_stacking_risk_cap_pct_override' => $this->scob_stacking_risk_cap_pct_override !== null ? (float) $this->scob_stacking_risk_cap_pct_override : null,
            'enabled_daily_pois_override' => $this->enabled_daily_pois_override,
            'enabled_4h_pois_override' => $this->enabled_4h_pois_override,
        ];
    }
}
