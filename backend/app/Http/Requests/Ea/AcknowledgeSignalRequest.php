<?php

namespace App\Http\Requests\Ea;

use Illuminate\Foundation\Http\FormRequest;
use Illuminate\Validation\Rule;

class AcknowledgeSignalRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        $isFailed = $this->input('status') === 'failed';

        return [
            'license_key' => ['required', 'string'],
            'account_token' => ['required', 'string'],
            'status' => ['nullable', 'string', 'in:open,failed'],
            'ticket_id' => [Rule::requiredIf(! $isFailed), 'nullable', 'string'],
            'lot_size' => [Rule::requiredIf(! $isFailed), 'nullable', 'numeric'],
            'open_price' => [Rule::requiredIf(! $isFailed), 'nullable', 'numeric'],
            'suggested_extended_tp' => ['nullable', 'numeric'],
        ];
    }
}
