<?php

namespace App\Http\Resources;

use App\Models\Signal;
use Illuminate\Http\Request;
use Illuminate\Http\Resources\Json\JsonResource;

/** @mixin Signal */
class SignalResource extends JsonResource
{
    public function toArray(Request $request): array
    {
        return [
            'id' => $this->id,
            'pair_id' => $this->pair_id,
            'direction' => $this->direction->value,
            'entry_price' => (float) $this->entry_price,
            'sl_price' => (float) $this->sl_price,
            'tp_price' => (float) $this->tp_price,
            'entry_type' => $this->entry_type->value,
            'parent_signal_id' => $this->parent_signal_id,
            'expiry_time' => $this->expiry_time->toIso8601String(),
            'reasoning_metadata' => $this->reasoning_metadata,
            'created_at' => $this->created_at->toIso8601String(),
        ];
    }
}
