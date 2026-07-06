<?php

namespace App\Services;

use App\Enums\TradeStatus;
use App\Models\Signal;
use App\Models\SignalDelivery;
use App\Models\Subscriber;
use App\Models\TradeLog;
use Illuminate\Support\Collection;

/**
 * Shared by both the subscriber-scoped and admin platform-wide performance
 * endpoints -- the aggregate math (win rate, avg RR, signals per pair) is
 * identical, only which trades/signals are in scope differs.
 *
 * risk_reward_ratio lives inside signals.reasoning_metadata (a JSON column),
 * so the average is computed in PHP over the matched signals rather than via
 * DB-specific JSON operators, which would otherwise diverge between the
 * sqlite used in tests/local dev and the mysql used in production.
 */
class PerformanceStatsService
{
    public function forSubscriber(Subscriber $subscriber): array
    {
        $closedTrades = TradeLog::query()
            ->where('subscriber_id', $subscriber->id)
            ->whereIn('status', [TradeStatus::ClosedTp->value, TradeStatus::ClosedSl->value])
            ->with('signal.pair')
            ->get();

        return array_merge(
            ['total_signals' => SignalDelivery::query()->where('subscriber_id', $subscriber->id)->count()],
            $this->aggregate($closedTrades),
        );
    }

    public function platformWide(): array
    {
        $closedTrades = TradeLog::query()
            ->whereIn('status', [TradeStatus::ClosedTp->value, TradeStatus::ClosedSl->value])
            ->with('signal.pair')
            ->get();

        return array_merge(
            ['total_signals' => Signal::query()->count()],
            $this->aggregate($closedTrades),
        );
    }

    private function aggregate(Collection $closedTrades): array
    {
        $wins = $closedTrades->where('status', TradeStatus::ClosedTp)->count();
        $losses = $closedTrades->where('status', TradeStatus::ClosedSl)->count();
        $totalClosed = $wins + $losses;

        $riskRewardRatios = $closedTrades
            ->map(fn (TradeLog $trade) => $trade->signal?->reasoning_metadata['risk_reward_ratio'] ?? null)
            ->filter(fn ($ratio) => is_numeric($ratio));

        $signalsPerPair = $closedTrades
            ->groupBy(fn (TradeLog $trade) => $trade->signal?->pair?->symbol ?? 'unknown')
            ->map(fn (Collection $trades) => $trades->count());

        return [
            'total_closed_trades' => $totalClosed,
            'wins' => $wins,
            'losses' => $losses,
            'win_rate' => $totalClosed > 0 ? round($wins / $totalClosed, 4) : null,
            'avg_risk_reward_ratio' => $riskRewardRatios->isNotEmpty() ? round($riskRewardRatios->avg(), 2) : null,
            'signals_per_pair' => $signalsPerPair,
        ];
    }
}
