<?php

namespace App\Http\Controllers\Admin;

use App\Http\Controllers\Controller;
use App\Http\Resources\AdminAuditLogResource;
use App\Models\AdminAuditLog;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class AuditLogController extends Controller
{
    public function index(Request $request): JsonResponse
    {
        $logs = AdminAuditLog::query()
            ->with('adminUser')
            ->when($request->filled('target_type'), fn ($q) => $q->where('target_type', $request->string('target_type')->value()))
            ->when($request->filled('admin_user_id'), fn ($q) => $q->where('admin_user_id', $request->integer('admin_user_id')))
            ->when($request->filled('action'), fn ($q) => $q->where('action', $request->string('action')->value()))
            ->when($request->filled('from'), fn ($q) => $q->where('created_at', '>=', $request->date('from')))
            ->when($request->filled('to'), fn ($q) => $q->where('created_at', '<=', $request->date('to')))
            ->latest()
            ->paginate(50);

        return AdminAuditLogResource::collection($logs)->response();
    }
}
