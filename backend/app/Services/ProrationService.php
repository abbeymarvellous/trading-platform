<?php

namespace App\Services;

use App\Models\PlatformSetting;
use App\Models\Subscriber;
use Carbon\CarbonImmutable;

/**
 * Paystack's standard subscription "Plans" only support a fixed recurring
 * amount, which doesn't fit this seat-based model where the charge changes as
 * subscribers add account slots -- see PaystackService for the alternative
 * (stored authorization_code + charge-authorization on a schedule). Proration
 * here only covers the remaining days of the *current* cycle; the full new
 * total (price_per_account_slot * num_licensed_accounts) applies from the
 * next renewal via that scheduled charge.
 *
 * The current billing cycle is assumed to run from (subscription_ends_at - 1
 * month) to subscription_ends_at, since no separate cycle-start column is
 * tracked -- documented assumption, not given explicitly in the spec.
 */
class ProrationService
{
    public function calculateAddSlotCharge(Subscriber $subscriber, int $additionalSlots): float
    {
        $pricePerSlot = (float) PlatformSetting::get('price_per_account_slot', 0);

        $cycleEnd = CarbonImmutable::parse($subscriber->subscription_ends_at ?? now());
        $cycleStart = $cycleEnd->subMonth();

        $totalDays = max($cycleStart->diffInDays($cycleEnd), 1);
        $remainingDays = max(CarbonImmutable::now()->diffInDays($cycleEnd, false), 0);

        $fullSlotCost = $pricePerSlot * $additionalSlots;

        return round($fullSlotCost * ($remainingDays / $totalDays), 2);
    }
}
