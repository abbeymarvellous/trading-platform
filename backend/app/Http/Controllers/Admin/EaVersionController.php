<?php

namespace App\Http\Controllers\Admin;

use App\Http\Controllers\Controller;
use App\Http\Requests\Admin\StoreEaVersionRequest;
use App\Http\Resources\EaVersionResource;
use App\Models\EaVersion;
use Illuminate\Http\JsonResponse;

class EaVersionController extends Controller
{
    public function index(): JsonResponse
    {
        return EaVersionResource::collection(EaVersion::query()->latest('released_at')->get())->response();
    }

    public function store(StoreEaVersionRequest $request): JsonResponse
    {
        $path = $request->file('file')->store('ea-versions', 'local');

        $eaVersion = EaVersion::query()->create([
            'version_number' => $request->string('version_number')->value(),
            'file_path' => $path,
            'release_notes' => $request->input('release_notes'),
            'released_at' => now(),
        ]);

        return (new EaVersionResource($eaVersion))->response()->setStatusCode(201);
    }
}
