<?php

namespace App\Http\Controllers\Admin;

use App\Enums\NotificationType;
use App\Http\Controllers\Controller;
use App\Http\Requests\Admin\StorePairRequest;
use App\Http\Requests\Admin\UpdatePairRequest;
use App\Http\Resources\PairResource;
use App\Models\Pair;
use App\Services\NotificationBroadcastService;
use Illuminate\Http\JsonResponse;

class PairController extends Controller
{
    public function index(): JsonResponse
    {
        return PairResource::collection(Pair::query()->orderBy('symbol')->get())->response();
    }

    public function store(StorePairRequest $request): JsonResponse
    {
        $pair = Pair::query()->create($request->validated());

        return (new PairResource($pair))->response()->setStatusCode(201);
    }

    public function show(Pair $pair): JsonResponse
    {
        return (new PairResource($pair))->response();
    }

    /**
     * entry_model_preference is the only admin-editable pair field classified
     * as a "major" strategy change per the product spec -- threshold/override
     * values are "minor" and must NOT trigger the subscriber notification.
     */
    public function update(UpdatePairRequest $request, Pair $pair, NotificationBroadcastService $broadcast): JsonResponse
    {
        $previousEntryModel = $pair->entry_model_preference;

        $pair->update($request->validated());

        if ($request->has('entry_model_preference') && $pair->entry_model_preference !== $previousEntryModel) {
            $broadcast->broadcastToAllSubscribers(
                NotificationType::MajorStrategyChange,
                "Entry approach changed for {$pair->symbol}",
                "The entry model used for {$pair->symbol} has changed from {$previousEntryModel->value} to "
                    ."{$pair->entry_model_preference->value}.",
            );
        }

        return (new PairResource($pair))->response();
    }

    public function destroy(Pair $pair): JsonResponse
    {
        $pair->delete();

        return response()->json(['message' => 'Pair deleted.']);
    }
}
