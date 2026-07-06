<?php

namespace App\Http\Controllers\Subscriber;

use App\Http\Controllers\Controller;
use App\Models\Signal;
use App\Models\SignalDelivery;
use App\Models\Subscriber;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class SignalExplanationController extends Controller
{
    public function show(Request $request, Signal $signal): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        $wasDelivered = SignalDelivery::query()
            ->where('signal_id', $signal->id)
            ->where('subscriber_id', $subscriber->id)
            ->exists();

        if (! $wasDelivered) {
            return response()->json(['message' => 'Not found.'], 404);
        }

        return response()->json([
            'signal_id' => $signal->id,
            'pair' => $signal->pair->symbol,
            'direction' => $signal->direction->value,
            'entry_type' => $signal->entry_type->value,
            'reasoning' => $signal->reasoning_metadata,
        ]);
    }
}
