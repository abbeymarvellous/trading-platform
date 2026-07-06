<?php

namespace App\Models;

use Database\Factories\LicensedAccountFactory;
use Illuminate\Database\Eloquent\Factories\HasFactory;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;
use Illuminate\Database\Eloquent\Relations\HasMany;
use Illuminate\Database\Eloquent\SoftDeletes;

class LicensedAccount extends Model
{
    /** @use HasFactory<LicensedAccountFactory> */
    use HasFactory, SoftDeletes;

    protected $fillable = [
        'subscriber_id',
        'mt5_account_number',
        'broker_name',
        'account_token',
        'is_active',
        'registered_at',
        'last_seen_ip',
        'last_seen_country_code',
        'last_seen_at',
        'last_reported_ea_version',
    ];

    protected $hidden = [
        'account_token',
    ];

    protected function casts(): array
    {
        return [
            'is_active' => 'boolean',
            'registered_at' => 'datetime',
            'last_seen_at' => 'datetime',
        ];
    }

    public function subscriber(): BelongsTo
    {
        return $this->belongsTo(Subscriber::class);
    }

    public function signalDeliveries(): HasMany
    {
        return $this->hasMany(SignalDelivery::class);
    }

    public function tradeLogs(): HasMany
    {
        return $this->hasMany(TradeLog::class);
    }
}
