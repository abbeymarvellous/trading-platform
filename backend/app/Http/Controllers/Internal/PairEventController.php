<?php

namespace App\Http\Controllers\Internal;

use App\Http\Controllers\Controller;
use App\Http\Requests\Internal\StorePairEventRequest;
use App\Jobs\SendStageEventAlert;
use App\Models\Pair;
use Illuminate\Http\JsonResponse;

class PairEventController extends Controller
{
    /**
     * Stage-transition events never create a signal record -- they only
     * trigger the admin notification email for that strategy stage.
     */
    public function store(StorePairEventRequest $request, Pair $pair): JsonResponse
    {
        SendStageEventAlert::dispatch($pair->id, $request->string('event_type')->value(), $request->array('metadata'));

        return response()->json(['message' => 'Event recorded.'], 202);
    }
}
