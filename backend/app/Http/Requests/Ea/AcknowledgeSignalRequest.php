<?php

namespace App\Http\Requests\Ea;

use Illuminate\Foundation\Http\FormRequest;

class AcknowledgeSignalRequest extends FormRequest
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
            'ticket_id' => ['required', 'string'],
            'lot_size' => ['required', 'numeric'],
            'open_price' => ['required', 'numeric'],
            'suggested_extended_tp' => ['nullable', 'numeric'],
        ];
    }
}
