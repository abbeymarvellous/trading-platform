<?php

namespace Database\Factories;

use App\Models\LicensedAccount;
use App\Models\Subscriber;
use Illuminate\Database\Eloquent\Factories\Factory;
use Illuminate\Support\Str;

/** @extends Factory<LicensedAccount> */
class LicensedAccountFactory extends Factory
{
    protected $model = LicensedAccount::class;

    public function definition(): array
    {
        return [
            'subscriber_id' => Subscriber::factory(),
            'mt5_account_number' => (string) $this->faker->unique()->numberBetween(100000, 999999),
            'broker_name' => 'Deriv',
            'account_token' => Str::random(48),
            'is_active' => true,
            'registered_at' => now(),
        ];
    }
}
