<?php

namespace App\Models;

use App\Enums\EntryType;
use App\Enums\SignalDirection;
use Database\Factories\SignalFactory;
use Illuminate\Database\Eloquent\Factories\HasFactory;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;
use Illuminate\Database\Eloquent\Relations\HasMany;

class Signal extends Model
{
    /** @use HasFactory<SignalFactory> */
    use HasFactory;

    protected $fillable = [
        'pair_id',
        'direction',
        'entry_price',
        'sl_price',
        'tp_price',
        'entry_type',
        'parent_signal_id',
        'expiry_time',
        'reasoning_metadata',
    ];

    protected function casts(): array
    {
        return [
            'direction' => SignalDirection::class,
            'entry_type' => EntryType::class,
            'entry_price' => 'decimal:8',
            'sl_price' => 'decimal:8',
            'tp_price' => 'decimal:8',
            'expiry_time' => 'datetime',
            'reasoning_metadata' => 'array',
        ];
    }

    public function pair(): BelongsTo
    {
        return $this->belongsTo(Pair::class);
    }

    public function parent(): BelongsTo
    {
        return $this->belongsTo(Signal::class, 'parent_signal_id');
    }

    public function children(): HasMany
    {
        return $this->hasMany(Signal::class, 'parent_signal_id');
    }

    public function deliveries(): HasMany
    {
        return $this->hasMany(SignalDelivery::class);
    }

    public function tradeLogs(): HasMany
    {
        return $this->hasMany(TradeLog::class);
    }

    public function isExpired(): bool
    {
        return $this->expiry_time->isPast();
    }
}
