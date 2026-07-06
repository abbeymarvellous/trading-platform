<?php

namespace Database\Factories;

use App\Models\AdminUser;
use App\Models\Announcement;
use Illuminate\Database\Eloquent\Factories\Factory;

/** @extends Factory<Announcement> */
class AnnouncementFactory extends Factory
{
    protected $model = Announcement::class;

    public function definition(): array
    {
        return [
            'admin_user_id' => AdminUser::factory(),
            'title' => $this->faker->sentence(3),
            'body' => $this->faker->paragraph(),
            'channel' => 'dashboard',
            'audience_type' => 'all',
        ];
    }
}
