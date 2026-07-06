<?php

use App\Models\AdminUser;
use App\Models\Subscriber;

return [

    /*
    |--------------------------------------------------------------------------
    | Authentication Defaults
    |--------------------------------------------------------------------------
    |
    | This is an API-only backend with two independent auth guards: "subscriber"
    | (paying customers / EA & dashboard clients) and "admin" (internal staff).
    | Both are Sanctum personal-access-token guards. Sanctum resolves a token to
    | its owning model via the token's polymorphic relation regardless of which
    | guard name is used, so routes additionally run the EnsureUserIsSubscriber /
    | EnsureUserIsAdmin middleware to reject a token issued to the wrong guard.
    |
    */

    'defaults' => [
        'guard' => env('AUTH_GUARD', 'subscriber'),
        'passwords' => env('AUTH_PASSWORD_BROKER', 'subscribers'),
    ],

    'guards' => [
        'subscriber' => [
            'driver' => 'sanctum',
            'provider' => 'subscribers',
        ],

        'admin' => [
            'driver' => 'sanctum',
            'provider' => 'admin_users',
        ],
    ],

    'providers' => [
        'subscribers' => [
            'driver' => 'eloquent',
            'model' => env('AUTH_SUBSCRIBER_MODEL', Subscriber::class),
        ],

        'admin_users' => [
            'driver' => 'eloquent',
            'model' => env('AUTH_ADMIN_MODEL', AdminUser::class),
        ],
    ],

    'passwords' => [
        'subscribers' => [
            'provider' => 'subscribers',
            'table' => env('AUTH_PASSWORD_RESET_TOKEN_TABLE', 'password_reset_tokens'),
            'expire' => 60,
            'throttle' => 60,
        ],
    ],

    'password_timeout' => env('AUTH_PASSWORD_TIMEOUT', 10800),

];
