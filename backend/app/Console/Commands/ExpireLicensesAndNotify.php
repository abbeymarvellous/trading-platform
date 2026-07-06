<?php

namespace App\Console\Commands;

use App\Enums\LicenseStatus;
use App\Enums\NotificationType;
use App\Jobs\SendSubscriberMail;
use App\Models\Notification as NotificationModel;
use App\Models\Subscriber;
use Illuminate\Console\Command;

class ExpireLicensesAndNotify extends Command
{
    protected $signature = 'subscribers:expire-and-notify';

    protected $description = 'Expire trials/overdue-grace subscriptions and warn subscribers whose trial ends soon';

    public function handle(): int
    {
        $this->expireOverdueTrials();
        $this->expireOverdueGracePeriods();
        $this->warnTrialsEndingSoon();

        return self::SUCCESS;
    }

    /**
     * trial_ends_at is locked in per-subscriber at signup and never
     * recalculated retroactively if the admin changes the global trial_days
     * setting afterward -- see Subscriber creation in RegisterController.
     */
    private function expireOverdueTrials(): void
    {
        Subscriber::query()
            ->where('license_status', LicenseStatus::Trial->value)
            ->where('trial_ends_at', '<', now())
            ->whereNull('subscription_ends_at')
            ->each(function (Subscriber $subscriber) {
                $subscriber->update(['license_status' => LicenseStatus::Expired->value]);
            });
    }

    /**
     * A failed renewal charge gets a 3-day grace period (see
     * ChargeRecurringSubscriptions) before the license actually flips to
     * expired -- this is what enforces that deadline.
     */
    private function expireOverdueGracePeriods(): void
    {
        Subscriber::query()
            ->where('license_status', LicenseStatus::Active->value)
            ->whereNotNull('subscription_ends_at')
            ->where('subscription_ends_at', '<', now()->subDays(3))
            ->each(function (Subscriber $subscriber) {
                $subscriber->update(['license_status' => LicenseStatus::Expired->value]);
            });
    }

    private function warnTrialsEndingSoon(): void
    {
        Subscriber::query()
            ->where('license_status', LicenseStatus::Trial->value)
            ->whereBetween('trial_ends_at', [now()->addDays(2), now()->addDays(3)])
            ->each(function (Subscriber $subscriber) {
                $alreadyWarned = NotificationModel::query()
                    ->where('subscriber_id', $subscriber->id)
                    ->where('type', NotificationType::TrialEndingSoon->value)
                    ->where('created_at', '>=', now()->subDays(3))
                    ->exists();

                if ($alreadyWarned) {
                    return;
                }

                NotificationModel::query()->create([
                    'subscriber_id' => $subscriber->id,
                    'type' => NotificationType::TrialEndingSoon->value,
                    'title' => 'Your trial is ending soon',
                    'body' => "Your trial ends on {$subscriber->trial_ends_at->toFormattedDateString()}. Subscribe to keep receiving signals without interruption.",
                ]);

                SendSubscriberMail::dispatch(
                    $subscriber->id,
                    'Your trial ends soon',
                    'Your trial is ending soon',
                    ["Your trial ends on {$subscriber->trial_ends_at->toFormattedDateString()}. Subscribe to keep receiving signals without interruption."],
                );
            });
    }
}
