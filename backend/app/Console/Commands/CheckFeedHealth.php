<?php

namespace App\Console\Commands;

use App\Jobs\SendFeedDownAlert;
use App\Models\PlatformSetting;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\Cache;

class CheckFeedHealth extends Command
{
    protected $signature = 'analyzer:check-feed-health';

    protected $description = 'Alert admin if a feed (deriv/forex_com) has not posted a health-check ping recently';

    private const FEEDS = ['deriv', 'forex_com'];

    private const STALE_AFTER_MINUTES = 10;

    public function handle(): int
    {
        foreach (self::FEEDS as $feed) {
            $lastSeenAt = PlatformSetting::get("health_check_{$feed}_at");
            $isStale = ! $lastSeenAt || now()->diffInMinutes($lastSeenAt) > self::STALE_AFTER_MINUTES;

            $alreadyAlerted = Cache::has("feed_down_alerted:{$feed}");

            if ($isStale && ! $alreadyAlerted) {
                SendFeedDownAlert::dispatch($feed);
                Cache::put("feed_down_alerted:{$feed}", true, now()->addHours(6));
            }

            if (! $isStale) {
                Cache::forget("feed_down_alerted:{$feed}");
            }
        }

        return self::SUCCESS;
    }
}
