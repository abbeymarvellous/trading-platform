<?php

namespace App\Http\Requests\Subscriber;

use Illuminate\Foundation\Http\FormRequest;

class StoreLicensedAccountRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'mt5_account_number' => ['required', 'string', 'max:255'],
            'broker_name' => ['required', 'string', 'max:255'],
        ];
    }
}
