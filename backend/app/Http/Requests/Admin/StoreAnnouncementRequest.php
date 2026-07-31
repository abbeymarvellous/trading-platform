<?php

namespace App\Http\Requests\Admin;

use Illuminate\Foundation\Http\FormRequest;
use Illuminate\Validation\Rule;

class StoreAnnouncementRequest extends FormRequest
{
    public function authorize(): bool
    {
        return true;
    }

    public function rules(): array
    {
        return [
            'title' => ['required', 'string', 'max:255'],
            'body' => ['required', 'string'],
            'channel' => ['required', 'string', 'in:dashboard,email,both'],
            'audience_type' => ['required', 'string', 'in:all,license_status,manual_list'],
            'audience_value' => [
                Rule::requiredIf(fn () => in_array($this->input('audience_type'), ['license_status', 'manual_list'], true)),
                'array',
            ],
        ];
    }
}
