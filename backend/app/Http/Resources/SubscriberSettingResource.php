<?php

namespace App\Http\Resources;

use App\Models\SubscriberSetting;
use Illuminate\Http\Request;
use Illuminate\Http\Resources\Json\JsonResource;

/** @mixin SubscriberSetting */
class SubscriberSettingResource extends JsonResource
{
    public function toArray(Request $request): array
    {
        return [
            'risk_mode' => $this->risk_mode->value,
            'risk_value' => (float) $this->risk_value,
            'max_total_risk_pct' => $this->max_total_risk_pct !== null ? (float) $this->max_total_risk_pct : null,
            'allow_scob_addons' => $this->allow_scob_addons,
            'allow_continuation_entries' => $this->allow_continuation_entries,
            'allow_multi_pair_positions' => $this->allow_multi_pair_positions,
        ];
    }
}
