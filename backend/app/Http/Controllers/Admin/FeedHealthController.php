<?php

namespace App\Http\Controllers\Admin;

use App\Http\Controllers\Controller;
use App\Models\PlatformSetting;
use Illuminate\Http\JsonResponse;
use Illuminate\Support\Carbon;

class FeedHealthController extends Controller
{
    private const STALE_AFTER_MINUTES = 10;

    public function index(): JsonResponse
    {
        $feeds = collect(['deriv', 'forex_com'])->map(function (string $feed) {
            $lastSeenAt = PlatformSetting::get("health_check_{$feed}_at");

            return [
                'feed' => $feed,
                'last_seen_at' => $lastSeenAt,
                'is_stale' => ! $lastSeenAt || Carbon::parse($lastSeenAt)->diffInMinutes(now()) > self::STALE_AFTER_MINUTES,
                'analyzer_enabled' => (bool) PlatformSetting::get("{$feed}_analyzer_enabled", true),
                'distribution_enabled' => (bool) PlatformSetting::get("{$feed}_distribution_enabled", true),
            ];
        });

        return response()->json(['feeds' => $feeds]);
    }
}
