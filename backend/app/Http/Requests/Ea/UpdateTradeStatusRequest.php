<?php

namespace App\Http\Requests\Ea;

use Illuminate\Foundation\Http\FormRequest;

class UpdateTradeStatusRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'license_key' => ['required', 'string'],
            'account_token' => ['required', 'string'],
            'status' => ['required', 'string', 'in:filled,closed_tp,closed_sl,cancelled'],
            'close_price' => ['nullable', 'numeric'],
        ];
    }
}
