<?php

namespace App\Http\Controllers\Subscriber;

use App\Http\Controllers\Controller;
use App\Http\Requests\Subscriber\AddAccountSlotRequest;
use App\Http\Requests\Subscriber\StoreLicensedAccountRequest;
use App\Http\Resources\LicensedAccountResource;
use App\Models\LicensedAccount;
use App\Models\Subscriber;
use App\Services\PaystackService;
use App\Services\ProrationService;
use Illuminate\Http\JsonResponse;
use Illuminate\Support\Str;

class LicensedAccountController extends Controller
{
    public function store(StoreLicensedAccountRequest $request): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        $activeCount = $subscriber->licensedAccounts()->count();

        if ($activeCount >= $subscriber->num_licensed_accounts) {
            return response()->json([
                'message' => 'You have reached the number of MT5 accounts included in your current plan. '
                    .'Add another account slot before registering a new one.',
            ], 422);
        }

        $account = $subscriber->licensedAccounts()->create([
            'mt5_account_number' => $request->string('mt5_account_number')->value(),
            'broker_name' => $request->string('broker_name')->value(),
            'account_token' => Str::random(48),
            'is_active' => true,
            'registered_at' => now(),
        ]);

        return (new LicensedAccountResource($account))->response()->setStatusCode(201);
    }

    /**
     * The {account} in the URL is only used as an ownership anchor (which of
     * the subscriber's accounts this was actioned from) -- the actual effect
     * is on the subscriber's total num_licensed_accounts, since slots aren't
     * tied to a single MT5 account.
     */
    public function addSlot(
        AddAccountSlotRequest $request,
        LicensedAccount $account,
        ProrationService $proration,
        PaystackService $paystack,
    ): JsonResponse {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        if ($account->subscriber_id !== $subscriber->id) {
            return response()->json(['message' => 'Not found.'], 404);
        }

        if (! $subscriber->paystack_authorization_code) {
            return response()->json([
                'message' => 'No payment method on file yet -- complete your first subscription payment before adding slots.',
            ], 422);
        }

        $slots = (int) $request->input('slots', 1);
        $amount = $proration->calculateAddSlotCharge($subscriber, $slots);

        $response = $paystack->chargeAuthorization($subscriber, $amount);
        $succeeded = $response->successful() && ($response->json('data.status') === 'success');

        $subscriber->payments()->create([
            'gateway' => 'paystack',
            'amount' => $amount,
            'currency' => 'USD',
            'status' => $succeeded ? 'success' : 'failed',
            'paystack_reference' => $response->json('data.reference'),
            'paid_at' => $succeeded ? now() : null,
            'is_proration' => true,
        ]);

        if (! $succeeded) {
            return response()->json(['message' => 'The prorated charge for the additional slot(s) failed.'], 402);
        }

        $subscriber->increment('num_licensed_accounts', $slots);

        return response()->json([
            'message' => "Added {$slots} slot(s).",
            'num_licensed_accounts' => $subscriber->fresh()->num_licensed_accounts,
            'prorated_charge' => $amount,
        ]);
    }
}
