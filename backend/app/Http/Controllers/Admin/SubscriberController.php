<?php

namespace App\Http\Controllers\Admin;

use App\Enums\LicenseStatus;
use App\Http\Controllers\Controller;
use App\Http\Requests\Admin\IssueLicenseRequest;
use App\Http\Resources\SubscriberResource;
use App\Models\Subscriber;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class SubscriberController extends Controller
{
    public function index(Request $request): JsonResponse
    {
        $subscribers = Subscriber::query()
            ->when($request->filled('license_status'), fn ($q) => $q->where('license_status', $request->string('license_status')->value()))
            ->latest()
            ->paginate(25);

        return SubscriberResource::collection($subscribers)->response();
    }

    public function show(Subscriber $subscriber): JsonResponse
    {
        return (new SubscriberResource($subscriber))->response();
    }

    public function suspend(Subscriber $subscriber): JsonResponse
    {
        $subscriber->update(['license_status' => LicenseStatus::Suspended->value]);

        return (new SubscriberResource($subscriber))->response();
    }

    public function reactivate(Subscriber $subscriber): JsonResponse
    {
        $subscriber->update(['license_status' => LicenseStatus::Active->value]);

        return (new SubscriberResource($subscriber))->response();
    }

    public function issueLicense(IssueLicenseRequest $request, Subscriber $subscriber): JsonResponse
    {
        $subscriber->update([
            'license_status' => LicenseStatus::Active->value,
            'subscription_ends_at' => $request->input('subscription_ends_at', now()->addMonth()),
            'num_licensed_accounts' => $request->input('num_licensed_accounts', $subscriber->num_licensed_accounts),
        ]);

        return (new SubscriberResource($subscriber))->response();
    }

    public function revokeLicense(Subscriber $subscriber): JsonResponse
    {
        $subscriber->update(['license_status' => LicenseStatus::Cancelled->value]);

        return (new SubscriberResource($subscriber))->response();
    }
}
