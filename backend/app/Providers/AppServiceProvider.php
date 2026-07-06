<?php

namespace App\Providers;

use App\Models\Announcement;
use App\Models\EaVersion;
use App\Models\LicensedAccount;
use App\Models\Pair;
use App\Models\PlatformSetting;
use App\Models\Subscriber;
use App\Models\SupportTicket;
use App\Models\SupportTicketMessage;
use App\Observers\AuditLogObserver;
use App\Services\ResendKeyConfigurator;
use Illuminate\Cache\RateLimiting\Limit;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\RateLimiter;
use Illuminate\Support\ServiceProvider;

class AppServiceProvider extends ServiceProvider
{
    /**
     * Register any application services.
     */
    public function register(): void
    {
        //
    }

    /**
     * Bootstrap any application services.
     */
    public function boot(): void
    {
        // See ResendKeyConfigurator docblock for why this alone isn't sufficient
        // for long-running queue workers, and where the other call site is.
        $this->app->make(ResendKeyConfigurator::class)->sync();

        $this->configureRateLimiters();

        foreach ([Pair::class, PlatformSetting::class, EaVersion::class, Subscriber::class, LicensedAccount::class, Announcement::class, SupportTicket::class, SupportTicketMessage::class] as $model) {
            $model::observe(AuditLogObserver::class);
        }
    }

    private function configureRateLimiters(): void
    {
        // EA polls every 15-30s per account; keyed by license_key (falling back to
        // IP) per the non-functional requirement, not by the authenticated user
        // since EA requests don't authenticate via Sanctum.
        RateLimiter::for('ea', fn (Request $request) => Limit::perMinute(12)
            ->by($request->input('license_key') ?: $request->ip()));

        RateLimiter::for('analyzer', fn (Request $request) => Limit::perMinute(120)->by($request->ip()));

        RateLimiter::for('subscriber-api', fn (Request $request) => Limit::perMinute(60)
            ->by($request->user('subscriber')?->id ?: $request->ip()));

        RateLimiter::for('admin-api', fn (Request $request) => Limit::perMinute(120)
            ->by($request->user('admin')?->id ?: $request->ip()));

        RateLimiter::for('auth', fn (Request $request) => Limit::perMinute(10)->by($request->ip()));
    }
}
