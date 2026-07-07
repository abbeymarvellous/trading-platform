<?php

namespace App\Http\Requests\Admin;

use App\Enums\PoiType;
use App\Models\PlatformSetting;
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
            'value' => ['required', 'string', function (string $attribute, mixed $value, \Closure $fail) {
                $key = $this->route('key') ?? $this->input('key');

                if (! in_array($key, PlatformSetting::POI_LIST_KEYS, true)) {
                    return;
                }

                $decoded = json_decode($value, true);

                if (! is_array($decoded) || array_diff($decoded, PoiType::values()) !== []) {
                    $fail('The value must be a JSON array containing only valid POI type strings ('.implode(', ', PoiType::values()).').');
                }
            }],
        ];
    }
}
