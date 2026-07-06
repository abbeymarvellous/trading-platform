<?php

namespace App\Models;

use App\Enums\ExecutionStatus;
use Database\Factories\SignalDeliveryFactory;
use Illuminate\Database\Eloquent\Factories\HasFactory;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;

class SignalDelivery extends Model
{
    /** @use HasFactory<SignalDeliveryFactory> */
    use HasFactory;

    protected $fillable = [
        'signal_id',
        'subscriber_id',
        'licensed_account_id',
        'delivered_at',
        'acknowledged_at',
        'execution_status',
    ];

    protected function casts(): array
    {
        return [
            'delivered_at' => 'datetime',
            'acknowledged_at' => 'datetime',
            'execution_status' => ExecutionStatus::class,
        ];
    }

    public function signal(): BelongsTo
    {
        return $this->belongsTo(Signal::class);
    }

    public function subscriber(): BelongsTo
    {
        return $this->belongsTo(Subscriber::class);
    }

    public function licensedAccount(): BelongsTo
    {
        return $this->belongsTo(LicensedAccount::class);
    }
}
