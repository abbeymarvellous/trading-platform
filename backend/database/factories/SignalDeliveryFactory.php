<?php

namespace Database\Factories;

use App\Models\LicensedAccount;
use App\Models\Signal;
use App\Models\SignalDelivery;
use App\Models\Subscriber;
use Illuminate\Database\Eloquent\Factories\Factory;

/** @extends Factory<SignalDelivery> */
class SignalDeliveryFactory extends Factory
{
    protected $model = SignalDelivery::class;

    public function definition(): array
    {
        return [
            'signal_id' => Signal::factory(),
            'subscriber_id' => Subscriber::factory(),
            'licensed_account_id' => LicensedAccount::factory(),
            'execution_status' => 'pending',
        ];
    }
}
