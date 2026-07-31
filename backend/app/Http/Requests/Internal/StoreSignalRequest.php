<?php

namespace App\Http\Requests\Internal;

use Illuminate\Foundation\Http\FormRequest;

class StoreSignalRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'pair_id' => ['required', 'integer', 'exists:pairs,id'],
            'direction' => ['required', 'string', 'in:buy,sell'],
            'entry_price' => ['required', 'numeric'],
            'sl_price' => ['required', 'numeric'],
            'tp_price' => ['required', 'numeric'],
            'entry_type' => ['required', 'string', 'in:QMR,SBR,RBS,SCOB_addon'],
            'parent_signal_id' => ['nullable', 'integer', 'exists:signals,id'],
            'expiry_time' => ['required', 'date'],
            'reasoning_metadata' => ['required', 'array'],
        ];
    }
}
