<?php

namespace Database\Factories;

use App\Models\Subscriber;
use App\Models\SubscriberSetting;
use Illuminate\Database\Eloquent\Factories\Factory;

/** @extends Factory<SubscriberSetting> */
class SubscriberSettingFactory extends Factory
{
    protected $model = SubscriberSetting::class;

    public function definition(): array
    {
        return [
            'subscriber_id' => Subscriber::factory(),
            'risk_mode' => 'percentage',
            'risk_value' => 1,
            'allow_scob_addons' => true,
            'allow_continuation_entries' => true,
            'allow_multi_pair_positions' => true,
        ];
    }
}
