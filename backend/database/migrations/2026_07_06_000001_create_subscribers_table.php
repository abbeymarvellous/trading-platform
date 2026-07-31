<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('subscribers', function (Blueprint $table) {
            $table->id();
            $table->string('name');
            $table->string('email')->unique();
            $table->timestamp('email_verified_at')->nullable();
            $table->string('password');
            $table->string('license_key')->unique();
            $table->unsignedInteger('num_licensed_accounts')->default(1);
            $table->enum('license_status', ['trial', 'active', 'expired', 'cancelled', 'suspended'])
                ->default('trial');
            $table->timestamp('trial_ends_at')->nullable();
            $table->timestamp('subscription_ends_at')->nullable();
            $table->string('paystack_authorization_code')->nullable();
            $table->rememberToken();
            $table->timestamps();
            $table->softDeletes();

            $table->index('license_status');
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('subscribers');
    }
};
