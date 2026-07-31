<?php

namespace App\Http\Controllers\Ea;

use App\Enums\ExecutionStatus;
use App\Enums\TradeStatus;
use App\Http\Controllers\Controller;
use App\Http\Requests\Ea\AcknowledgeSignalRequest;
use App\Models\LicensedAccount;
use App\Models\Signal;
use App\Models\SignalDelivery;
use App\Models\Subscriber;
use Illuminate\Http\JsonResponse;

class AcknowledgeSignalController extends Controller
{
    public function store(AcknowledgeSignalRequest $request, Signal $signal): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->attributes->get('subscriber');
        /** @var LicensedAccount $licensedAccount */
        $licensedAccount = $request->attributes->get('licensedAccount');

        $delivery = SignalDelivery::query()
            ->where('signal_id', $signal->id)
            ->where('licensed_account_id', $licensedAccount->id)
            ->first();

        if (! $delivery) {
            return response()->json(['message' => 'Not found.'], 404);
        }

        $delivery->update([
            'execution_status' => ExecutionStatus::Placed->value,
            'acknowledged_at' => now(),
        ]);

        $failed = $request->input('status') === 'failed';

        $tradeLog = $subscriber->tradeLogs()->create([
            'signal_id' => $signal->id,
            'licensed_account_id' => $licensedAccount->id,
            'ticket_id' => $request->input('ticket_id'),
            'lot_size' => $request->input('lot_size'),
            'open_price' => $request->input('open_price'),
            'status' => $failed ? TradeStatus::Failed->value : TradeStatus::Open->value,
            'opened_at' => now(),
            'suggested_extended_tp' => $request->input('suggested_extended_tp'),
        ]);

        return response()->json(['message' => 'Acknowledged.', 'trade_log_id' => $tradeLog->id], 201);
    }
}
