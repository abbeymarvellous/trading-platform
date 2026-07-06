<?php

namespace App\Http\Requests\Admin;

use Illuminate\Foundation\Http\FormRequest;

class StorePairRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'symbol' => ['required', 'string', 'max:255'],
            'broker_source' => ['required', 'string', 'in:deriv,forex_com'],
            'entry_model_preference' => ['sometimes', 'string', 'in:QMR,SBR_RBS'],
            'is_active' => ['sometimes', 'boolean'],
            'poi_tolerance_pct_override' => ['sometimes', 'nullable', 'numeric'],
            'zone_width_atr_multiplier_override' => ['sometimes', 'nullable', 'numeric'],
            'poi_lookback_candles_override' => ['sometimes', 'nullable', 'integer'],
            'scob_stacking_risk_cap_pct_override' => ['sometimes', 'nullable', 'numeric'],
        ];
    }
}
