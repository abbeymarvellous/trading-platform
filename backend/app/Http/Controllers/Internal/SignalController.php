<?php

namespace App\Http\Controllers\Internal;

use App\Http\Controllers\Controller;
use App\Http\Requests\Internal\StoreSignalRequest;
use App\Http\Resources\SignalResource;
use App\Jobs\DistributeSignal;
use App\Models\Signal;
use Illuminate\Http\JsonResponse;

class SignalController extends Controller
{
    public function store(StoreSignalRequest $request): JsonResponse
    {
        $signal = Signal::query()->create($request->validated());

        // Fanning out to potentially hundreds of subscribers must not block
        // the analyzer's request.
        DistributeSignal::dispatch($signal->id);

        return (new SignalResource($signal))->response()->setStatusCode(201);
    }
}
