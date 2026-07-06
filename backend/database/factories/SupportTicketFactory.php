<?php

namespace Database\Factories;

use App\Models\Subscriber;
use App\Models\SupportTicket;
use Illuminate\Database\Eloquent\Factories\Factory;

/** @extends Factory<SupportTicket> */
class SupportTicketFactory extends Factory
{
    protected $model = SupportTicket::class;

    public function definition(): array
    {
        return [
            'subscriber_id' => Subscriber::factory(),
            'subject' => $this->faker->sentence(4),
            'status' => 'open',
        ];
    }
}
