<?php

namespace Database\Factories;

use App\Models\LicensedAccount;
use App\Models\Signal;
use App\Models\Subscriber;
use App\Models\TradeLog;
use Illuminate\Database\Eloquent\Factories\Factory;

/** @extends Factory<TradeLog> */
class TradeLogFactory extends Factory
{
    protected $model = TradeLog::class;

    public function definition(): array
    {
        return [
            'subscriber_id' => Subscriber::factory(),
            'signal_id' => Signal::factory(),
            'licensed_account_id' => LicensedAccount::factory(),
            'ticket_id' => (string) $this->faker->unique()->numberBetween(1000000, 9999999),
            'lot_size' => 0.10,
            'open_price' => 1.1000,
            'status' => 'open',
            'opened_at' => now(),
        ];
    }
}
