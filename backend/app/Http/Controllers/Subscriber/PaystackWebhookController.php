<?php

namespace App\Http\Controllers\Subscriber;

use App\Enums\LicenseStatus;
use App\Http\Controllers\Controller;
use App\Models\Payment;
use App\Models\Subscriber;
use App\Services\PaystackService;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class PaystackWebhookController extends Controller
{
    /**
     * Handles both the subscriber's very first checkout-initiated payment
     * (which is how paystack_authorization_code first gets stored) and the
     * webhook Paystack also fires for the recurring charge_authorization
     * calls made by App\Console\Commands\ChargeRecurringSubscriptions --
     * the latter already records its own Payment row synchronously, so this
     * is made idempotent on paystack_reference to avoid double-processing.
     */
    public function handle(Request $request, PaystackService $paystack): JsonResponse
    {
        if (! $paystack->verifyWebhookSignature($request->getContent(), $request->header('x-paystack-signature'))) {
            return response()->json(['message' => 'Invalid signature.'], 401);
        }

        $payload = $request->json()->all();

        if (($payload['event'] ?? null) !== 'charge.success') {
            return response()->json(['message' => 'Ignored.']);
        }

        $data = $payload['data'] ?? [];
        $reference = $data['reference'] ?? null;

        if ($reference && Payment::query()->where('paystack_reference', $reference)->exists()) {
            return response()->json(['message' => 'Already processed.']);
        }

        $email = $data['customer']['email'] ?? null;
        $subscriber = $email ? Subscriber::query()->where('email', $email)->first() : null;

        if (! $subscriber) {
            return response()->json(['message' => 'Unknown subscriber.']);
        }

        $authorizationCode = $data['authorization']['authorization_code'] ?? null;

        $subscriber->payments()->create([
            'gateway' => 'paystack',
            'amount' => ($data['amount'] ?? 0) / 100,
            'currency' => $data['currency'] ?? 'USD',
            'status' => 'success',
            'paystack_reference' => $reference,
            'paid_at' => now(),
            'next_billing_date' => now()->addMonth(),
            'is_proration' => false,
        ]);

        $subscriber->update([
            'paystack_authorization_code' => $authorizationCode ?: $subscriber->paystack_authorization_code,
            'license_status' => LicenseStatus::Active->value,
            'subscription_ends_at' => now()->addMonth(),
        ]);

        return response()->json(['message' => 'ok']);
    }
}
