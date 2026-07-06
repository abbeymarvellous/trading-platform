<?php

namespace App\Http\Controllers\Admin;

use App\Http\Controllers\Controller;
use App\Services\PerformanceStatsService;
use Illuminate\Http\JsonResponse;

class PerformanceController extends Controller
{
    public function index(PerformanceStatsService $stats): JsonResponse
    {
        return response()->json($stats->platformWide());
    }
}
