<?php

namespace App\Http\Controllers\Admin;

use App\Http\Controllers\Controller;
use App\Models\Signal;
use Illuminate\Http\JsonResponse;

class SignalFeedController extends Controller
{
    /**
     * Live signal feed for the admin dashboard, with per-signal delivery/
     * execution counts -- deliberately does not expose raw application log
     * files over the API (path traversal / sensitive-data-leak risk for no
     * real benefit); admin_audit_logs already covers admin-action traceability.
     */
    public function index(): JsonResponse
    {
        $signals = Signal::query()
            ->with('pair')
            ->withCount([
                'deliveries as delivered_count' => fn ($q) => $q->whereNotNull('delivered_at'),
                'deliveries as filled_count' => fn ($q) => $q->where('execution_status', 'filled'),
                'tradeLogs as failed_count' => fn ($q) => $q->where('status', 'failed'),
            ])
            ->latest()
            ->paginate(25);

        return response()->json([
            'data' => $signals->through(fn (Signal $signal) => [
                'id' => $signal->id,
                'pair' => $signal->pair->symbol,
                'direction' => $signal->direction->value,
                'entry_type' => $signal->entry_type->value,
                'expiry_time' => $signal->expiry_time->toIso8601String(),
                'delivered_count' => $signal->delivered_count,
                'filled_count' => $signal->filled_count,
                'failed_count' => $signal->failed_count,
                'created_at' => $signal->created_at->toIso8601String(),
            ]),
            'meta' => [
                'current_page' => $signals->currentPage(),
                'last_page' => $signals->lastPage(),
                'total' => $signals->total(),
            ],
        ]);
    }
}
