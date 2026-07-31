<?php

namespace App\Http\Controllers\Admin;

use App\Http\Controllers\Controller;
use App\Http\Requests\Admin\UpsertPlatformSettingRequest;
use App\Http\Resources\PlatformSettingResource;
use App\Models\PlatformSetting;
use Illuminate\Http\JsonResponse;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Crypt;

class PlatformSettingController extends Controller
{
    public function index(): JsonResponse
    {
        return PlatformSettingResource::collection(PlatformSetting::query()->orderBy('key')->get())->response();
    }

    public function show(string $key): JsonResponse
    {
        $setting = PlatformSetting::query()->where('key', $key)->firstOrFail();

        return (new PlatformSettingResource($setting))->response();
    }

    public function store(UpsertPlatformSettingRequest $request): JsonResponse
    {
        $setting = $this->upsert($request);

        return (new PlatformSettingResource($setting))->response()->setStatusCode(201);
    }

    public function update(UpsertPlatformSettingRequest $request, string $key): JsonResponse
    {
        $setting = $this->upsert($request, $key);

        return (new PlatformSettingResource($setting))->response();
    }

    public function destroy(string $key): JsonResponse
    {
        PlatformSetting::query()->where('key', $key)->delete();

        return response()->json(['message' => 'Setting deleted.']);
    }

    private function upsert(UpsertPlatformSettingRequest $request, ?string $keyFromRoute = null): PlatformSetting
    {
        $key = $keyFromRoute ?? $request->string('key')->value();
        $value = $request->string('value')->value();

        if (PlatformSetting::isSensitive($key)) {
            $value = Crypt::encryptString($value);
        }

        $setting = PlatformSetting::query()->updateOrCreate(['key' => $key], ['value' => $value]);

        Cache::forget("platform_setting:{$key}");

        return $setting;
    }
}
