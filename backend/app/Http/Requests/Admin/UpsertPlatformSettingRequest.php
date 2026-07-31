<?php

namespace App\Http\Requests\Admin;

use Illuminate\Foundation\Http\FormRequest;

class UpsertPlatformSettingRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'key' => ['required', 'string', 'max:255'],
            // Sensitive keys only ever accept a full replacement value, never a
            // partial edit -- there is nothing to merge since we never return
            // the decrypted value for the client to build a diff against.
            'value' => ['required', 'string'],
        ];
    }
}
