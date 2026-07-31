<?php

namespace Database\Factories;

use App\Models\Pair;
use App\Models\Signal;
use Illuminate\Database\Eloquent\Factories\Factory;

/** @extends Factory<Signal> */
class SignalFactory extends Factory
{
    protected $model = Signal::class;

    public function definition(): array
    {
        return [
            'pair_id' => Pair::factory(),
            'direction' => 'buy',
            'entry_price' => 1.1000,
            'sl_price' => 1.0950,
            'tp_price' => 1.1150,
            'entry_type' => 'QMR',
            'expiry_time' => now()->addHours(4),
            'reasoning_metadata' => [
                'daily_poi_type' => 'resistance_key_level',
                'daily_rejection_date' => now()->toDateString(),
                'h4_breakout_level' => 1.0842,
                'h4_rejection_path' => 'original',
                'h1_breakout_level' => 1.0835,
                'entry_model_used' => 'QMR',
                'entry_model_reason' => 'QMR preferred for this pair',
                'zone_width_status' => 'normal_edge',
                'risk_reward_ratio' => 3.0,
            ],
        ];
    }

    public function expired(): static
    {
        return $this->state(fn () => ['expiry_time' => now()->subHour()]);
    }
}
