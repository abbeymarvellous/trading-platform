<?php

namespace App\Http\Requests\Subscriber;

use Illuminate\Foundation\Http\FormRequest;

class UpdateSubscriberSettingsRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'risk_mode' => ['sometimes', 'string', 'in:fixed_lot,percentage'],
            'risk_value' => ['sometimes', 'numeric', 'min:0'],
            'max_total_risk_pct' => ['sometimes', 'nullable', 'numeric', 'min:0', 'max:100'],
            'allow_scob_addons' => ['sometimes', 'boolean'],
            'allow_continuation_entries' => ['sometimes', 'boolean'],
            'allow_multi_pair_positions' => ['sometimes', 'boolean'],
        ];
    }
}
