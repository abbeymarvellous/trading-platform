<?php

namespace App\Http\Requests\Admin;

use Illuminate\Foundation\Http\FormRequest;

class StoreEaVersionRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'version_number' => ['required', 'string', 'max:50'],
            'release_notes' => ['sometimes', 'nullable', 'string'],
            'file' => ['required', 'file', 'mimes:ex4,ex5,zip', 'max:10240'],
        ];
    }
}
