<?php

namespace Database\Factories;

use App\Models\Pair;
use Illuminate\Database\Eloquent\Factories\Factory;

/** @extends Factory<Pair> */
class PairFactory extends Factory
{
    protected $model = Pair::class;

    public function definition(): array
    {
        return [
            'symbol' => $this->faker->unique()->lexify('SYM???'),
            'broker_source' => 'forex_com',
            'entry_model_preference' => 'QMR',
            'is_active' => true,
        ];
    }
}
