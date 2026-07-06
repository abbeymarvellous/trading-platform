<?php

namespace App\Http\Controllers\Subscriber;

use App\Http\Controllers\Controller;
use App\Models\Subscriber;
use App\Services\PerformanceStatsService;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class PerformanceController extends Controller
{
    public function index(Request $request, PerformanceStatsService $stats): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        return response()->json([
            'personal' => $stats->forSubscriber($subscriber),
            'strategy_wide' => $stats->platformWide(),
        ]);
    }
}
