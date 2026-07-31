<?php

namespace App\Models;

use App\Enums\LicenseStatus;
use Database\Factories\SubscriberFactory;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Factories\HasFactory;
use Illuminate\Database\Eloquent\Relations\HasMany;
use Illuminate\Database\Eloquent\Relations\HasOne;
use Illuminate\Database\Eloquent\SoftDeletes;
use Illuminate\Foundation\Auth\User as Authenticatable;
use Illuminate\Support\Str;
use Laravel\Sanctum\HasApiTokens;

class Subscriber extends Authenticatable
{
    /** @use HasFactory<SubscriberFactory> */
    use HasApiTokens, HasFactory, SoftDeletes;

    protected $fillable = [
        'name',
        'email',
        'password',
        'license_key',
        'num_licensed_accounts',
        'license_status',
        'trial_ends_at',
        'subscription_ends_at',
        'paystack_authorization_code',
    ];

    protected $hidden = [
        'password',
        'remember_token',
        'paystack_authorization_code',
    ];

    protected function casts(): array
    {
        return [
            'email_verified_at' => 'datetime',
            'password' => 'hashed',
            'license_status' => LicenseStatus::class,
            'trial_ends_at' => 'datetime',
            'subscription_ends_at' => 'datetime',
            'num_licensed_accounts' => 'integer',
            // Encrypted at rest -- this is a reusable payment-charging credential.
            'paystack_authorization_code' => 'encrypted',
        ];
    }

    public function settings(): HasOne
    {
        return $this->hasOne(SubscriberSetting::class);
    }

    public function licensedAccounts(): HasMany
    {
        return $this->hasMany(LicensedAccount::class);
    }

    public function signalDeliveries(): HasMany
    {
        return $this->hasMany(SignalDelivery::class);
    }

    public function tradeLogs(): HasMany
    {
        return $this->hasMany(TradeLog::class);
    }

    public function payments(): HasMany
    {
        return $this->hasMany(Payment::class);
    }

    public function supportTickets(): HasMany
    {
        return $this->hasMany(SupportTicket::class);
    }

    public function notifications(): HasMany
    {
        return $this->hasMany(Notification::class);
    }

    /**
     * Active subscription, or a trial that hasn't passed its locked-in
     * trial_ends_at yet. Used both for EA license checks and to decide who a
     * new signal fans out to.
     */
    public function scopeLicenseUsable(Builder $query): void
    {
        $query->where(function (Builder $q) {
            $q->where('license_status', LicenseStatus::Active->value)
                ->orWhere(function (Builder $q2) {
                    $q2->where('license_status', LicenseStatus::Trial->value)
                        ->where(function (Builder $q3) {
                            $q3->whereNull('trial_ends_at')->orWhere('trial_ends_at', '>', now());
                        });
                });
        });
    }

    public function isTrialExpired(): bool
    {
        return $this->trial_ends_at !== null && $this->trial_ends_at->isPast();
    }

    public function hasUsableLicense(): bool
    {
        if ($this->license_status === LicenseStatus::Active) {
            return true;
        }

        return $this->license_status === LicenseStatus::Trial && ! $this->isTrialExpired();
    }

    public static function generateLicenseKey(): string
    {
        do {
            $key = 'TRD-'.strtoupper(Str::random(4)).'-'.strtoupper(Str::random(4)).'-'.strtoupper(Str::random(4));
        } while (static::query()->where('license_key', $key)->exists());

        return $key;
    }
}
