<?php

namespace App\Services;

use App\Enums\AudienceType;
use App\Enums\NotificationType;
use App\Jobs\SendSubscriberMail;
use App\Models\Announcement;
use App\Models\Notification;
use App\Models\Subscriber;

/**
 * Bulk-inserts rows into the single unified notifications table, used both
 * for admin-composed announcements and the automatic major-strategy-change
 * notice (see Admin\PairController::update).
 */
class NotificationBroadcastService
{
    public function broadcastToAllSubscribers(NotificationType $type, string $title, string $body): void
    {
        Subscriber::query()->select('id')->chunkById(500, function ($subscribers) use ($type, $title, $body) {
            $rows = $subscribers->map(fn (Subscriber $subscriber) => [
                'subscriber_id' => $subscriber->id,
                'type' => $type->value,
                'title' => $title,
                'body' => $body,
                'created_at' => now(),
            ])->all();

            if ($rows !== []) {
                Notification::query()->insert($rows);
            }
        });
    }

    public function send(Announcement $announcement): void
    {
        $subscriberIds = $this->resolveAudience($announcement);

        if ($announcement->channel->value !== 'email') {
            foreach (array_chunk($subscriberIds, 500) as $chunk) {
                $rows = array_map(fn (int $id) => [
                    'subscriber_id' => $id,
                    'type' => 'admin_announcement',
                    'title' => $announcement->title,
                    'body' => $announcement->body,
                    'source_announcement_id' => $announcement->id,
                    'created_at' => now(),
                ], $chunk);

                Notification::query()->insert($rows);
            }
        }

        if ($announcement->channel->value !== 'dashboard') {
            foreach ($subscriberIds as $subscriberId) {
                SendSubscriberMail::dispatch($subscriberId, $announcement->title, $announcement->title, [$announcement->body]);
            }
        }

        $announcement->update(['sent_at' => now()]);
    }

    private function resolveAudience(Announcement $announcement): array
    {
        return match ($announcement->audience_type) {
            AudienceType::All => Subscriber::query()->pluck('id')->all(),
            AudienceType::LicenseStatus => Subscriber::query()
                ->whereIn('license_status', $announcement->audience_value ?? [])
                ->pluck('id')->all(),
            AudienceType::ManualList => $announcement->audience_value ?? [],
        };
    }
}
