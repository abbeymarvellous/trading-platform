<?php

namespace App\Models;

use App\Enums\BrokerSource;
use App\Enums\EntryModelPreference;
use Database\Factories\PairFactory;
use Illuminate\Database\Eloquent\Factories\HasFactory;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\HasMany;

class Pair extends Model
{
    /** @use HasFactory<PairFactory> */
    use HasFactory;

    protected $fillable = [
        'symbol',
        'broker_source',
        'entry_model_preference',
        'is_active',
        'poi_tolerance_pct_override',
        'zone_width_atr_multiplier_override',
        'poi_lookback_candles_override',
        'scob_stacking_risk_cap_pct_override',
    ];

    protected function casts(): array
    {
        return [
            'broker_source' => BrokerSource::class,
            'entry_model_preference' => EntryModelPreference::class,
            'is_active' => 'boolean',
            'poi_tolerance_pct_override' => 'decimal:4',
            'zone_width_atr_multiplier_override' => 'decimal:4',
            'poi_lookback_candles_override' => 'integer',
            'scob_stacking_risk_cap_pct_override' => 'decimal:4',
        ];
    }

    public function signals(): HasMany
    {
        return $this->hasMany(Signal::class);
    }
}
