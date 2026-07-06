<?php

namespace App\Http\Controllers\Ea;

use App\Enums\ExecutionStatus;
use App\Http\Controllers\Controller;
use App\Http\Requests\Ea\UpdateTradeStatusRequest;
use App\Models\LicensedAccount;
use App\Models\SignalDelivery;
use App\Models\TradeLog;
use Illuminate\Http\JsonResponse;

class TradeStatusController extends Controller
{
    /**
     * "filled" here refers to the signal_deliveries execution lifecycle
     * (placed -> filled), not trade_logs.status -- that enum only has
     * open/closed_tp/closed_sl/cancelled, since a trade_log row is already
     * "open" from the moment it's created via the acknowledge endpoint.
     */
    public function update(UpdateTradeStatusRequest $request, TradeLog $tradeLog): JsonResponse
    {
        /** @var LicensedAccount $licensedAccount */
        $licensedAccount = $request->attributes->get('licensedAccount');

        if ($tradeLog->licensed_account_id !== $licensedAccount->id) {
            return response()->json(['message' => 'Not found.'], 404);
        }

        $status = $request->string('status')->value();

        $delivery = SignalDelivery::query()
            ->where('signal_id', $tradeLog->signal_id)
            ->where('licensed_account_id', $licensedAccount->id)
            ->first();

        match ($status) {
            'filled' => $delivery?->update(['execution_status' => ExecutionStatus::Filled->value]),
            'cancelled' => $delivery?->update(['execution_status' => ExecutionStatus::Rejected->value]),
            default => null,
        };

        if ($status === 'filled') {
            return response()->json(['message' => 'Trade status updated.']);
        }

        $tradeLog->update([
            'status' => $status,
            'close_price' => $request->input('close_price'),
            'closed_at' => now(),
        ]);

        return response()->json(['message' => 'Trade status updated.']);
    }
}
