<?php

namespace App\Http\Requests\Admin;

use App\Models\PlatformSetting;
use Illuminate\Foundation\Http\FormRequest;

class UpsertPlatformSettingRequest extends FormRequest
{
    // Same 6 POI type strings validated in Store/UpdatePairRequest for the
    // per-pair enabled_*_pois_override fields -- kept as a plain array
    // here rather than a shared enum for now (a PoiType enum exists on
    // another branch and is worth adopting later to remove this
    // duplication, but out of scope for this fix).
    private const VALID_POI_TYPES = [
        'ocl', 'resistance_key_level', 'support_key_level', 'rbs', 'sbr', 'inverse_ocl',
    ];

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

                if (! is_array($decoded) || array_diff($decoded, self::VALID_POI_TYPES) !== []) {
                    $fail('The value must be a JSON array containing only valid POI type strings ('.implode(', ', self::VALID_POI_TYPES).').');
                }
            }],
        ];
    }
}
