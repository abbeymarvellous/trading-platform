<?php

namespace Database\Seeders;

use App\Models\Pair;
use Illuminate\Database\Seeder;

/**
 * CAVEAT (see the phase build prompt / README): the `symbol` value here must
 * exactly match the symbol name as it literally appears in each broker's own
 * MT5 terminal Market Watch window. Naming conventions vary by broker -- an
 * index might be listed as NAS100, US100, or USTEC depending on the broker,
 * and Deriv's volatility index naming can also vary slightly by platform/
 * account type. The analyzer connects using these exact strings to fetch
 * candle data, so a mismatch means that pair silently fails to fetch data.
 *
 * These are a reasonable STARTING GUESS, not a verified-correct list. Before
 * running this seeder for real, open each MT5 terminal's Market Watch, search
 * for each instrument, and copy the exact symbol name shown there.
 */
class PairsSeeder extends Seeder
{
    public function run(): void
    {
        $forexCom = [
            'XAUUSD', 'XAGUSD', 'GBPUSD', 'GBPJPY', 'NAS100', 'GER40', 'US30', 'SPX500', 'BTCUSD',
        ];

        $deriv = [
            'Volatility 10 Index',
            'Volatility 25 Index',
            'Volatility 50 Index',
            'Volatility 75 Index',
            'Volatility 100 Index',
            'Volatility 15 (1s) Index',
            'Volatility 25 (1s) Index',
            'Volatility 75 (1s) Index',
        ];

        foreach ($forexCom as $symbol) {
            Pair::query()->firstOrCreate(
                ['symbol' => $symbol, 'broker_source' => 'forex_com'],
                ['entry_model_preference' => 'QMR', 'is_active' => true],
            );
        }

        foreach ($deriv as $symbol) {
            Pair::query()->firstOrCreate(
                ['symbol' => $symbol, 'broker_source' => 'deriv'],
                ['entry_model_preference' => 'QMR', 'is_active' => true],
            );
        }
    }
}
