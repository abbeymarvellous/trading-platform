<?php

namespace App\Http\Controllers\Ea;

use App\Http\Controllers\Controller;
use App\Models\LicensedAccount;
use App\Models\TradeLog;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class TpUpdateController extends Controller
{
    public function update(Request $request, TradeLog $tradeLog): JsonResponse
    {
        /** @var LicensedAccount $licensedAccount */
        $licensedAccount = $request->attributes->get('licensedAccount');

        if ($tradeLog->licensed_account_id !== $licensedAccount->id) {
            return response()->json(['message' => 'Not found.'], 404);
        }

        $tradeLog->update(['tp_update_pending' => false]);

        return response()->json(['message' => 'TP update confirmed.']);
    }
}
