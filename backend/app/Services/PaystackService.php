<?php

namespace App\Services;

use App\Models\Subscriber;
use Illuminate\Http\Client\Response;
use Illuminate\Support\Facades\Http;

/**
 * Deliberately does NOT use Paystack Plans/Subscriptions -- those only support
 * a fixed recurring amount, which doesn't fit a seat-based model where the
 * charge changes as a subscriber adds account slots. Instead we store the
 * authorization_code returned by the first successful charge and re-charge it
 * on a schedule (see App\Jobs\ChargeRecurringSubscriptions) for whatever the
 * subscriber's *current* total happens to be at that moment.
 */
class PaystackService
{
    private const BASE_URL = 'https://api.paystack.co';

    public function verifyWebhookSignature(string $rawPayload, ?string $signatureHeader): bool
    {
        if (! $signatureHeader) {
            return false;
        }

        $secret = (string) config('services.paystack.secret_key');
        $expected = hash_hmac('sha512', $rawPayload, $secret);

        return hash_equals($expected, $signatureHeader);
    }

    /**
     * Charges a previously stored authorization for whatever amount is passed
     * (the caller computes the current total or a prorated amount).
     */
    public function chargeAuthorization(Subscriber $subscriber, float $amount, string $currency = 'USD'): Response
    {
        return $this->client()->post('/transaction/charge_authorization', [
            'authorization_code' => $subscriber->paystack_authorization_code,
            'email' => $subscriber->email,
            'amount' => (int) round($amount * 100),
            'currency' => $currency,
        ]);
    }

    private function client()
    {
        return Http::withToken((string) config('services.paystack.secret_key'))
            ->baseUrl(self::BASE_URL)
            ->timeout(15)
            ->connectTimeout(5)
            ->retry(3, 200);
    }
}
