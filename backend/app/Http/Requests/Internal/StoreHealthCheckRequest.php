<?php

namespace App\Http\Requests\Internal;

use Illuminate\Foundation\Http\FormRequest;

class StoreHealthCheckRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'feed' => ['required', 'string', 'in:deriv,forex_com'],
            'timestamp' => ['required', 'date'],
        ];
    }
}
