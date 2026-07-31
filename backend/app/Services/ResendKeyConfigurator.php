<?php

namespace App\Services;

use App\Models\PlatformSetting;
use Illuminate\Contracts\Foundation\Application;
use Illuminate\Support\Facades\Crypt;

/**
 * The Resend API key is admin-panel editable, not a static .env value (see
 * PlatformSettingController) -- it is stored encrypted in platform_settings.
 * Laravel's mail config is normally read once at application boot from .env,
 * so this class re-applies the decrypted key into config('services.resend.key')
 * at runtime and busts MailManager's cached mailer instance so the new key
 * takes effect immediately.
 *
 * It is called from two places, matching the two ways this can go stale:
 *  - AppServiceProvider::boot() -- covers normal web requests and a freshly
 *    started queue worker.
 *  - The top of every queued mailable/notification job that actually sends
 *    mail -- covers a long-running `queue:work` process picking up a key an
 *    admin changed after the worker booted (boot() only runs once per process).
 */
class ResendKeyConfigurator
{
    public function __construct(private readonly Application $app) {}

    public function sync(): void
    {
        // Guards against the chicken-and-egg case where this provider boots
        // before platform_settings exists yet -- a fresh install prior to its
        // first `migrate`, or a test suite's lazily-refreshed database.
        try {
            $encrypted = PlatformSetting::get('resend_api_key');
        } catch (\Throwable) {
            return;
        }

        if (! $encrypted) {
            return;
        }

        $key = Crypt::decryptString($encrypted);

        if (config('services.resend.key') === $key) {
            return;
        }

        config(['services.resend.key' => $key]);

        if ($this->app->resolved('mail.manager')) {
            $this->app->make('mail.manager')->forgetMailers();
        }
    }
}
