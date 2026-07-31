<?php

namespace App\Http\Controllers\Ea;

use App\Http\Controllers\Controller;
use App\Models\LicensedAccount;
use App\Models\Subscriber;
use App\Services\PendingSignalsResolver;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class PendingSignalsController extends Controller
{
    public function index(Request $request, PendingSignalsResolver $resolver): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->attributes->get('subscriber');
        /** @var LicensedAccount $licensedAccount */
        $licensedAccount = $request->attributes->get('licensedAccount');

        $eaVersion = $request->header('X-EA-Version', $request->query('ea_version'));

        return response()->json($resolver->resolve($subscriber, $licensedAccount, $eaVersion));
    }
}
