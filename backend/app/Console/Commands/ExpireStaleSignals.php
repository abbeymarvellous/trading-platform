<?php

namespace App\Console\Commands;

use App\Enums\ExecutionStatus;
use App\Models\Signal;
use App\Models\SignalDelivery;
use Illuminate\Console\Command;

class ExpireStaleSignals extends Command
{
    protected $signature = 'signals:expire-stale';

    protected $description = 'Mark undelivered/unfilled signal_deliveries as expired once their signal\'s expiry_time has passed';

    public function handle(): int
    {
        $expiredSignalIds = Signal::query()
            ->where('expiry_time', '<', now())
            ->pluck('id');

        if ($expiredSignalIds->isEmpty()) {
            return self::SUCCESS;
        }

        // Only 'pending' deliveries expire -- 'placed'/'filled' already have a real
        // order behind them (a trade_logs row), which the expiry sweep must not touch.
        $updated = SignalDelivery::query()
            ->whereIn('signal_id', $expiredSignalIds)
            ->where('execution_status', ExecutionStatus::Pending->value)
            ->update(['execution_status' => ExecutionStatus::Expired->value]);

        $this->info("Expired {$updated} signal_deliveries.");

        return self::SUCCESS;
    }
}
