<?php

namespace App\Http\Requests\Admin;

use App\Enums\PoiType;
use Illuminate\Foundation\Http\FormRequest;
use Illuminate\Validation\Rule;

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
            'poi_tolerance_pct_override' => ['sometimes', 'nullable', 'numeric'],
            'sl_buffer_pct_override' => ['sometimes', 'nullable', 'numeric'],
            'zone_width_atr_multiplier_override' => ['sometimes', 'nullable', 'numeric'],
            'poi_lookback_candles_override' => ['sometimes', 'nullable', 'integer'],
            'scob_stacking_risk_cap_pct_override' => ['sometimes', 'nullable', 'numeric'],
            'enabled_daily_pois_override' => ['sometimes', 'nullable', 'array'],
            'enabled_daily_pois_override.*' => [Rule::in(PoiType::values())],
            'enabled_4h_pois_override' => ['sometimes', 'nullable', 'array'],
            'enabled_4h_pois_override.*' => [Rule::in(PoiType::values())],
        ];
    }
}
