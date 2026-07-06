<?php

namespace Database\Factories;

use App\Models\Payment;
use App\Models\Subscriber;
use Illuminate\Database\Eloquent\Factories\Factory;

/** @extends Factory<Payment> */
class PaymentFactory extends Factory
{
    protected $model = Payment::class;

    public function definition(): array
    {
        return [
            'subscriber_id' => Subscriber::factory(),
            'gateway' => 'paystack',
            'amount' => 50,
            'currency' => 'USD',
            'status' => 'success',
            'paid_at' => now(),
        ];
    }
}
