<?php

namespace App\Http\Controllers\Subscriber;

use App\Enums\LicenseStatus;
use App\Http\Controllers\Controller;
use App\Http\Requests\Subscriber\LoginSubscriberRequest;
use App\Http\Requests\Subscriber\RegisterSubscriberRequest;
use App\Http\Resources\SubscriberResource;
use App\Models\PlatformSetting;
use App\Models\Subscriber;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Hash;
use Illuminate\Validation\ValidationException;

class AuthController extends Controller
{
    public function register(RegisterSubscriberRequest $request): JsonResponse
    {
        $trialDays = (int) PlatformSetting::get('trial_days', 14);

        $subscriber = Subscriber::query()->create([
            'name' => $request->string('name')->value(),
            'email' => $request->string('email')->value(),
            'password' => Hash::make($request->string('password')->value()),
            'license_key' => Subscriber::generateLicenseKey(),
            'num_licensed_accounts' => 1,
            'license_status' => LicenseStatus::Trial->value,
            // Locked in at signup -- a later admin change to the global trial_days
            // setting must never retroactively affect this subscriber.
            'trial_ends_at' => now()->addDays($trialDays),
        ]);

        $subscriber->settings()->create([
            'risk_mode' => 'percentage',
            'risk_value' => 1,
        ]);

        $token = $subscriber->createToken('subscriber-api')->plainTextToken;

        return response()->json([
            'subscriber' => new SubscriberResource($subscriber),
            'token' => $token,
        ], 201);
    }

    public function login(LoginSubscriberRequest $request): JsonResponse
    {
        $subscriber = Subscriber::query()->where('email', $request->string('email')->value())->first();

        if (! $subscriber || ! Hash::check($request->string('password')->value(), $subscriber->password)) {
            throw ValidationException::withMessages(['email' => ['These credentials do not match our records.']]);
        }

        $token = $subscriber->createToken('subscriber-api')->plainTextToken;

        return response()->json([
            'subscriber' => new SubscriberResource($subscriber),
            'token' => $token,
        ]);
    }

    public function logout(Request $request): JsonResponse
    {
        $request->user('subscriber')->currentAccessToken()->delete();

        return response()->json(['message' => 'Logged out.']);
    }
}
