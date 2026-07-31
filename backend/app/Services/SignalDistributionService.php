<?php

namespace App\Services;

use App\Enums\ExecutionStatus;
use App\Models\LicensedAccount;
use App\Models\Signal;
use App\Models\SignalDelivery;

/**
 * Fans a newly created signal out to every currently-eligible licensed
 * account by pre-creating an undelivered signal_deliveries row for each.
 *
 * Deliberately does NOT apply the per-subscriber toggles (allow_scob_addons,
 * allow_continuation_entries, allow_multi_pair_positions) or the admin
 * distribution-pause flags here -- those can change *after* fan-out and are
 * evaluated fresh on every EA poll instead (see PendingSignalsController),
 * so a delivery row simply sits undelivered until conditions allow it, and
 * expires normally like any other undelivered signal.
 */
class SignalDistributionService
{
    public function distribute(Signal $signal): void
    {
        LicensedAccount::query()
            ->where('is_active', true)
            ->whereHas('subscriber', fn ($q) => $q->licenseUsable())
            ->select(['id', 'subscriber_id'])
            ->chunkById(500, function ($accounts) use ($signal) {
                $rows = $accounts->map(fn (LicensedAccount $account) => [
                    'signal_id' => $signal->id,
                    'subscriber_id' => $account->subscriber_id,
                    'licensed_account_id' => $account->id,
                    'execution_status' => ExecutionStatus::Pending->value,
                    'created_at' => now(),
                    'updated_at' => now(),
                ])->all();

                if ($rows !== []) {
                    SignalDelivery::query()->insertOrIgnore($rows);
                }
            });
    }
}
