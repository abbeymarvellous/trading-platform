<?php

namespace App\Jobs;

use App\Mail\GenericMail;
use App\Models\AdminUser;
use App\Models\LicensedAccount;
use App\Services\ResendKeyConfigurator;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Bus\Dispatchable;
use Illuminate\Queue\InteractsWithQueue;
use Illuminate\Queue\SerializesModels;
use Illuminate\Support\Facades\Mail;

class SendAbuseSuspensionAdminAlert implements ShouldQueue
{
    use Dispatchable, InteractsWithQueue, SerializesModels;

    public function __construct(public int $licensedAccountId) {}

    public function handle(ResendKeyConfigurator $resendKeyConfigurator): void
    {
        // Long-running queue workers only re-read the admin-panel-set Resend key
        // at process boot (AppServiceProvider::boot()); re-sync here so a key
        // changed mid-run is picked up before this email actually sends.
        $resendKeyConfigurator->sync();

        $account = LicensedAccount::query()->with('subscriber')->find($this->licensedAccountId);

        if (! $account) {
            return;
        }

        $mail = new GenericMail(
            subjectLine: 'Abuse detection: account suspended',
            heading: 'A licensed account was auto-suspended',
            lines: [
                "Subscriber: {$account->subscriber?->name} ({$account->subscriber?->email})",
                "MT5 account: {$account->mt5_account_number} ({$account->broker_name})",
                "Reason: poll request country differs from this account's recent pattern within the configured rolling window.",
                'It has been set to inactive pending manual review -- reinstate it via the admin API if this was a false positive.',
            ],
        );

        foreach (AdminUser::query()->pluck('email') as $email) {
            Mail::to($email)->queue($mail);
        }
    }
}
