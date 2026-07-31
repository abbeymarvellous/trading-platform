<?php

namespace App\Models;

use App\Enums\AnnouncementChannel;
use App\Enums\AudienceType;
use Database\Factories\AnnouncementFactory;
use Illuminate\Database\Eloquent\Factories\HasFactory;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;
use Illuminate\Database\Eloquent\Relations\HasMany;

class Announcement extends Model
{
    /** @use HasFactory<AnnouncementFactory> */
    use HasFactory;

    protected $fillable = [
        'admin_user_id',
        'title',
        'body',
        'channel',
        'audience_type',
        'audience_value',
        'sent_at',
    ];

    protected function casts(): array
    {
        return [
            'channel' => AnnouncementChannel::class,
            'audience_type' => AudienceType::class,
            'audience_value' => 'array',
            'sent_at' => 'datetime',
        ];
    }

    public function adminUser(): BelongsTo
    {
        return $this->belongsTo(AdminUser::class);
    }

    public function notifications(): HasMany
    {
        return $this->hasMany(Notification::class, 'source_announcement_id');
    }
}
