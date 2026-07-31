<?php

return [

    /*
    |--------------------------------------------------------------------------
    | MaxMind GeoLite2 Database Path
    |--------------------------------------------------------------------------
    |
    | Local .mmdb file used for IP -> country lookups by the abuse-detection
    | service. This file is NOT bundled with the repo -- see the README
    | "Manual setup steps" section for how to obtain a MaxMind license key and
    | download GeoLite2-Country.mmdb into this path.
    |
    */

    'database_path' => env('GEOIP_DATABASE_PATH', storage_path('app/geoip/GeoLite2-Country.mmdb')),

    /*
    |--------------------------------------------------------------------------
    | Abuse Detection Rolling Window
    |--------------------------------------------------------------------------
    |
    | Fallback used only if the platform_settings 'abuse_detection_window_hours'
    | row is missing (it is seeded by PlatformSettingsSeeder).
    |
    */

    'default_window_hours' => 24,

];
