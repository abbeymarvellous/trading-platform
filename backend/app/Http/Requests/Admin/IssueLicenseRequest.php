<?php

namespace App\Http\Requests\Admin;

use Illuminate\Foundation\Http\FormRequest;

class IssueLicenseRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'subscription_ends_at' => ['sometimes', 'nullable', 'date'],
            'num_licensed_accounts' => ['sometimes', 'integer', 'min:1'],
        ];
    }
}
