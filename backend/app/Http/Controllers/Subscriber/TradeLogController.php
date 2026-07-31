<?php

namespace App\Http\Controllers\Subscriber;

use App\Http\Controllers\Controller;
use App\Http\Requests\Subscriber\ConfirmTpRequest;
use App\Http\Resources\TradeLogResource;
use App\Models\Subscriber;
use App\Models\TradeLog;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class TradeLogController extends Controller
{
    public function index(Request $request): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        $trades = $subscriber->tradeLogs()
            ->with(['signal.pair'])
            ->latest('opened_at')
            ->paginate(25);

        return TradeLogResource::collection($trades)->response();
    }

    public function confirmTp(ConfirmTpRequest $request, TradeLog $tradeLog): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        if ($tradeLog->subscriber_id !== $subscriber->id) {
            return response()->json(['message' => 'Not found.'], 404);
        }

        $tradeLog->update([
            'confirmed_tp' => $request->float('confirmed_tp'),
            'tp_update_pending' => true,
        ]);

        return (new TradeLogResource($tradeLog))->response();
    }
}
