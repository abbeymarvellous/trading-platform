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
        'poi_tolerance_mode_override',
        'poi_tolerance_pct_override',
        'poi_tolerance_price_pct_override',
        'sl_buffer_pct_override',
        'zone_width_atr_multiplier_override',
        'poi_lookback_candles_override',
        'scob_stacking_risk_cap_pct_override',
        'enabled_daily_pois_override',
        'enabled_4h_pois_override',
    ];

    protected function casts(): array
    {
        return [
            'broker_source' => BrokerSource::class,
            'entry_model_preference' => EntryModelPreference::class,
            'is_active' => 'boolean',
            'poi_tolerance_mode_override' => 'string',
            'poi_tolerance_pct_override' => 'decimal:4',
            // decimal:8, not decimal:4 like the ATR-mode field above --
            // price-percentage tolerance values are genuinely tiny (the
            // calibrated default is ~0.000125 = 0.0125%); decimal:4 would
            // round that to 0.0001 and silently lose the precision this
            // mode depends on. Matches the migration's decimal(12,8) column.
            'poi_tolerance_price_pct_override' => 'decimal:8',
            'sl_buffer_pct_override' => 'decimal:4',
            'zone_width_atr_multiplier_override' => 'decimal:4',
            'poi_lookback_candles_override' => 'integer',
            'scob_stacking_risk_cap_pct_override' => 'decimal:4',
            // array, not a bespoke cast -- analyzer/config.py's own
            // _parse_poi_list expects these to already be a decoded
            // list/None (as opposed to the global settings store, where
            // the equivalent default_* value is a raw JSON-encoded string).
            'enabled_daily_pois_override' => 'array',
            'enabled_4h_pois_override' => 'array',
        ];
    }

    public function signals(): HasMany
    {
        return $this->hasMany(Signal::class);
    }
}
