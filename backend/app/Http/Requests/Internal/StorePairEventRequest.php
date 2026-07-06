<?php

namespace App\Http\Requests\Internal;

use Illuminate\Foundation\Http\FormRequest;

class StorePairEventRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'event_type' => ['required', 'string', 'in:daily_setup_sighted,h4_breakout,h4_rejection,h1_breakout'],
            'metadata' => ['sometimes', 'array'],
        ];
    }
}
