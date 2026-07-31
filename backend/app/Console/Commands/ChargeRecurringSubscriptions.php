<?php

namespace App\Console\Commands;

use App\Enums\LicenseStatus;
use App\Enums\NotificationType;
use App\Jobs\SendSubscriberMail;
use App\Models\Notification as NotificationModel;
use App\Models\PlatformSetting;
use App\Models\Subscriber;
use App\Services\PaystackService;
use Illuminate\Console\Command;

/**
 * Paystack Plans/Subscriptions don't fit this seat-based model (see
 * PaystackService), so renewals are driven from here instead: charge the
 * subscriber's stored authorization_code for whatever their *current* total
 * (price_per_account_slot * num_licensed_accounts) is at the moment of
 * renewal, which naturally absorbs any slot changes made since the last cycle.
 */
class ChargeRecurringSubscriptions extends Command
{
    protected $signature = 'subscribers:charge-renewals';

    protected $description = 'Charge the stored Paystack authorization for subscribers due for renewal today';

    public function handle(PaystackService $paystack): int
    {
        $pricePerSlot = (float) PlatformSetting::get('price_per_account_slot', 0);

        Subscriber::query()
            ->where('license_status', LicenseStatus::Active->value)
            ->whereNotNull('paystack_authorization_code')
            ->whereDate('subscription_ends_at', '<=', now()->toDateString())
            ->each(function (Subscriber $subscriber) use ($paystack, $pricePerSlot) {
                $amount = $pricePerSlot * $subscriber->num_licensed_accounts;

                $response = $paystack->chargeAuthorization($subscriber, $amount);
                $succeeded = $response->successful() && ($response->json('data.status') === 'success');

                $subscriber->payments()->create([
                    'gateway' => 'paystack',
                    'amount' => $amount,
                    'currency' => 'USD',
                    'status' => $succeeded ? 'success' : 'failed',
                    'paystack_reference' => $response->json('data.reference'),
                    'paid_at' => $succeeded ? now() : null,
                    'next_billing_date' => $succeeded ? now()->addMonth() : null,
                    'is_proration' => false,
                ]);

                if ($succeeded) {
                    $subscriber->update(['subscription_ends_at' => now()->addMonth()]);

                    return;
                }

                NotificationModel::query()->create([
                    'subscriber_id' => $subscriber->id,
                    'type' => NotificationType::PaymentFailed->value,
                    'title' => 'Your renewal payment failed',
                    'body' => 'We could not charge your card for this billing cycle. Please update your payment '
                        .'method within 3 days to avoid losing access.',
                ]);

                SendSubscriberMail::dispatch(
                    $subscriber->id,
                    'Action needed: your renewal payment failed',
                    'Your renewal payment failed',
                    [
                        'We could not charge your card for this billing cycle.',
                        'You have a 3-day grace period to update your payment method before access is suspended.',
                    ],
                );
            });

        return self::SUCCESS;
    }
}
