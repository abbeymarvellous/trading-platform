<?php

namespace App\Models;

use App\Enums\NotificationType;
use Database\Factories\NotificationFactory;
use Illuminate\Database\Eloquent\Factories\HasFactory;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;

/**
 * Bespoke dashboard-notification-center model -- not Laravel's built-in
 * polymorphic notifications system. See the notifications migration.
 */
class Notification extends Model
{
    /** @use HasFactory<NotificationFactory> */
    use HasFactory;

    public const UPDATED_AT = null;

    protected $fillable = [
        'subscriber_id',
        'type',
        'title',
        'body',
        'source_announcement_id',
        'read_at',
    ];

    protected function casts(): array
    {
        return [
            'type' => NotificationType::class,
            'read_at' => 'datetime',
            'created_at' => 'datetime',
        ];
    }

    public function subscriber(): BelongsTo
    {
        return $this->belongsTo(Subscriber::class);
    }

    public function sourceAnnouncement(): BelongsTo
    {
        return $this->belongsTo(Announcement::class, 'source_announcement_id');
    }
}
