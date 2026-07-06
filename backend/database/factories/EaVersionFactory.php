<?php

namespace Database\Factories;

use App\Models\EaVersion;
use Illuminate\Database\Eloquent\Factories\Factory;

/** @extends Factory<EaVersion> */
class EaVersionFactory extends Factory
{
    protected $model = EaVersion::class;

    public function definition(): array
    {
        return [
            'version_number' => '1.0.0',
            'file_path' => 'ea-versions/fake.ex5',
            'release_notes' => 'Initial release.',
            'released_at' => now(),
        ];
    }
}
