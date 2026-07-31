<?php

namespace App\Http\Resources;

use App\Models\LicensedAccount;
use Illuminate\Http\Request;
use Illuminate\Http\Resources\Json\JsonResource;

/** @mixin LicensedAccount */
class LicensedAccountResource extends JsonResource
{
    public function toArray(Request $request): array
    {
        return [
            'id' => $this->id,
            'mt5_account_number' => $this->mt5_account_number,
            'broker_name' => $this->broker_name,
            // Only ever exposed once, at registration time -- never re-shown on
            // subsequent reads (the model also hides it by default via $hidden).
            'account_token' => $this->when($this->wasRecentlyCreated, $this->getRawOriginal('account_token')),
            'is_active' => $this->is_active,
            'registered_at' => $this->registered_at?->toIso8601String(),
        ];
    }
}
