<?php

namespace App\Models;

use App\Enums\TradeStatus;
use Database\Factories\TradeLogFactory;
use Illuminate\Database\Eloquent\Factories\HasFactory;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;

class TradeLog extends Model
{
    /** @use HasFactory<TradeLogFactory> */
    use HasFactory;

    protected $fillable = [
        'subscriber_id',
        'signal_id',
        'licensed_account_id',
        'ticket_id',
        'lot_size',
        'open_price',
        'close_price',
        'status',
        'opened_at',
        'closed_at',
        'suggested_extended_tp',
        'confirmed_tp',
        'tp_update_pending',
    ];

    protected function casts(): array
    {
        return [
            'status' => TradeStatus::class,
            'lot_size' => 'decimal:2',
            'open_price' => 'decimal:8',
            'close_price' => 'decimal:8',
            'opened_at' => 'datetime',
            'closed_at' => 'datetime',
            'suggested_extended_tp' => 'decimal:8',
            'confirmed_tp' => 'decimal:8',
            'tp_update_pending' => 'boolean',
        ];
    }

    public function subscriber(): BelongsTo
    {
        return $this->belongsTo(Subscriber::class);
    }

    public function signal(): BelongsTo
    {
        return $this->belongsTo(Signal::class);
    }

    public function licensedAccount(): BelongsTo
    {
        return $this->belongsTo(LicensedAccount::class);
    }
}
