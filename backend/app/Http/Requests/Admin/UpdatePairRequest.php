<?php

namespace App\Http\Requests\Admin;

use Illuminate\Foundation\Http\FormRequest;

class UpdatePairRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'symbol' => ['sometimes', 'string', 'max:255'],
            'broker_source' => ['sometimes', 'string', 'in:deriv,forex_com'],
            'entry_model_preference' => ['sometimes', 'string', 'in:QMR,SBR_RBS'],
            'is_active' => ['sometimes', 'boolean'],
            'poi_tolerance_mode_override' => ['sometimes', 'nullable', 'string', 'in:atr,price_pct'],
            'poi_tolerance_pct_override' => ['sometimes', 'nullable', 'numeric'],
            'poi_tolerance_price_pct_override' => ['sometimes', 'nullable', 'numeric'],
            'sl_buffer_pct_override' => ['sometimes', 'nullable', 'numeric'],
            'zone_width_atr_multiplier_override' => ['sometimes', 'nullable', 'numeric'],
            'poi_lookback_candles_override' => ['sometimes', 'nullable', 'integer'],
            'scob_stacking_risk_cap_pct_override' => ['sometimes', 'nullable', 'numeric'],
            'enabled_daily_pois_override' => ['sometimes', 'nullable', 'array'],
            'enabled_daily_pois_override.*' => ['string', 'in:ocl,resistance_key_level,support_key_level,rbs,sbr,inverse_ocl'],
            'enabled_4h_pois_override' => ['sometimes', 'nullable', 'array'],
            'enabled_4h_pois_override.*' => ['string', 'in:ocl,resistance_key_level,support_key_level,rbs,sbr,inverse_ocl'],
        ];
    }
}
