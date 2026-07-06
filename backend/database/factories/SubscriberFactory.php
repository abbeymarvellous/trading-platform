<?php

namespace Database\Factories;

use App\Enums\LicenseStatus;
use App\Models\Subscriber;
use Illuminate\Database\Eloquent\Factories\Factory;
use Illuminate\Support\Facades\Hash;

/** @extends Factory<Subscriber> */
class SubscriberFactory extends Factory
{
    protected $model = Subscriber::class;

    public function definition(): array
    {
        return [
            'name' => $this->faker->name(),
            'email' => $this->faker->unique()->safeEmail(),
            'password' => Hash::make('password'),
            'license_key' => Subscriber::generateLicenseKey(),
            'num_licensed_accounts' => 1,
            'license_status' => LicenseStatus::Trial->value,
            'trial_ends_at' => now()->addDays(14),
        ];
    }

    public function active(): static
    {
        return $this->state(fn () => [
            'license_status' => LicenseStatus::Active->value,
            'subscription_ends_at' => now()->addMonth(),
        ]);
    }

    public function trialExpired(): static
    {
        return $this->state(fn () => [
            'license_status' => LicenseStatus::Trial->value,
            'trial_ends_at' => now()->subDay(),
        ]);
    }
}
