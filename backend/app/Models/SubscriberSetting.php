<?php

namespace App\Models;

use App\Enums\RiskMode;
use Database\Factories\SubscriberSettingFactory;
use Illuminate\Database\Eloquent\Factories\HasFactory;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;

class SubscriberSetting extends Model
{
    /** @use HasFactory<SubscriberSettingFactory> */
    use HasFactory;

    protected $fillable = [
        'subscriber_id',
        'risk_mode',
        'risk_value',
        'allow_scob_addons',
        'allow_continuation_entries',
        'allow_multi_pair_positions',
        'max_total_risk_pct',
    ];

    protected function casts(): array
    {
        return [
            'risk_mode' => RiskMode::class,
            'risk_value' => 'decimal:2',
            'allow_scob_addons' => 'boolean',
            'allow_continuation_entries' => 'boolean',
            'allow_multi_pair_positions' => 'boolean',
            'max_total_risk_pct' => 'decimal:2',
        ];
    }

    public function subscriber(): BelongsTo
    {
        return $this->belongsTo(Subscriber::class);
    }
}
