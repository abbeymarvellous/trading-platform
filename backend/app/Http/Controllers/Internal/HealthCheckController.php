<?php

namespace App\Http\Controllers\Internal;

use App\Http\Controllers\Controller;
use App\Http\Requests\Internal\StoreHealthCheckRequest;
use App\Models\PlatformSetting;
use Illuminate\Http\JsonResponse;
use Illuminate\Support\Carbon;

class HealthCheckController extends Controller
{
    /**
     * The two analyzer processes (deriv, forex_com) report liveness
     * independently; App\Console\Commands\CheckFeedHealth compares each
     * feed's last-reported timestamp against ~10 minutes to decide staleness.
     */
    public function store(StoreHealthCheckRequest $request): JsonResponse
    {
        PlatformSetting::set(
            "health_check_{$request->string('feed')->value()}_at",
            Carbon::parse($request->string('timestamp')->value())->toIso8601String(),
        );

        return response()->json(['message' => 'Health check recorded.']);
    }
}
