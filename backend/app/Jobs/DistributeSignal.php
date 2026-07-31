<?php

namespace App\Jobs;

use App\Models\Signal;
use App\Services\SignalDistributionService;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Bus\Dispatchable;
use Illuminate\Queue\InteractsWithQueue;
use Illuminate\Queue\SerializesModels;

/**
 * Fanning out to potentially hundreds of subscribers is exactly the kind of
 * work that shouldn't block the analyzer's POST /api/internal/signals request.
 */
class DistributeSignal implements ShouldQueue
{
    use Dispatchable, InteractsWithQueue, SerializesModels;

    public function __construct(public int $signalId) {}

    public function handle(SignalDistributionService $distributionService): void
    {
        $signal = Signal::query()->find($this->signalId);

        if ($signal) {
            $distributionService->distribute($signal);
        }
    }
}
