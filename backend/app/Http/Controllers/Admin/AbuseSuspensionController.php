<?php

namespace App\Http\Controllers\Admin;

use App\Http\Controllers\Controller;
use App\Http\Resources\LicensedAccountResource;
use App\Models\LicensedAccount;
use Illuminate\Http\JsonResponse;

class AbuseSuspensionController extends Controller
{
    public function index(): JsonResponse
    {
        $suspended = LicensedAccount::query()
            ->where('is_active', false)
            ->with('subscriber')
            ->latest('last_seen_at')
            ->paginate(25);

        return LicensedAccountResource::collection($suspended)->response();
    }

    public function reinstate(LicensedAccount $licensedAccount): JsonResponse
    {
        $licensedAccount->update(['is_active' => true]);

        return (new LicensedAccountResource($licensedAccount))->response();
    }
}
