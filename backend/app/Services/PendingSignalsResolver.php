<?php

namespace App\Services;

use App\Enums\EntryType;
use App\Enums\TradeStatus;
use App\Models\EaVersion;
use App\Models\LicensedAccount;
use App\Models\PlatformSetting;
use App\Models\SignalDelivery;
use App\Models\Subscriber;
use App\Models\TradeLog;

/**
 * Builds the full /api/ea/pending-signals response. Kept out of the
 * controller since it's the single most business-logic-heavy endpoint in the
 * API: license/suspension gating, the three subscriber-controlled entry
 * toggles, the admin distribution pause, and EA-version flagging all meet
 * here.
 *
 * Filtering of allow_scob_addons / allow_continuation_entries /
 * allow_multi_pair_positions / {broker}_distribution_enabled happens
 * server-side (rather than returning flags for the EA to interpret) so the
 * EA stays a thin client and every subscriber's rules are enforced
 * consistently in one place.
 */
class PendingSignalsResolver
{
    public function resolve(Subscriber $subscriber, LicensedAccount $account, ?string $eaVersion): array
    {
        $settings = $subscriber->settings;

        $response = [
            'license_status' => $subscriber->hasUsableLicense() ? $subscriber->license_status->value : 'expired',
            'account_suspended' => ! $account->is_active,
            'signals' => [],
            'settings' => $settings ? [
                'risk_mode' => $settings->risk_mode->value,
                'risk_value' => (float) $settings->risk_value,
                'max_total_risk_pct' => $settings->max_total_risk_pct !== null ? (float) $settings->max_total_risk_pct : null,
                'allow_scob_addons' => $settings->allow_scob_addons,
                'allow_continuation_entries' => $settings->allow_continuation_entries,
                'allow_multi_pair_positions' => $settings->allow_multi_pair_positions,
            ] : null,
            'tp_updates' => TradeLog::query()
                ->where('licensed_account_id', $account->id)
                ->where('tp_update_pending', true)
                ->get(['id', 'ticket_id', 'confirmed_tp'])
                ->map(fn (TradeLog $trade) => [
                    'trade_log_id' => $trade->id,
                    'ticket_id' => $trade->ticket_id,
                    'confirmed_tp' => (float) $trade->confirmed_tp,
                ])->all(),
            'ea_outdated' => $this->isEaOutdated($eaVersion),
        ];

        $account->forceFill(['last_reported_ea_version' => $eaVersion])->saveQuietly();

        if (! $subscriber->hasUsableLicense() || ! $account->is_active || ! $settings) {
            return $response;
        }

        $response['signals'] = $this->collectDeliverableSignals($account, $settings);

        return $response;
    }

    private function collectDeliverableSignals(LicensedAccount $account, $settings): array
    {
        $openPairIds = TradeLog::query()
            ->where('licensed_account_id', $account->id)
            ->where('status', TradeStatus::Open->value)
            ->join('signals', 'signals.id', '=', 'trade_logs.signal_id')
            ->pluck('signals.pair_id')
            ->unique();

        $derivDistributionEnabled = (bool) PlatformSetting::get('deriv_distribution_enabled', true);
        $forexDistributionEnabled = (bool) PlatformSetting::get('forex_distribution_enabled', true);

        $deliveries = SignalDelivery::query()
            ->where('licensed_account_id', $account->id)
            ->whereNull('delivered_at')
            ->with(['signal.pair'])
            ->get();

        $deliverable = [];
        $deliveredIds = [];

        foreach ($deliveries as $delivery) {
            $signal = $delivery->signal;
            $pair = $signal->pair;

            if ($signal->isExpired()) {
                continue;
            }

            $distributionEnabled = $pair->broker_source->value === 'deriv' ? $derivDistributionEnabled : $forexDistributionEnabled;
            if (! $distributionEnabled) {
                continue;
            }

            if ($signal->entry_type === EntryType::SCOBAddon && ! $settings->allow_scob_addons) {
                continue;
            }

            if ($signal->parent_signal_id !== null && $signal->entry_type !== EntryType::SCOBAddon && ! $settings->allow_continuation_entries) {
                continue;
            }

            if (! $settings->allow_multi_pair_positions && $openPairIds->isNotEmpty() && ! $openPairIds->contains($pair->id)) {
                continue;
            }

            $deliverable[] = [
                'signal_delivery_id' => $delivery->id,
                'signal_id' => $signal->id,
                'pair' => $pair->symbol,
                'direction' => $signal->direction->value,
                'entry_price' => (float) $signal->entry_price,
                'sl_price' => (float) $signal->sl_price,
                'tp_price' => (float) $signal->tp_price,
                'entry_type' => $signal->entry_type->value,
                'expiry_time' => $signal->expiry_time->toIso8601String(),
                'reasoning_metadata' => $signal->reasoning_metadata,
            ];
            $deliveredIds[] = $delivery->id;
        }

        if ($deliveredIds !== []) {
            SignalDelivery::query()->whereIn('id', $deliveredIds)->update(['delivered_at' => now()]);
        }

        return $deliverable;
    }

    private function isEaOutdated(?string $eaVersion): bool
    {
        if (! $eaVersion) {
            return false;
        }

        $latest = EaVersion::query()->latest('released_at')->value('version_number');

        if (! $latest) {
            return false;
        }

        return version_compare($eaVersion, $latest, '<');
    }
}
