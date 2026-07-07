<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;
use Illuminate\Support\Facades\Cache;

class PlatformSetting extends Model
{
    protected $fillable = [
        'key',
        'value',
    ];

    /**
     * Sensitive keys are stored encrypted (via Crypt::encryptString) and must never be
     * returned decrypted from the admin API -- see PlatformSettingResource.
     */
    public const SENSITIVE_KEYS = [
        'resend_api_key',
    ];

    /**
     * These keys store a JSON-encoded array of PoiType values as their string
     * value -- UpsertPlatformSettingRequest validates against this list so an
     * admin can't save a value the analyzer wouldn't be able to parse.
     */
    public const POI_LIST_KEYS = [
        'default_enabled_daily_pois',
        'default_enabled_4h_pois',
    ];

    public static function get(string $key, mixed $default = null): mixed
    {
        return Cache::remember("platform_setting:{$key}", now()->addMinute(), function () use ($key, $default) {
            $value = static::query()->where('key', $key)->value('value');

            return $value ?? $default;
        });
    }

    public static function set(string $key, mixed $value): void
    {
        static::query()->updateOrCreate(['key' => $key], ['value' => $value]);

        Cache::forget("platform_setting:{$key}");
    }

    public static function isSensitive(string $key): bool
    {
        return in_array($key, self::SENSITIVE_KEYS, true);
    }
}
