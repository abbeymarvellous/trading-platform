<?php

namespace App\Http\Resources;

use App\Models\TradeLog;
use Illuminate\Http\Request;
use Illuminate\Http\Resources\Json\JsonResource;

/** @mixin TradeLog */
class TradeLogResource extends JsonResource
{
    public function toArray(Request $request): array
    {
        return [
            'id' => $this->id,
            'signal_id' => $this->signal_id,
            'pair' => $this->whenLoaded('signal', fn () => $this->signal->pair?->symbol),
            'licensed_account_id' => $this->licensed_account_id,
            'ticket_id' => $this->ticket_id,
            'lot_size' => (float) $this->lot_size,
            'open_price' => (float) $this->open_price,
            'close_price' => $this->close_price !== null ? (float) $this->close_price : null,
            'status' => $this->status->value,
            'opened_at' => $this->opened_at?->toIso8601String(),
            'closed_at' => $this->closed_at?->toIso8601String(),
            'suggested_extended_tp' => $this->suggested_extended_tp !== null ? (float) $this->suggested_extended_tp : null,
            'confirmed_tp' => $this->confirmed_tp !== null ? (float) $this->confirmed_tp : null,
            'tp_update_pending' => $this->tp_update_pending,
        ];
    }
}
