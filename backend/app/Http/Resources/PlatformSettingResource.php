<?php

namespace App\Http\Resources;

use App\Models\PlatformSetting;
use Illuminate\Http\Request;
use Illuminate\Http\Resources\Json\JsonResource;

/** @mixin PlatformSetting */
class PlatformSettingResource extends JsonResource
{
    public function toArray(Request $request): array
    {
        $isSensitive = PlatformSetting::isSensitive($this->key);

        return [
            'key' => $this->key,
            // Sensitive values (currently: resend_api_key) are stored encrypted and
            // must never be returned decrypted -- only a masked "configured"
            // placeholder is exposed once a value has been set.
            'value' => $isSensitive
                ? ($this->value !== null ? '••••••••' : null)
                : $this->value,
            'is_sensitive' => $isSensitive,
        ];
    }
}
